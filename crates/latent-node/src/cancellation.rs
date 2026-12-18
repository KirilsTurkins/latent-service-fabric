use std::collections::HashMap;
use std::fmt;
use std::sync::{Arc, Mutex, MutexGuard, Weak};

use latent_core::{
    ActivationId, ActivationTerminalState, BoxFuture, CancelDisposition, ErrorDetail, Metadata,
    PlatformError, PlatformErrorCode,
};
use latent_executor::{ExecutionCancellation, ExecutionCancellationProbe};
use latent_scheduler::SchedulingCancellation;
use tokio::sync::watch;

const DEFAULT_MAXIMUM_REASON_BYTES: usize = 256;
const DEFAULT_REASON: &str = "cancelled";

/// Constant-time observations for one activation cancellation registry.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct CancellationRegistrySnapshot {
    pub active_registrations: u64,
}

/// Node-local, activation-keyed cancellation state.
///
/// Registrations are removed by their non-cloneable guard. Cancellation and
/// terminal publication share one linearized state transition: a cancellation
/// that wins first is idempotently accepted and determines a cancelled terminal
/// result, while a terminal publication that wins first is reported as
/// [`CancelDisposition::AlreadyTerminal`].
#[derive(Clone)]
pub struct ActivationCancellationRegistry {
    inner: Arc<RegistryInner>,
}

struct RegistryInner {
    maximum_reason_bytes: usize,
    registrations: Mutex<HashMap<ActivationId, Arc<CancellationState>>>,
}

impl fmt::Debug for ActivationCancellationRegistry {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("ActivationCancellationRegistry")
            .field("maximum_reason_bytes", &self.inner.maximum_reason_bytes)
            .field("snapshot", &self.snapshot())
            .finish()
    }
}

impl Default for ActivationCancellationRegistry {
    fn default() -> Self {
        Self::new(DEFAULT_MAXIMUM_REASON_BYTES)
            .expect("the default cancellation reason bound is valid")
    }
}

impl ActivationCancellationRegistry {
    pub fn new(maximum_reason_bytes: usize) -> Result<Self, PlatformError> {
        if maximum_reason_bytes == 0 {
            return Err(registry_error(
                PlatformErrorCode::InvalidArgument,
                "cancellation reason bound must be non-zero",
                "activation.cancellation-invalid-configuration",
                Metadata::new(),
            ));
        }
        Ok(Self {
            inner: Arc::new(RegistryInner {
                maximum_reason_bytes,
                registrations: Mutex::new(HashMap::new()),
            }),
        })
    }

    /// Registers one live activation. Duplicate IDs are rejected before any
    /// activation work is delegated.
    pub fn register(
        &self,
        activation_id: ActivationId,
    ) -> Result<CancellationRegistration, PlatformError> {
        if activation_id.0.trim().is_empty() {
            return Err(registry_error(
                PlatformErrorCode::InvalidArgument,
                "activation ID must not be empty",
                "activation.cancellation-invalid-id",
                Metadata::new(),
            ));
        }
        let mut registrations = self.lock_registrations();
        if registrations.contains_key(&activation_id) {
            let fields = Metadata::from([("activation_id".to_owned(), activation_id.0.clone())]);
            return Err(registry_error(
                PlatformErrorCode::AlreadyExists,
                "activation already has a live cancellation registration",
                "activation.cancellation-duplicate-registration",
                fields,
            ));
        }
        let state = Arc::new(CancellationState::new(activation_id.clone()));
        registrations.insert(activation_id.clone(), Arc::clone(&state));
        Ok(CancellationRegistration {
            registry: self.clone(),
            activation_id,
            state,
        })
    }

    /// Cancels a registered activation. Repeated requests are accepted and do
    /// not replace the first reason.
    /// Accepted commit I/O remains unavailable until its actual disposition is
    /// published; callers must recover through current-authorized durable lookup.
    pub fn cancel(
        &self,
        activation_id: &ActivationId,
        reason: &str,
    ) -> Result<CancelDisposition, PlatformError> {
        let state = self.lock_registrations().get(activation_id).cloned();
        let Some(state) = state else {
            return Ok(CancelDisposition::NotFound);
        };
        self.request_state(&state, reason)
    }

