//! Invocation-local timer readiness. No background worker or callback is
//! created. A maintained language scheduler consumes each readiness result.
use super::shared::Shared;
use super::{error, ActivationRuntime, OwnerKind, RuntimeOwner, RuntimePhase, RuntimeToken};
use crate::{PlatformError, PlatformErrorCode};
use std::sync::Mutex;
use std::task::{Context, Poll, Waker};
use std::time::Duration;
use std::time::Instant;

#[derive(Debug, Clone)]
pub struct RuntimeTimer {
    inner: Shared<Inner>,
}
#[derive(Debug)]
struct Inner {
    runtime: ActivationRuntime,
    schedule: Mutex<Schedule>,
    owner: RuntimeOwner,
}
#[derive(Debug)]
struct Schedule {
    next: Option<Instant>,
    period_nanos: Option<u64>,
    waiting: bool,
    close_waker: Option<Waker>,
    closed: bool,
}

/// An affine, non-overlapping next-readiness registration. Dropping a waiter
/// clears only its registration; the physical timer still owns its reservation.
#[derive(Debug)]
pub struct TimerWait {
    inner: Shared<Inner>,
    requested: Instant,
    _owner: RuntimeOwner,
}
impl RuntimeTimer {
    pub fn new(
        runtime: &ActivationRuntime,
        first: Instant,
        period: Option<Duration>,
        continuation: Option<RuntimeToken>,
    ) -> Result<Self, PlatformError> {
        let period_nanos = period
            .map(|period| u64::try_from(period.as_nanos()))
            .transpose()
            .map_err(|_| error(PlatformErrorCode::InvalidArgument, "runtime-timer-period"))?;
        if period_nanos == Some(0) {
            return Err(error(
                PlatformErrorCode::InvalidArgument,
                "runtime-timer-period",
            ));
        }
        let allocation = Shared::<Inner>::reserve(&runtime.inner.budget)?;
        let owner = runtime.register(OwnerKind::Timer, continuation)?;
        let inner = allocation.allocate(Inner {
            runtime: runtime.clone(),
            schedule: Mutex::new(Schedule {
                next: Some(first),
                period_nanos,
                waiting: false,
                close_waker: None,
                closed: false,
            }),
            owner,
        });
        Ok(Self { inner })
    }
    #[must_use]
    pub fn token(&self) -> RuntimeToken {
        self.inner.owner.token()
    }
    pub fn begin_wait(&self) -> Result<TimerWait, PlatformError> {
        self.inner.runtime.check_live()?;
        let mut schedule = self
            .inner
            .schedule
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let requested = schedule
            .next
            .filter(|_| !schedule.closed)
            .ok_or_else(|| error(PlatformErrorCode::InvalidArgument, "runtime-timer-closed"))?;
        if schedule.waiting {
            return Err(error(
                PlatformErrorCode::ResourceExhausted,
                "runtime-timer-wait-inflight",
            ));
        }
        let owner = self
            .inner
            .runtime
            .register(OwnerKind::Wait, Some(self.token()))?;
        schedule.waiting = true;
        Ok(TimerWait {
            inner: self.inner.clone(),
            requested,
            _owner: owner,
        })
    }
    pub fn close(&self) {
        let mut schedule = self
            .inner
            .schedule
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        schedule.closed = true;
        schedule.next = None;
        let notify = schedule.close_waker.take();
        drop(schedule);
        if let Some(waker) = notify {
            waker.wake();
        }
    }
}
impl TimerWait {
    /// Register the current host task for a stop signal. Closing never publishes a tick.
    pub fn poll_closed(&self, context: &Context<'_>) -> Poll<()> {
        let candidate = context.waker().clone();
        let mut schedule = self
            .inner
            .schedule
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if schedule.closed || schedule.next != Some(self.requested) {
            return Poll::Ready(());
        }
        let replaced = schedule.close_waker.replace(candidate);
        drop(schedule);
        drop(replaced);
        Poll::Pending
    }

    #[must_use]
    pub const fn requested(&self) -> Instant {
        self.requested
    }
    #[must_use]
    pub fn is_closed(&self) -> bool {
        self.inner
            .schedule
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .closed
    }
    /// Fixed-rate recurrence emits at most one readiness result per wait and
    /// coalesces all missed ticks in O(1). There is no unbounded catch-up queue.
    pub fn complete(&mut self, now: Instant) -> Result<u64, PlatformError> {
        self.complete_with_after_live_check(now, || {})
    }

