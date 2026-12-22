use super::{
    authorization::StateAuthorization, CommandHostSelection, CommandTimeSource, OwnedSession,
    Physical, QueryOperation, StatePayloadVerifier, StateTransactionHost,
};
use latent_core::{transaction_contract::Precondition, ActivationId, BudgetDimension};
use latent_effects::authority::EffectAuthorityOwner;
use latent_executor::transaction::StateFailure;
use latent_state::{
    embedded::ReadView,
    protected_store::{ProtectedStoreError, ProtectedStoreOwner},
    session::{StateError, StateScope, StateSession},
};
use std::sync::{
    atomic::{AtomicBool, AtomicU8, Ordering},
    Arc, Mutex,
};

// A dispatched view owns the original session until its response is restored.
// Cancellation or any failed submission/worker response must not let a later
// guest return certify that the incomplete state operation succeeded.
struct InFlightView<'a>(Option<&'a AtomicBool>);

impl Drop for InFlightView<'_> {
    fn drop(&mut self) {
        if let Some(fault) = self.0 {
            fault.store(true, Ordering::Release);
        }
    }
}

impl StateTransactionHost {
    #[allow(
        clippy::too_many_arguments,
        clippy::too_many_lines,
        reason = "Keep every native error exit beside its retirement or quarantine proof"
    )]
    pub async fn open(
        store: Arc<ProtectedStoreOwner>,
        authorization: Arc<StateAuthorization>,
        activation: ActivationId,
        scope: StateScope,
        mut command: Option<CommandHostSelection>,
        effects: Option<EffectAuthorityOwner>,
        time: Arc<dyn CommandTimeSource>,
        conditions: Vec<Precondition>,
        minimum_view: Option<Vec<u8>>,
        read_payload: Option<Arc<StatePayloadVerifier>>,
    ) -> Result<Arc<Self>, StateFailure> {
        let configured = super::initialization::configuration(
            &authorization,
            &activation,
            &scope,
            command.as_ref(),
            &conditions,
        );
        let (mode, limits, retained_bytes) = match configured {
            Ok(configuration) => configuration,
            Err(error) => {
                retire_unstarted(command.take());
                return Err(error);
            }
        };
        let selected = scope.clone();
        let auth = Arc::clone(&authorization);
        HostOpening {
            store,
            activation,
            scope,
            command,
            effects,
            time,
            read_payload,
        }
        .initialize(
            &authorization.budget,
            retained_bytes,
            0,
            Arc::clone(&authorization),
            move |view, memory| {
                super::initialization::initialize(
                    view,
                    selected,
                    limits,
                    mode,
                    &super::initialization::ViewPreconditions {
                        records: &conditions,
                        minimum: minimum_view.as_deref(),
                    },
                    &auth,
                    memory,
                )
                .map(|result| result.map(|payload| (auth, payload)))
            },
            std::convert::identity,
        )
        .await
    }

    pub(super) async fn access<T: Send + 'static>(
        &self,
        operation: &'static str,
        input_bytes: usize,
        output_bytes: usize,
        call: impl FnOnce(&mut StateSession, &ReadView) -> Result<T, StateError> + Send + 'static,
    ) -> Result<T, StateFailure> {
        self.check_live()?;
        self.authorization
            .authorize(operation, input_bytes, output_bytes, || Ok(()))
            .map_err(|_| StateFailure::PermissionDenied)?;
        let owned = self
            .session
            .lock()
            .map_err(|_| StateFailure::Unavailable)?
            .take()
            .ok_or(StateFailure::Unavailable)?;
        let mut in_flight = InFlightView(Some(&self.technical_fault));
        let auth = Arc::clone(&self.authorization);
        let mut payload = owned.payload;
        let job = self
            .store
            .with_view(
                owned.view,
                self.retained_bytes + output_bytes as u64,
                move |view| {
                    if auth
                        .authorize(operation, input_bytes, output_bytes, || Ok(()))
                        .is_err()
                    {
                        return Ok((payload, Err(StateFailure::PermissionDenied), Ok(())));
                    }
                    let before = payload.session.charged_bytes();
                    let result = call(&mut payload.session, view);
                    if let Err(error) = &result {
                        if let Some(fatal) = error.storage_error() {
                            return Err(fatal);
                        }
                    }
                    let charged = charge(&auth.budget, before, payload.session.charged_bytes());
                    Ok((
                        payload,
                        result.map_err(|error| {
                            state_error(error, matches!(operation, "put" | "delete"))
                        }),
                        charged,
                    ))
                },
            )
            .map_err(protected_error)?;
        let (view, result) = job.await.map_err(|_| StateFailure::Unavailable)?;
        let (payload, result, charged) = result.map_err(protected_error)?;
        let replaced = self
            .session
            .lock()
            .map_err(|_| StateFailure::Unavailable)?
            .replace(OwnedSession { view, payload });
        if replaced.is_some() {
            self.technical_fault.store(true, Ordering::Release);
            return Err(StateFailure::Unavailable);
        }
        in_flight.0 = None;
        if let Err(error) = charged {
            self.technical_fault.store(true, Ordering::Release);
            return Err(error);
        }
        self.authorization
            .authorize(operation, 0, 0, || Ok(()))
            .map_err(|_| StateFailure::PermissionDenied)?;
        result
    }
}

