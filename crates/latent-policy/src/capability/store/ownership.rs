use super::super::{capacity, unavailable};
use latent_core::authority_rejection::{AuthorityRejection, AuthorityRejectionRegistration};
use latent_core::PlatformError;
use std::sync::{
    atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering},
    Arc, RwLock,
};

/// This compact fence owns no file, catalog map, documents or background task.
pub(super) struct Owner {
    pub fence: RwLock<()>,
    pub live: AtomicBool,
    pub healthy: AtomicBool,
    readers: AtomicUsize,
    mutation_readers: AtomicUsize,
    maximum_readers: usize,
    pub(super) rejection: AuthorityRejectionRegistration,
}
impl Owner {
    pub fn new(maximum_readers: usize) -> Arc<Self> {
        Arc::new(Self {
            fence: RwLock::new(()),
            live: AtomicBool::new(true),
            healthy: AtomicBool::new(true),
            readers: AtomicUsize::new(0),
            mutation_readers: AtomicUsize::new(0),
            maximum_readers,
            rejection: AuthorityRejectionRegistration::default(),
        })
    }
    pub fn check(&self) -> Result<(), PlatformError> {
        if !self.live.load(Ordering::Acquire) || !self.healthy.load(Ordering::Acquire) {
            return Err(unavailable());
        }
        self.rejection.expose()
    }
    pub fn lease(self: &Arc<Self>) -> Result<PolicyReadLease, PlatformError> {
        self.snapshot_lease().map(Lease::shared)
    }
    pub(super) fn snapshot_lease(self: &Arc<Self>) -> Result<Lease, PlatformError> {
        self.check()?;
        self.readers
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |value| {
                (value < self.maximum_readers).then_some(value + 1)
            })
            .map_err(|_| capacity())?;
        Ok(Lease {
            owner: Arc::clone(self),
            mutation: false,
        })
    }
    pub fn mutation_lease(self: &Arc<Self>) -> Result<PolicyReadLease, PlatformError> {
        self.check()?;
        // Held snapshots/read pages cannot prevent a revocation from returning
        // its compact receipt. Four separate response owners bound this headroom.
        self.mutation_readers
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |value| {
                (value < 4).then_some(value + 1)
            })
            .map_err(|_| capacity())?;
        Ok(PolicyReadLease {
            _inner: Arc::new(Lease {
                owner: Arc::clone(self),
                mutation: true,
            }),
        })
    }
    pub fn poison(&self) {
        self.healthy.store(false, Ordering::Release);
        let _ = self.rejection.reject(AuthorityRejection::OwnerRetired);
    }
    pub fn retire(&self) {
        self.live.store(false, Ordering::Release);
        let _ = self.rejection.reject(AuthorityRejection::OwnerRetired);
    }
    pub fn readers(&self) -> usize {
        self.readers.load(Ordering::Acquire) + self.mutation_readers.load(Ordering::Acquire)
    }
}
/// A record cannot change tenant or name across revisions. Keep this
/// immutable identity with the original revision witness, so snapshots
/// retain one owner instead of allocating the same strings on every check.
pub(super) struct Stamp {
    pub revision: AtomicU64,
    pub tenant: latent_core::TenantId,
    pub id: Box<str>,
}
impl Stamp {
    pub fn new(record: &super::RecordView) -> Arc<Self> {
        Arc::new(Self {
            revision: AtomicU64::new(record.revision),
            tenant: latent_core::TenantId(record.tenant.clone()),
            id: record.id.as_str().into(),
        })
    }
}

/// Keep through the final serialization/body/frame owner. Clones share one
/// reservation, so dropping an RPC waiter cannot refund retained response data.
#[derive(Clone)]
pub struct PolicyReadLease {
    _inner: Arc<Lease>,
}
pub(super) struct Lease {
    pub(super) owner: Arc<Owner>,
    mutation: bool,
}
impl Lease {
    // A snapshot has one owner. Only a response needs to share its existing
    // reservation across serialization and delivery.
    pub(super) fn shared(self) -> PolicyReadLease {
        PolicyReadLease {
            _inner: Arc::new(self),
        }
    }
}
impl Drop for Lease {
    fn drop(&mut self) {
        let counter = if self.mutation {
            &self.owner.mutation_readers
        } else {
            &self.owner.readers
        };
        counter.fetch_sub(1, Ordering::AcqRel);
    }
}
pub struct PolicyRead<T> {
    pub(super) value: T,
    pub(super) lease: PolicyReadLease,
}
impl<T> PolicyRead<T> {
    #[must_use]
    pub fn value(&self) -> &T {
        &self.value
    }
    #[must_use]
    pub fn into_parts(self) -> (T, PolicyReadLease) {
        (self.value, self.lease)
    }
}
