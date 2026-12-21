//! One protected, bounded node database. All native work, initialization and
//! affine view retirement belongs to the same fixed storage workers.

mod checkpoint;
mod config;
mod custody;
mod dispatcher;
mod migration;
mod mode;
mod native_capacity;
mod operation;
mod physical;
mod resource;
mod restore_adoption;
mod restore_input;
mod restore_stage;
mod restored_resume;
mod resume;
mod snapshot;
mod startup;
mod startup_memory;
mod view;

pub use checkpoint::{
    CheckpointInspection, ProtectedCheckpoint, ProtectedCheckpointConfig, ProtectedCheckpointJob,
    StoreInitializationWitness,
};
pub use config::{ProtectedStoreConfig, StoreFilesystemProfile};
pub use dispatcher::ProtectedStoreDispatcher;
pub use migration::{
    AggregateMigrationOwners, MigrationCommitFence, MigrationReceipt, ProtectedMigrationJob,
};
pub use mode::{StateModeObservation, STATE_MODE_FILE, STATE_MODE_NATIVE_BYTES};
pub use operation::ProtectedStoreOperation;
pub use resource::{ProtectedResourceJob, ProtectedResourceResult, ProtectedStoreResource};
pub use restore_adoption::{
    ProtectedRestoreAdoptionJob, RestoreAdoptionFence, RestoreAdoptionKind, RestoreAdoptionOwners,
    RestoreAdoptionPlan, RestoreAdoptionRequest, RestoreAdoptionStartError,
    RESTORE_ADOPTION_RESPONSE_BYTES,
};
pub use restore_input::{
    InboxHistoryComparison, ProtectedRestoreInput, ProtectedRestoreInputJob,
    ProtectedRestoreWindowFrame, RestoreInputOwners, RestoreInputPrecondition, RestoreReadFence,
    RESTORE_INPUT_RESPONSE_BYTES,
};
pub use restore_stage::{
    ProtectedRestoreDestinationConfig, ProtectedRestoreStageJob, RestoreRowDisposition,
    RestoreStageControls, RestoreStageError, RestoreStageOwners, RestoreStageReceipt,
    RestoreStageRequest, RestoreWriteFence, RestoreWriteKind,
};
pub use restored_resume::{
    ProtectedRestoredMigrationResumeJob, ProtectedRestoredMigrationResumeReceipt,
    RestoredMigrationResumeCommitFence, RestoredMigrationResumeOwners,
};
pub use resume::{
    MigrationResumeCommitFence, ProtectedMigrationResumeJob, ProtectedMigrationResumeReceipt,
};
pub use snapshot::{
    ProtectedSnapshot, ProtectedSnapshotConfig, ProtectedSnapshotJob,
    ProtectedSnapshotManifestFrame, ProtectedSnapshotProfile, ProtectedSnapshotReceipt,
    ProtectedSnapshotReceiptJob, SnapshotReceiptOwners, SnapshotReceiptReadFence,
    SNAPSHOT_RECEIPT_RESPONSE_BYTES,
};
pub use startup::{ProtectedStoreDrain, ProtectedStoreStartup};
pub use startup_memory::ProtectedStoreStartupMemory;
pub use view::{
    ProtectedStoreView, ProtectedViewInitialization, ProtectedViewJob, ProtectedViewOpenJob,
    ProtectedViewResult,
};

use std::future::Future;
use std::sync::Arc;
use std::time::Instant;

use crate::embedded::{AtomicBatch, StoreError, StoreLimits};
use crate::store_io::{StoreIoError, StoreIoJob, StoreIoKind, StoreIoReady, StoreIoSnapshot};
use physical::{FailureLatch, PhysicalStore};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProtectedStoreError {
    InvalidConfiguration,
    UnsupportedPlatform,
    UnsupportedFilesystem,
    UnsafeRoot,
    ForeignView,
    Store(StoreError),
    Io(StoreIoError),
    /// Physical commit succeeded but its protected ownership fence was lost.
    /// The caller must recover the original command; this is not abort proof.
    CommitUncertain,
}

#[derive(Debug, PartialEq, Eq)]
pub enum ProtectedFencedStoreError<E> {
    Store(ProtectedStoreError),
    Fence(E),
}

/// Readiness contains one node-owned database, never a caller-selected engine.
pub struct ProtectedStoreOwner {
    ready: StoreIoReady<PhysicalStore>,
    failure: Arc<FailureLatch>,
    observation: startup::StoreObservation,
    limits: StoreLimits,
    native_capacity: Arc<native_capacity::NativeBinding>,
}

/// One original protected startup may initialize a wholly empty new database.
/// Only its accepted native worker constructs this affine same-engine witness
/// after exclusive creation of both retained physical owner anchors. It cannot
/// escape that borrowed worker or certify a reopened, replaced or restored file.
pub struct FreshStoreInitialization<'a> {
    store: &'a crate::embedded::EmbeddedStore,
}

impl FreshStoreInitialization<'_> {
    #[must_use]
    pub fn matches_store(&self, store: &crate::embedded::EmbeddedStore) -> bool {
        std::ptr::eq(self.store, store)
    }
}

