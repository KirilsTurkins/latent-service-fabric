use std::sync::{Arc, OnceLock};

use super::physical::{FailureLatch, PhysicalStore};
use super::{ProtectedStoreError, ProtectedStoreOwner};
use crate::store_io::{StoreIoError, StoreIoRetained, StoreIoRetirement};

/// Affine, bounded physical operation fence. A provider/command owner keeps the
/// exclusive protected root open until its accepted physical operation and
/// buffers have actually retired. This is not a native read view or DB handle.
#[must_use = "retire only after actual physical cleanup; unexpected drop quarantines the root"]
pub struct ProtectedStoreOperation {
    retained: Option<StoreIoRetained<OnceLock<PhysicalStore>, ()>>,
    failure: Arc<FailureLatch>,
}

impl ProtectedStoreOwner {
    /// Reserve before durable claim or any physical provider operation starts.
    /// The same accepted-owner/byte budgets bound all operation pins and their
    /// pre-reserved retirement slots; logical close cannot discard retirement.
    pub fn reserve_operation(&self) -> Result<ProtectedStoreOperation, ProtectedStoreError> {
        self.available()?;
        let retained = self
            .ready
            .reserve_retained(512)
            .map_err(ProtectedStoreError::Io)?;
        Ok(ProtectedStoreOperation {
            retained: Some(retained),
            failure: Arc::clone(&self.failure),
        })
    }

    /// Bind the original shared capacity keeper before any ordinary native or
    /// provider work. It survives detached retirement and an unexpected pin drop.
    pub fn reserve_operation_retaining(
        &self,
        owner: Arc<dyn std::any::Any + Send + Sync>,
    ) -> Result<ProtectedStoreOperation, ProtectedStoreError> {
        self.available()?;
        let mut retained = self
            .ready
            .reserve_retained(512)
            .map_err(ProtectedStoreError::Io)?;
        retained
            .retain_owner(owner)
            .map_err(|_| ProtectedStoreError::InvalidConfiguration)?;
        Ok(ProtectedStoreOperation {
            retained: Some(retained),
            failure: Arc::clone(&self.failure),
        })
    }

    /// An explicit authenticated recovery keeps this same protected engine open
    /// using its reserved native partition. The original request owner survives
    /// actual worker retirement; a lost waiter cannot refund it.
    pub fn reserve_recovery_operation_retaining(
        &self,
        owner: Arc<dyn std::any::Any + Send + Sync>,
    ) -> Result<ProtectedStoreOperation, ProtectedStoreError> {
        self.available()?;
        let mut retained = self
            .ready
            .reserve_recovery_retained(512)
            .map_err(ProtectedStoreError::Io)?;
        retained
            .retain_owner(owner)
            .map_err(|_| ProtectedStoreError::InvalidConfiguration)?;
        Ok(ProtectedStoreOperation {
            retained: Some(retained),
            failure: Arc::clone(&self.failure),
        })
    }
}

impl ProtectedStoreOperation {
    pub(super) fn retire_after<T: Send + 'static>(
        &mut self,
        view: &mut StoreIoRetained<OnceLock<PhysicalStore>, T>,
    ) -> bool {
        if self
            .retained
            .as_mut()
            .is_some_and(|pin| view.release_pin_after(pin))
        {
            self.retained.take();
            return true;
        }
        false
    }

    /// Actual cleanup owns this call, including a proven never-started path.
    /// Release is queued on the existing fixed storage workers, even after
    /// logical close/quarantine. Until that release runs, root ownership remains.
    pub fn retire(mut self) -> StoreIoRetirement {
        self.retained
            .take()
            .expect("affine physical operation pin")
            .retire()
    }
}

impl Drop for ProtectedStoreOperation {
    fn drop(&mut self) {
        if let Some(retained) = self.retained.take() {
            self.failure
                .record(ProtectedStoreError::Io(StoreIoError::RecoveryRequired));
            // Losing physical completion evidence cannot release exclusive root
            // and authorize another process/owner while old work may be live.
            // The bounded reserved slot is retained until actual process loss.
            std::mem::forget(retained);
        }
    }
}
