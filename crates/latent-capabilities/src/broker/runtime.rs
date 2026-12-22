use super::{
    denied, ActivationCapabilityBroker, CapabilityPlanSource, CapabilitySession, PlatformError,
};
use latent_artifacts::{LifecycleAuthorityHandle, ReleaseUseEligibility};
use latent_executor::{ExecutionCancellation, ExecutionRequest, PreparedComponent};
use std::borrow::Borrow;
use std::sync::{Arc, OnceLock, RwLock};

/// One configured authority plus a trusted immutable-plan source. The full
/// control-plane source is implemented by #207; no second route journal exists.
pub struct ActivationCapabilityRuntime {
    broker: Arc<ActivationCapabilityBroker>,
    plans: RwLock<Option<Arc<dyn CapabilityPlanSource>>>,
    local_services: OnceLock<Arc<dyn super::LocalServiceInvoker>>,
    streaming_http: OnceLock<Arc<dyn super::streaming_http::StreamingHttpInvoker>>,
    phase_http: OnceLock<Arc<dyn super::streaming_http::StreamingHttpInvoker>>,
    outbound_streams: OnceLock<Arc<dyn super::network::OutboundStreamInvoker>>,
    http: OnceLock<Arc<dyn super::http::OutboundHttpInvoker>>,
    blobs: OnceLock<Arc<dyn super::blob::BlobInvoker>>,
    events: OnceLock<Arc<dyn super::events::EventPublisher>>,
    secrets: OnceLock<Arc<dyn super::secrets::SecretInvoker>>,
    random: OnceLock<Arc<super::random::RandomProvider>>,
    metrics: OnceLock<Arc<super::metrics::MetricProvider>>,
}
impl ActivationCapabilityRuntime {
    #[must_use]
    pub fn new(
        broker: Arc<ActivationCapabilityBroker>,
        plans: Arc<dyn CapabilityPlanSource>,
    ) -> Self {
        Self {
            broker,
            plans: RwLock::new(Some(plans)),
            local_services: OnceLock::new(),
            http: OnceLock::new(),
            streaming_http: OnceLock::new(),
            phase_http: OnceLock::new(),
            outbound_streams: OnceLock::new(),
            blobs: OnceLock::new(),
            events: OnceLock::new(),
            secrets: OnceLock::new(),
            random: OnceLock::new(),
            metrics: OnceLock::new(),
        }
    }
    #[must_use]
    pub fn broker(&self) -> &Arc<ActivationCapabilityBroker> {
        &self.broker
    }
    pub fn install_random(
        &self,
        provider: Arc<super::random::RandomProvider>,
    ) -> Result<(), PlatformError> {
        self.random.set(provider).map_err(|_| denied())
    }
    pub fn random(&self) -> Result<Arc<super::random::RandomProvider>, PlatformError> {
        self.random.get().cloned().ok_or_else(denied)
    }
    pub fn install_metrics(
        &self,
        provider: Arc<super::metrics::MetricProvider>,
    ) -> Result<(), PlatformError> {
        self.metrics.set(provider).map_err(|_| denied())
    }
    pub fn metrics(&self) -> Result<Arc<super::metrics::MetricProvider>, PlatformError> {
        self.metrics.get().cloned().ok_or_else(denied)
    }
    /// Configure one node-owned adapter during composition. Implementations
    /// must hold only a weak manager reference to avoid backend/runtime cycles.
    pub fn install_local_services(
        &self,
        invoker: Arc<dyn super::LocalServiceInvoker>,
    ) -> Result<(), PlatformError> {
        self.local_services.set(invoker).map_err(|_| denied())
    }
    pub fn local_services(&self) -> Result<Arc<dyn super::LocalServiceInvoker>, PlatformError> {
        self.local_services.get().cloned().ok_or_else(denied)
    }
    pub fn install_http(
        &self,
        invoker: Arc<dyn super::http::OutboundHttpInvoker>,
    ) -> Result<(), PlatformError> {
        self.http.set(invoker).map_err(|_| denied())
    }
    pub fn http(&self) -> Result<Arc<dyn super::http::OutboundHttpInvoker>, PlatformError> {
        self.http.get().cloned().ok_or_else(denied)
    }
    pub fn install_streaming_http(
        &self,
        invoker: Arc<dyn super::streaming_http::StreamingHttpInvoker>,
    ) -> Result<(), PlatformError> {
        self.streaming_http.set(invoker).map_err(|_| denied())
    }
    pub fn streaming_http(
        &self,
    ) -> Result<Arc<dyn super::streaming_http::StreamingHttpInvoker>, PlatformError> {
        self.streaming_http.get().cloned().ok_or_else(denied)
    }
    /// A new phase profile never replaces the existing v0.3 provider.
    pub fn install_phase_http(
        &self,
        invoker: Arc<dyn super::streaming_http::StreamingHttpInvoker>,
    ) -> Result<(), PlatformError> {
        self.phase_http.set(invoker).map_err(|_| denied())
    }
    pub fn phase_http(
        &self,
    ) -> Result<Arc<dyn super::streaming_http::StreamingHttpInvoker>, PlatformError> {
        self.phase_http.get().cloned().ok_or_else(denied)
    }
    pub fn install_outbound_streams(
        &self,
        invoker: Arc<dyn super::network::OutboundStreamInvoker>,
    ) -> Result<(), PlatformError> {
        // The single original broker observes the same installed owner weakly.
        // Reserving this once also prevents a second runtime from replacing
        // the diagnostic source after an earlier installation is retired.
        self.broker
            .inner
            .stream_diagnostics
            .set(Arc::downgrade(&invoker))
            .map_err(|_| denied())?;
        self.outbound_streams.set(invoker).map_err(|_| denied())
    }
    pub fn outbound_streams(
        &self,
    ) -> Result<Arc<dyn super::network::OutboundStreamInvoker>, PlatformError> {
        self.outbound_streams.get().cloned().ok_or_else(denied)
    }
    pub fn check_catalog(&self, owner: &LifecycleAuthorityHandle) -> Result<(), PlatformError> {
        if !self.broker.catalog_owner_matches(owner) {
            return Err(denied());
        }
        Ok(())
    }
    pub fn install_events(
        &self,
        publisher: Arc<dyn super::events::EventPublisher>,
    ) -> Result<(), PlatformError> {
        self.events.set(publisher).map_err(|_| denied())
    }
    pub fn events(&self) -> Result<Arc<dyn super::events::EventPublisher>, PlatformError> {
        self.events.get().cloned().ok_or_else(denied)
    }
    pub fn install_secrets(
        &self,
        invoker: Arc<dyn super::secrets::SecretInvoker>,
    ) -> Result<(), PlatformError> {
        self.secrets.set(invoker).map_err(|_| denied())
    }
    pub fn secrets(&self) -> Result<Arc<dyn super::secrets::SecretInvoker>, PlatformError> {
        self.secrets.get().cloned().ok_or_else(denied)
    }
    pub fn install_blobs(
        &self,
        invoker: Arc<dyn super::blob::BlobInvoker>,
    ) -> Result<(), PlatformError> {
        self.blobs.set(invoker).map_err(|_| denied())
    }
    pub fn blobs(&self) -> Result<Arc<dyn super::blob::BlobInvoker>, PlatformError> {
        self.blobs.get().cloned().ok_or_else(denied)
    }
    pub fn check_policy_owner(
        &self,
        policies: &Arc<latent_policy::capability::PolicyStore>,
    ) -> Result<(), PlatformError> {
        if !self.broker.policy_owner_matches(policies) {
            return Err(denied());
        }
        Ok(())
    }
    pub fn check_clock(
        &self,
        clock: &Arc<dyn latent_core::ActivationClock>,
    ) -> Result<(), PlatformError> {
        if !self.broker.clock_owner_matches(clock) {
            return Err(denied());
        }
        Ok(())
    }
    pub fn open_session(
        &self,
        request: &ExecutionRequest<impl Borrow<PreparedComponent>>,
        cancellation: &dyn ExecutionCancellation,
        publication: &ReleaseUseEligibility,
        deadline: &latent_core::EffectiveDeadline,
    ) -> Result<CapabilitySession, PlatformError> {
        let revision = request
            .activation
            .resolved_revision
            .as_ref()
            .ok_or_else(denied)?;
        let source = self
            .plans
            .try_read()
            .map_err(|_| super::busy())?
            .as_ref()
            .cloned()
            .ok_or_else(denied)?;
        let plan = source.plan(revision)?;
        self.broker.open_session(
            plan,
            request,
            &RuntimeCancellation {
                owner: cancellation,
                deadline,
            },
            publication,
        )
    }
    pub fn retire(&self) {
        self.broker.retire();
        // Drop all dormant plan/snapshot ownership outside the source lock.
        let plans = self
            .plans
            .write()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .take();
        drop(plans);
    }
}
impl Drop for ActivationCapabilityRuntime {
    fn drop(&mut self) {
        self.retire();
    }
}

// Borrowed original execution owner; this only narrows its effective deadline.
struct RuntimeCancellation<'a> {
    owner: &'a dyn ExecutionCancellation,
    deadline: &'a latent_core::EffectiveDeadline,
}
impl ExecutionCancellation for RuntimeCancellation<'_> {
    fn activation_id(&self) -> &latent_core::ActivationId {
        self.owner.activation_id()
    }
    fn is_cancelled(&self) -> bool {
        self.owner.is_cancelled()
    }
    fn reason(&self) -> Option<String> {
        self.owner.reason()
    }
    fn budget_accounting(&self) -> Option<&latent_core::ActivationBudget> {
        self.owner.budget_accounting()
    }
    fn probe(&self) -> Option<Arc<dyn latent_executor::ExecutionCancellationProbe>> {
        self.owner.probe()
    }
    fn effective_deadline(&self) -> Option<&latent_core::EffectiveDeadline> {
        Some(self.deadline)
    }
    fn transaction_host(&self) -> Option<Arc<dyn latent_executor::transaction::TransactionHost>> {
        self.owner.transaction_host()
    }
}
