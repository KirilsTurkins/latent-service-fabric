use std::sync::{Arc, Mutex, OnceLock};

use super::physical::PhysicalStore;
use super::{ProtectedStoreError, ProtectedStoreOwner};
use crate::embedded::{ReadView, StoreError};
use crate::store_io::{
    StoreIoJob, StoreIoKind, StoreIoRetained, StoreIoRetirement, StoreIoRetirementWitness,
};

/// Coherent host snapshot. The native handle has no public accessor and every
/// read borrows it inside a fixed worker. Drop retires it on those same workers.
pub struct ProtectedStoreView {
    retained: StoreIoRetained<OnceLock<PhysicalStore>, RetainedReadView>,
    recovery: bool,
}

// Declaration order matters: destroy the actual native snapshot before
// releasing the original admission owner on the same storage worker.
struct RetainedReadView {
    view: ReadView,
    _owner: Option<Box<dyn Send>>,
}

// A Send-only admitted owner keeps its original type and drop behavior. The
// mutex supplies Sync without accessing or cloning that owner. The same Arc is
// bound to the empty retained slot before submission and kept by the native
// wrapper; actual worker retirement drops the view before both owner references.
struct RetainedViewOwner {
    _owner: Mutex<Box<dyn Send>>,
}

impl ProtectedStoreView {
    /// Capture before moving this view through a job whose response may detach.
    /// One observer is permitted for the entire affine lifetime. A positive
    /// observation proves actual native destruction and physical charge release.
    pub fn retirement_witness(&mut self) -> Option<StoreIoRetirementWitness> {
        self.retained.retirement_witness()
    }

    /// Retire the view and its completed operation on the same physical
    /// worker. A mismatched operation stays with the caller for separate
    /// retirement. The caller must first finish every non-view cleanup.
    pub fn retire_with_operation(
        mut self,
        operation: &mut Option<super::ProtectedStoreOperation>,
    ) -> StoreIoRetirement {
        if operation
            .as_mut()
            .is_some_and(|pin| pin.retire_after(&mut self.retained))
        {
            operation.take();
        }
        self.retire()
    }

    /// Observe actual native view destruction on the fixed storage workers.
    /// Dropping this receipt detaches observation without cancelling cleanup.
    pub fn retire(self) -> StoreIoRetirement {
        self.retained.retire()
    }
}

pub type ProtectedViewResult<T> = (ProtectedStoreView, Result<T, ProtectedStoreError>);
pub type ProtectedViewJob<T> = StoreIoJob<ProtectedViewResult<T>>;

pub type ProtectedViewOpenJob = StoreIoJob<Result<ProtectedStoreView, ProtectedStoreError>>;
type ViewOpening<T = ProtectedStoreView> = (
    StoreIoJob<Result<T, ProtectedStoreError>>,
    Option<StoreIoRetirementWitness>,
);
pub type ProtectedViewInitialization<T> = (
    StoreIoJob<Result<ProtectedViewResult<T>, ProtectedStoreError>>,
    StoreIoRetirementWitness,
);

impl ProtectedStoreOwner {
    pub fn open_view(&self) -> Result<ProtectedViewOpenJob, ProtectedStoreError> {
        self.open_view_inner(false, false, None).map(|(job, _)| job)
    }

