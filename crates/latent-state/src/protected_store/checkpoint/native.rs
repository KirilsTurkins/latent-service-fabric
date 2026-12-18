use latent_core::native_capacity::NativeReservation;
use std::sync::Arc;

use super::{
    CheckpointInspection, InventoryObservation, ProtectedCheckpointConfig,
    StoreInitializationWitness,
};
use crate::embedded::{ReadView, StoreError};
use crate::protected_store::physical::{FailureLatch, PhysicalStore};
use crate::store_identity::{ExternalCheckpoint, StoreIdentity};

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
use latent_protected_files::{ProtectedMutableFile, ProtectedRoot};
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
use std::os::unix::fs::{FileExt, MetadataExt};

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const FILE_NAME: &str = "transaction-checkpoint.v1";
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const LOCK_NAME: &str = "transaction-checkpoint-owner.lock";

pub(in crate::protected_store) struct CheckpointFile {
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    root: ProtectedRoot,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fence: ProtectedMutableFile,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    lock_fence: ProtectedMutableFile,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    file: Option<std::fs::File>,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    root_lock: Option<std::fs::File>,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    current: std::sync::Mutex<Option<ExternalCheckpoint>>,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    created_here: bool,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    identity: StoreIdentity,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    failure: Arc<FailureLatch>,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    original: Arc<NativeReservation>,
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
impl ProtectedCheckpointConfig {
    /// Candidate checks have no fresh-store witness. In particular, ordinary
    /// startup's permission to initialize a lock file does not apply here.
    pub(in crate::protected_store) fn check_existing(
        &self,
        business: &ProtectedRoot,
        identity: &StoreIdentity,
        dispatch: Option<(u64, u64)>,
        inventory: impl FnOnce() -> Result<
            Option<crate::store_identity::InboxCustodyWatermark>,
            StoreError,
        >,
    ) -> Result<(), StoreError> {
        let unsafe_root = |_| StoreError::Unavailable;
        let root = ProtectedRoot::open(&self.root).map_err(unsafe_root)?;
        root.require_private_owner().map_err(unsafe_root)?;
        if root.filesystem_type().map_err(unsafe_root)? != 0xef53
            || !business.is_separate_from(&root).map_err(unsafe_root)?
        {
            return Err(StoreError::Invalid);
        }
        let (lock, lock_fence) = root
            .open_mutable_file(LOCK_NAME, 1, false)
            .map_err(unsafe_root)?;
        lock.try_lock().map_err(|_| StoreError::Conflict)?;
        let maximum = u64::try_from(ExternalCheckpoint::MAXIMUM_ENCODED_BYTES)
            .expect("bounded checkpoint length");
        let (file, fence) = root
            .open_mutable_file(FILE_NAME, maximum, false)
            .map_err(unsafe_root)?;
        let current = read_record(&file)?;
        CheckpointFile::check_observation(
            &current,
            identity,
            dispatch,
            InventoryObservation::Observed(inventory()?),
        )?;
        if read_record(&file)? != current {
            return Err(StoreError::Conflict);
        }
        root.check_mutable_file(&fence).map_err(unsafe_root)?;
        root.check_mutable_file(&lock_fence).map_err(unsafe_root)
    }
}

impl CheckpointFile {
    #[cfg_attr(
        not(all(target_os = "linux", target_arch = "x86_64")),
        allow(clippy::unused_self)
    )]
    pub(in crate::protected_store) fn restore_fence(
        &self,
    ) -> Result<crate::protected_store::restore_adoption::RestoredRootFence, StoreError> {
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        {
            self.original
                .with_live(|| ())
                .map_err(|_| StoreError::SnapshotExpired)?;
            self.check()?;
            Ok(
                crate::protected_store::restore_adoption::RestoredRootFence {
                    root: self.root.identity(),
                    file: self.fence.identity(),
                    lock: self.lock_fence.identity(),
                    mode: None,
                },
            )
        }
        #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
        {
            Err(StoreError::UnsupportedFormat)
        }
    }

    /// Strict private restore producer. Unlike ordinary reopen, no existing
    /// root entry, interrupted initializer or matching identity is Fresh.
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(in crate::protected_store) fn create_restore(
        store: &PhysicalStore,
        source: &PhysicalStore,
        snapshot: &crate::protected_store::snapshot::SnapshotFile,
        config: ProtectedCheckpointConfig,
        fresh: StoreInitializationWitness,
        mut current: impl FnMut() -> Result<(), StoreError>,
    ) -> Result<Self, StoreError> {
        current()?;
        source.check().map_err(|_| StoreError::Unavailable)?;
        store.check().map_err(|_| StoreError::Unavailable)?;
        let business_root = store.root_identity().map_err(|_| StoreError::Unavailable)?;
        if !Arc::ptr_eq(&fresh.owner, &store.failure) || fresh.fresh_root != Some(business_root) {
            return Err(StoreError::Conflict);
        }
        super::check_fresh_view(&store.engine().snapshot()?, &fresh.identity)?;
        let ProtectedCheckpointConfig {
            root: checkpoint_root,
        } = config;
        let root = ProtectedRoot::open(&checkpoint_root).map_err(|_| StoreError::Unavailable)?;
        if !store
            .is_separate_root(&root)
            .map_err(|_| StoreError::Unavailable)?
            || !source
                .is_separate_root(&root)
                .map_err(|_| StoreError::Unavailable)?
            || !snapshot.is_separate_root(&root)?
            || root
                .filesystem_type()
                .map_err(|_| StoreError::Unavailable)?
                != 0xef53
        {
            return Err(StoreError::Invalid);
        }
        root.check_empty().map_err(|_| StoreError::Conflict)?;
        current()?;
        let (root_lock, lock_fence) = root
            .create_mutable_file(LOCK_NAME, 1)
            .map_err(|_| StoreError::Conflict)?;
        root_lock.try_lock().map_err(|_| StoreError::Conflict)?;
        root.check_exact_mutable_files(&[&lock_fence])
            .map_err(|_| StoreError::Unavailable)?;
        current()?;
        let maximum = u64::try_from(ExternalCheckpoint::MAXIMUM_ENCODED_BYTES)
            .expect("bounded checkpoint length");
        let (file, fence) = root
            .create_mutable_file(FILE_NAME, maximum)
            .map_err(|_| StoreError::Conflict)?;
        root.check_exact_mutable_files(&[&lock_fence, &fence])
            .map_err(|_| StoreError::Unavailable)?;
        current()?;
        Ok(Self {
            root,
            fence,
            lock_fence,
            file: Some(file),
            root_lock: Some(root_lock),
            current: std::sync::Mutex::new(None),
            created_here: true,
            identity: fresh.identity,
            failure: Arc::clone(&store.failure),
            original: snapshot.retain_original(),
        })
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    pub(in crate::protected_store) fn create_restore(
        _: &PhysicalStore,
        _: &PhysicalStore,
        _: &crate::protected_store::snapshot::SnapshotFile,
        _: ProtectedCheckpointConfig,
        _: StoreInitializationWitness,
        _: impl FnMut() -> Result<(), StoreError>,
    ) -> Result<Self, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    /// Publish the first external anti-rollback record for this physically
    /// created paused destination only. Installed controls supply observations
    /// from its actual view and the SAME protected clock; no archive flag can
    /// renew authority. Currentness surrounds the physical write/readback.
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(in crate::protected_store) fn seal_restore(
        &self,
        view: &ReadView,
        protected_clock_epoch: u64,
        dispatch: (u64, u64),
        inbox_custody: Option<crate::store_identity::InboxCustodyWatermark>,
        mut current: impl FnMut() -> Result<(), StoreError>,
        accept: impl FnOnce() -> Result<(), StoreError>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        current()?;
        self.original
            .with_live(|| ())
            .map_err(|_| StoreError::SnapshotExpired)?;
        self.check_identity(view)?;
        {
            let recorded = self.current.lock().map_err(|_| StoreError::Unavailable)?;
            if !self.created_here || recorded.is_some() {
                return Err(StoreError::Conflict);
            }
            self.exact_current(recorded.as_ref())?;
        }
        let next = ExternalCheckpoint::initial_with_inbox_custody(
            self.identity.clone(),
            protected_clock_epoch,
            dispatch.0,
            dispatch.1,
            inbox_custody,
        )?;
        let encoded = next.encode();
        self.root
            .check_exact_mutable_files(&[&self.lock_fence, &self.fence])
            .map_err(|_| StoreError::Unavailable)?;
        current()?;
        let file = self.file.as_ref().expect("worker-owned checkpoint file");
        accept()?;
        let written = (|| {
            file.write_all_at(&encoded, 0)
                .map_err(|_| StoreError::CommitUncertain)?;
            file.set_len(u64::try_from(encoded.len()).expect("bounded checkpoint length"))
                .map_err(|_| StoreError::CommitUncertain)?;
            file.sync_all().map_err(|_| StoreError::CommitUncertain)?;
            self.root
                .check_exact_mutable_files(&[&self.lock_fence, &self.fence])
                .map_err(|_| StoreError::CommitUncertain)?;
            current().map_err(|_| StoreError::CommitUncertain)?;
            if read_record(file).map_err(|_| StoreError::CommitUncertain)? != next {
                return Err(StoreError::CommitUncertain);
            }
            current().map_err(|_| StoreError::CommitUncertain)?;
            Ok(())
        })();
        if let Err(error) = written {
            self.failure
                .record(crate::protected_store::ProtectedStoreError::Store(error));
            return Err(error);
        }
        *self
            .current
            .lock()
            .map_err(|_| StoreError::CommitUncertain)? = Some(next.clone());
        Ok(next)
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    pub(in crate::protected_store) fn seal_restore(
        &self,
        _: &ReadView,
        _: u64,
        _: (u64, u64),
        _: Option<crate::store_identity::InboxCustodyWatermark>,
        _: impl FnMut() -> Result<(), StoreError>,
        _: impl FnOnce() -> Result<(), StoreError>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    #[expect(
        clippy::too_many_arguments,
        reason = "Retain the exact store, file and observation owners together"
    )]
    pub(in crate::protected_store) fn open(
        store: &PhysicalStore,
        config: ProtectedCheckpointConfig,
        identity: StoreIdentity,
        fresh: Option<StoreInitializationWitness>,
        dispatch: Option<(u64, u64)>,
        inventory: InventoryObservation,
        failure: Arc<FailureLatch>,
        original: Arc<NativeReservation>,
    ) -> Result<Self, StoreError> {
        original
            .with_live(|| ())
            .map_err(|_| StoreError::Conflict)?;
        let business_root = store.root_identity().map_err(|_| StoreError::Unavailable)?;
        let ProtectedCheckpointConfig {
            root: checkpoint_root,
        } = config;
        let root = ProtectedRoot::open(&checkpoint_root).map_err(|_| StoreError::Unavailable)?;
        if root.identity() == business_root
            || !store
                .is_separate_root(&root)
                .map_err(|_| StoreError::Unavailable)?
            || root
                .filesystem_type()
                .map_err(|_| StoreError::Unavailable)?
                != 0xef53
        {
            return Err(StoreError::Invalid);
        }
        let (root_lock, lock_fence) = root
            .open_mutable_file(LOCK_NAME, 1, true)
            .map_err(|_| StoreError::Unavailable)?;
        root_lock.try_lock().map_err(|_| StoreError::Conflict)?;
        let maximum = u64::try_from(ExternalCheckpoint::MAXIMUM_ENCODED_BYTES)
            .expect("bounded checkpoint length");
        let initialized_identity = fresh.map(|witness| witness.identity);
        let (file, fence, created_here) = if initialized_identity.is_some() {
            if let Ok((file, fence)) = root.create_mutable_file(FILE_NAME, maximum) {
                (file, fence, true)
            } else {
                // An existing entry, including one created by interrupted
                // initialization, is never assumed fresh or overwritten.
                let (file, fence) = root
                    .open_mutable_file(FILE_NAME, maximum, false)
                    .map_err(|_| StoreError::Unavailable)?;
                (file, fence, false)
            }
        } else {
            let (file, fence) = root
                .open_mutable_file(FILE_NAME, maximum, false)
                .map_err(|_| StoreError::Unavailable)?;
            (file, fence, false)
        };
        let current = if created_here {
            if matches!(inventory, InventoryObservation::Observed(Some(_))) {
                return Err(StoreError::Conflict);
            }
            if file.metadata().map_err(|_| StoreError::Unavailable)?.len() != 0 {
                return Err(StoreError::Corrupt);
            }
            None
        } else {
            let current = read_record(&file)?;
            if current.identity() != &identity {
                return Err(StoreError::Corrupt);
            }
            Self::check_observation(&current, &identity, dispatch, inventory)?;
            Some(current)
        };
        root.check_mutable_file(&lock_fence)
            .map_err(|_| StoreError::Unavailable)?;
        root.check_mutable_file(&fence)
            .map_err(|_| StoreError::Unavailable)?;
        Ok(Self {
            root,
            fence,
            lock_fence,
            file: Some(file),
            root_lock: Some(root_lock),
            current: std::sync::Mutex::new(current),
            created_here,
            identity,
            failure,
            original,
        })
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    #[expect(
        clippy::too_many_arguments,
        reason = "Match the native bounded opening interface"
    )]
    pub(in crate::protected_store) fn open(
        _: &PhysicalStore,
        _: ProtectedCheckpointConfig,
        _: StoreIdentity,
        _: Option<StoreInitializationWitness>,
        _: Option<(u64, u64)>,
        _: InventoryObservation,
        _: Arc<FailureLatch>,
        _: Arc<NativeReservation>,
    ) -> Result<Self, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn check(&self) -> Result<(), StoreError> {
        self.root
            .check_mutable_file(&self.lock_fence)
            .map_err(|_| StoreError::Unavailable)?;
        self.root
            .check_mutable_file(&self.fence)
            .map_err(|_| StoreError::Unavailable)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn exact_current(&self, cached: Option<&ExternalCheckpoint>) -> Result<(), StoreError> {
        self.check()?;
        let file = self.file.as_ref().expect("worker-owned checkpoint file");
        if let Some(expected) = cached {
            if read_record(file)?.encode() != expected.encode() {
                return Err(StoreError::Corrupt);
            }
        } else if !self.created_here
            || file.metadata().map_err(|_| StoreError::Unavailable)?.len() != 0
        {
            return Err(StoreError::Corrupt);
        }
        self.check()
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn check_identity(&self, view: &ReadView) -> Result<(), StoreError> {
        if StoreIdentity::inspect(view)?.as_ref() == Some(&self.identity) {
            Ok(())
        } else {
            Err(StoreError::Corrupt)
        }
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn check_observation(
        current: &ExternalCheckpoint,
        identity: &StoreIdentity,
        dispatch: Option<(u64, u64)>,
        inventory: InventoryObservation,
    ) -> Result<(), StoreError> {
        let (epoch, floor) = dispatch.ok_or(StoreError::Conflict)?;
        match (current.inbox_custody(), inventory) {
            (_, InventoryObservation::NotObserved)
            | (None, InventoryObservation::Observed(None)) => {
                current.check_store(identity, epoch, floor)
            }
            (Some(_), InventoryObservation::Observed(Some(actual))) => {
                current.check_store_with_inbox_custody(identity, epoch, floor, actual)
            }
            _ => Err(StoreError::Conflict),
        }
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(in crate::protected_store) fn inspect(
        &self,
        view: &ReadView,
        dispatch: Option<(u64, u64)>,
    ) -> Result<CheckpointInspection, StoreError> {
        self.inspect_inner(view, dispatch, InventoryObservation::NotObserved)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(in crate::protected_store) fn inspect_with_inventory(
        &self,
        view: &ReadView,
        dispatch: Option<(u64, u64)>,
        inventory: InventoryObservation,
        keeper: &Arc<NativeReservation>,
    ) -> Result<CheckpointInspection, StoreError> {
        self.require_original(keeper)?;
        self.inspect_inner(view, dispatch, inventory)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(in crate::protected_store) fn require_original(
        &self,
        keeper: &Arc<NativeReservation>,
    ) -> Result<(), StoreError> {
        if !Arc::ptr_eq(&self.original, keeper) {
            return Err(StoreError::Conflict);
        }
        self.original
            .with_live(|| ())
            .map_err(|_| StoreError::Conflict)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn inspect_inner(
        &self,
        view: &ReadView,
        dispatch: Option<(u64, u64)>,
        inventory: InventoryObservation,
    ) -> Result<CheckpointInspection, StoreError> {
        self.original
            .with_live(|| ())
            .map_err(|_| StoreError::Conflict)?;
        self.check_identity(view)?;
        let current = self.current.lock().map_err(|_| StoreError::Unavailable)?;
        self.exact_current(current.as_ref())?;
        if let Some(checkpoint) = current.as_ref() {
            Self::check_observation(checkpoint, &self.identity, dispatch, inventory)?;
        } else if matches!(inventory, InventoryObservation::Observed(Some(_))) {
            return Err(StoreError::Conflict);
        }
        Ok(CheckpointInspection {
            checkpoint: current.clone(),
            dispatch_owner: dispatch,
        })
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    #[allow(clippy::unused_self)]
    pub(in crate::protected_store) fn inspect(
        &self,
        _: &ReadView,
        _: Option<(u64, u64)>,
    ) -> Result<CheckpointInspection, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    #[allow(clippy::unused_self)]
    pub(in crate::protected_store) fn inspect_with_inventory(
        &self,
        _: &ReadView,
        _: Option<(u64, u64)>,
        _: InventoryObservation,
        _: &Arc<NativeReservation>,
    ) -> Result<CheckpointInspection, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    #[allow(clippy::unused_self)]
    pub(in crate::protected_store) fn require_original(
        &self,
        _: &Arc<NativeReservation>,
    ) -> Result<(), StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(super) fn advance(
        &self,
        view: &ReadView,
        expected: Option<&ExternalCheckpoint>,
        protected_clock_epoch: u64,
        dispatch: Option<(u64, u64)>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        self.advance_inner(
            view,
            expected,
            protected_clock_epoch,
            dispatch,
            InventoryObservation::NotObserved,
            || {},
        )
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(super) fn advance_with_inventory(
        &self,
        view: &ReadView,
        expected: Option<&ExternalCheckpoint>,
        protected_clock_epoch: u64,
        dispatch: Option<(u64, u64)>,
        inventory: InventoryObservation,
        keeper: &Arc<NativeReservation>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        self.require_original(keeper)?;
        self.advance_inner(
            view,
            expected,
            protected_clock_epoch,
            dispatch,
            inventory,
            || {},
        )
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn advance_inner(
        &self,
        view: &ReadView,
        expected: Option<&ExternalCheckpoint>,
        protected_clock_epoch: u64,
        dispatch: Option<(u64, u64)>,
        inventory: InventoryObservation,
        after_write: impl FnOnce(),
    ) -> Result<ExternalCheckpoint, StoreError> {
        self.original
            .with_live(|| ())
            .map_err(|_| StoreError::Conflict)?;
        self.check_identity(view)?;
        let mut current = self.current.lock().map_err(|_| StoreError::Unavailable)?;
        self.exact_current(current.as_ref())?;
        if current.as_ref() != expected {
            return Err(StoreError::Conflict);
        }
        match (
            current.as_ref().and_then(ExternalCheckpoint::inbox_custody),
            inventory,
        ) {
            (Some(_), InventoryObservation::NotObserved) => {
                return Err(StoreError::UnsupportedFormat)
            }
            (_, InventoryObservation::NotObserved)
            | (None, InventoryObservation::Observed(None)) => {}
            (Some(expected), InventoryObservation::Observed(Some(actual)))
                if expected == actual => {}
            _ => return Err(StoreError::Conflict),
        }
        let (epoch, floor) = dispatch.ok_or(StoreError::Conflict)?;
        let next = if let Some(original) = current.as_ref() {
            original.advance(protected_clock_epoch, epoch, floor)?
        } else {
            if !self.created_here {
                return Err(StoreError::Corrupt);
            }
            ExternalCheckpoint::initial(self.identity.clone(), protected_clock_epoch, epoch, floor)?
        };
        self.write_current(&next, after_write)?;
        *current = Some(next.clone());
        Ok(next)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(super) fn seal_enrolled_inbox_source(
        &self,
        view: &ReadView,
        expected: &ExternalCheckpoint,
        watermark: crate::store_identity::InboxCustodyWatermark,
        keeper: &Arc<NativeReservation>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        self.require_original(keeper)?;
        self.check_identity(view)?;
        let mut current = self.current.lock().map_err(|_| StoreError::Unavailable)?;
        self.exact_current(current.as_ref())?;
        if current.as_ref() != Some(expected) {
            return Err(StoreError::Conflict);
        }
        let next = expected.advance_inbox_custody(watermark)?;
        self.write_current(&next, || {})?;
        *current = Some(next.clone());
        Ok(next)
    }

    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    fn write_current(
        &self,
        next: &ExternalCheckpoint,
        after_write: impl FnOnce(),
    ) -> Result<(), StoreError> {
        let encoded = next.encode();
        let file = self.file.as_ref().expect("worker-owned checkpoint file");
        // From this point every error may follow a partial write. Never report
        // abort, recreate the file or authorize a later unsafe retry.
        file.write_all_at(&encoded, 0)
            .map_err(|_| StoreError::CommitUncertain)?;
        file.set_len(u64::try_from(encoded.len()).expect("bounded checkpoint length"))
            .map_err(|_| StoreError::CommitUncertain)?;
        after_write();
        file.sync_all().map_err(|_| StoreError::CommitUncertain)?;
        self.check().map_err(|_| StoreError::CommitUncertain)?;
        if &read_record(file).map_err(|_| StoreError::CommitUncertain)? != next {
            return Err(StoreError::CommitUncertain);
        }
        Ok(())
    }

    #[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
    pub(super) fn advance_for_test(
        &self,
        view: &ReadView,
        expected: Option<&ExternalCheckpoint>,
        protected_clock_epoch: u64,
        dispatch: Option<(u64, u64)>,
        after_write: impl FnOnce(),
    ) -> Result<ExternalCheckpoint, StoreError> {
        self.advance_inner(
            view,
            expected,
            protected_clock_epoch,
            dispatch,
            InventoryObservation::NotObserved,
            after_write,
        )
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    #[allow(clippy::unused_self)]
    pub(super) fn advance(
        &self,
        _: &ReadView,
        _: Option<&ExternalCheckpoint>,
        _: u64,
        _: Option<(u64, u64)>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }

    #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
    #[allow(clippy::unused_self)]
    pub(super) fn advance_with_inventory(
        &self,
        _: &ReadView,
        _: Option<&ExternalCheckpoint>,
        _: u64,
        _: Option<(u64, u64)>,
        _: InventoryObservation,
        _: &Arc<NativeReservation>,
    ) -> Result<ExternalCheckpoint, StoreError> {
        Err(StoreError::UnsupportedFormat)
    }
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
fn read_record(file: &std::fs::File) -> Result<ExternalCheckpoint, StoreError> {
    let before = file.metadata().map_err(|_| StoreError::Unavailable)?;
    let length = usize::try_from(before.len()).map_err(|_| StoreError::Corrupt)?;
    if length == 0 || length > ExternalCheckpoint::MAXIMUM_ENCODED_BYTES {
        return Err(StoreError::Corrupt);
    }
    let mut bytes = [0; ExternalCheckpoint::MAXIMUM_ENCODED_BYTES];
    file.read_exact_at(&mut bytes[..length], 0)
        .map_err(|_| StoreError::Unavailable)?;
    let after = file.metadata().map_err(|_| StoreError::Unavailable)?;
    if before.len() != after.len()
        || before.mtime() != after.mtime()
        || before.mtime_nsec() != after.mtime_nsec()
        || before.ctime() != after.ctime()
        || before.ctime_nsec() != after.ctime_nsec()
    {
        return Err(StoreError::Unavailable);
    }
    ExternalCheckpoint::decode(&bytes[..length])
}

impl Drop for CheckpointFile {
    fn drop(&mut self) {
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        {
            // These native destructors execute through the resource's existing
            // pre-reserved recovery retirement. Global keeper refund and the
            // physical witness follow actual file/lock/root destruction.
            drop(self.file.take());
            if self
                .root_lock
                .as_ref()
                .is_some_and(|lock| lock.unlock().is_err())
            {
                self.failure
                    .record(crate::protected_store::ProtectedStoreError::Io(
                        crate::store_io::StoreIoError::FinalizationFailed,
                    ));
            }
            drop(self.root_lock.take());
        }
    }
}