type Opened<E> = Result<
    Result<(Arc<StateAuthorization>, super::SessionPayload), E>,
    latent_state::embedded::StoreError,
>;

/// Both admission paths use this owner for memory, operation and view
/// custody. The query seal may be issued on the opening worker itself.
pub(super) struct HostOpening {
    pub store: Arc<ProtectedStoreOwner>,
    pub activation: ActivationId,
    pub scope: StateScope,
    pub command: Option<CommandHostSelection>,
    pub effects: Option<EffectAuthorityOwner>,
    pub time: Arc<dyn CommandTimeSource>,
    pub read_payload: Option<Arc<StatePayloadVerifier>>,
}

impl HostOpening {
    #[allow(
        clippy::too_many_lines,
        reason = "Keep every native error exit beside its retirement or quarantine proof"
    )]
    pub(super) async fn initialize<E: Send + 'static>(
        self,
        budget: &latent_core::ActivationBudget,
        retained_bytes: u64,
        opening_scratch: u64,
        retention: impl Send + Sync + 'static,
        initialize: impl FnOnce(&ReadView, Arc<latent_core::HostMemoryReservation>) -> Opened<E>
            + Send
            + 'static,
        failure: fn(StateFailure) -> E,
    ) -> Result<Arc<StateTransactionHost>, E> {
        let Self {
            store,
            activation,
            scope,
            mut command,
            effects,
            time,
            read_payload,
        } = self;
        let mode = match scope.mode {
            latent_state::session::StateMode::Query => latent_executor::transaction::Mode::Query,
            latent_state::session::StateMode::Command => {
                latent_executor::transaction::Mode::Command
            }
        };
        let query = mode == latent_executor::transaction::Mode::Query;
        let memory = if let Ok(memory) = budget.reserve_host_memory(retained_bytes) {
            Arc::new(memory)
        } else {
            retire_unstarted(command.take());
            return Err(failure(StateFailure::ReadBudgetExhausted));
        };
        let retained_memory = Arc::clone(&memory);
        let keeper: Arc<dyn std::any::Any + Send + Sync> = Arc::new((memory.clone(), retention));
        let reserved = if query {
            store.reserve_operation_retaining(Arc::clone(&keeper))
        } else {
            store.reserve_operation()
        };
        let mut operation = match reserved {
            Ok(operation) => Some(operation),
            Err(error) => {
                retire_unstarted(command.take());
                return Err(failure(protected_error(error)));
            }
        };
        // Attach the same query operation before opening. The fixed view worker
        // releases its copy only after actual native destruction.
        let query_operation = if query {
            Some(Arc::new(QueryOperation(Mutex::new(operation.take()))))
        } else {
            None
        };
        let physical_memory: Arc<dyn std::any::Any + Send + Sync> =
            Arc::new((keeper, query_operation.clone()));
        let job_bytes = retained_bytes.saturating_add(opening_scratch);
        let job = store.initialize_view_retaining(physical_memory, job_bytes, move |view| {
            initialize(view, memory)
        });
        let (opening, witness) = match job {
            Ok(opening) => opening,
            Err(error) => {
                if let Some(operation) = operation.take() {
                    operation.retire().await;
                }
                retire_unstarted(command.take());
                return Err(failure(protected_error(error)));
            }
        };
        let result = match opening.await {
            Ok(result) => result.map_err(protected_error),
            Err(_) => Err(StateFailure::Unavailable),
        };
        let (authorization, owned) = match result {
            Ok((view, Ok(Ok((auth, payload))))) => (auth, OwnedSession { view, payload }),
            Ok((view, Ok(Err(error)))) => {
                QueryOperation::retire_view(query_operation.as_deref(), view).await;
                if let Some(operation) = operation.take() {
                    operation.retire().await;
                }
                retire_unstarted(command.take());
                return Err(error);
            }
            Ok((view, Err(error))) => {
                QueryOperation::retire_view(query_operation.as_deref(), view).await;
                if let Some(operation) = operation.take() {
                    operation.retire().await;
                }
                retire_unstarted(command.take());
                return Err(failure(protected_error(error)));
            }
            Err(error) => {
                if let Some(operation) = operation.take() {
                    operation.retire().await;
                }
                // A rejected/detached job may already own native retirement.
                // Its actual issued witness, never the waiter's failure, is
                // the only permission to retire this physical attempt guard.
                if witness.has_retired() {
                    retire_unstarted(command.take());
                }
                return Err(failure(error));
            }
        };
        let view_token = owned.payload.view_token.clone();
        let (context, info, work, staging_identity) =
            command.map_or((None, None, None, None), |mut command| {
                command.info.view = latent_executor::transaction::ViewIdentity {
                    namespace: scope.namespace.0.clone(),
                    incarnation: scope.incarnation.to_string(),
                    version: view_token.clone(),
                    state_schema: scope.state_schema.clone(),
                };
                (
                    Some(command.context),
                    Some(command.info),
                    Some(command.work),
                    Some(command.staging_identity),
                )
            });
        Ok(Arc::new(StateTransactionHost {
            activation,
            mode,
            scope,
            view_token,
            authorization,
            #[cfg(target_os = "linux")]
            local_payloads: read_payload
                .as_ref()
                .map(|_| Arc::new(Mutex::new(Default::default()))),
            read_payload,
            store,
            session: Mutex::new(Some(owned)),
            witness,
            physical: Mutex::new(Some(Physical {
                operation,
                query_operation,
                work,
            })),
            acquired: AtomicU8::new(0),
            released: AtomicBool::new(false),
            guest_closed: AtomicBool::new(false),
            technical_fault: AtomicBool::new(false),
            result_unavailable_after_return: AtomicBool::new(false),
            deferred_guest_cleanup: Mutex::new(None),
            context,
            command: info,
            staging_identity,
            staging_observer: Mutex::new(None),
            effects,
            time,
            retained_bytes,
            memory: retained_memory,
        }))
    }
}

