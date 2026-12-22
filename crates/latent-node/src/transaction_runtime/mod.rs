//! Activation-scoped native state sessions over the existing protected owner.
mod authorization;
pub(crate) mod cancellation;
mod capacity;
mod command_role;
mod completion;
mod entity_queue;
mod factory;
mod host;
mod initialization;
mod io;
#[cfg(target_os = "linux")]
mod local_payloads;
mod observation;
mod response;
mod shared_owner;
mod staging;
#[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
mod tests;
pub use authorization::{PolicyCallBinding, StateAuthorization};
pub(crate) use cancellation::CommandCancellationIdentity;
pub use cancellation::{
    CommandCancellationAuthority, OriginalCommandCancelDisposition, OriginalCommandCancellation,
};
pub use capacity::TransactionRetention;
pub use command_role::PendingCommandAdmission;
pub use completion::{CommandCompletion, CommandCompletionDisposition};
pub use factory::{
    NativeTransactionAdmission, TransactionAdmissionOwners, TransactionAdmissionResult,
    TransactionCompletionResult, TransactionIngressFence, TransactionInstallation,
    TransactionInstallationSelection, TransactionOutcomeValidator, TransactionRetrySelection,
    TransactionSelection,
};
pub use response::{OwnedTransactionCompletion, TransactionResponseAuthority};
pub use shared_owner::SharedCommandOwner;

use latent_commit::atomic::{
    AdmittedCommand, CapturedIntent, CommandTime, IntentCaptureContext, PhysicalAttemptWork,
};
use latent_core::{ActivationId, HostMemoryReservation};
use latent_effects::authority::EffectAuthorityOwner;
use latent_executor::transaction::{CommandInfo, Mode, StateFailure};
use latent_state::{
    embedded::{ReadView, RowKey, StoreError},
    protected_store::{ProtectedStoreOperation, ProtectedStoreOwner, ProtectedStoreView},
    session::{StatePlan, StateScope, StateSession},
    store_io::StoreIoRetirementWitness,
};
use std::sync::{
    atomic::{AtomicBool, AtomicU8},
    Arc, Mutex,
};

/// Host result metadata while the cell owner waits for native commit custody.
pub const DEFERRED_GUEST_CLEANUP_DISPOSITION: &str = "retained-through-transaction-completion";

/// Continuity is supplied by the protected node time/restore owner. Local wall
/// time alone cannot assert continuity after an older restore or process loss.
pub trait CommandTimeSource: Send + Sync {
    fn sample(&self) -> CommandTime;
}

/// The configured local payload reader runs on the original state read worker.
pub type StatePayloadVerifier = dyn Fn(&ReadView, &RowKey, &[u8], &dyn Fn() -> Result<(), StoreError>) -> Result<(), StoreError>
    + Send
    + Sync;

pub struct CommandHostSelection {
    context: IntentCaptureContext,
    info: CommandInfo,
    work: PhysicalAttemptWork,
    key: latent_core::transaction_contract::CommandKey,
    publication: String,
    staging_identity: latent_executor::transaction::TransactionStagingIdentity,
}
impl CommandHostSelection {
    pub fn from_claim(
        claim: &AdmittedCommand,
        view: latent_executor::transaction::ViewIdentity,
    ) -> Result<Self, latent_commit::atomic::AtomicError> {
        let record = claim.record();
        if view.namespace != record.key().namespace
            || view.incarnation != record.key().incarnation
            || view.state_schema != record.source().state_schema
        {
            return Err(latent_commit::atomic::AtomicError::PermissionDenied);
        }
        Ok(Self {
            context: claim.intent_capture_context(),
            key: record.key().clone(),
            publication: record.source().publication.clone(),
            staging_identity: latent_executor::transaction::TransactionStagingIdentity {
                command_id: record.id().hex(),
                attempt_id: record.attempt().to_string(),
                transaction_id: record.transaction_id().hex(),
                publication_id: record.source().publication.clone(),
            },
            info: CommandInfo {
                view,
                command_id: record.id().hex(),
                attempt_id: record.attempt().to_string(),
                entity: record.key().entity.clone(),
            },
            work: claim.physical_work()?,
        })
    }
}
struct SessionPayload {
    session: StateSession,
    view_token: Vec<u8>,
    intents: Vec<CapturedIntent>,
    memory: Arc<HostMemoryReservation>,
}
struct OwnedSession {
    view: ProtectedStoreView,
    payload: SessionPayload,
}
// The query operation is shared with its original native view before opening.
// Its final owner can therefore queue the pin's retirement only after the view
// has been destroyed, even if the activation/completion waiter is lost.
struct QueryOperation(Mutex<Option<ProtectedStoreOperation>>);

