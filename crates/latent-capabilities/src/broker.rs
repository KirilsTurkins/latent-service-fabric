//! Sealed activation authority. Numeric guest handles are lookup data.
//!
//! Lock order is broker -> installed provider -> session -> policy -> catalog ->
//! publisher authority -> original budget ledger. Authority admission uses
//! try-locks. The final fence only commits the already-reserved ledger group and
//! marks work started; no ledger callback acquires an authority fence. No provider
//! I/O or await holds a fence.

use latent_artifacts::LifecycleAuthorityHandle;
use latent_core::{ActivationClock, PlatformError, PlatformErrorCode};
use latent_policy::capability::PolicyStore;
use std::sync::{Arc, Mutex, RwLock, Weak};

mod audit;
mod clock;
pub mod scalar_configuration;
pub use clock::{HostClock, HostTaskTransition};
mod currentness;
pub use currentness::is_authority_bookkeeping_busy;
pub mod blob;
pub mod diagnostics;
mod native_stacks;
pub use native_stacks::NativeStackMetrics;
pub mod events;
pub mod secrets;
pub use audit::{reconcile_capability_audit, CapabilityAuditDurability, CapabilityRequestDigest};
pub mod http;
mod invocation;
pub mod io;
mod limits;
mod local_service;
pub mod network;
mod ownership;
mod plan;
pub mod pools;
mod provider;
mod runtime;
mod session;
mod stream_budget;
pub mod streaming_http;
pub use stream_budget::CapabilityStreamBudget;
mod waiting;
mod work;

pub use invocation::{
    InvocationBindingTarget, LOCAL_SERVICE_INVOCATION_PROFILE, SERVICE_INVOCATION_CAPABILITY,
};
pub use latent_audit::AuditProviderOutcome;
pub use limits::{CapabilityBrokerLimits, CapabilityBrokerSnapshot};
pub use local_service::{
    LocalServiceCompletion, LocalServiceInvocation, LocalServiceInvoker, LocalServiceRequest,
};
pub use plan::{
    CapabilityBindingSpec, CapabilityPlanSource, CapabilityRouteFence, CompiledCapabilityPlan,
};
pub use provider::{
    ProviderBudgetRequirement, ProviderConfiguration, ProviderReference, ProviderRegistration,
};
pub use runtime::ActivationCapabilityRuntime;
pub use session::{
    CapabilitySession, CapabilitySessionObserver, GuestCapabilityHandle, RetiredCapabilitySession,
    SessionResourceTableReservation,
};
pub use work::{
    CapabilityCallCost, CapabilityDispatch, OwnedCapabilityResponse, ProviderCall,
    RetainedBlobPolicy, RetainedBlobRead,
};

use ownership::{Charge, Counters, Kind};