    fn request_state(
        &self,
        state: &CancellationState,
        reason: &str,
    ) -> Result<CancelDisposition, PlatformError> {
        match state.request_cancellation(self.bound_reason(reason)) {
            CancellationRequest::Installed | CancellationRequest::AlreadyAccepted => {
                Ok(CancelDisposition::Accepted)
            }
            CancellationRequest::AlreadyTerminal(state) => {
                Ok(CancelDisposition::AlreadyTerminal(state))
            }
            CancellationRequest::CommitIoAccepted => Err(registry_error(
                PlatformErrorCode::Unavailable,
                "commit acceptance observed; durable command lookup required",
                "activation.command-commit-acceptance-observed",
                Metadata::new(),
            )),
        }
    }

    #[must_use]
    pub fn token(&self, activation_id: &ActivationId) -> Option<CancellationToken> {
        self.lock_registrations()
            .get(activation_id)
            .cloned()
            .map(|state| CancellationToken { state })
    }

    #[must_use]
    pub fn snapshot(&self) -> CancellationRegistrySnapshot {
        CancellationRegistrySnapshot {
            active_registrations: u64::try_from(self.lock_registrations().len())
                .unwrap_or(u64::MAX),
        }
    }

    fn bound_reason(&self, reason: &str) -> String {
        let reason = if reason.trim().is_empty() {
            DEFAULT_REASON
        } else {
            reason
        };
        bounded_text(reason, self.inner.maximum_reason_bytes)
    }

    fn remove_if_current(&self, activation_id: &ActivationId, state: &Arc<CancellationState>) {
        let mut registrations = self.lock_registrations();
        if registrations
            .get(activation_id)
            .is_some_and(|current| Arc::ptr_eq(current, state))
        {
            registrations.remove(activation_id);
        }
    }

    fn lock_registrations(&self) -> MutexGuard<'_, HashMap<ActivationId, Arc<CancellationState>>> {
        self.inner
            .registrations
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }
}

/// Non-cloneable lifetime guard for one registry entry.
pub struct CancellationRegistration {
    registry: ActivationCancellationRegistry,
    activation_id: ActivationId,
    state: Arc<CancellationState>,
}

impl CancellationRegistration {
    pub(crate) fn weak_owner(&self) -> WeakCancellationOwner {
        WeakCancellationOwner {
            registry: Arc::downgrade(&self.registry.inner),
            state: Arc::downgrade(&self.state),
        }
    }
    #[must_use]
    pub fn activation_id(&self) -> &ActivationId {
        &self.activation_id
    }

    #[must_use]
    pub fn token(&self) -> CancellationToken {
        CancellationToken {
            state: Arc::clone(&self.state),
        }
    }

    #[must_use]
    pub fn handle(&self) -> CancellationHandle {
        CancellationHandle {
            state: Arc::clone(&self.state),
            maximum_reason_bytes: self.registry.inner.maximum_reason_bytes,
        }
    }

    /// Atomically publishes the terminal state against cancellation requests.
    /// A previously accepted cancellation changes the published state to
    /// `Cancelled`; a later cancellation observes `AlreadyTerminal`.
    pub(crate) fn publish_terminal(
        &self,
        proposed: ActivationTerminalState,
    ) -> TerminalPublication {
        self.state.publish_terminal(proposed)
    }

    pub(crate) fn commit_accepted(&self) -> bool {
        matches!(
            &*self.state.lock_lifecycle(),
            CancellationLifecycle::CommitAccepted
        )
    }
}

impl fmt::Debug for CancellationRegistration {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("CancellationRegistration")
            .field("activation_id", &self.activation_id)
            .field("cancelled", &self.state.is_cancelled())
            .field("terminal_state", &self.state.terminal_state())
            .finish_non_exhaustive()
    }
}

impl Drop for CancellationRegistration {
    fn drop(&mut self) {
        self.registry
            .remove_if_current(&self.activation_id, &self.state);
    }
}

/// Cloneable mutation capability for one activation.
#[derive(Clone)]
pub struct CancellationHandle {
    state: Arc<CancellationState>,
    maximum_reason_bytes: usize,
}

