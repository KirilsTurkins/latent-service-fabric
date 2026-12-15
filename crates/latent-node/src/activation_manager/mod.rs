//! One lifecycle owner from accepted identity through terminal publication.

mod admission_wait;
mod control;
mod inbound;
mod lifecycle;
mod local_service;
mod observation;
mod preparation;
mod probes;
mod run;
mod transaction;
mod transport_stop;

use std::future::Future;
use std::pin::Pin;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::task::{Context, Poll};
use std::time::Duration;

use latent_activation::{
    ActivationEnvelope, ActivationEvent, ActivationIdSource, ActivationManager, ActivationOutcome,
    ActivationRequest, ActivationRequestBuilder, ActivationRequestLimits, ActivationStatus,
    SystemActivationIdSource,
};
use latent_admission::LocalAdmissionController;
use latent_artifacts::ArtifactRepository;
use latent_core::{
    ActivationClock, ActivationId, BoxFuture, BudgetConsumption, CancelDisposition,
    IncomingDeadline, PlatformError, PlatformErrorCode, SystemActivationClock, TenantId,
};
use latent_executor::ExecutionBackend;
use latent_routing::{ActivationCatalogSource, ResolvedRevision};
use latent_scheduler::ActivationScheduler;
use latent_telemetry::{ActivationObserver, CanaryCapture};

use crate::activation_runner::failure_for_platform_error;
use crate::{
    ActivationCancellationRegistry, CancellationRegistrySnapshot, LocalActivationJournal,
    LocalActivationJournalConfig,
};
use control::{error, CatchPanic};
pub use inbound::InboundActivationReservation;
use lifecycle::Lifecycle;
pub use observation::ActivationObservationSnapshot;
use observation::{Counters, ObservationServices};
pub(crate) use transaction::OriginalCancellationMetadataFence;
pub use transaction::{
    TransactionActivationAdmission, TransactionAdmissionControl, TransactionCommitControl,
};
pub use transport_stop::ActivationTransportInterruption;
use transport_stop::TransportStop;

static NEXT_OBSERVATION_OWNER: AtomicU64 = AtomicU64::new(1);

#[derive(Debug, Clone)]
pub struct LocalActivationManagerConfig {
    pub requests: ActivationRequestLimits,
    pub journal: LocalActivationJournalConfig,
    pub maximum_cancellation_reason_bytes: usize,
    /// Bound cooperative backend/pool cleanup after cancellation or expiry.
    pub cleanup_grace: Duration,
}

impl Default for LocalActivationManagerConfig {
    fn default() -> Self {
        Self {
            requests: ActivationRequestLimits::default(),
            journal: LocalActivationJournalConfig::default(),
            maximum_cancellation_reason_bytes: 256,
            cleanup_grace: Duration::from_millis(100),
        }
    }
}

#[derive(Clone)]
pub struct LocalActivationDependencies {
    pub catalog: Arc<dyn ActivationCatalogSource>,
    pub admission: LocalAdmissionController,
    pub scheduler: Arc<dyn ActivationScheduler>,
    pub artifacts: Arc<dyn ArtifactRepository>,
    pub backend: Arc<dyn ExecutionBackend>,
}

#[derive(Clone)]
pub struct LocalActivationServices {
    pub clock: Arc<dyn ActivationClock>,
    pub ids: Arc<dyn ActivationIdSource>,
    pub observer: Option<Arc<dyn ActivationObserver>>,
    /// Optional bounded canary capture; independent of structured telemetry export.
    pub canary: Option<CanaryCapture>,
}

impl Default for LocalActivationServices {
    fn default() -> Self {
        Self {
            clock: Arc::new(SystemActivationClock),
            ids: Arc::new(SystemActivationIdSource::default()),
            observer: None,
            canary: None,
        }
    }
}

/// Complete response identity is separate from the outcome and retained status.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActivationReceipt {
    pub activation_id: ActivationId,
    pub resolved_revision: Option<ResolvedRevision>,
    pub outcome: ActivationOutcome,
}