impl QueryOperation {
    // An owned rejected opening never admitted the guest or attached any
    // payload work. Hand its pin to the view just as for a closed query.
    // If custody cannot transfer, the original owner still holds the pin.
    fn retire_view(
        query: Option<&Self>,
        view: ProtectedStoreView,
    ) -> latent_state::store_io::StoreIoRetirement {
        if let Some(query) = query {
            if let Ok(mut operation) = query.0.lock() {
                return view.retire_with_operation(&mut operation);
            }
        }
        view.retire()
    }
}

impl Drop for QueryOperation {
    fn drop(&mut self) {
        if let Ok(slot) = self.0.get_mut() {
            if let Some(operation) = slot.take() {
                drop(operation.retire());
            }
        }
    }
}

struct Physical {
    operation: Option<ProtectedStoreOperation>,
    query_operation: Option<Arc<QueryOperation>>,
    work: Option<PhysicalAttemptWork>,
}

pub struct StateTransactionHost {
    activation: ActivationId,
    mode: Mode,
    scope: StateScope,
    view_token: Vec<u8>,
    authorization: Arc<StateAuthorization>,
    read_payload: Option<Arc<StatePayloadVerifier>>,
    #[cfg(target_os = "linux")]
    local_payloads: Option<Arc<Mutex<local_payloads::PendingPayloads>>>,
    store: Arc<ProtectedStoreOwner>,
    session: Mutex<Option<OwnedSession>>,
    witness: StoreIoRetirementWitness,
    physical: Mutex<Option<Physical>>,
    acquired: AtomicU8,
    released: AtomicBool,
    guest_closed: AtomicBool,
    technical_fault: AtomicBool,
    result_unavailable_after_return: AtomicBool,
    deferred_guest_cleanup: Mutex<Option<Box<dyn FnOnce() -> bool + Send>>>,
    context: Option<IntentCaptureContext>,
    command: Option<CommandInfo>,
    staging_identity: Option<latent_executor::transaction::TransactionStagingIdentity>,
    staging_observer:
        Mutex<Option<Arc<dyn latent_executor::transaction::TransactionStagingObserver>>>,
    effects: Option<EffectAuthorityOwner>,
    time: Arc<dyn CommandTimeSource>,
    retained_bytes: u64,
    memory: Arc<HostMemoryReservation>,
}

/// Only host coordination receives the affine view and staged state/intent
/// owners. Carry memory through actual writer and native-view retirement.
pub struct StateHandoff {
    pub view: ProtectedStoreView,
    pub plan: StatePlan,
    pub intents: Vec<CapturedIntent>,
    pub memory: Arc<HostMemoryReservation>,
    #[cfg(target_os = "linux")]
    local_payloads: Option<local_payloads::CompletedPayloads>,
}
impl StateTransactionHost {
    #[must_use]
    pub fn authority(&self) -> &StateAuthorization {
        &self.authorization
    }

    #[cfg(target_os = "linux")]
    fn take_rejected_result(
        &self,
    ) -> Result<Option<local_payloads::CompletedPayloads>, StateFailure> {
        if !self.guest_closed.load(std::sync::atomic::Ordering::Acquire) {
            return Err(StateFailure::HandleClosed);
        }
        let Some(pending) = &self.local_payloads else {
            return Ok(None);
        };
        pending
            .lock()
            .map_err(|_| StateFailure::Unavailable)?
            .take_rejected_result()
    }