#[derive(Clone)]
pub(crate) struct WeakCancellationOwner {
    registry: Weak<RegistryInner>,
    state: Weak<CancellationState>,
}

/// Read-only view of the original accepted cancellation. It retains neither
/// the registration table nor an activation/guest owner.
pub(crate) struct CancellationMetadataProbe(Weak<CancellationState>);

impl CancellationMetadataProbe {
    pub(crate) fn is_current(&self) -> bool {
        self.0.upgrade().is_some_and(|state| {
            matches!(
                &*state.lock_lifecycle(),
                CancellationLifecycle::CancellationAccepted { .. }
                    | CancellationLifecycle::Terminal {
                        state: ActivationTerminalState::Cancelled,
                        cancellation_reason: Some(_),
                    }
            )
        })
    }
}

impl WeakCancellationOwner {
    pub(crate) fn matches_handle(&self, handle: &CancellationHandle) -> bool {
        self.state
            .upgrade()
            .is_some_and(|state| Arc::ptr_eq(&state, &handle.state))
    }
    pub(crate) fn matches_activation(&self, activation: &ActivationId) -> bool {
        self.state
            .upgrade()
            .is_some_and(|original| &original.activation_id == activation)
    }

    pub(crate) fn is_registered(&self) -> bool {
        let (Some(inner), Some(original)) = (self.registry.upgrade(), self.state.upgrade()) else {
            return false;
        };
        ActivationCancellationRegistry { inner }
            .lock_registrations()
            .get(&original.activation_id)
            .is_some_and(|current| Arc::ptr_eq(current, &original))
    }

    pub(crate) fn cancel(
        &self,
        reason: &str,
    ) -> crate::transaction_runtime::OriginalCommandCancelDisposition {
        use crate::transaction_runtime::OriginalCommandCancelDisposition as D;
        let (Some(inner), Some(original)) = (self.registry.upgrade(), self.state.upgrade()) else {
            return D::RecoveryRequired;
        };
        let registry = ActivationCancellationRegistry { inner };
        let registrations = registry.lock_registrations();
        if !registrations
            .get(&original.activation_id)
            .is_some_and(|current| Arc::ptr_eq(current, &original))
        {
            return D::RecoveryRequired;
        }
        // The real registration remains current through the same cancellation
        // transition used by activation control and commit I/O acceptance.
        let result = match original.request_cancellation(registry.bound_reason(reason)) {
            CancellationRequest::Installed | CancellationRequest::AlreadyAccepted => D::Requested,
            CancellationRequest::AlreadyTerminal(_) | CancellationRequest::CommitIoAccepted => {
                D::RecoveryRequired
            }
        };
        drop(registrations);
        result
    }

    pub(crate) fn cancel_authorized(
        &self,
        reason: &str,
        install: impl FnOnce() -> Result<(), PlatformError>,
    ) -> Result<crate::transaction_runtime::OriginalCommandCancelDisposition, PlatformError> {
        use crate::transaction_runtime::OriginalCommandCancelDisposition as D;
        let (Some(inner), Some(original)) = (self.registry.upgrade(), self.state.upgrade()) else {
            return Ok(D::RecoveryRequired);
        };
        let registry = ActivationCancellationRegistry { inner };
        let registrations = registry.lock_registrations();
        if !registrations
            .get(&original.activation_id)
            .is_some_and(|current| Arc::ptr_eq(current, &original))
        {
            return Ok(D::RecoveryRequired);
        }
        let mut lifecycle = original.lock_lifecycle();
        let installed = matches!(*lifecycle, CancellationLifecycle::Live);
        let result = match &*lifecycle {
            CancellationLifecycle::Live => {
                install()?;
                *lifecycle = CancellationLifecycle::CancellationAccepted {
                    reason: registry.bound_reason(reason),
                };
                D::Requested
            }
            CancellationLifecycle::CancellationAccepted { .. } => D::Requested,
            CancellationLifecycle::CommitAccepted | CancellationLifecycle::Terminal { .. } => {
                D::RecoveryRequired
            }
        };
        drop(lifecycle);
        drop(registrations);
        if installed {
            original.signal.send_replace(true);
        }
        Ok(result)
    }
}

