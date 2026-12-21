use std::collections::VecDeque;
use std::sync::{Arc, Condvar, Mutex};
use std::task::Waker;
use std::time::Instant;

use latent_core::ActivationClock;

use super::{
    StoreIoEnginePhase, StoreIoError, StoreIoKind, StoreIoLimits, StoreIoShutdown, StoreIoSnapshot,
};

pub(super) enum Bootstrap {
    Spawning,
    Ready,
    Failed,
}

pub(super) trait Work<S>: Send {
    fn run(self: Box<Self>, store: &S, kind: StoreIoKind);
    fn reject(self: Box<Self>);
}

pub(super) trait Retirement: Send {
    fn retire(self: Box<Self>);
}

pub(super) type Finalizer<S> = Box<dyn FnOnce(&S) -> Result<(), StoreIoError> + Send>;

pub(super) struct QueuedWork<S> {
    pub kind: StoreIoKind,
    pub work: Box<dyn Work<S>>,
}

pub(super) struct State<S> {
    pub limits: StoreIoLimits,
    pub queue: VecDeque<QueuedWork<S>>,
    pub recovery_queue: VecDeque<QueuedWork<S>>,
    pub recovery_accepted: usize,
    pub recovery_retained_bytes: u64,
    pub active_recovery_reads: usize,
    pub active_recovery_writes: usize,
    pub retirements: VecDeque<Box<dyn Retirement>>,
    pub recovery_retirements: VecDeque<Box<dyn Retirement>>,
    pub physical_owners: usize,
    pub accepted: usize,
    pub retained_bytes: u64,
    pub retained_operation_bytes: u64,
    pub active_reads: usize,
    pub active_writes: usize,
    pub live_workers: usize,
    pub exiting_workers: usize,
    pub next_job: u64,
    pub next_custody: u64,
    pub custody: Option<CustodyState>,
    pub next_drain: u64,
    pub drain_waiter: Option<(u64, Option<Waker>)>,
    pub closed: bool,
    pub quarantined: bool,
    pub failure: Option<StoreIoError>,
    pub engine_phase: StoreIoEnginePhase,
    pub retired_at: Option<Instant>,
    pub shutdown_deadline: Option<Instant>,
    pub finalizer: Option<Finalizer<S>>,
    pub bootstrap: Bootstrap,
}

pub(super) struct CustodyState {
    pub sequence: u64,
    pub deadline: Instant,
    pub physically_retired: bool,
}

impl<S> State<S> {
    pub fn new(limits: StoreIoLimits, finalizer: Finalizer<S>) -> Self {
        let queue = VecDeque::with_capacity(limits.queued_jobs);
        let recovery_queue = VecDeque::with_capacity(limits.recovery.map_or(0, |r| r.queued_jobs));
        let retirements = VecDeque::with_capacity(limits.accepted_jobs);
        let recovery_retirements =
            VecDeque::with_capacity(limits.recovery.map_or(0, |r| r.accepted_jobs));
        let retained_bytes = limits.resident_bytes;
        Self {
            limits,
            queue,
            recovery_queue,
            recovery_accepted: 0,
            recovery_retained_bytes: 0,
            active_recovery_reads: 0,
            active_recovery_writes: 0,
            retirements,
            recovery_retirements,
            physical_owners: 0,
            accepted: 0,
            retained_bytes,
            retained_operation_bytes: 0,
            active_reads: 0,
            active_writes: 0,
            live_workers: 0,
            exiting_workers: 0,
            next_job: 0,
            next_custody: 0,
            custody: None,
            next_drain: 0,
            drain_waiter: None,
            closed: false,
            quarantined: false,
            failure: None,
            engine_phase: StoreIoEnginePhase::Owned,
            retired_at: None,
            shutdown_deadline: None,
            finalizer: Some(finalizer),
            bootstrap: Bootstrap::Spawning,
        }
    }

    pub fn admit(&self, recovery: bool, bytes: u64) -> Result<(), StoreIoError> {
        if self.custody.is_some() {
            return Err(StoreIoError::CustodyBusy);
        }
        self.admit_capacity(recovery, bytes, false)
    }

    pub fn admit_custody(
        &self,
        sequence: u64,
        bytes: u64,
        now: Instant,
    ) -> Result<(), StoreIoError> {
        let custody = self.custody.as_ref().ok_or(StoreIoError::CustodyMismatch)?;
        if custody.sequence != sequence || custody.physically_retired {
            return Err(StoreIoError::CustodyMismatch);
        }
        if now >= custody.deadline {
            return Err(StoreIoError::CustodyExpired);
        }
        self.admit_capacity(true, bytes, false)
    }