/// No detached task is spawned. Dropping this handle, even before its first
/// poll, completes its accepted journal entry through the same lifecycle guard.
#[must_use = "await the activation, or drop it to abandon and reclaim its work"]
pub struct ActivationHandle {
    activation_id: ActivationId,
    completion: Pin<Box<dyn Future<Output = ActivationReceipt> + Send>>,
    transport_stop: Arc<TransportStop>,
}

impl ActivationHandle {
    #[must_use]
    pub fn activation_id(&self) -> &ActivationId {
        &self.activation_id
    }

    /// Whether this activation crossed the backend invocation boundary.
    /// A recovered transaction or a refusal before execution leaves it false.
    /// This does not imply successful guest execution or durable completion.
    #[must_use]
    pub fn backend_started(&self) -> bool {
        self.transport_stop.backend_started()
    }

    /// Consumes this exact lifecycle owner after its transport deadline expires.
    /// Inner execution is dropped before the existing lifecycle guard finalizes
    /// accounting and publishes the terminal state. An already accepted explicit
    /// cancellation or completed publication retains its existing winner.
    /// This never looks up an activation by a possibly reused caller ID.
    pub fn abort_due_to_deadline(self) {
        drop(self.interrupt_for_cleanup(ActivationTransportInterruption::DeadlineExceeded));
    }

    /// Marks this exact owner for a bounded, externally owned cleanup driver.
    /// The returned handle retains its original future, deadline and accounting;
    /// it must still be polled to obtain backend cleanup and cell disposition.
    /// A transport stop never installs an explicit cancellation winner.
    ///
    /// Call only for a trusted local transport interruption and outside ownership
    /// locks: marking may wake the task that last polled this handle. Repeated
    /// marks retain the first cause. Dropping the result remains fail-closed.
    #[must_use = "retain and drive this exact interrupted lifecycle through cleanup"]
    pub fn interrupt_for_cleanup(self, cause: ActivationTransportInterruption) -> Self {
        self.transport_stop.mark(cause);
        self
    }
}

impl Future for ActivationHandle {
    type Output = ActivationReceipt;
    fn poll(mut self: Pin<&mut Self>, context: &mut Context<'_>) -> Poll<Self::Output> {
        self.completion.as_mut().poll(context)
    }
}

fn handle(
    inner: Arc<Inner>,
    envelope: ActivationEnvelope,
    lifecycle: Lifecycle,
) -> ActivationHandle {
    let activation_id = envelope.activation_id.clone();
    let transport_stop = lifecycle.transport_stop.clone();
    let completion = Box::pin(async move {
        let mut lifecycle = lifecycle;
        let result = CatchPanic::new(async {
            let outcome = inner.drive(envelope, &mut lifecycle).await;
            let outcome = lifecycle.complete_transaction(outcome).await;
            inner
                .finish_deferred_transaction(&mut lifecycle, outcome)
                .await
        })
        .await;
        let outcome = match result {
            Ok(outcome) => outcome,
            Err(()) => failure_for_platform_error(
                error(
                    PlatformErrorCode::Internal,
                    "activation execution or cleanup panicked",
                ),
                BudgetConsumption::default(),
            ),
        };
        let resolved_revision = lifecycle.resolved.clone();
        let activation_id = lifecycle.activation_id().clone();
        let outcome = lifecycle.complete(outcome);
        ActivationReceipt {
            activation_id,
            resolved_revision,
            outcome,
        }
    });
    ActivationHandle {
        activation_id,
        completion,
        transport_stop,
    }
}

struct Inner {
    config: LocalActivationManagerConfig,
    dependencies: LocalActivationDependencies,
    clock: Arc<dyn ActivationClock>,
    ids: Arc<dyn ActivationIdSource>,
    requests: ActivationRequestBuilder,
    journal: LocalActivationJournal,
    cancellations: ActivationCancellationRegistry,
    observations: Option<ObservationServices>,
    observation_counters: Arc<Counters>,
}

#[derive(Clone)]
pub struct LocalActivationManager {
    inner: Arc<Inner>,
}

impl LocalActivationManager {
    pub fn new(
        config: LocalActivationManagerConfig,
        dependencies: LocalActivationDependencies,
    ) -> Result<Self, PlatformError> {
        Self::with_services(config, dependencies, LocalActivationServices::default())
    }