impl Clone for ProtectedStoreOwner {
    fn clone(&self) -> Self {
        Self {
            ready: self.ready.clone(),
            failure: Arc::clone(&self.failure),
            observation: self.observation.clone(),
            limits: self.limits,
            native_capacity: Arc::clone(&self.native_capacity),
        }
    }
}

impl ProtectedStoreOwner {
    /// Trusted one-time dispatcher initialization on the original storage
    /// writer. Ordinary reopening receives no fresh witness, even when the
    /// configured create option is true or the dispatch owner row is missing.
    pub fn with_initializing_store<T: Send + 'static>(
        &self,
        retained_payload_bytes: u64,
        operation: impl FnOnce(
                &crate::embedded::EmbeddedStore,
                Option<FreshStoreInitialization<'_>>,
            ) -> Result<T, StoreError>
            + Send
            + 'static,
    ) -> Result<StoreIoJob<Result<T, ProtectedStoreError>>, ProtectedStoreError> {
        self.available()?;
        self.ready
            .submit(StoreIoKind::Write, retained_payload_bytes, move |store| {
                store.with_initialization(operation)
            })
            .map_err(ProtectedStoreError::Io)
    }

    /// Validate the immutable recovery partition configured before physical
    /// startup. This creates no worker, result-read or mutation authority.
    pub fn install_recovery_capacity(
        &self,
        reserve: crate::store_io::StoreIoRecoveryCapacity,
    ) -> Result<(), ProtectedStoreError> {
        self.available()?;
        self.ready
            .install_recovery_capacity(reserve)
            .map_err(ProtectedStoreError::Io)
    }

    pub fn recovery_snapshot(
        &self,
    ) -> Result<crate::store_io::StoreIoRecoverySnapshot, ProtectedStoreError> {
        self.ready
            .recovery_snapshot()
            .map_err(ProtectedStoreError::Io)
    }

    /// Use only after current purpose-specific policy authorization. A bounded
    /// read can use the reserved worker while ordinary jobs saturate admission;
    /// a blocked physical writer remains owned and cannot be bypassed.
    pub fn with_recovery_store<T: Send + 'static>(
        &self,
        kind: StoreIoKind,
        retained_payload_bytes: u64,
        operation: impl FnOnce(&crate::embedded::EmbeddedStore) -> Result<T, StoreError>
            + Send
            + 'static,
    ) -> Result<StoreIoJob<Result<T, ProtectedStoreError>>, ProtectedStoreError> {
        self.available()?;
        self.ready
            .submit_recovery(kind, retained_payload_bytes, move |store| {
                store.with_store(kind, operation)
            })
            .map_err(ProtectedStoreError::Io)
    }

    /// Describes this actual selected engine/configuration. The digest binds
    /// native limits and the current format; it is not a qualification receipt.
    #[must_use]
    pub fn inspection_profile(&self) -> (&'static str, [u8; 32]) {
        config::inspection_profile(self.limits)
    }
    /// Compares sealed physical ownership, including clones of this same owner.
    /// Paths, epochs and caller descriptions cannot establish this identity.
    #[must_use]
    pub fn is_same_owner(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.failure, &other.failure)
    }

    /// Trusted namespace/command control operations use this same physical
    /// owner. Declare all retained payload/result bytes and the correct I/O
    /// class. Return bounded owned metadata; native read views use `open_view`
    /// and must not escape this callback. Guest execution never runs here.
    pub fn with_store<T: Send + 'static>(
        &self,
        kind: StoreIoKind,
        retained_payload_bytes: u64,
        operation: impl FnOnce(&crate::embedded::EmbeddedStore) -> Result<T, StoreError>
            + Send
            + 'static,
    ) -> Result<StoreIoJob<Result<T, ProtectedStoreError>>, ProtectedStoreError> {
        self.available()?;
        self.ready
            .submit(kind, retained_payload_bytes, move |store| {
                store.with_store(kind, operation)
            })
            .map_err(ProtectedStoreError::Io)
    }

    /// Retain an original global request owner through protected native file
    /// checks and unclaimed result destruction. Claimed responses keep that same
    /// owner in their typed delivery/frame guard. This installs no new capacity.
    pub fn with_store_retaining<T: Send + 'static>(
        &self,
        kind: StoreIoKind,
        retained_payload_bytes: u64,
        keeper: Arc<dyn std::any::Any + Send + Sync>,
        operation: impl FnOnce(&crate::embedded::EmbeddedStore) -> Result<T, StoreError>
            + Send
            + 'static,
    ) -> Result<StoreIoJob<Result<T, ProtectedStoreError>>, ProtectedStoreError> {
        self.available()?;
        self.ready
            .submit_retaining(kind, retained_payload_bytes, keeper, move |store| {
                store.with_store(kind, operation)
            })
            .map_err(ProtectedStoreError::Io)
    }

    /// Reserve captured batch bytes and intermediate encoded rows before queue
    /// allocation. The immutable owned batch executes once if accepted.
    pub fn apply(
        &self,
        batch: AtomicBatch,
    ) -> Result<StoreIoJob<Result<(), ProtectedStoreError>>, ProtectedStoreError> {
        let bytes = batch_charge(&batch, self.limits)?;
        self.available()?;
        self.ready
            .submit(StoreIoKind::Write, bytes, move |store| store.apply(batch))
            .map_err(ProtectedStoreError::Io)
    }

    /// `fence` is the host's short no-I/O acceptance check while the actual
    /// engine writer is still abortable. Protected path checks occur outside it.
    pub fn apply_fenced<E: Send + 'static>(
        &self,
        batch: AtomicBatch,
        fence_retained_bytes: u64,
        fence: impl FnOnce() -> Result<(), E> + Send + 'static,
    ) -> Result<StoreIoJob<Result<(), ProtectedFencedStoreError<E>>>, ProtectedStoreError> {
        let bytes = batch_charge(&batch, self.limits)?
            .checked_add(fence_retained_bytes)
            .ok_or(ProtectedStoreError::InvalidConfiguration)?;
        self.available()?;
        self.ready
            .submit(StoreIoKind::Write, bytes, move |store| {
                store.apply_fenced(batch, fence)
            })
            .map_err(ProtectedStoreError::Io)
    }

    pub fn snapshot(&self) -> Result<StoreIoSnapshot, ProtectedStoreError> {
        self.ready.snapshot().map_err(ProtectedStoreError::Io)
    }

    /// Read the committed logical counters for this writer generation. No
    /// job is admitted and an occupied writer returns no observation.
    pub fn logical_capacity(
        &self,
    ) -> Result<crate::embedded::StoreLogicalCapacity, ProtectedStoreError> {
        if let Some(error) = self.failure.get() {
            return Err(error);
        }
        let capacity = self
            .observation
            .logical
            .snapshot(self.limits)
            .map_err(ProtectedStoreError::Store)?;
        self.failure.get().map_or(Ok(capacity), Err)
    }

    /// Observe the original backing file without admitting an engine job.
    pub fn file_capacity(&self) -> Result<crate::embedded::StoreFileCapacity, ProtectedStoreError> {
        if let Some(error) = self.failure.get() {
            return Err(error);
        }
        self.observation
            .file
            .capacity()
            .map_err(ProtectedStoreError::Store)
    }

    #[must_use]
    pub fn failure(&self) -> Option<ProtectedStoreError> {
        self.failure.get()
    }

    pub fn close(&self) {
        self.ready.close();
    }

    pub fn quarantine(&self) {
        self.ready.quarantine();
    }

    pub fn drain_async<F: Future<Output = ()>>(
        &self,
        deadline: Instant,
        wait: F,
    ) -> Result<ProtectedStoreDrain<F>, ProtectedStoreError> {
        self.ready
            .drain_async(deadline, wait)
            .map(ProtectedStoreDrain::new)
            .map_err(ProtectedStoreError::Io)
    }

    pub fn reap_retired_threads(&self) -> Result<usize, ProtectedStoreError> {
        self.ready
            .reap_retired_threads()
            .map_err(ProtectedStoreError::Io)
    }

    /// Remaining owned OS thread handles, including workers finishing their
    /// exit epilogue after the physical-worker count reaches zero.
    pub fn pending_thread_joins(&self) -> Result<usize, ProtectedStoreError> {
        self.ready
            .pending_thread_joins()
            .map_err(ProtectedStoreError::Io)
    }

    fn available(&self) -> Result<(), ProtectedStoreError> {
        self.native_capacity.seal()?;
        self.failure.get().map_or(Ok(()), Err)
    }
}