/// One configured node owner. It owns neither an executor nor a provider pool.
pub struct ActivationCapabilityBroker {
    inner: Arc<Inner>,
}
struct Inner {
    audit: Option<audit::Configuration>,
    catalog: LifecycleAuthorityHandle,
    policies: Arc<PolicyStore>,
    clock: Arc<dyn ActivationClock>,
    live: RwLock<bool>,
    limits: CapabilityBrokerLimits,
    counters: Counters,
    sessions: Mutex<Vec<session::RegistryEntry>>,
    tenant_session_refusals: std::sync::atomic::AtomicU64,
    store_reuse_reports: std::sync::atomic::AtomicU64,
    store_quarantine_reports: std::sync::atomic::AtomicU64,
    closed_runtime_refusals: [std::sync::atomic::AtomicU64; 7],
    closed_runtime_peak_sums: [std::sync::atomic::AtomicU64; 7],
    closed_runtime_lifecycle: Arc<[std::sync::atomic::AtomicU64; 5]>,
    retired_memory: Arc<latent_core::budget::RetiredMemoryMetrics>,
    tenant_ledgers: Option<Mutex<latent_core::budget::TenantLedgers>>,
    native_stacks: Option<NativeStackMetrics>,
    pool_diagnostics: std::sync::OnceLock<Weak<pools::Inner>>,
    stream_diagnostics: std::sync::OnceLock<Weak<dyn network::OutboundStreamInvoker>>,
    pool_registered: std::sync::atomic::AtomicBool,
    diagnostic_sink:
        std::sync::OnceLock<Arc<dyn latent_core::diagnostic::ActivationDiagnosticSink>>,
}
impl ActivationCapabilityBroker {
    pub fn new(
        catalog: LifecycleAuthorityHandle,
        policies: Arc<PolicyStore>,
        clock: Arc<dyn ActivationClock>,
        limits: CapabilityBrokerLimits,
    ) -> Result<Self, PlatformError> {
        limits.validate()?;
        if !policies.catalog_owner_matches(&catalog) {
            return Err(denied());
        }
        Ok(Self {
            inner: Arc::new(Inner {
                audit: None,
                catalog,
                policies,
                clock,
                live: RwLock::new(true),
                limits,
                counters: Counters::new(limits),
                tenant_session_refusals: std::sync::atomic::AtomicU64::new(0),
                store_reuse_reports: std::sync::atomic::AtomicU64::new(0),
                store_quarantine_reports: std::sync::atomic::AtomicU64::new(0),
                closed_runtime_refusals: Default::default(),
                closed_runtime_peak_sums: Default::default(),
                closed_runtime_lifecycle: Arc::default(),
                retired_memory: Arc::default(),
                tenant_ledgers: limits.maximum_sessions_per_tenant.map(|_| {
                    Mutex::new(latent_core::budget::TenantLedgers::new(
                        limits.maximum_sessions,
                    ))
                }),
                native_stacks: limits
                    .maximum_sessions_per_tenant
                    .map(|_| NativeStackMetrics::default()),
                pool_registered: std::sync::atomic::AtomicBool::new(false),
                sessions: Mutex::new(
                    std::iter::repeat_with(session::RegistryEntry::default)
                        .take(limits.maximum_sessions)
                        .collect(),
                ),
                pool_diagnostics: std::sync::OnceLock::new(),
                stream_diagnostics: std::sync::OnceLock::new(),
                diagnostic_sink: std::sync::OnceLock::new(),
            }),
        })
    }
    #[must_use]
    pub fn catalog_owner_matches(&self, catalog: &LifecycleAuthorityHandle) -> bool {
        self.inner.catalog.same_owner(catalog)
    }
    /// Configure the single existing node journal before transports start.
    pub fn install_diagnostic_sink(
        &self,
        sink: Arc<dyn latent_core::diagnostic::ActivationDiagnosticSink>,
    ) -> Result<(), PlatformError> {
        self.inner.diagnostic_sink.set(sink).map_err(|_| denied())
    }
    #[must_use]
    pub fn clock_owner_matches(&self, clock: &Arc<dyn ActivationClock>) -> bool {
        Arc::ptr_eq(&self.inner.clock, clock)
    }
    #[must_use]
    pub fn policy_owner_matches(&self, policies: &Arc<PolicyStore>) -> bool {
        Arc::ptr_eq(&self.inner.policies, policies)
    }
    #[must_use]
    pub fn same_owner(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.inner, &other.inner)
    }
    #[must_use]
    pub fn limits(&self) -> CapabilityBrokerLimits {
        self.inner.limits
    }
    #[must_use]
    pub fn snapshot(&self) -> CapabilityBrokerSnapshot {
        self.inner.counters.snapshot()
    }
    /// Stops new sessions/binds/calls. Existing work keeps its actual owners.
    pub fn retire(&self) {
        *self
            .inner
            .live
            .write()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = false;
    }
}
impl Drop for ActivationCapabilityBroker {
    fn drop(&mut self) {
        self.retire();
    }
}
fn error(code: PlatformErrorCode, message: &'static str) -> PlatformError {
    PlatformError {
        code,
        message: message.into(),
        retryable: false,
        details: Vec::new(),
    }
}
fn invalid() -> PlatformError {
    error(PlatformErrorCode::InvalidArgument, "capability-invalid")
}
fn denied() -> PlatformError {
    latent_core::diagnostic::ActivationDiagnostic::new(
        latent_core::diagnostic::DiagnosticStage::Binding,
        latent_core::diagnostic::DiagnosticReason::GrantDenied,
    )
    .attach(error(
        PlatformErrorCode::PermissionDenied,
        "capability-denied",
    ))
}
fn registration_busy() -> PlatformError {
    error(
        PlatformErrorCode::ResourceExhausted,
        "capability-registration-busy",
    )
}

/// Only the pre-reservation session registry read can yield this diagnostic.
/// It never denotes a quota refusal, a published session or an accepted call.
#[must_use]
pub fn is_registration_busy(failure: &PlatformError) -> bool {
    failure.code == PlatformErrorCode::ResourceExhausted
        && failure.message == "capability-registration-busy"
        && !failure.retryable
        && failure.details.is_empty()
}

fn busy() -> PlatformError {
    error(PlatformErrorCode::ResourceExhausted, "capability-busy")
}
fn capacity() -> PlatformError {
    error(PlatformErrorCode::ResourceExhausted, "capability-capacity")
}
fn stopped() -> PlatformError {
    error(PlatformErrorCode::Cancelled, "capability-session-stopped")
}
fn token(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 256
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.:/@".contains(&b))
}
fn checked_text(value: &str) -> Result<String, PlatformError> {
    if !token(value) {
        return Err(invalid());
    }
    Ok(value.to_owned())
}

pub mod metrics;
pub mod random;
#[cfg(all(test, target_os = "linux"))]
mod tests;