    pub fn with_services(
        config: LocalActivationManagerConfig,
        dependencies: LocalActivationDependencies,
        services: LocalActivationServices,
    ) -> Result<Self, PlatformError> {
        if config.cleanup_grace.is_zero() || config.cleanup_grace > Duration::from_secs(1) {
            return Err(error(
                PlatformErrorCode::InvalidArgument,
                "invalid activation cleanup grace",
            ));
        }
        let requests = ActivationRequestBuilder::with_profile(
            config.requests,
            services.ids.clone(),
            dependencies.admission.quotas().budget_profile(),
        )?;
        let journal = LocalActivationJournal::new(config.journal, Arc::clone(&services.clock))?;
        let cancellations =
            ActivationCancellationRegistry::new(config.maximum_cancellation_reason_bytes)?;
        let observation_counters = Arc::new(Counters::default());
        let observations = if services.observer.is_some() || services.canary.is_some() {
            let owner = NEXT_OBSERVATION_OWNER
                .fetch_update(Ordering::Relaxed, Ordering::Relaxed, |value| {
                    value.checked_add(1)
                })
                .map_err(|_| {
                    error(
                        PlatformErrorCode::ResourceExhausted,
                        "activation observation owner namespace exhausted",
                    )
                })?;
            Some(ObservationServices {
                observer: services.observer,
                canary: services.canary,
                counters: Arc::clone(&observation_counters),
                clock: Arc::clone(&services.clock),
                owner,
            })
        } else {
            None
        };
        Ok(Self {
            inner: Arc::new(Inner {
                config,
                dependencies,
                clock: services.clock,
                ids: services.ids,
                requests,
                journal,
                cancellations,
                observations,
                observation_counters,
            }),
        })
    }

    /// Authenticate before calling this method. Context and lineage fields never
    /// replace the principal/target tenant check performed by the request builder.
    pub fn start(&self, request: ActivationRequest) -> Result<ActivationHandle, PlatformError> {
        self.start_with_deadline(request, None)
    }

    /// Start with an already-intersected trusted transport deadline in this manager's
    /// injected clock domain. Identity reservation remains synchronous; the incoming
    /// constraint is never reconstructed from its diagnostic wall-clock projection.
    pub fn start_with_deadline(
        &self,
        request: ActivationRequest,
        deadline: Option<IncomingDeadline>,
    ) -> Result<ActivationHandle, PlatformError> {
        self.start_scoped(request, deadline, None)
    }

    /// Trusted transaction ingress supplies one owned admission, independently
    /// of guest metadata. It consumes the normal resolver, budget and scheduler.
    pub fn start_transaction_with_deadline(
        &self,
        request: ActivationRequest,
        deadline: Option<IncomingDeadline>,
        transaction: Arc<dyn TransactionActivationAdmission>,
    ) -> Result<ActivationHandle, PlatformError> {
        self.start_scoped(request, deadline, Some(transaction))
    }