impl CancellationHandle {
    pub(crate) fn metadata_probe(&self) -> CancellationMetadataProbe {
        CancellationMetadataProbe(Arc::downgrade(&self.state))
    }
    pub(crate) fn accepted_cancellation(&self) -> bool {
        matches!(
            *self.state.lock_lifecycle(),
            CancellationLifecycle::CancellationAccepted { .. }
        )
    }
    #[must_use]
    pub fn activation_id(&self) -> &ActivationId {
        &self.state.activation_id
    }

    /// Returns `true` only for the request that installed the retained reason.
    /// A terminal activation and an already-accepted cancellation both return
    /// `false` without changing the retained state.
    pub fn cancel(&self, reason: &str) -> bool {
        let reason = if reason.trim().is_empty() {
            DEFAULT_REASON
        } else {
            reason
        };
        matches!(
            self.state
                .request_cancellation(bounded_text(reason, self.maximum_reason_bytes,)),
            CancellationRequest::Installed
        )
    }

    /// Last metadata-only CAS at actual protected writer acceptance. The
    /// original registry remains live until physical disposition is published.
    pub(crate) fn accept_commit(
        &self,
        _proposed: ActivationTerminalState,
        current: impl FnOnce() -> bool,
    ) -> bool {
        let mut lifecycle = self.state.lock_lifecycle();
        if !matches!(*lifecycle, CancellationLifecycle::Live) || !current() {
            return false;
        }
        *lifecycle = CancellationLifecycle::CommitAccepted;
        true
    }
}

/// Scheduling observes and requests cancellation on the activation's original
/// registry state. It does not create another cancellation registration or
/// bypass the shared cancellation-versus-terminal publication transition.
impl SchedulingCancellation for CancellationHandle {
    fn activation_id(&self) -> &ActivationId {
        self.activation_id()
    }

    fn is_cancelled(&self) -> bool {
        self.state.is_cancelled()
    }

    fn request_cancellation(&self) -> bool {
        self.cancel("scheduler cancellation")
    }

    fn cancelled(&self) -> BoxFuture<'_, ()> {
        Box::pin(self.state.cancelled())
    }
}

impl fmt::Debug for CancellationHandle {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("CancellationHandle")
            .field("activation_id", &self.state.activation_id)
            .field("cancelled", &self.state.is_cancelled())
            .field("terminal_state", &self.state.terminal_state())
            .finish_non_exhaustive()
    }
}

/// Cloneable read-only cancellation view suitable for an executor/store.
#[derive(Clone)]
pub struct CancellationToken {
    state: Arc<CancellationState>,
}

impl CancellationToken {
    #[must_use]
    pub fn activation_id(&self) -> &ActivationId {
        &self.state.activation_id
    }

    #[must_use]
    pub fn is_cancelled(&self) -> bool {
        self.state.is_cancelled()
    }

    #[must_use]
    pub fn reason(&self) -> Option<String> {
        self.state.reason()
    }

    pub async fn cancelled(&self) {
        self.state.cancelled().await;
    }
}

impl fmt::Debug for CancellationToken {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("CancellationToken")
            .field("activation_id", &self.state.activation_id)
            .field("cancelled", &self.state.is_cancelled())
            .field("reason", &self.state.reason())
            .field("terminal_state", &self.state.terminal_state())
            .finish_non_exhaustive()
    }
}

impl ExecutionCancellationProbe for CancellationState {
    fn is_cancelled(&self) -> bool {
        self.is_cancelled()
    }

    fn reason(&self) -> Option<String> {
        self.reason()
    }
}

impl ExecutionCancellation for CancellationToken {
    fn activation_id(&self) -> &ActivationId {
        self.activation_id()
    }

    fn is_cancelled(&self) -> bool {
        self.is_cancelled()
    }

    fn reason(&self) -> Option<String> {
        self.reason()
    }

