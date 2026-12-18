//! Closed current package/schema, linked rows and conservative clock owners.
use super::{authority::Authority, catalog::Catalog, request::Action};
use latent_core::native_capacity::{NativeBufferPermit, NativeReservation};
use latent_effects::{
    authority::EffectTime, dispatch_store::DispatchCatalog, runtime::EffectTimeSource,
};
use latent_state::{
    embedded::{Family, ReadView, RowKey, StoreError},
    namespace::{catalog::NamespaceCatalog, NamespaceRecord},
    payload_references,
    recovery::{
        namespace_resume::NamespaceRecoveryView,
        snapshot::{RequiredArtifact, SnapshotClosure},
    },
    store_identity::{ExternalCheckpoint, StoreIdentity},
    tenant::TenantQuota,
};
use sha2::{Digest, Sha256};
use std::sync::Arc;
type Validator = fn(&RowKey, &[u8]) -> Result<(), StoreError>;

pub(super) struct Codecs {
    pub catalog: Catalog,
    pub authority: Authority,
    pub action: Action,
    pub runtime: [u8; 32],
    pub review: [u8; 32],
    pub namespace: NamespaceRecord,
    pub identity: StoreIdentity,
    pub quotas: Vec<TenantQuota>,
    pub payloads: Option<super::super::store::InventoryPayloads>,
    #[cfg(target_os = "linux")]
    pub restored_payloads: super::restore::RestoredPayloads,
    pub checkpoint: ExternalCheckpoint,
    pub original: Arc<NativeReservation>,
    pub _metadata: NativeBufferPermit,
}

impl Codecs {
    #[cfg(target_os = "linux")]
    pub fn payload_destination(&self) -> Result<std::path::PathBuf, StoreError> {
        let (Action::InspectRestore {
            destination_root: destination,
            ..
        }
        | Action::Restore {
            destination_root: destination,
            ..
        }) = &self.action
        else {
            return Err(StoreError::Invalid);
        };
        let (_, provider) = self
            .payloads
            .as_ref()
            .ok_or(StoreError::UnsupportedFormat)?;
        let parent = destination.parent().ok_or(StoreError::Invalid)?;
        let root = parent.join(format!("provider-blobs-{}", provider.id));
        if root == *destination || root.as_os_str().len() > 4096 {
            return Err(StoreError::Conflict);
        }
        Ok(root)
    }

    pub fn identities(
        catalog: &Catalog,
        actor: &str,
        action: &Action,
    ) -> Result<([u8; 32], [u8; 32]), StoreError> {
        let mut runtime = Sha256::new();
        runtime.update(b"latent.current.installed-offline-review.v2\0");
        runtime.update(latent_state::embedded::STORE_FORMAT);
        runtime.update(serde_json::to_vec(&catalog.formats).map_err(|_| StoreError::Invalid)?);
        let runtime: [u8; 32] = runtime.finalize().into();
        let mut review = Sha256::new();
        review.update(b"latent.current.native-schema-review.v3\0");
        review.update(runtime);
        // The target's proofs must remain identical through the later
        // activation under the newly installed writer. All participants,
        // including the current publication, are still covered below.
        let schema = catalog.reviewed_schema(action)?;
        review.update(schema.proof_digest());
        review.update(schema.declaration_digest());
        let mut sources = catalog.schemas.iter().collect::<Vec<_>>();
        sources.sort_by(|one, two| {
            one.operation
                .publication()
                .publication()
                .as_str()
                .cmp(two.operation.publication().publication().as_str())
        });
        for source in sources {
            for identity in [
                source.operation.publication().publication().as_str(),
                &source.operation.publication().release().0,
            ] {
                review.update((identity.len() as u64).to_le_bytes());
                review.update(identity.as_bytes());
            }
            review.update(source.schema.proof_digest());
            review.update(source.schema.declaration_digest());
        }
        review.update((actor.len() as u64).to_le_bytes());
        review.update(actor.as_bytes());
        // Preserve the original fingerprint when the explicit option is
        // absent. A different pause can never complete a staged operation.
        if let Some(pause) = action.pending_pause() {
            review.update(b"latent.migration.unattempted-effects.v1\0");
            review.update(pause);
        }
        Ok((runtime, review.finalize().into()))
    }
    pub fn check(&self) -> Result<(), StoreError> {
        self.authority.check(self.action.purposes()[0])?;
        self.catalog.current()?;
        self.original
            .with_live(|| ())
            .map_err(|_| StoreError::SnapshotExpired)
    }
    pub fn fence(
        &self,
        purpose: &str,
        action: impl FnOnce() -> Result<(), StoreError>,
    ) -> Result<(), StoreError> {
        self.check()?;
        let publications = self
            .catalog
            .schemas
            .iter()
            .map(|schema| schema.operation.publication().clone())
            .collect::<Vec<_>>();
        self.authority
            .with_current_dependencies(purpose, &publications, action)
    }
    pub fn time(&self) -> Result<EffectTime, StoreError> {
        let time = self.authority.clock.observe();
        if !time.continuity_proven || time.unix_millis < self.checkpoint.clock_floor_millis() {
            return Err(StoreError::Unavailable);
        }
        Ok(time)
    }
    pub fn selected_view(&self, view: &ReadView) -> Result<NamespaceRecoveryView, StoreError> {
        let selected = &self.catalog.primary().operation;
        let observed = NamespaceRecoveryView::capture(
            view,
            &selected.target().tenant,
            &latent_core::StateNamespaceId(selected.namespace().into()),
        )?;
        if observed.namespace.version.incarnation != selected.incarnation() {
            return Err(StoreError::Conflict);
        }
        self.catalog
            .primary()
            .schema
            .require_namespace(&observed.namespace)
            .map_err(|_| StoreError::UnsupportedFormat)?;
        Ok(observed)
    }
    pub fn closure(&self, view: &ReadView) -> Result<SnapshotClosure, StoreError> {
        self.validate_installation(view)?;
        self.catalog.closure(view, self.authority.deadline)
    }