fn retire_unstarted(command: Option<CommandHostSelection>) {
    if let Some(command) = command {
        command.work.retire();
    }
}
pub(super) fn charge(
    budget: &latent_core::ActivationBudget,
    before: (usize, usize),
    after: (usize, usize),
) -> Result<(), StateFailure> {
    let mut charges = Vec::with_capacity(2);
    if after.0 > before.0 {
        charges.push((BudgetDimension::StateReadBytes, (after.0 - before.0) as u64));
    }
    if after.1 > before.1 {
        charges.push((
            BudgetDimension::StateWriteBytes,
            (after.1 - before.1) as u64,
        ));
    }
    if charges.is_empty() {
        return Ok(());
    }
    budget
        .reserve_group(&charges)
        .and_then(latent_core::BudgetReservationGroup::commit)
        .map_err(|error| match error {
            latent_core::BudgetError::Exhausted {
                dimension: BudgetDimension::StateWriteBytes,
                ..
            } => StateFailure::WriteBudgetExhausted,
            latent_core::BudgetError::Exhausted {
                dimension: BudgetDimension::StateReadBytes,
                ..
            } => StateFailure::ReadBudgetExhausted,
            latent_core::BudgetError::DeadlineExceeded { .. } => StateFailure::Cancelled,
            _ => StateFailure::Unavailable,
        })
}
pub(super) fn protected_error(_: ProtectedStoreError) -> StateFailure {
    StateFailure::Unavailable
}
pub(super) fn state_error(error: StateError, write: bool) -> StateFailure {
    match error {
        StateError::Invalid => StateFailure::InvalidValue,
        StateError::InvalidCursor => StateFailure::InvalidCursor,
        StateError::Conflict => StateFailure::Conflict,
        StateError::PermissionDenied => StateFailure::PermissionDenied,
        StateError::Closed => StateFailure::HandleClosed,
        StateError::Expired => StateFailure::Cancelled,
        StateError::Limit => {
            if write {
                StateFailure::WriteBudgetExhausted
            } else {
                StateFailure::ReadBudgetExhausted
            }
        }
        StateError::UnsupportedFormat => StateFailure::UnsupportedVersion,
        StateError::Corrupt | StateError::Unavailable | StateError::RecoveryRequired => {
            StateFailure::Unavailable
        }
    }
}