    /// A private exclusive resource holds the actual destination cache and
    /// descriptors across callbacks. Its full bytes consume the SAME retained
    /// partition; each active callback independently keeps the fixed job limit.
    pub fn admit_custody_resource(&self, bytes: u64) -> Result<(), StoreIoError> {
        self.require_idle_custody()?;
        self.admit_capacity(true, bytes, true)
    }

    pub fn require_idle_custody(&self) -> Result<(), StoreIoError> {
        if self.closed {
            return Err(StoreIoError::AdmissionClosed);
        }
        if self.custody.is_some()
            || self.accepted != 0
            || self.physical_owners != 0
            || self.active_reads != 0
            || self.active_writes != 0
            || self.active_recovery_reads != 0
            || !self.queue.is_empty()
            || !self.recovery_queue.is_empty()
            || !self.retirements.is_empty()
            || !self.recovery_retirements.is_empty()
            || !matches!(self.bootstrap, Bootstrap::Ready)
            || self.engine_phase != StoreIoEnginePhase::Owned
        {
            return Err(StoreIoError::CustodyBusy);
        }
        Ok(())
    }

    /// Only the actual native destructor marks custody retired. The final job
    /// bookkeeping/response reservation must also retire before admission opens.
    pub fn release_retired_custody(&mut self) {
        if self
            .custody
            .as_ref()
            .is_some_and(|custody| custody.physically_retired)
            && self.accepted == 0
            && self.physical_owners == 0
            && self.active_reads == 0
            && self.active_writes == 0
            && self.active_recovery_reads == 0
            && self.queue.is_empty()
            && self.recovery_queue.is_empty()
            && self.retirements.is_empty()
            && self.recovery_retirements.is_empty()
        {
            self.custody = None;
        }
    }

    fn admit_capacity(
        &self,
        recovery: bool,
        bytes: u64,
        custody_resource: bool,
    ) -> Result<(), StoreIoError> {
        if self.closed {
            return Err(StoreIoError::AdmissionClosed);
        }
        let (
            queue,
            accepted,
            current_bytes,
            maximum_queue,
            maximum_accepted,
            job_bytes,
            maximum_bytes,
        ) = if recovery {
            let limits = self
                .limits
                .recovery
                .ok_or(StoreIoError::RecoveryUnavailable)?;
            (
                self.recovery_queue.len(),
                self.recovery_accepted,
                self.recovery_retained_bytes,
                limits.queued_jobs,
                limits.accepted_jobs,
                limits.job_bytes,
                limits.retained_bytes,
            )
        } else {
            (
                self.queue.len(),
                self.accepted - self.recovery_accepted,
                self.retained_bytes - self.recovery_retained_bytes,
                self.limits.queued_jobs,
                self.limits.accepted_jobs,
                self.limits.job_bytes,
                self.limits.retained_bytes - self.limits.recovery.map_or(0, |r| r.retained_bytes),
            )
        };
        if queue >= maximum_queue {
            return Err(StoreIoError::QueueFull);
        }
        if accepted >= maximum_accepted {
            return Err(StoreIoError::AcceptedFull);
        }
        if !custody_resource && bytes > job_bytes {
            return Err(StoreIoError::JobTooLarge);
        }
        if current_bytes
            .checked_add(bytes)
            .is_none_or(|sum| sum > maximum_bytes)
        {
            return Err(StoreIoError::ByteBudget);
        }
        Ok(())
    }

    pub fn reserve(&mut self, recovery: bool, bytes: u64) {
        self.retained_operation_bytes = self
            .retained_operation_bytes
            .checked_add(bytes)
            .expect("accepted operation byte accounting overflow");
        self.accepted += 1;
        self.retained_bytes += bytes;
        if recovery {
            self.recovery_accepted += 1;
            self.recovery_retained_bytes += bytes;
        }
    }

    pub fn can_run(&self, kind: StoreIoKind) -> bool {
        match kind {
            StoreIoKind::Read => self.active_reads < self.limits.active_reads,
            StoreIoKind::RecoveryRead => {
                self.active_recovery_reads < self.limits.recovery.map_or(0, |r| r.workers)
            }
            StoreIoKind::Write | StoreIoKind::RecoveryWrite => {
                self.active_writes < self.limits.active_writes
            }
        }
    }