    pub(super) fn validate_installation(&self, view: &ReadView) -> Result<(), StoreError> {
        self.inbox_custody(view)?;
        let owner = DispatchCatalog::checkpoint(view)?.ok_or(StoreError::Corrupt)?;
        if owner.0 < self.checkpoint.dispatch_owner_epoch()
            || owner.1 < self.checkpoint.clock_floor_millis()
            || self.time()?.unix_millis < owner.1
        {
            return Err(StoreError::Unavailable);
        }
        Ok(())
    }
    pub(super) fn inbox_custody(
        &self,
        view: &ReadView,
    ) -> Result<Option<latent_state::store_identity::InboxCustodyWatermark>, StoreError> {
        self.check()?;
        let observed = super::super::validation::validate_offline_inventory(
            view,
            &self.identity,
            &self.quotas,
            &self.original,
            self.payloads.as_ref(),
        )?;
        if observed != self.checkpoint.inbox_custody() {
            return Err(StoreError::Conflict);
        }
        Ok(observed)
    }
    pub(super) fn restored_closure(&self, view: &ReadView) -> Result<SnapshotClosure, StoreError> {
        self.check()?;
        let identity = self
            .action
            .restore_destination_identity(&self.identity)
            .map_err(|_| StoreError::Invalid)?;
        #[cfg(target_os = "linux")]
        let payloads = self.restored_payloads.for_view(self, view)?;
        #[cfg(not(target_os = "linux"))]
        let payloads = None;
        super::super::validation::validate_offline_inventory(
            view,
            &identity,
            &self.quotas,
            &self.original,
            payloads.as_ref(),
        )?;
        let owner = DispatchCatalog::checkpoint(view)?.ok_or(StoreError::Corrupt)?;
        if owner.0 < self.checkpoint.dispatch_owner_epoch()
            || owner.1 < self.checkpoint.clock_floor_millis()
            || self.time()?.unix_millis < owner.1
        {
            return Err(StoreError::Unavailable);
        }
        self.catalog.closure(view, self.authority.deadline)
    }
    pub fn artifact(&self, artifact: &RequiredArtifact) -> Result<(), StoreError> {
        self.check()?;
        if self.catalog.artifacts.contains(artifact)
            || self.catalog.authenticates_migration_package(artifact)
        {
            Ok(())
        } else {
            Err(StoreError::UnsupportedFormat)
        }
    }
    pub fn row(&self, key: &RowKey, bytes: &[u8]) -> Result<(), StoreError> {
        self.check()?;
        if payload_references::owns_row(key) {
            if self.payloads.is_none() {
                super::super::validation::reject_unverified_payload(key, bytes)?;
            }
            return if payload_references::row_tenant(key, bytes)? == self.namespace.tenant.0 {
                Ok(())
            } else {
                Err(StoreError::Conflict)
            };
        }
        match latent_state::inbox_scope::retained_scope(key, bytes) {
            Ok(scope) => {
                return if scope.tenant == self.namespace.tenant.0
                    && scope.namespace == self.namespace.id.0
                    && scope.incarnation == self.namespace.version.incarnation
                {
                    Ok(())
                } else {
                    Err(StoreError::Conflict)
                };
            }
            Err(StoreError::UnsupportedFormat) => {}
            Err(error) => return Err(error),
        }
        match latent_commit::atomic::validate_row(key, bytes) {
            Err(StoreError::UnsupportedFormat) => {}
            result => return result,
        }
        if *key == latent_state::tenant::guard_key() {
            return latent_state::tenant::validate_guard_bytes(bytes, &self.quotas);
        }
        if key.family == Family::Maintenance
            && key.key.starts_with(latent_state::tenant::QUOTA_PREFIX)
        {
            let record = latent_state::tenant::TenantRecord::decode(bytes)?;
            return if self.quotas.contains(&record.quota)
                && *key == latent_state::tenant::quota_key(&record.quota.tenant)?
            {
                Ok(())
            } else {
                Err(StoreError::UnsupportedFormat)
            };
        }
        match latent_state::session::validate_row_in_namespace(key, bytes, &self.namespace) {
            Err(StoreError::UnsupportedFormat) => {}
            result => return result,
        }
        let validators: [Validator; 9] = [
            latent_wire::phase4::StateManagementBackend::validate_operation_bytes,
            |key, bytes| {
                NamespaceCatalog::validate_row(key, bytes).map_err(|error| match error {
                    latent_state::namespace::NamespaceError::UnsupportedFormat => {
                        StoreError::UnsupportedFormat
                    }
                    _ => StoreError::Corrupt,
                })
            },
            latent_effects::dispatch_store::validate_row,
            latent_state::store_identity::StoreIdentity::validate_row,
            latent_state::recovery::RecoveryGuard::validate_row,
            latent_state::recovery::migration::AggregateMigrationProgress::validate_row,
            latent_state::recovery::resume::MigrationResumeReceipt::validate_row,
            latent_state::recovery::namespace_resume::NamespaceResumeReceipt::validate_row,
            latent_state::recovery::restored_resume::RestoredMigrationResumeReceipt::validate_row,
        ];
        for validator in validators {
            match validator(key, bytes) {
                Err(StoreError::UnsupportedFormat) => {}
                result => return result,
            }
        }
        Err(StoreError::UnsupportedFormat)
    }
}