fn batch_charge(batch: &AtomicBatch, limits: StoreLimits) -> Result<u64, ProtectedStoreError> {
    let invalid = || ProtectedStoreError::Store(StoreError::Capacity);
    if batch.expectations.len() > limits.maximum_batch_rows
        || batch.mutations.len() > limits.maximum_batch_rows
    {
        return Err(invalid());
    }
    let entries = batch
        .expectations
        .capacity()
        .checked_add(batch.mutations.capacity())
        .and_then(|entries| {
            entries.checked_mul(std::mem::size_of::<crate::embedded::ExpectedRow>())
        });
    let mut bytes = u64::try_from(entries.ok_or_else(invalid)?).map_err(|_| invalid())?;
    let values = batch
        .expectations
        .iter()
        .map(|row| (&row.key.key, &row.value))
        .chain(batch.mutations.iter().map(|row| (&row.key.key, &row.value)));
    for (key, value) in values {
        let amount = key
            .capacity()
            .checked_add(value.as_ref().map_or(0, Vec::capacity))
            .and_then(|bytes| bytes.checked_mul(2))
            .and_then(|bytes| bytes.checked_add(256))
            .and_then(|bytes| u64::try_from(bytes).ok())
            .ok_or_else(invalid)?;
        bytes = bytes.checked_add(amount).ok_or_else(invalid)?;
    }
    Ok(bytes)
}

#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
mod tests;
