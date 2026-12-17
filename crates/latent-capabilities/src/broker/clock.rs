//! Bounded pre-dispatch currentness admission for local clocks and task transitions.

use super::{session::PendingBinding, waiting::WaitingCall, work::PendingWork};
use super::{CapabilitySession, PlatformError, ProviderCall};
use latent_executor::PreparationReadWait;
use std::{
    future::Future,
    ops::Deref,
    sync::{Arc, Mutex, MutexGuard, TryLockError},
};

/// Session-table contention is identified at the lock itself. A provider or
/// route fence returning an arbitrary resource error cannot request a wait.
pub(super) enum AttemptFailure {
    SessionContended,
    Platform(PlatformError),
}

impl From<PlatformError> for AttemptFailure {
    fn from(error: PlatformError) -> Self {
        Self::Platform(error)
    }
}

impl From<AttemptFailure> for PlatformError {
    fn from(failure: AttemptFailure) -> Self {
        match failure {
            AttemptFailure::SessionContended => super::busy(),
            AttemptFailure::Platform(error) => error,
        }
    }
}

pub(super) fn try_session_state<T>(state: &Mutex<T>) -> Result<MutexGuard<'_, T>, AttemptFailure> {
    state.try_lock().map_err(|error| match error {
        TryLockError::WouldBlock => AttemptFailure::SessionContended,
        TryLockError::Poisoned(_) => AttemptFailure::Platform(super::busy()),
    })
}

mod window;
use window::Window;

/// Closed host-clock adapter identity; neither variant grants authority.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HostClock {
    Monotonic,
    Wall,
}

impl HostClock {
    #[must_use]
    pub const fn capability(self) -> &'static str {
        match self {
            Self::Monotonic => "latent:clock/monotonic@0.1.0",
            Self::Wall => "latent:clock/wall@0.1.0",
        }
    }

    #[must_use]
    pub const fn operation(self) -> &'static str {
        match self {
            Self::Monotonic => "now-nanos",
            Self::Wall => "now-unix-millis",
        }
    }
}

/// WIT operations on the activation's local runtime.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HostTaskTransition {
    Register,
    Park,
    Wake,
    Settle,
    Close,
    Observe,
    TimerStart,
    TimerNext,
    TimerStop,
    WaitFor,
    WaitUntil,
}

impl HostTaskTransition {
    #[must_use]
    pub const fn operation(self) -> &'static str {
        match self {
            Self::Register => "register",
            Self::Park => "park",
            Self::Wake => "wake",
            Self::Settle => "settle",
            Self::Close => "close",
            Self::Observe => "observe",
            Self::TimerStart => "timer-start",
            Self::TimerNext => "timer-next",
            Self::TimerStop => "timer-stop",
            Self::WaitFor => "wait-for",
            Self::WaitUntil => "wait-until",
        }
    }
}

#[derive(Clone, Copy)]
pub(super) enum LocalCall {
    Clock(HostClock),
    Task(HostTaskTransition),
}

impl LocalCall {
    pub(super) const fn capability(self) -> &'static str {
        match self {
            Self::Clock(clock) => clock.capability(),
            Self::Task(_) => "latent:runtime/activation@0.1.0",
        }
    }

    pub(super) const fn operation(self) -> &'static str {
        match self {
            Self::Clock(clock) => clock.operation(),
            Self::Task(task) => task.operation(),
        }
    }

    pub(super) const fn output_bytes(self) -> usize {
        match self {
            Self::Clock(_) => 8,
            Self::Task(_) => 128,
        }
    }
}

impl CapabilitySession {
    /// Admit exactly one 8-byte, 100-fuel host clock call. Only contention on the
    /// session table or a validated currentness fence can defer before commit. The original
    /// grant, deadline, bounded pending owners and a single five-second window
    /// span binding and work admission. No clock sample or provider callback is
    /// run here. Dropping the future drops its timer and all pending ownership.
    /// Required-audit policies remain rejected, like synchronous clock calls.
    pub async fn begin_host_clock(
        &self,
        clock: HostClock,
        wait: &dyn PreparationReadWait,
    ) -> Result<ProviderCall, PlatformError> {
        self.begin_local_call(LocalCall::Clock(clock), wait).await
    }

    /// Retain the original 128-byte, 100-fuel runtime admission across a
    /// transient currentness fence. The host applies the transition only after
    /// this returns the single authorized call.
    pub async fn begin_host_task_transition(
        &self,
        transition: HostTaskTransition,
        wait: &dyn PreparationReadWait,
    ) -> Result<ProviderCall, PlatformError> {
        self.begin_local_call(LocalCall::Task(transition), wait)
            .await
    }

    /// Prepare a bounded task admission while the Store is available. The
    /// returned future owns its original waiter and timer. Dropping the Store
    /// still closes the session and prevents a pending admission from succeeding.
    pub fn prepare_host_task_transition(
        &self,
        transition: HostTaskTransition,
        wait: Arc<dyn PreparationReadWait>,
    ) -> impl Future<Output = Result<ProviderCall, PlatformError>> + Send + 'static {
        self.begin_local_call(LocalCall::Task(transition), wait)
    }

    fn begin_local_call<W>(
        &self,
        operation: LocalCall,
        wait: W,
    ) -> impl Future<Output = Result<ProviderCall, PlatformError>> + Send + use<W>
    where
        W: Deref + Send + Sync,
        W::Target: PreparationReadWait,
    {
        let prepared = (|| {
            let mut binding = PendingBinding::new(self, operation);
            let window = Window::new(wait, self.core.deadline.monotonic())
                .map_err(|failure| binding.observe_failure(failure))?;
            let waiting =
                WaitingCall::new(self).map_err(|failure| binding.observe_failure(failure))?;
            Ok::<_, PlatformError>((binding, window, waiting))
        })();
        async move {
            let (mut binding, window, waiting) = prepared?;
            let result = async {
                loop {
                    waiting.check()?;
                    match binding.attempt() {
                        Ok(row) => break Ok(row),
                        Err(failure) => {
                            if binding.entered() || !window.pause(&failure, &waiting, None).await? {
                                break Err(failure.into());
                            }
                        }
                    }
                }
            }
            .await;
            binding.observe(&result);
            let mut work = PendingWork::new(&waiting.core, result?, operation);
            loop {
                waiting.check()?;
                match work.attempt() {
                    Ok(()) => break,
                    Err(failure) => {
                        if work.entered()
                            || !window.pause(&failure, &waiting, work.deadline()).await?
                        {
                            return Err(failure.into());
                        }
                    }
                }
            }
            // The lookup is closed by PendingBinding, but the affine call retains
            // its row until the adapter actually finishes. No guard reaches await.
            let call = work.finish();
            call.require_host_mode()?;
            Ok(call)
        }
    }
}