    pub fn running(&mut self, kind: StoreIoKind, enter: bool) {
        let count = match kind {
            StoreIoKind::Read => &mut self.active_reads,
            StoreIoKind::RecoveryRead => &mut self.active_recovery_reads,
            StoreIoKind::Write | StoreIoKind::RecoveryWrite => &mut self.active_writes,
        };
        if enter {
            *count += 1;
        } else {
            *count -= 1;
        }
        if kind == StoreIoKind::RecoveryWrite {
            if enter {
                self.active_recovery_writes += 1;
            } else {
                self.active_recovery_writes -= 1;
            }
        }
        if !enter {
            self.release_retired_custody();
        }
    }

    pub fn snapshot(&self) -> StoreIoSnapshot {
        debug_assert!(self.retained_operation_bytes <= self.retained_bytes);
        debug_assert!(self.recovery_retained_bytes <= self.retained_operation_bytes);
        debug_assert!(self.accepted != 0 || self.retained_operation_bytes == 0);
        StoreIoSnapshot {
            queued: self.queue.len() + self.recovery_queue.len(),
            recovery_queued: self.recovery_queue.len(),
            recovery_accepted: self.recovery_accepted,
            recovery_retained_bytes: self.recovery_retained_bytes,
            active_recovery_reads: self.active_recovery_reads,
            active_recovery_writes: self.active_recovery_writes,
            active_reads: self.active_reads + self.active_recovery_reads,
            active_writes: self.active_writes,
            accepted: self.accepted,
            retained_bytes: self.retained_bytes,
            retained_operation_bytes: self.retained_operation_bytes,
            physical_owners: self.physical_owners,
            queued_retirements: self.retirements.len() + self.recovery_retirements.len(),
            custody_active: self.custody.is_some(),
            live_workers: self.live_workers,
            admission_closed: self.closed,
            engine_phase: self.engine_phase,
            quarantined: self.quarantined,
            failure: self.failure,
        }
    }

    pub fn shutdown_report(&mut self, deadline: Instant) -> StoreIoShutdown {
        let deadline = self
            .shutdown_deadline
            .map_or(deadline, |original| original.min(deadline));
        if self.retired_at.is_some_and(|retired| retired > deadline) {
            self.quarantined = true;
        }
        let snapshot = self.snapshot();
        StoreIoShutdown {
            clean: snapshot.physically_retired()
                && !snapshot.quarantined
                && snapshot.failure.is_none(),
            snapshot,
        }
    }

    pub fn check_shutdown_deadline(&mut self, now: Instant) {
        if self
            .shutdown_deadline
            .is_some_and(|deadline| now >= deadline)
            && !self.snapshot().physically_retired()
        {
            self.quarantined = true;
        }
    }
}

pub(super) struct Control<S> {
    pub state: Mutex<State<S>>,
    pub ordinary: Condvar,
    pub recovery: Condvar,
    #[cfg(test)]
    pub changed: Condvar,
    pub clock: Arc<dyn ActivationClock>,
}

impl<S> Control<S> {
    pub fn fail(&self, error: StoreIoError) {
        {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            state.closed = true;
            state.quarantined = true;
            state.failure = Some(error);
        }
        self.notify();
    }
    pub fn available(&self, recovery: bool) -> &Condvar {
        if recovery {
            &self.recovery
        } else {
            &self.ordinary
        }
    }

    pub fn submitted(&self, recovery: bool) {
        self.available(recovery).notify_one();
        #[cfg(test)]
        self.changed.notify_all();
    }

    pub fn wake_all(&self) {
        self.ordinary.notify_all();
        self.recovery.notify_all();
    }

    pub fn notify(&self) {
        // A release can unblock a writer in either partition. Wake one
        // worker in each partition with pending work, including destructors.
        // Closing and bootstrap transitions must reach every worker.
        let state = self
            .state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let ordinary = !state.queue.is_empty() || !state.retirements.is_empty();
        let recovery = !state.recovery_queue.is_empty() || !state.recovery_retirements.is_empty();
        let closed = state.closed;
        let waker = state
            .drain_waiter
            .as_ref()
            .and_then(|(_, waker)| waker.clone());
        drop(state);
        if closed {
            self.wake_all();
        } else {
            if ordinary {
                self.ordinary.notify_one();
            }
            if recovery {
                self.recovery.notify_one();
            }
        }
        #[cfg(test)]
        self.changed.notify_all();
        if let Some(waker) = waker {
            waker.wake();
        }
    }

    pub fn close(&self, quarantine: bool) {
        {
            let mut state = self
                .state
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            state.closed = true;
            state.quarantined |= quarantine;
        }
        self.notify();
    }
}