    fn probe(&self) -> Option<Arc<dyn ExecutionCancellationProbe>> {
        Some(self.state.clone())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum CancellationLifecycle {
    Live,
    CancellationAccepted {
        reason: String,
    },
    CommitAccepted,
    Terminal {
        state: ActivationTerminalState,
        cancellation_reason: Option<String>,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum CancellationRequest {
    Installed,
    AlreadyAccepted,
    AlreadyTerminal(ActivationTerminalState),
    CommitIoAccepted,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct TerminalPublication {
    pub state: ActivationTerminalState,
    pub cancellation_reason: Option<String>,
}

struct CancellationState {
    activation_id: ActivationId,
    lifecycle: Mutex<CancellationLifecycle>,
    signal: watch::Sender<bool>,
}

impl CancellationState {
    fn new(activation_id: ActivationId) -> Self {
        let (signal, _) = watch::channel(false);
        Self {
            activation_id,
            lifecycle: Mutex::new(CancellationLifecycle::Live),
            signal,
        }
    }

    fn request_cancellation(&self, reason: String) -> CancellationRequest {
        let transition = {
            let mut lifecycle = self.lock_lifecycle();
            match &*lifecycle {
                CancellationLifecycle::Live => {
                    *lifecycle = CancellationLifecycle::CancellationAccepted { reason };
                    CancellationRequest::Installed
                }
                CancellationLifecycle::CancellationAccepted { .. } => {
                    CancellationRequest::AlreadyAccepted
                }
                CancellationLifecycle::Terminal { state, .. } => {
                    CancellationRequest::AlreadyTerminal(*state)
                }
                CancellationLifecycle::CommitAccepted => CancellationRequest::CommitIoAccepted,
            }
        };
        if transition == CancellationRequest::Installed {
            self.signal.send_replace(true);
        }
        transition
    }

    fn publish_terminal(&self, proposed: ActivationTerminalState) -> TerminalPublication {
        let (publication, notify_cancelled) = {
            let mut lifecycle = self.lock_lifecycle();
            match &*lifecycle {
                CancellationLifecycle::Live => {
                    let publication = TerminalPublication {
                        state: proposed,
                        cancellation_reason: None,
                    };
                    *lifecycle = CancellationLifecycle::Terminal {
                        state: publication.state,
                        cancellation_reason: None,
                    };
                    (publication, proposed == ActivationTerminalState::Cancelled)
                }
                CancellationLifecycle::CommitAccepted => {
                    let publication = TerminalPublication {
                        state: proposed,
                        cancellation_reason: None,
                    };
                    *lifecycle = CancellationLifecycle::Terminal {
                        state: proposed,
                        cancellation_reason: None,
                    };
                    (publication, false)
                }
                CancellationLifecycle::CancellationAccepted { reason } => {
                    let reason = reason.clone();
                    let publication = TerminalPublication {
                        state: ActivationTerminalState::Cancelled,
                        cancellation_reason: Some(reason.clone()),
                    };
                    *lifecycle = CancellationLifecycle::Terminal {
                        state: ActivationTerminalState::Cancelled,
                        cancellation_reason: Some(reason),
                    };
                    (publication, false)
                }
                CancellationLifecycle::Terminal {
                    state,
                    cancellation_reason,
                } => (
                    TerminalPublication {
                        state: *state,
                        cancellation_reason: cancellation_reason.clone(),
                    },
                    false,
                ),
            }
        };
        if notify_cancelled {
            self.signal.send_replace(true);
        }
        publication
    }

    fn is_cancelled(&self) -> bool {
        matches!(
            &*self.lock_lifecycle(),
            CancellationLifecycle::CancellationAccepted { .. }
                | CancellationLifecycle::Terminal {
                    state: ActivationTerminalState::Cancelled,
                    ..
                }
        )
    }

    fn reason(&self) -> Option<String> {
        match &*self.lock_lifecycle() {
            CancellationLifecycle::CancellationAccepted { reason } => Some(reason.clone()),
            CancellationLifecycle::Terminal {
                cancellation_reason,
                ..
            } => cancellation_reason.clone(),
            CancellationLifecycle::Live | CancellationLifecycle::CommitAccepted => None,
        }
    }

    fn terminal_state(&self) -> Option<ActivationTerminalState> {
        match &*self.lock_lifecycle() {
            CancellationLifecycle::Terminal { state, .. } => Some(*state),
            CancellationLifecycle::Live
            | CancellationLifecycle::CancellationAccepted { .. }
            | CancellationLifecycle::CommitAccepted => None,
        }
    }

    async fn cancelled(&self) {
        let mut receiver = self.signal.subscribe();
        if *receiver.borrow() {
            return;
        }
        while receiver.changed().await.is_ok() {
            if *receiver.borrow() {
                return;
            }
        }
    }

    fn lock_lifecycle(&self) -> MutexGuard<'_, CancellationLifecycle> {
        self.lifecycle
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }
}

fn bounded_text(value: &str, maximum_bytes: usize) -> String {
    if value.len() <= maximum_bytes {
        return value.to_owned();
    }
    let mut end = maximum_bytes;
    while !value.is_char_boundary(end) {
        end -= 1;
    }
    value[..end].to_owned()
}

fn registry_error(
    code: PlatformErrorCode,
    message: &str,
    kind: &str,
    fields: Metadata,
) -> PlatformError {
    PlatformError {
        code,
        message: message.to_owned(),
        retryable: false,
        details: vec![ErrorDetail {
            kind: kind.to_owned(),
            fields,
        }],
    }
}

#[cfg(test)]
mod tests {
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Barrier;
    use std::thread;
    use std::time::Duration;

    use super::*;

    #[test]
    fn original_command_weak_owner_cannot_cancel_a_reused_registration() {
        use crate::transaction_runtime::OriginalCommandCancelDisposition as D;
        let registry = ActivationCancellationRegistry::default();
        let id = ActivationId("original-command-reuse".into());
        let registration = registry.register(id.clone()).unwrap();
        let original = registration.weak_owner();
        let retained = registration.token();
        drop(registration);
        let replacement = registry.register(id).unwrap();
        assert_eq!(original.cancel("stale"), D::RecoveryRequired);
        assert!(!replacement.token().is_cancelled());
        assert!(!retained.is_cancelled());
        assert_eq!(replacement.weak_owner().cancel("current"), D::Requested);
        assert!(replacement.token().is_cancelled());
        assert!(!retained.is_cancelled());
    }

    #[test]
    fn original_command_weak_owner_preserves_commit_acceptance_and_terminal_unknown() {
        use crate::transaction_runtime::OriginalCommandCancelDisposition as D;
        let registry = ActivationCancellationRegistry::default();
        let registration = registry
            .register(ActivationId("original-command-commit".into()))
            .unwrap();
        let original = registration.weak_owner();
        assert!(registration
            .handle()
            .accept_commit(ActivationTerminalState::Completed, || true));
        assert_eq!(original.cancel("after accepted IO"), D::RecoveryRequired);
        assert!(registration.commit_accepted());
        assert!(!registration.token().is_cancelled());
        assert_eq!(registration.state.terminal_state(), None);
        let terminal = registration.publish_terminal(ActivationTerminalState::PlatformFailed);
        assert_eq!(terminal.state, ActivationTerminalState::PlatformFailed);
        assert_eq!(
            original.cancel("only registry terminal"),
            D::RecoveryRequired
        );
        drop(registration);
        assert_eq!(original.cancel("missing live owner"), D::RecoveryRequired);
    }

    #[test]
    fn commit_acceptance_keeps_registration_live_and_preserves_actual_disposition() {
        let registry = ActivationCancellationRegistry::default();
        let id = ActivationId("commit-original-owner".into());
        let registration = registry.register(id.clone()).unwrap();
        let handle = registration.handle();
        assert!(!handle.accept_commit(ActivationTerminalState::Completed, || false));
        assert!(!registration.commit_accepted());
        assert!(handle.accept_commit(ActivationTerminalState::Completed, || true));
        assert!(registration.commit_accepted());
        assert_eq!(handle.state.terminal_state(), None);
        assert_eq!(registry.snapshot().active_registrations, 1);
        let pending = registry.cancel(&id, "late").unwrap_err();
        assert_eq!(pending.code, PlatformErrorCode::Unavailable);
        assert!(!pending.retryable);
        assert_eq!(registry.snapshot().active_registrations, 1);
        assert_eq!(handle.state.terminal_state(), None);
        // Accepted physical I/O can still report unknown. Acceptance alone must
        // not publish success, and late cancellation cannot disguise unknown.
        let terminal = registration.publish_terminal(ActivationTerminalState::PlatformFailed);
        assert_eq!(terminal.state, ActivationTerminalState::PlatformFailed);
        assert_eq!(terminal.cancellation_reason, None);
        assert_eq!(
            registry.cancel(&id, "after actual publication").unwrap(),
            CancelDisposition::AlreadyTerminal(ActivationTerminalState::PlatformFailed)
        );
    }

    #[test]
    fn original_commit_acceptance_and_cancellation_have_one_winner() {
        for index in 0..128 {
            let registry = ActivationCancellationRegistry::default();
            let id = ActivationId(format!("commit-cancel-race-{index}"));
            let registration = registry.register(id.clone()).unwrap();
            let gate = Arc::new(Barrier::new(2));
            let handle = registration.handle();
            let worker_gate = gate.clone();
            let commit = thread::spawn(move || {
                worker_gate.wait();
                handle.accept_commit(ActivationTerminalState::Completed, || true)
            });
            gate.wait();
            let cancelled = registry.cancel(&id, "original cancellation");
            let accepted = commit.join().unwrap();
            assert_eq!(
                accepted,
                cancelled
                    .as_ref()
                    .is_err_and(|error| error.code == PlatformErrorCode::Unavailable)
            );
            let terminal = registration.publish_terminal(ActivationTerminalState::Completed);
            assert_eq!(
                terminal.state,
                if accepted {
                    ActivationTerminalState::Completed
                } else {
                    ActivationTerminalState::Cancelled
                }
            );
        }
    }

    #[test]
    fn cancellation_is_idempotent_and_first_reason_wins() {
        let registry = ActivationCancellationRegistry::new(12).expect("valid registry");
        let id = ActivationId("activation-cancel".to_owned());
        let registration = registry.register(id.clone()).expect("registered");
        assert_eq!(
            registry.cancel(&id, "first-reason").unwrap(),
            CancelDisposition::Accepted
        );
        assert_eq!(
            registry.cancel(&id, "second-reason").unwrap(),
            CancelDisposition::Accepted
        );
        assert_eq!(
            registration.token().reason().as_deref(),
            Some("first-reason")
        );
    }

    #[test]
    fn concurrent_cancellation_has_one_linearization_winner() {
        let registry = ActivationCancellationRegistry::default();
        let id = ActivationId("activation-race".to_owned());
        let registration = registry.register(id).expect("registered");
        let winners = Arc::new(AtomicUsize::new(0));
        let mut workers = Vec::new();
        for index in 0..32 {
            let handle = registration.handle();
            let winners = Arc::clone(&winners);
            workers.push(thread::spawn(move || {
                if handle.cancel(&format!("reason-{index}")) {
                    winners.fetch_add(1, Ordering::Relaxed);
                }
            }));
        }
        for worker in workers {
            worker.join().expect("worker completes");
        }
        assert_eq!(winners.load(Ordering::Relaxed), 1);
        assert!(registration.token().reason().is_some());
    }

    #[test]
    fn terminal_publication_returns_already_terminal_until_removal() {
        let registry = ActivationCancellationRegistry::default();
        let id = ActivationId("activation-terminal".to_owned());
        let registration = registry.register(id.clone()).expect("registered");
        let publication = registration.publish_terminal(ActivationTerminalState::Completed);
        assert_eq!(publication.state, ActivationTerminalState::Completed);
        assert_eq!(publication.cancellation_reason, None);
        assert_eq!(
            registry.cancel(&id, "too late").unwrap(),
            CancelDisposition::AlreadyTerminal(ActivationTerminalState::Completed)
        );
        drop(registration);
        assert_eq!(
            registry.cancel(&id, "removed").unwrap(),
            CancelDisposition::NotFound
        );
    }

    #[test]
    fn scheduler_cancellation_preserves_terminal_publication_order() {
        for cancellation_first in [true, false] {
            let registry = ActivationCancellationRegistry::default();
            let id = ActivationId("scheduler-terminal-order".to_owned());
            let registration = registry.register(id.clone()).expect("registered");
            let handle = registration.handle();
            if cancellation_first {
                assert!(SchedulingCancellation::request_cancellation(&handle));
            }
            let publication = registration.publish_terminal(ActivationTerminalState::Completed);
            assert!(!SchedulingCancellation::request_cancellation(&handle));
            assert_eq!(
                SchedulingCancellation::is_cancelled(&handle),
                cancellation_first
            );
            assert_eq!(
                publication.state,
                if cancellation_first {
                    ActivationTerminalState::Cancelled
                } else {
                    ActivationTerminalState::Completed
                }
            );
            assert_eq!(
                publication.cancellation_reason.as_deref(),
                cancellation_first.then_some("scheduler cancellation")
            );
            assert_eq!(
                registry.cancel(&id, "after terminal publication").unwrap(),
                CancelDisposition::AlreadyTerminal(publication.state)
            );
        }
    }

    #[test]
    fn cancellation_and_terminal_publication_have_one_linearization_winner() {
        for index in 0..256 {
            let registry = ActivationCancellationRegistry::default();
            let id = ActivationId(format!("activation-terminal-race-{index}"));
            let registration = Arc::new(registry.register(id.clone()).expect("registered"));
            let barrier = Arc::new(Barrier::new(3));

            let cancel_registry = registry.clone();
            let cancel_id = id.clone();
            let cancel_barrier = Arc::clone(&barrier);
            let cancel = thread::spawn(move || {
                cancel_barrier.wait();
                cancel_registry
                    .cancel(&cancel_id, "race cancellation")
                    .unwrap()
            });

            let publish_registration = Arc::clone(&registration);
            let publish_barrier = Arc::clone(&barrier);
            let publish = thread::spawn(move || {
                publish_barrier.wait();
                publish_registration.publish_terminal(ActivationTerminalState::Completed)
            });

            barrier.wait();
            let disposition = cancel.join().expect("cancellation racer completes");
            let publication = publish.join().expect("publication racer completes");
            match disposition {
                CancelDisposition::Accepted => {
                    assert_eq!(publication.state, ActivationTerminalState::Cancelled);
                    assert_eq!(
                        publication.cancellation_reason.as_deref(),
                        Some("race cancellation")
                    );
                }
                CancelDisposition::AlreadyTerminal(ActivationTerminalState::Completed) => {
                    assert_eq!(publication.state, ActivationTerminalState::Completed);
                    assert_eq!(publication.cancellation_reason, None);
                }
                other => panic!("unexpected cancellation race disposition: {other:?}"),
            }
            assert_eq!(
                registry.cancel(&id, "after publication").unwrap(),
                CancelDisposition::AlreadyTerminal(publication.state)
            );
        }
    }

    #[tokio::test]
    async fn token_observes_signal_and_reason() {
        let registry = ActivationCancellationRegistry::default();
        let id = ActivationId("activation-observe".to_owned());
        let registration = registry.register(id).expect("registered");
        let token = registration.token();
        let handle = registration.handle();
        let waiter = tokio::spawn(async move {
            token.cancelled().await;
            token.reason()
        });
        tokio::time::sleep(Duration::from_millis(1)).await;
        assert!(handle.cancel("observable"));
        let reason = waiter.await.expect("waiter joins");
        assert_eq!(reason.as_deref(), Some("observable"));
    }

    #[test]
    fn registration_drop_removes_the_activation() {
        let registry = ActivationCancellationRegistry::default();
        let id = ActivationId("activation-drop".to_owned());
        let registration = registry.register(id.clone()).expect("registered");
        assert_eq!(registry.snapshot().active_registrations, 1);
        drop(registration);
        assert_eq!(registry.snapshot().active_registrations, 0);
        assert_eq!(
            registry.cancel(&id, "too late").unwrap(),
            CancelDisposition::NotFound
        );
    }

    #[test]
    fn bounded_reason_preserves_utf8_boundaries() {
        let registry = ActivationCancellationRegistry::new(5).expect("valid registry");
        let id = ActivationId("activation-utf8".to_owned());
        let registration = registry.register(id.clone()).expect("registered");
        assert_eq!(
            registry.cancel(&id, "ééé").unwrap(),
            CancelDisposition::Accepted
        );
        assert_eq!(registration.token().reason().as_deref(), Some("éé"));
    }
}
