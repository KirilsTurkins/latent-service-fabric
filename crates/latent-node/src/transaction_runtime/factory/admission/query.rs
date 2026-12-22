//! Open the admission record and the session on the same fresh read view.
use super::{
    authorization, check_view, current_namespace, observation, open_error,
    NativeTransactionAdmission, OwnedPolicyDecision, Phase, PlatformError, Seal, StateScope,
    TransactionAdmissionResult, TransactionHost, TransactionSelection,
};
use crate::transaction_runtime::{initialization, io::HostOpening, StateAuthorization};
use latent_core::measurement::{Sample, Stage};
use latent_executor::transaction::StateFailure;
use std::sync::{Arc, OnceLock};

impl NativeTransactionAdmission {
    pub(super) async fn open_query(
        &self,
        selection: TransactionSelection,
        scope: StateScope,
        seal: Seal,
        initial: OwnedPolicyDecision,
    ) -> Result<Arc<dyn TransactionHost>, PlatformError> {
        let budget = seal.budget.clone();
        let (_, _, bytes) = initialization::reservation(&budget).map_err(open_error)?;
        let retention = Arc::clone(&seal.retention);
        // Keep the original authority alive until the physical view and
        // operation retire, including when a waiting caller disappears.
        let issued = Arc::new(OnceLock::<Arc<StateAuthorization>>::new());
        let keeper = Arc::clone(&issued);
        let sample = Sample::current();
        let activation = seal.activation.clone();
        let opening = HostOpening {
            store: Arc::clone(&self.owners.store),
            activation: activation.clone(),
            scope: scope.clone(),
            command: None,
            effects: None,
            time: Arc::clone(&self.owners.time),
            read_payload: self.owners.state_payload_verifier.clone(),
        };
        let open = opening.initialize(
            &budget,
            bytes,
            // Charge the same namespace scratch as the independent read job.
            super::NAMESPACE_SCRATCH,
            (retention, Arc::clone(&issued)),
            move |view, memory| {
                let read = sample.span(Stage::TxNamespace);
                let namespace = match observation::platform(
                    Phase::NamespaceRead,
                    current_namespace(view, &scope.tenant, &scope.namespace)?,
                ) {
                    Ok(namespace) => namespace,
                    Err(error) => return Ok(Err(error)),
                };
                drop(read);
                let checked = check_view(
                    &selection,
                    &namespace,
                    &seal.installation.declaration.state_schema,
                );
                if let Err(error) = checked {
                    return Ok(Err(error));
                }
                let auth = match observation::platform(
                    Phase::InitialSeal,
                    seal.issue(initial, namespace, None),
                ) {
                    Ok(auth) => auth,
                    Err(error) => return Ok(Err(error)),
                };
                if keeper.set(Arc::clone(&auth)).is_err() {
                    return Ok(Err(authorization::denied()));
                }
                let configuration = initialization::configuration(
                    &auth,
                    &activation,
                    &scope,
                    None,
                    &selection.expected_versions,
                );
                let (mode, limits, retained) = match configuration {
                    Ok(values) => values,
                    Err(error) => return Ok(Err(open_error(error))),
                };
                if retained != bytes {
                    return Ok(Err(open_error(StateFailure::ReadBudgetExhausted)));
                }
                initialization::initialize(
                    view,
                    scope,
                    limits,
                    mode,
                    &initialization::ViewPreconditions {
                        records: &selection.expected_versions,
                        minimum: selection.minimum_view_version.as_deref(),
                    },
                    &auth,
                    memory,
                )
                .map(|result| result.map(|payload| (auth, payload)).map_err(open_error))
            },
            open_error,
        );
        let _opening = sample.span(Stage::TxHostOpen);
        let result = open.await;
        if let Some(auth) = issued.get() {
            self.retain_response_authority(Arc::clone(auth), true)?;
        }
        let host = observation::platform(Phase::HostOpen, result)?;
        *self.state.lock().map_err(|_| authorization::denied())? =
            super::State::Ready(Some(TransactionAdmissionResult::Query {
                host: Arc::clone(&host),
            }));
        Ok(host)
    }
}