    fn start_scoped(
        &self,
        request: ActivationRequest,
        deadline: Option<IncomingDeadline>,
        transaction: Option<Arc<dyn TransactionActivationAdmission>>,
    ) -> Result<ActivationHandle, PlatformError> {
        let envelope = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            self.inner.requests.build(request)
        }))
        .map_err(|_| {
            error(
                PlatformErrorCode::Internal,
                "activation request builder panicked",
            )
        })??;
        if envelope.parent_activation_id.is_some()
            || envelope.root_activation_id != envelope.activation_id
        {
            return Err(error(
                PlatformErrorCode::PermissionDenied,
                "activation lineage requires a trusted broker",
            ));
        }
        let activation_id = envelope.activation_id.clone();
        let (journal, cancellation) = self.inner.journal.begin_with(&envelope, || {
            self.inner.cancellations.register(activation_id.clone())
        })?;
        let transport_stop = Arc::new(TransportStop::default());
        let mut lifecycle = Lifecycle::new(
            journal,
            cancellation,
            Arc::clone(&self.inner.clock),
            Arc::clone(&transport_stop),
            deadline,
        );
        lifecycle.begin_observation(self.inner.observations.as_ref(), &envelope);
        lifecycle.transaction_admission = transaction;
        Ok(handle(self.inner.clone(), envelope, lifecycle))
    }

    pub fn status(
        &self,
        tenant: &TenantId,
        id: &ActivationId,
    ) -> Result<Option<ActivationStatus>, PlatformError> {
        self.validate_query_size(tenant, id)?;
        self.inner.journal.status(tenant, id)
    }

    pub fn events(
        &self,
        tenant: &TenantId,
        id: &ActivationId,
    ) -> Result<Vec<ActivationEvent>, PlatformError> {
        self.validate_query_size(tenant, id)?;
        self.inner.journal.events(tenant, id)
    }

    /// Authorization and cancellation share the journal's identity lock, so
    /// eviction and ID reuse cannot redirect a tenant's cancellation request.
    pub fn cancel_for(
        &self,
        tenant: &TenantId,
        id: &ActivationId,
        reason: &str,
    ) -> Result<CancelDisposition, PlatformError> {
        self.validate_query_size(tenant, id)?;
        self.inner
            .journal
            .cancel_with(tenant, id, || self.inner.cancellations.cancel(id, reason))
    }

    /// Caller must freshly authorize this exact protected record for cancellation.
    /// Association and request remain linearized with original registration reuse.
    pub fn cancel_original_command(
        &self,
        tenant: &TenantId,
        command: &latent_commit::atomic::CommandRecord,
        store: &latent_state::protected_store::ProtectedStoreOwner,
        reason: &str,
    ) -> Result<crate::transaction_runtime::OriginalCommandCancelDisposition, PlatformError> {
        self.inner
            .journal
            .cancel_original_command(tenant, command, store, reason)
    }

    /// The actual installed management owner supplies its still-current purpose
    /// and prepaid reservation. Only the first original request may retain it.
    pub fn cancel_original_command_authorized(
        &self,
        tenant: &TenantId,
        command: &latent_commit::atomic::CommandRecord,
        store: &latent_state::protected_store::ProtectedStoreOwner,
        reason: &str,
        authority: Arc<dyn crate::transaction_runtime::CommandCancellationAuthority>,
        before: impl FnOnce() -> Result<(), PlatformError>,
    ) -> Result<crate::transaction_runtime::OriginalCommandCancelDisposition, PlatformError> {
        self.inner
            .journal
            .cancel_original_command_authorized(tenant, command, store, reason, authority, before)
    }

    fn validate_query_size(
        &self,
        tenant: &TenantId,
        id: &ActivationId,
    ) -> Result<(), PlatformError> {
        let maximum = self.inner.config.requests.maximum_identifier_bytes;
        if tenant.0.len() > maximum || id.0.len() > maximum {
            return Err(error(
                PlatformErrorCode::InvalidArgument,
                "activation query identifier exceeds its bound",
            ));
        }
        Ok(())
    }

    #[must_use]
    pub fn journal(&self) -> LocalActivationJournal {
        self.inner.journal.clone()
    }
    #[must_use]
    pub fn cancellation_snapshot(&self) -> CancellationRegistrySnapshot {
        self.inner.cancellations.snapshot()
    }

    #[must_use]
    pub fn observation_snapshot(&self) -> ActivationObservationSnapshot {
        self.inner.observation_counters.snapshot()
    }
}

impl ActivationManager for LocalActivationManager {
    fn invoke(&self, envelope: ActivationEnvelope) -> BoxFuture<'_, ActivationOutcome> {
        // A caller-provided revision is not a trusted catalog view.
        let started = self.start(ActivationRequest::from_envelope(envelope));
        Box::pin(async move {
            match started {
                Ok(handle) => handle.await.outcome,
                Err(error) => failure_for_platform_error(error, BudgetConsumption::default()),
            }
        })
    }

    fn cancel<'a>(
        &'a self,
        _id: &'a ActivationId,
        _reason: &'a str,
    ) -> BoxFuture<'a, Result<CancelDisposition, PlatformError>> {
        // This old port carries no authenticated tenant. Product adapters must
        // use cancel_for rather than turning knowledge of an ID into authority.
        Box::pin(async {
            Err(error(
                PlatformErrorCode::PermissionDenied,
                "activation cancellation requires tenant scope",
            ))
        })
    }
}
