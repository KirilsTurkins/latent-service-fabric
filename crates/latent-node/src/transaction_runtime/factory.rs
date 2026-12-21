//! Trusted installed bindings meet the real pinned activation admission seam.
mod abort_recovery;
mod admission;
mod completion;
mod entity_replay;
mod policy;
pub(super) mod pre_host_conflict;
mod publication;
mod replay;
mod retry;
mod selection;
mod selection_pins;
pub use selection::{TransactionInstallation, TransactionRetrySelection, TransactionSelection};
pub use selection_pins::TransactionInstallationSelection;

use super::{
    authorization, CommandTimeSource, PolicyCallBinding, StatePayloadVerifier,
    StateTransactionHost, TransactionRetention,
};
use latent_capabilities::namespace::RecoverySelection;
use latent_commit::atomic::{AdmittedCommand, AtomicError, CommandRecord, ResultPolicy};
use latent_core::native_capacity::{NativeCapacityOwner, NativeReservation};
use latent_core::PlatformError;
use latent_effects::authority::EffectAuthorityOwner;
use latent_effects::runtime::CommandAdmissionSource;
use latent_manifest::TransactionOperationMode;
use latent_policy::capability::PolicyStore;
use latent_state::{namespace::catalog::NamespaceCatalog, protected_store::ProtectedStoreOwner};
use std::sync::{Arc, Mutex};

pub struct TransactionAdmissionOwners {
    store: Arc<ProtectedStoreOwner>,
    namespaces: Arc<NamespaceCatalog>,
    policy: Arc<PolicyStore>,
    effects: EffectAuthorityOwner,
    time: Arc<dyn CommandTimeSource>,
    command: CommandAdmissionSource,
    native: NativeCapacityOwner,
    result_payload_verifier: Option<Arc<latent_commit::atomic::ResultPayloadVerifier>>,
    state_payload_verifier: Option<Arc<StatePayloadVerifier>>,
    pub(super) lanes: super::entity_queue::EntityQueue,
}
impl TransactionAdmissionOwners {
    /// Current number of authorized duplicate callers waiting for a claim.
    pub fn entity_duplicate_waiter_count(&self) -> Result<usize, PlatformError> {
        self.lanes.duplicate_waiter_count().map_err(|_| {
            error(
                latent_core::PlatformErrorCode::Unavailable,
                "entity-queue-unavailable",
            )
        })
    }
    /// Current aggregate lane counts and byte charges. The observation grants
    /// no execution, command, or namespace authority.
    pub fn entity_lanes_snapshot(
        &self,
    ) -> Result<latent_state::entity_lanes::EntityLaneSnapshot, PlatformError> {
        self.lanes.observe().map_err(|_| {
            error(
                latent_core::PlatformErrorCode::Unavailable,
                "entity-queue-unavailable",
            )
        })
    }

    /// Prepay the original global slot and finite physical byte envelope before
    /// transport dispatch returns a future or starts the activation manager.
    /// The affine reservation must be transferred into the same admission.
    pub fn reserve_ingress(
        &self,
        encoded_request_bytes: usize,
        deadline: std::time::Instant,
    ) -> Result<NativeReservation, PlatformError> {
        self.reserve_ingress_for(
            encoded_request_bytes,
            deadline,
            TransactionOperationMode::StrictCommand,
        )
    }

    /// The installed query operation prepays its own bounded view work.
    /// The admission rechecks that this allowance matches the selected mode.
    pub fn reserve_ingress_for(
        &self,
        encoded_request_bytes: usize,
        deadline: std::time::Instant,
        mode: TransactionOperationMode,
    ) -> Result<NativeReservation, PlatformError> {
        super::capacity::reserve_ingress(&self.native, encoded_request_bytes, deadline, mode)
    }

