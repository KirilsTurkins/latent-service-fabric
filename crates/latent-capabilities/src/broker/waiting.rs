use super::{
    busy, capacity, session::SessionCoreOwner, CapabilitySession, Charge, Kind, PlatformError,
};
use std::{sync::atomic::Ordering, time::Instant};

// An activation owner while waiting for shared I/O capacity. It confers no
// provider authority: dispatch still performs the final policy/publication fence.
pub(super) struct WaitingCall {
    pub core: SessionCoreOwner,
    _metadata: Charge,
    _lifetime: WaitingLifetime,
}
struct WaitingLifetime(super::session::StatsOwner);
impl Drop for WaitingLifetime {
    fn drop(&mut self) {
        self.0.waiting.fetch_sub(1, Ordering::AcqRel);
    }
}
impl WaitingCall {
    pub fn new(session: &CapabilitySession) -> Result<Self, PlatformError> {
        let core = &session.core;
        let live = core.owner.live.try_read().map_err(|_| busy())?;
        if !*live {
            return Err(super::stopped());
        }
        core.check()?;
        if core.state.is_poisoned() {
            return Err(busy());
        }
        let metadata = core.owner.counters.acquire(Kind::Metadata, 512)?;
        // Waiting owns a counter and metadata, not a row in the handle table.
        // Reserve atomically so concurrent waiters cannot exceed the session cap.
        core.stats
            .waiting
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |waiting| {
                (waiting < core.owner.limits.maximum_calls_per_session).then(|| waiting + 1)
            })
            .map_err(|_| capacity())?;
        let lifetime = WaitingLifetime(core.stats.clone());
        // Make the waiter visible before checking for concurrent session closure.
        core.check()?;
        Ok(Self {
            core: core.clone(),
            _metadata: metadata,
            _lifetime: lifetime,
        })
    }
    pub fn deadline(&self) -> Result<Instant, PlatformError> {
        self.core.deadline.monotonic().ok_or_else(super::denied)
    }
    pub fn check(&self) -> Result<(), PlatformError> {
        self.core.check()?;
        let live = self.core.owner.live.try_read().map_err(|_| busy())?;
        if !*live {
            return Err(super::stopped());
        }
        Ok(())
    }
}
