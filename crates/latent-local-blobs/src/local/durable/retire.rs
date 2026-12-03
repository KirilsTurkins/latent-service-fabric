//! Reclaim one reviewed immutable object without sweeping nearby entries.
use super::{storage, BlobReference, EmbeddedStore, LocalBlobError, LocalBlobStore, ReadView};
use crate::local::{fs, Ordering, ReferenceRecord, Result, TenantId, RECORD_BYTES};
use latent_state::payload_references::review_physical_owner_page;
use sha2::{Digest, Sha256};

impl LocalBlobStore {
    /// Return a review token for a known object with no remaining durable owner.
    /// A missing ownership head is not evidence that an untracked blob is stale.
    pub fn inspect_durable_reclamation(
        &self,
        view: &ReadView,
        scope: &TenantId,
        reference: &BlobReference,
        checkpoint: &dyn Fn() -> Result<()>,
    ) -> Result<Option<String>> {
        let _work = self.inner.work()?;
        let _publication = self.inner.publication()?;
        self.reclamation_token(view, scope, reference, checkpoint)
    }

    /// Retire the exact reviewed object through the installed state binding.
    /// Recheck live durable owners and provisional pins under the publication
    /// guard. The tombstone and removal keep the original crash ordering.
    pub fn reclaim_durable_reference(
        &self,
        store: &EmbeddedStore,
        scope: &TenantId,
        reference: &BlobReference,
        expected_token: &str,
        checkpoint: &dyn Fn() -> Result<()>,
    ) -> Result<u64> {
        let _work = self.inner.work()?;
        let _publication = self.inner.publication()?;
        let view = store.snapshot().map_err(storage)?;
        let token = self
            .reclamation_token(&view, scope, reference, checkpoint)?
            .ok_or(LocalBlobError::Busy)?;
        if token != expected_token {
            return Err(LocalBlobError::Busy);
        }
        let record = ReferenceRecord::requested(
            self.namespace(),
            scope,
            reference,
            self.limits().maximum_object_bytes,
        )?;
        let key = record.key();
        let current = || {
            checkpoint()?;
            view.is_empty().map_err(storage)?;
            self.inner.check()
        };
        self.release_reference_checked(scope, reference, true, &current)?;
        self.reclaim_released_object(&key, &current)
    }

    fn reclamation_token(
        &self,
        view: &ReadView,
        scope: &TenantId,
        reference: &BlobReference,
        checkpoint: &dyn Fn() -> Result<()>,
    ) -> Result<Option<String>> {
        checkpoint()?;
        let physical = self.retention_identity(view, scope, reference)?;
        let (page, generation) =
            review_physical_owner_page(view, &physical, None).map_err(storage)?;
        let Some(generation) = generation else {
            return Ok(None);
        };
        if !page.references.is_empty() || page.resume.is_some() {
            return Ok(None);
        }
        let record = ReferenceRecord::requested(
            self.namespace(),
            scope,
            reference,
            self.limits().maximum_object_bytes,
        )?;
        let key = record.key();
        let Some(referenced) = self
            .inner
            .state()?
            .objects
            .get(&key)
            .map(|object| object.referenced.load(Ordering::Acquire))
        else {
            return Ok(None);
        };
        let directory = self.inner.objects.child(&key, false)?;
        let mut hash = Sha256::new();
        hash.update(b"LSF retired immutable payload review v1\0");
        hash.update(physical.provider_configuration);
        hash.update(key.as_bytes());
        hash.update(generation.to_le_bytes());
        match directory.open_file("STAGE.json", false, false, RECORD_BYTES as u64) {
            Ok(stage) => {
                hash.update([0]);
                fs::Identity::of(&stage)?.hash_into(&mut hash);
            }
            // A previous attempt can remove the staging receipt before the
            // last directory unlink. Review that retired directory anew.
            Err(LocalBlobError::NotFound) if !referenced => {
                hash.update([1]);
                fs::Identity::of(&directory.file)?.hash_into(&mut hash);
            }
            Err(error) => return Err(error),
        }
        checkpoint()?;
        Ok(Some(format!(
            "sha256:{:x}",
            latent_core::digest::HexDigest(hash.finalize())
        )))
    }
}