    pub fn new(
        store: Arc<ProtectedStoreOwner>,
        namespaces: Arc<NamespaceCatalog>,
        policy: Arc<PolicyStore>,
        command: CommandAdmissionSource,
    ) -> Result<Self, PlatformError> {
        let native = command
            .native_capacity()
            .map_err(|_| authorization::denied())?;
        if !command.uses_store(&store) || !store.uses_native_capacity(&native) {
            return Err(authorization::denied());
        }
        let limits = native.limits();
        let bytes = limits.ordinary.bytes;
        let minimum = super::capacity::minimum_ingress_bytes();
        let byte_slots = usize::try_from(bytes / minimum).unwrap_or(usize::MAX);
        let slots = limits.ordinary.slots.min(byte_slots).max(1);
        let tenant_slots = if slots > 2 { slots - 1 } else { slots };
        let tenant_bytes = if slots > 2 { bytes - minimum } else { bytes }
            .max(
                limits
                    .ordinary
                    .maximum_reservation_bytes
                    .saturating_add(16 * 1024),
            )
            .min(bytes);
        let entity_bytes = (bytes / 2)
            .max(
                limits
                    .ordinary
                    .maximum_reservation_bytes
                    .saturating_add(16 * 1024),
            )
            .min(bytes);
        let lanes = super::entity_queue::EntityQueue::new(
            latent_state::entity_lanes::EntityLaneLimits {
                global_queued: slots,
                tenant_queued: tenant_slots,
                // Leave room for the queued original and one authorized
                // duplicate when the shared global capacity permits it.
                entity_queued: (slots / 4).max(slots.min(2)),
                global_keys: slots,
                tenant_keys: tenant_slots,
                global_active: slots,
                tenant_active: tenant_slots,
                global_bytes: bytes,
                tenant_bytes,
                entity_bytes,
                scope_bytes: 3 * latent_core::transaction_contract::IDENTITY_BYTES,
                command_identity_bytes: latent_core::transaction_contract::IDENTITY_BYTES,
                maximum_wait_age: limits.maximum_lifetime,
            },
            native.clock(),
        )
        .map_err(|_| authorization::denied())?;
        Ok(Self {
            store,
            namespaces,
            policy,
            effects: command.effect_authority(),
            time: Arc::new(super::command_role::CommandClock(command.clone())),
            command,
            native,
            result_payload_verifier: None,
            state_payload_verifier: None,
            lanes,
        })
    }

    /// Install the composition root's physical result reader before admission.
    #[must_use]
    pub fn with_result_payload_verifier(
        mut self,
        verifier: Option<Arc<latent_commit::atomic::ResultPayloadVerifier>>,
    ) -> Self {
        self.result_payload_verifier = verifier;
        self
    }

    #[must_use]
    pub fn with_state_payload_verifier(
        mut self,
        verifier: Option<Arc<StatePayloadVerifier>>,
    ) -> Self {
        self.state_payload_verifier = verifier;
        self
    }
}

/// Retained by the fixed node completion worker, independently of RPC delivery.
pub enum TransactionAdmissionResult {
    Command {
        claim: AdmittedCommand,
        host: Arc<StateTransactionHost>,
    },
    Query {
        host: Arc<StateTransactionHost>,
    },
    Existing {
        command: CommandRecord,
        retained: Arc<TransactionRetention>,
    },
    /// Admission flushed Pending but no host was published. This original
    /// affine claim still owns cleanup/recovery; no second guest is admitted.
    Pending(super::PendingCommandAdmission),
}

/// Affine native completion retained by the fixed driver. Large guest/result
/// bodies live here, rather than being copied into the activation journal.
pub enum TransactionCompletionResult {
    Command(super::CommandCompletionDisposition),
    Query {
        outcome: latent_activation::ActivationOutcome,
        view: latent_executor::transaction::ViewIdentity,
        retained: Arc<latent_core::HostMemoryReservation>,
        native: Arc<TransactionRetention>,
    },
    Existing {
        command: CommandRecord,
        result: Result<Option<Arc<latent_commit::atomic::DurableResult>>, PlatformError>,
        retained: Arc<TransactionRetention>,
    },
    PendingRetired {
        command: CommandRecord,
        proof: Result<Box<latent_commit::atomic::RetiredAttempt>, AtomicError>,
        retained: Arc<TransactionRetention>,
    },
}
enum State {
    Fresh(Option<TransactionSelection>),
    Pending {
        claim: Option<AdmittedCommand>,
        role: Arc<super::command_role::CommandRole>,
        conflict: Option<pre_host_conflict::OriginalConflict>,
    },
    Ready(Option<TransactionAdmissionResult>),
    Failed,
}
/// Trusted transport representation checks run before the common commit owner.
pub trait TransactionOutcomeValidator: Send + Sync {
    fn validate(&self, outcome: &latent_activation::ActivationOutcome)
        -> Result<(), PlatformError>;
}

/// Trusted transports retain the currentness of the exact original route.
/// The callback is a short logical acceptance or one protected response write.
pub trait TransactionIngressFence: Send + Sync {
    fn with_current(
        &self,
        action: &mut dyn FnMut() -> Result<(), PlatformError>,
    ) -> Result<(), PlatformError>;
}