    fn complete_with_after_live_check(
        &mut self,
        now: Instant,
        after_check: impl FnOnce(),
    ) -> Result<u64, PlatformError> {
        self.complete_with_hooks(now, after_check, || {}, || {})
    }

    fn complete_with_hooks(
        &mut self,
        now: Instant,
        after_check: impl FnOnce(),
        after_commit_check: impl FnOnce(),
        after_publication_check: impl FnOnce(),
    ) -> Result<u64, PlatformError> {
        self.complete_with_publication_hooks(
            now,
            after_check,
            after_commit_check,
            after_publication_check,
            || {},
            || {},
        )
    }

    fn complete_with_publication_hooks(
        &mut self,
        now: Instant,
        after_check: impl FnOnce(),
        after_commit_check: impl FnOnce(),
        after_publication_check: impl FnOnce(),
        after_tentative_write: impl FnOnce(),
        after_commit: impl FnOnce(),
    ) -> Result<u64, PlatformError> {
        #[cfg(not(test))]
        let _unused_test_hooks = (after_publication_check, after_tentative_write, after_commit);
        self.inner.runtime.check_live()?;
        after_check();
        let mut schedule = self
            .inner
            .schedule
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if schedule.closed || now < self.requested || schedule.next != Some(self.requested) {
            return Err(error(PlatformErrorCode::Cancelled, "runtime-timer-closed"));
        }
        // `begin_wait` already takes schedule before runtime state. Hold the
        // same order through completion so a concurrent runtime cancellation
        // either wins first or follows this committed readiness observation.
        let mut state = self
            .inner
            .runtime
            .inner
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        if matches!(
            state.phase,
            RuntimePhase::Cancelling | RuntimePhase::Retired
        ) {
            return Err(error(PlatformErrorCode::Cancelled, "runtime-retired"));
        }
        let (next, skipped) = if let Some(period) = schedule.period_nanos {
            let elapsed = now.duration_since(self.requested).as_nanos();
            let skipped = u64::try_from(elapsed / u128::from(period)).unwrap_or(u64::MAX);
            let remaining = period
                - u64::try_from(elapsed % u128::from(period)).expect("remainder bounded by period");
            let next = Some(
                now.checked_add(Duration::from_nanos(remaining))
                    .ok_or_else(|| {
                        error(PlatformErrorCode::InvalidArgument, "runtime-timer-range")
                    })?,
            );
            (next, skipped)
        } else {
            (None, 0)
        };
        // `now` represents timer readiness sampled by the provider, not the
        // current root deadline. Recheck the original ledger and deadline
        // after both locks and range validation, before publishing the schedule.
        self.inner.runtime.check_commit_ledger_locked(&mut state)?;
        after_commit_check();
        // Same-ledger finalization uses the accounting lock and releases it
        // before terminal signalling. Keep schedule -> runtime -> accounting
        // order through the final observation and the schedule write. This
        // leaves external probes and deadline passage independent. The RMW
        // also checks the bounded original ancestor flags.
        let publication = self.inner.runtime.inner.budget.runtime_publication_guard();
        self.inner.runtime.check_commit_ledger_locked(&mut state)?;
        #[cfg(test)]
        after_publication_check();
        schedule.next = next;
        #[cfg(test)]
        after_tentative_write();
        // The schedule mutex keeps this tentative write hidden. The RMW
        // orders it with closure of the original ledger and its ancestors.
        if !publication.commit_while_open() {
            schedule.next = Some(self.requested);
            self.inner.runtime.inner.start_cancelling(&mut state);
            return Err(error(PlatformErrorCode::Cancelled, "runtime-cancelled"));
        }
        #[cfg(test)]
        after_commit();
        drop(publication);
        drop(state);
        let notify = schedule.close_waker.take();
        drop(schedule);
        drop(notify);
        Ok(skipped)
    }
}
impl Drop for TimerWait {
    fn drop(&mut self) {
        let mut schedule = self
            .inner
            .schedule
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        schedule.waiting = false;
        let notify = schedule.close_waker.take();
        drop(schedule);
        drop(notify);
    }
}

#[cfg(test)]
mod tests;