    /// Retain an already admitted physical owner through opening, response
    /// detachment and actual native destruction. This does not admit new work.
    pub fn open_view_retaining<T: Send + 'static>(
        &self,
        owner: T,
    ) -> Result<ProtectedViewOpenJob, ProtectedStoreError> {
        self.open_view_inner(false, false, Some(Box::new(owner)))
            .map(|(job, _)| job)
    }

    /// Authenticated recovery retains its admitted keeper inside the SAME
    /// affine native view, using the existing reserved I/O/retirement partition.
    /// The native snapshot drops before the original owner on the fixed worker.
    pub fn open_recovery_view_retaining<T: Send + 'static>(
        &self,
        owner: T,
    ) -> Result<ProtectedViewOpenJob, ProtectedStoreError> {
        self.open_view_inner(false, true, Some(Box::new(owner)))
            .map(|(job, _)| job)
    }

    /// Issue the single native retirement observer before accepting an open.
    /// The host keeps it across failed opening, response detachment and every
    /// move of the view. No elapsed deadline can complete this observer.
    pub fn open_view_observed(
        &self,
    ) -> Result<(ProtectedViewOpenJob, StoreIoRetirementWitness), ProtectedStoreError> {
        self.observed_opening(None)
    }

    /// Issue the original retirement observer while retaining the admitted
    /// owner inside the native snapshot until its actual worker destruction.
    pub fn open_view_observed_retaining<T: Send + 'static>(
        &self,
        owner: T,
    ) -> Result<(ProtectedViewOpenJob, StoreIoRetirementWitness), ProtectedStoreError> {
        self.observed_opening(Some(Box::new(owner)))
    }

    fn observed_opening(
        &self,
        owner: Option<Box<dyn Send>>,
    ) -> Result<(ProtectedViewOpenJob, StoreIoRetirementWitness), ProtectedStoreError> {
        self.open_view_inner(true, false, owner)
            .map(|(job, witness)| {
                (
                    job,
                    witness.expect("fresh affine view issues its first observer"),
                )
            })
    }

    fn open_view_inner(
        &self,
        observed: bool,
        recovery: bool,
        owner: Option<Box<dyn Send>>,
    ) -> Result<ViewOpening, ProtectedStoreError> {
        self.open_view_map(observed, recovery, owner, 0, |_, view| view)
    }

    /// Initialize the new snapshot on its opening worker. Reserve the entire
    /// payload up front. The opening's final identity check also fences the
    /// first read. Return the view even on an initialization error so that
    /// its caller can wait for physical retirement before releasing capacity.
    pub fn initialize_view_retaining<T: Send + 'static>(
        &self,
        owner: impl Send + 'static,
        retained_payload_bytes: u64,
        initialize: impl FnOnce(&ReadView) -> Result<T, StoreError> + Send + 'static,
    ) -> Result<ProtectedViewInitialization<T>, ProtectedStoreError> {
        let (job, witness) = self.open_view_map(
            true,
            false,
            Some(Box::new(owner)),
            retained_payload_bytes,
            move |store, view| {
                let native = view.retained.get().expect("worker-owned opened read view");
                let initial = store.classify(initialize(&native.view));
                let result = store.check().and(initial);
                (view, result)
            },
        )?;
        Ok((
            job,
            witness.expect("fresh affine view issues its first observer"),
        ))
    }

    fn open_view_map<T: Send + 'static>(
        &self,
        observed: bool,
        recovery: bool,
        owner: Option<Box<dyn Send>>,
        retained_payload_bytes: u64,
        opened: impl FnOnce(&PhysicalStore, ProtectedStoreView) -> T + Send + 'static,
    ) -> Result<ViewOpening<T>, ProtectedStoreError> {
        self.available()?;
        let mut retained = if recovery {
            self.ready
                .reserve_recovery_retained::<RetainedReadView>(8192)
        } else {
            self.ready.reserve_retained::<RetainedReadView>(8192)
        }
        .map_err(ProtectedStoreError::Io)?;
        let owner = owner.map(|original| {
            Arc::new(RetainedViewOwner {
                _owner: Mutex::new(original),
            })
        });
        if let Some(owner) = &owner {
            retained.retain_owner(owner.clone()).map_err(|_| {
                ProtectedStoreError::Io(crate::store_io::StoreIoError::RecoveryRequired)
            })?;
        }
        let witness = if observed {
            retained.retirement_witness()
        } else {
            None
        };
        let job = self
            .ready
            .submit(
                if recovery {
                    StoreIoKind::RecoveryRead
                } else {
                    StoreIoKind::Read
                },
                retained_payload_bytes,
                move |store| {
                    store.check()?;
                    let view = store.classify(store.engine().snapshot())?;
                    if let Err(view) = retained.attach(RetainedReadView {
                        view,
                        _owner: owner.map(|owner| Box::new(owner) as Box<dyn Send>),
                    }) {
                        drop(view); // already on the native worker
                        return Err(ProtectedStoreError::Io(
                            crate::store_io::StoreIoError::RecoveryRequired,
                        ));
                    }
                    store.check()?;
                    Ok(opened(store, ProtectedStoreView { retained, recovery }))
                },
            )
            .map_err(ProtectedStoreError::Io)?;
        Ok((job, witness))
    }

    /// Move the complete host transaction payload into `operation`, declaring
    /// all retained input and possible result bytes. Errors before acceptance
    /// consume this view and enqueue its reserved native retirement.
    pub fn with_view<T: Send + 'static>(
        &self,
        view: ProtectedStoreView,
        retained_payload_bytes: u64,
        operation: impl FnOnce(&ReadView) -> Result<T, StoreError> + Send + 'static,
    ) -> Result<ProtectedViewJob<T>, ProtectedStoreError> {
        if !self.ready.owns_retained(&view.retained) {
            return Err(ProtectedStoreError::ForeignView);
        }
        self.available()?;
        self.ready
            .submit(
                if view.recovery {
                    StoreIoKind::RecoveryRead
                } else {
                    StoreIoKind::Read
                },
                retained_payload_bytes,
                move |store| {
                    let result = (|| {
                        store.check()?;
                        let native = view.retained.get().expect("worker-owned opened read view");
                        let result = store.classify(operation(&native.view));
                        store.check()?;
                        result
                    })();
                    (view, result)
                },
            )
            .map_err(ProtectedStoreError::Io)
    }
}