    /// Guest Store destruction must already be positively observed. A busy
    /// detached native read returns unavailable until its issued witness proves
    /// destruction; it never releases an operation pin based on elapsed time.
    pub async fn retire(&self) -> Result<(), StateFailure> {
        use std::sync::atomic::Ordering;
        if !self.guest_closed.load(Ordering::Acquire) {
            return Err(StateFailure::HandleClosed);
        }
        let owned = self
            .session
            .lock()
            .map_err(|_| StateFailure::Unavailable)?
            .take();
        if let Some(owned) = owned {
            drop(owned.payload);
            self.retire_session_view(owned.view).await;
        }
        if !self.witness.has_retired() {
            return Err(StateFailure::Unavailable);
        }
        #[cfg(target_os = "linux")]
        if let Some(pending) = &self.local_payloads {
            let discarded =
                std::mem::take(&mut *pending.lock().map_err(|_| StateFailure::Unavailable)?);
            drop(discarded);
        }
        let physical = self
            .physical
            .lock()
            .map_err(|_| StateFailure::Unavailable)?
            .take();
        let Some(physical) = physical else {
            // The issued witness is positive and the affine physical owner was
            // already retired. Re-observation cannot refund a second charge.
            return Ok(());
        };
        if let Some(operation) = physical.operation {
            operation.retire().await;
        }
        if let Some(query) = physical.query_operation {
            let operation = query
                .0
                .lock()
                .map_err(|_| StateFailure::Unavailable)?
                .take();
            if let Some(operation) = operation {
                operation.retire().await;
            }
        }
        if let Some(work) = physical.work {
            work.retire();
        }
        Ok(())
    }

    fn retire_session_view(
        &self,
        view: ProtectedStoreView,
    ) -> latent_state::store_io::StoreIoRetirement {
        // Commands, deferred payloads and detached views keep the full
        // standalone operation fence. Only the closed, owned query session
        // can hand its empty pin to its own native snapshot.
        #[cfg(target_os = "linux")]
        if self.local_payloads.is_some() {
            return view.retire();
        }
        if self.mode == Mode::Query {
            let query = self
                .physical
                .lock()
                .ok()
                .and_then(|owner| owner.as_ref()?.query_operation.clone());
            return QueryOperation::retire_view(query.as_deref(), view);
        }
        view.retire()
    }

    pub(super) fn retire_command_role(&self) -> Result<(), latent_commit::atomic::AtomicError> {
        if !self.guest_closed.load(std::sync::atomic::Ordering::Acquire)
            || !self.witness.has_retired()
            || self
                .physical
                .lock()
                .map_err(|_| latent_commit::atomic::AtomicError::RecoveryRequired)?
                .is_some()
        {
            return Err(latent_commit::atomic::AtomicError::RecoveryRequired);
        }
        self.authorization
            .role
            .as_ref()
            .map_or(Ok(()), |role| role.retire())
    }

    /// Seal only after actual guest references are severed. The returned native
    /// view stays owned by the command coordinator until its real destruction.
    pub async fn handoff(&self) -> Result<StateHandoff, StateFailure> {
        use std::sync::atomic::Ordering;
        if self.mode != Mode::Command
            || !self.guest_closed.load(Ordering::Acquire)
            || self.technical_fault.load(Ordering::Acquire)
        {
            return Err(StateFailure::WrongMode);
        }
        self.authorization
            .authorize_completion(|| Ok(()))
            .map_err(|_| StateFailure::PermissionDenied)?;
        let owned = self
            .session
            .lock()
            .map_err(|_| StateFailure::Unavailable)?
            .take()
            .ok_or(StateFailure::Unavailable)?;
        let auth = Arc::clone(&self.authorization);
        let payload = owned.payload;
        let job = self
            .store
            .with_view(owned.view, self.retained_bytes, move |view| {
                let plan = payload.session.seal(view, |_, _| {
                    auth.authorize_completion(|| Ok(()))
                        .map_err(|_| latent_state::session::StateError::PermissionDenied)
                });
                if let Err(error) = &plan {
                    if let Some(fatal) = error.storage_error() {
                        return Err(fatal);
                    }
                }
                Ok((plan, payload.intents, payload.memory))
            })
            .map_err(io::protected_error)?;
        let (view, result) = job.await.map_err(|_| StateFailure::Unavailable)?;
        let (plan, intents, memory) = match result {
            Ok(result) => result,
            Err(error) => {
                view.retire().await;
                return Err(io::protected_error(error));
            }
        };
        let plan = match plan {
            Ok(plan) => plan,
            Err(error) => {
                view.retire().await;
                return Err(io::state_error(error, false));
            }
        };
        #[cfg(target_os = "linux")]
        let local_payloads = match &self.local_payloads {
            Some(pending) => {
                let result = pending
                    .lock()
                    .map_err(|_| StateFailure::Unavailable)
                    .and_then(|mut pending| std::mem::take(&mut *pending).complete());
                match result {
                    Ok(done) => done,
                    Err(error) => {
                        view.retire().await;
                        return Err(error);
                    }
                }
            }
            None => None,
        };
        Ok(StateHandoff {
            view,
            plan,
            intents,
            memory,
            #[cfg(target_os = "linux")]
            local_payloads,
        })
    }
}