pub struct NativeTransactionAdmission {
    owners: Arc<TransactionAdmissionOwners>,
    installation: Arc<TransactionInstallation>,
    publication_turn: Mutex<Option<tokio::sync::OwnedMutexGuard<()>>>,
    state: Mutex<State>,
    completion: Mutex<Option<TransactionCompletionResult>>,
    response: Mutex<Option<Arc<super::TransactionResponseAuthority>>>,
    retention: Mutex<Option<Arc<TransactionRetention>>>,
    ingress: Mutex<Option<NativeReservation>>,
    validator: Option<Arc<dyn TransactionOutcomeValidator>>,
    ingress_fence: Option<Arc<dyn TransactionIngressFence>>,
    cancellation_abort: Mutex<Option<Arc<super::cancellation::CancellationAbortSlot>>>,
    inbox: Option<latent_commit::atomic::InboxIdentity>,
    inbox_scope: Option<latent_state::inbox_scope::InboxScope>,
    shared_owner: Option<Arc<super::SharedCommandOwner>>,
}
impl NativeTransactionAdmission {
    pub fn new(
        owners: Arc<TransactionAdmissionOwners>,
        installation: Arc<TransactionInstallation>,
        selection: TransactionSelection,
    ) -> Result<Self, PlatformError> {
        selection.validate(&installation)?;
        Ok(Self {
            owners,
            installation,
            publication_turn: Mutex::new(None),
            state: Mutex::new(State::Fresh(Some(selection))),
            completion: Mutex::new(None),
            response: Mutex::new(None),
            retention: Mutex::new(None),
            ingress: Mutex::new(None),
            validator: None,
            ingress_fence: None,
            cancellation_abort: Mutex::new(None),
            inbox: None,
            inbox_scope: None,
            shared_owner: None,
        })
    }

    /// Attach descriptive identity captured by a trusted local input owner.
    /// This grants no namespace or publication access: the normal admission,
    /// principal, source and physical-owner fences still apply. The transport
    /// must derive its command key from the same authenticated input scope.
    pub fn with_trusted_inbox(
        mut self,
        identity: latent_commit::atomic::InboxIdentity,
    ) -> Result<Self, PlatformError> {
        let expected_key = identity.command_key().map_err(atomic)?;
        let valid = match self.state.get_mut() {
            Ok(State::Fresh(Some(selection))) => {
                selection.mode == latent_manifest::TransactionOperationMode::StrictCommand
                    && selection.retry.is_none()
                    && selection.client_key.as_deref() == Some(expected_key.as_str())
            }
            _ => false,
        };
        if !valid || self.inbox.is_some() {
            return Err(authorization::denied());
        }
        self.inbox = Some(identity);
        Ok(self)
    }

    /// Require the separately qualified source to match a previously approved
    /// durable scope. Entity admission and duplicate waits recheck that source
    /// before joining a lane. This does not create a scope, authorize a retry,
    /// or establish restore safety.
    pub fn with_trusted_inbox_scope(
        mut self,
        scope: latent_state::inbox_scope::InboxScope,
    ) -> Result<Self, PlatformError> {
        let inbox = self.inbox.as_ref().ok_or_else(authorization::denied)?;
        let valid = match self.state.get_mut() {
            Ok(State::Fresh(Some(selection))) => {
                selection.retry.is_none()
                    && selection.namespace == scope.namespace
                    && selection.incarnation == scope.incarnation
                    && selection.entity == scope.entity
            }
            _ => false,
        };
        if !valid
            || self.inbox_scope.is_some()
            || inbox.provider != scope.provider
            || scope.input_binding().map_err(|_| authorization::denied())? != inbox.binding
        {
            return Err(authorization::denied());
        }
        self.inbox_scope = Some(scope);
        Ok(self)
    }

    /// Consume the transport's already accepted reservation. No second global
    /// slot, byte allowance, or original deadline is created at guest admission.
    pub fn with_ingress_reservation(
        owners: Arc<TransactionAdmissionOwners>,
        installation: Arc<TransactionInstallation>,
        selection: TransactionSelection,
        native: NativeReservation,
    ) -> Result<Self, PlatformError> {
        TransactionRetention::validate_ingress(&owners.native, &native, selection.mode)?;
        let mut admission = Self::new(owners, installation, selection)?;
        admission.ingress = Mutex::new(Some(native));
        Ok(admission)
    }

    /// Bind the already-reserved transport owner for an authenticated command.
    /// This adds no deadline, execution authority, worker, or native reservation.
    #[must_use]
    pub fn with_shared_command_owner(mut self, owner: Arc<super::SharedCommandOwner>) -> Self {
        self.shared_owner = Some(owner);
        self
    }

    /// Require typed prepared input and validate the promised result before
    /// durable completion. This consumes no new execution or storage authority.
    #[must_use]
    pub fn with_prepared_input(mut self, validator: Arc<dyn TransactionOutcomeValidator>) -> Self {
        self.validator = Some(validator);
        self
    }

