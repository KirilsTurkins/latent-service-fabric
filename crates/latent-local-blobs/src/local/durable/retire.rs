//! Reclaim one reviewed immutable object without sweeping nearby entries.
use super::{storage, BlobReference, EmbeddedStore, LocalBlobError, LocalBlobStore, ReadView};
use crate::local::{fs, Ordering, ReferenceRecord, Result, TenantId, RECORD_BYTES};
use latent_state::{
    embedded::FencedStoreError,
    payload_references::{
        prepare_retired_head_removal, review_physical_owner_page, LocalPayloadIdentity,
    },
};
use sha2::{Digest, Sha256};

struct ReclamationReview {
    token: String,
    physical: LocalPayloadIdentity,
    generation: u64,
    present: bool,
}

impl LocalBlobStore {
    /// Return a review token for a known object with no durable or physical owner.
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
        self.reclamation_review(view, scope, reference, checkpoint)
            .map(|review| review.map(|review| review.token))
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
        let review = self
            .reclamation_review(&view, scope, reference, checkpoint)?
            .ok_or(LocalBlobError::Busy)?;
        if review.token != expected_token {
            return Err(LocalBlobError::Busy);
        }
        let removal = prepare_retired_head_removal(&view, &review.physical, review.generation)
            .map_err(storage)?;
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
        let bytes = if review.present {
            self.release_reference_checked(scope, reference, true, &current)?;
            self.reclaim_released_object(&key, &current)?
        } else {
            // Recover an interrupted retirement whose directory is already
            // gone. Keep physical and metadata retirement in the same order.
            current()?;
            self.inner.objects.sync()?;
            0
        };
        drop(view);
        store
            .apply_fenced(removal, || {
                checkpoint()?;
                self.inner.check()?;
                if self.inner.objects.present(&key)? {
                    return Err(LocalBlobError::Busy);
                }
                Ok(())
            })
            .map_err(|error| match error {
                FencedStoreError::Store(error) => storage(error),
                FencedStoreError::Fence(error) => error,
            })?;
        Ok(bytes)
    }

    fn reclamation_review(
        &self,
        view: &ReadView,
        scope: &TenantId,
        reference: &BlobReference,
        checkpoint: &dyn Fn() -> Result<()>,
    ) -> Result<Option<ReclamationReview>> {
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
        let object = self.inner.state()?.objects.get(&key).cloned();
        let referenced = object
            .as_ref()
            .map(|object| object.referenced.load(Ordering::Acquire));
        let mut hash = Sha256::new();
        hash.update(b"LSF retired immutable payload review v1\0");
        hash.update(physical.provider_configuration);
        hash.update(key.as_bytes());
        hash.update(generation.to_le_bytes());
        if let Some(referenced) = referenced {
            let directory = self.inner.objects.child(&key, false)?;
            match directory.open_file("STAGE.json", false, false, RECORD_BYTES as u64) {
                Ok(stage) => {
                    hash.update([0]);
                    fs::Identity::of(&stage)?.hash_into(&mut hash);
                }
                // A previous attempt can remove the staging receipt before
                // the last directory unlink. Review that directory anew.
                Err(LocalBlobError::NotFound) if !referenced => {
                    hash.update([1]);
                    fs::Identity::of(&directory.file)?.hash_into(&mut hash);
                }
                Err(error) => return Err(error),
            }
        } else {
            if self.inner.objects.present(&key)? {
                return Err(LocalBlobError::Corrupt);
            }
            hash.update([2]);
        }
        checkpoint()?;
        let _ = view.is_empty().map_err(storage)?;
        self.inner.check()?;
        if object.as_ref().is_some_and(|object| {
            object.pins.load(Ordering::Acquire) != 0
                || object.durable_pins.load(Ordering::Acquire) != 0
        }) {
            return Ok(None);
        }
        Ok(Some(ReclamationReview {
            token: format!(
                "sha256:{:x}",
                latent_core::digest::HexDigest(hash.finalize())
            ),
            physical,
            generation,
            present: referenced.is_some(),
        }))
    }
}