    #[must_use]
    pub fn with_ingress_fence(mut self, fence: Arc<dyn TransactionIngressFence>) -> Self {
        self.ingress_fence = Some(fence);
        self
    }

    fn reserve_retention(
        &self,
        envelope: &latent_activation::ActivationEnvelope,
        budget: &latent_core::ActivationBudget,
        mode: TransactionOperationMode,
    ) -> Result<Arc<TransactionRetention>, PlatformError> {
        let ingress = self
            .ingress
            .lock()
            .map_err(|_| authorization::denied())?
            .take();
        match ingress {
            Some(native) => TransactionRetention::from_ingress(
                &self.owners.native,
                native,
                envelope,
                budget,
                mode,
            ),
            None => TransactionRetention::reserve(&self.owners.native, envelope, budget, mode),
        }
    }

    /// Called only after the exact activation handle has completed physical
    /// guest cleanup. Taking twice cannot duplicate a command or native view.
    pub fn take_result(&self) -> Result<Option<TransactionAdmissionResult>, PlatformError> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| super::authorization::denied())?;
        Ok(match &mut *state {
            State::Ready(result) => result.take(),
            State::Pending {
                claim,
                role,
                conflict,
            } => claim.take().map(|claim| {
                TransactionAdmissionResult::Pending(super::PendingCommandAdmission {
                    claim,
                    role: Arc::clone(role),
                    conflict: conflict.take(),
                })
            }),
            State::Fresh(_) | State::Failed => None,
        })
    }

    pub fn take_completion(&self) -> Result<Option<TransactionCompletionResult>, PlatformError> {
        let completion = self
            .completion
            .lock()
            .map_err(|_| authorization::denied())?
            .take();
        if completion.is_some() {
            let authority = self
                .response
                .lock()
                .map_err(|_| authorization::denied())?
                .take();
            drop(authority);
        }
        Ok(completion)
    }

    /// Transfer the actual terminal result and its original data permission
    /// together. A transport must retain this authority through all body/frames.
    pub fn take_owned_completion(
        &self,
    ) -> Result<Option<super::OwnedTransactionCompletion>, PlatformError> {
        let mut completion = self
            .completion
            .lock()
            .map_err(|_| authorization::denied())?;
        if completion.is_none() {
            return Ok(None);
        }
        let authority = self
            .response
            .lock()
            .map_err(|_| authorization::denied())?
            .take()
            .ok_or_else(authorization::denied)?;
        Ok(completion
            .take()
            .map(|result| super::OwnedTransactionCompletion { result, authority }))
    }

    fn retain_response_authority(
        &self,
        authorization: Arc<super::StateAuthorization>,
        query: bool,
    ) -> Result<(), PlatformError> {
        let retained = self.retained_capacity()?;
        *self
            .response
            .lock()
            .map_err(|_| super::authorization::denied())? = Some(Arc::new(
            super::TransactionResponseAuthority::new(authorization, retained, query),
        ));
        Ok(())
    }

    fn retained_capacity(&self) -> Result<Arc<TransactionRetention>, PlatformError> {
        self.retention
            .lock()
            .map_err(|_| authorization::denied())?
            .as_ref()
            .cloned()
            .ok_or_else(authorization::denied)
    }

    #[cfg(all(test, unix))]
    pub(super) fn original_host_for_native_test(&self) -> Arc<StateTransactionHost> {
        match &*self.state.lock().unwrap() {
            State::Ready(Some(TransactionAdmissionResult::Command { host, .. })) => host.clone(),
            _ => panic!("actual original native host absent"),
        }
    }
    #[cfg(all(test, unix))]
    pub(super) fn take_cancel_candidate_for_native_test(
        &self,
        record: &CommandRecord,
        host: &StateTransactionHost,
        control: &crate::TransactionCommitControl,
    ) -> super::cancellation::PendingCancellationAbort {
        self.cancellation_abort
            .lock()
            .unwrap()
            .as_ref()
            .unwrap()
            .take_original(record, host, control)
            .unwrap()
    }
}

fn error(code: latent_core::PlatformErrorCode, message: &str) -> PlatformError {
    PlatformError {
        code,
        message: message.into(),
        retryable: false,
        details: Vec::new(),
    }
}
fn atomic(error: AtomicError) -> PlatformError {
    use latent_core::PlatformErrorCode as Code;
    let code = match error {
        AtomicError::Conflict => Code::StateConflict,
        AtomicError::PermissionDenied => Code::PermissionDenied,
        AtomicError::Limit => Code::ResourceExhausted,
        AtomicError::Invalid | AtomicError::UnsupportedFormat => Code::InvalidArgument,
        _ => Code::Unavailable,
    };
    self::error(code, "transaction-admission-failed")
}
