#![allow(
    clippy::similar_names,
    reason = "caller and callee name the two component roles"
)]
use super::{component, packages};
use latent_activation::{ActivationIdSource, ActivationRequest};
use latent_admission::{
    LocalAdmissionController, LocalQuotaProvider, NodeLoadSnapshot, NodeLoadSource,
};
use latent_artifacts::{ArtifactRepository, DirectoryArtifactRepository, PackageAdmissionUpload};
use latent_capabilities::broker::*;
use latent_control_store::{
    bindings::{BindingDefinition, ConfiguredBindingProvider},
    DeploymentStore, DirectoryDeploymentRepository,
};
use latent_core::{
    ActivationClock, ActivationId, BudgetProfile, ContractId, DeploymentId, FunctionId,
    PlatformError, PolicyId, PrincipalKind, PublicationId, ServiceId, SystemActivationClock,
    TenantId,
};
use latent_manifest::{
    BindingMode, CapabilityGrantSpec, DeploymentManifest, JsonManifestCodec, ManifestCodec,
};
use latent_node::{LocalActivationDependencies, LocalActivationManager, LocalActivationServices};
use latent_policy::capability::{MutationRequest, PolicyStore, RecordKind};
use latent_scheduler::{CellClass, LocalScheduler, LocalSchedulerConfig};
use latent_wasmtime::{
    WasmtimeBackend, WasmtimeComponentEngineFactory, WasmtimeConfig, WasmtimeHostServices,
};
use serde_json::json;
use std::{
    collections::BTreeMap,
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};
#[path = "../../../latent-node/tests/activation_lifecycle/model.rs"]
#[allow(dead_code)]
mod admission_fixture;
#[path = "../../../latent-control-store/tests/admission/support.rs"]
mod authority;
#[path = "diagnostics.rs"]
mod diagnostics;
#[path = "../guest_sdk/runtime.rs"]
mod guest_runtime;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[path = "outbound/owners.rs"]
pub mod streams;
#[path = "zero_clock.rs"]
pub(crate) mod zero_clock;

pub struct Observations {
    pub starts: Mutex<Vec<latent_telemetry::ActivationObservationContext>>,
    pub terminals: Mutex<
        Vec<(
            latent_telemetry::ActivationObservationContext,
            latent_telemetry::ActivationTerminalObservation,
        )>,
    >,
    pub child_running: tokio::sync::Notify,
    pub child_failures: Arc<diagnostics::Recorder>,
}
impl latent_telemetry::ActivationObserver for Observations {
    fn on_observation(
        &self,
        context: &latent_telemetry::ActivationObservationContext,
        event: &latent_telemetry::ActivationObservation,
    ) {
        use latent_telemetry::ActivationObservationKind;
        match &event.kind {
            ActivationObservationKind::Received => {
                let mut starts = self.starts.lock().unwrap();
                assert!(starts.len() < 32);
                starts.push(context.clone());
            }
            ActivationObservationKind::Phase {
                phase: latent_core::ActivationPhase::Running,
                ..
            } if context.parent_activation_id.is_some() => self.child_running.notify_one(),
            ActivationObservationKind::Terminal(terminal) => {
                let mut terminals = self.terminals.lock().unwrap();
                assert!(terminals.len() < 32);
                terminals.push((context.clone(), terminal.clone()));
            }
            _ => (),
        }
    }
}
struct Ids(AtomicU64);
impl ActivationIdSource for Ids {
    fn next_id(&self) -> Result<ActivationId, PlatformError> {
        Ok(ActivationId(format!(
            "child-{}",
            self.0.fetch_add(1, Ordering::Relaxed) + 1
        )))
    }
}

/// Observe the real executor-owned timing registration; no artificial sleep or
/// synthetic provider blocks the guest. Dropping a pending wait removes it.
pub struct ObservedReadWait {
    pub active: AtomicU64,
    pub entered: tokio::sync::Notify,
    zero_clock: Option<Arc<zero_clock::ZeroClock>>,
    // Opt in to one late native completion. The slot holds the actual prepaid
    // Tokio sleep, without a Store, guest callback or activation authority.
    late: std::sync::OnceLock<Mutex<DelayedTimer>>,
}
enum DelayedTimer {
    Armed,
    Pending(latent_executor::OwnedPreparationWait<'static>),
    Taken,
}
impl ObservedReadWait {
    pub fn hold_next_timer(&self) {
        assert!(self.late.set(Mutex::new(DelayedTimer::Armed)).is_ok());
    }

    pub fn take_timer(&self) -> latent_executor::OwnedPreparationWait<'static> {
        let mut slot = self.late.get().unwrap().lock().unwrap();
        let DelayedTimer::Pending(wait) = std::mem::replace(&mut *slot, DelayedTimer::Taken) else {
            panic!("expected an original pending native sleep");
        };
        wait
    }

    pub fn system() -> Self {
        Self {
            active: AtomicU64::new(0),
            entered: tokio::sync::Notify::new(),
            zero_clock: None,
            late: std::sync::OnceLock::new(),
        }
    }

    pub fn controlled(clock: Arc<zero_clock::ZeroClock>) -> Self {
        Self {
            active: AtomicU64::new(0),
            entered: tokio::sync::Notify::new(),
            zero_clock: Some(clock),
            late: std::sync::OnceLock::new(),
        }
    }
}

impl latent_executor::PreparationReadWait for ObservedReadWait {
    fn now(&self) -> Instant {
        if let Some(clock) = &self.zero_clock {
            return clock.monotonic_now();
        }
        latent_executor::PreparationReadWait::now(&latent_node::CurrentnessReadTimer)
    }
    fn wait_until(&self, deadline: Instant) -> latent_core::BoxFuture<'_, ()> {
        if let Some(clock) = &self.zero_clock {
            return Box::pin(clock.wait(deadline, &self.active, &self.entered));
        }
        struct Active<'a>(&'a AtomicU64);
        impl Drop for Active<'_> {
            fn drop(&mut self) {
                self.0.fetch_sub(1, Ordering::AcqRel);
            }
        }
        Box::pin(async move {
            self.active.fetch_add(1, Ordering::AcqRel);
            let _active = Active(&self.active);
            self.entered.notify_one();
            latent_executor::PreparationReadWait::wait_until(
                &latent_node::CurrentnessReadTimer,
                deadline,
            )
            .await;
        })
    }

    fn wait_until_owned<'a>(
        &'a self,
        deadline: Instant,
        budget: &latent_core::ActivationBudget,
    ) -> Result<latent_executor::OwnedPreparationWait<'a>, PlatformError> {
        static TIMER: latent_node::CurrentnessReadTimer = latent_node::CurrentnessReadTimer;
        if let Some(clock) = &self.zero_clock {
            return latent_executor::OwnedPreparationWait::try_boxed(budget, || {
                clock.wait(deadline, &self.active, &self.entered)
            });
        }
        struct Active<'a>(&'a AtomicU64);
        impl Drop for Active<'_> {
            fn drop(&mut self) {
                self.0.fetch_sub(1, Ordering::AcqRel);
            }
        }
        // Retain both real allocations on the same original budget. If the
        // observation wrapper refuses, its still-unpolled inner sleep drops.
        let wait =
            latent_executor::PreparationReadWait::wait_until_owned(&TIMER, deadline, budget)?;
        if let Some(slot) = self.late.get() {
            if matches!(*slot.lock().unwrap(), DelayedTimer::Armed) {
                return latent_executor::OwnedPreparationWait::try_boxed(budget, || async move {
                    use std::future::Future;
                    *slot.lock().unwrap() = DelayedTimer::Pending(wait);
                    self.active.fetch_add(1, Ordering::AcqRel);
                    let _active = Active(&self.active);
                    self.entered.notify_one();
                    std::future::poll_fn(|cx| {
                        let mut held = slot.lock().unwrap();
                        let DelayedTimer::Pending(sleep) = &mut *held else {
                            panic!("native timer taken before the caller retired");
                        };
                        std::pin::Pin::new(sleep).poll(cx)
                    })
                    .await;
                });
            }
        }
        latent_executor::OwnedPreparationWait::try_boxed(budget, || async move {
            self.active.fetch_add(1, Ordering::AcqRel);
            let _active = Active(&self.active);
            self.entered.notify_one();
            wait.await;
        })
    }
}
pub struct RuntimeIdentities {
    pub tenant: TenantId,
    pub caller: ServiceId,
    pub callee: ServiceId,
}

enum TwoTenantAdmission {
    RefuseAtOne,
    OrdinaryEight { single_stream: bool },
}

impl Default for RuntimeIdentities {
    fn default() -> Self {
        Self {
            tenant: TenantId("tenant-a".into()),
            caller: ServiceId("caller".into()),
            callee: ServiceId("callee".into()),
        }
    }
}

pub struct Fixture {
    identities: RuntimeIdentities,
    _guest_runtime: guest_runtime::Runtime,
    pub manager: LocalActivationManager,
    scheduler: Arc<LocalScheduler>,
    pub backend: Arc<WasmtimeBackend>,
    _factory: WasmtimeComponentEngineFactory,
    pub store: Arc<DirectoryDeploymentRepository>,
    pub catalog: Arc<DirectoryArtifactRepository>,
    pub quotas: LocalQuotaProvider,
    pub broker: Arc<ActivationCapabilityBroker>,
    pub maximum_calls_per_session: usize,
    pub policies: Arc<PolicyStore>,
    _provider: ProviderRegistration,
    pub target: DeploymentManifest,
    pub observations: Arc<Observations>,
    pub read_wait: Arc<ObservedReadWait>,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub streams: Option<Box<streams::Owners>>,
    _root: tempfile::TempDir,
}
impl Fixture {
    /// Original immutable factory configuration, observed without changing admission.
    pub fn engine_profile(&self) -> &latent_wasmtime::WasmtimeEngineProfile {
        self._factory.profile()
    }

    pub async fn new(cells: u32, foreign: bool, permit_target: bool) -> Self {
        Self::with_audit(cells, foreign, permit_target, None).await
    }
    pub async fn with_audit(
        cells: u32,
        foreign: bool,
        permit_target: bool,
        audit: Option<latent_audit::AuditHandle>,
    ) -> Self {
        Self::with_packages(cells, foreign, permit_target, audit, None).await
    }
    pub async fn with_packages(
        cells: u32,
        foreign: bool,
        permit_target: bool,
        audit: Option<latent_audit::AuditHandle>,
        provided: Option<(
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        )>,
    ) -> Self {
        Self::with_packages_and_load(
            cells,
            foreign,
            permit_target,
            audit,
            provided,
            Arc::new(SyntheticFixtureLoad),
            None,
            None,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            None,
        )
        .await
    }
    pub async fn with_load_source(load: Arc<dyn NodeLoadSource>) -> Self {
        Self::with_packages_and_load(
            2,
            false,
            true,
            None,
            None,
            load,
            None,
            None,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            None,
        )
        .await
    }
    pub async fn with_activation_runtime(
        cells: u32,
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
    ) -> Self {
        Self::with_packages_and_load(
            cells,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            None,
            Some((limits, call_wall_millis, None)),
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            None,
        )
        .await
    }
    /// The zero-origin diagnostic alone supplies a finite test clock/wait.
    /// The real node, broker, signed component, timer and original budget remain.
    pub async fn with_zero_clock_activation_runtime(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
        clock: Arc<zero_clock::ZeroClock>,
    ) -> Self {
        Self::try_with_packages_and_load_controlled(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(ZeroClockFixtureLoad(Arc::clone(&clock))),
            None,
            Some((limits, call_wall_millis, None)),
            None,
            None,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            None,
            false,
            false,
            false,
            Some(clock),
        )
        .await
        .unwrap()
    }

    pub async fn with_named_activation_runtime(
        cells: u32,
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
        identities: RuntimeIdentities,
    ) -> Self {
        Self::with_packages_and_load(
            cells,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            Some(identities),
            Some((limits, call_wall_millis, None)),
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            None,
        )
        .await
    }
    /// Disposable original-component observation only. Each caller creates a
    /// fresh backend because the existing numeric observer can arm only once.
    #[cfg(all(
        feature = "development-test-host",
        target_os = "linux",
        target_arch = "x86_64"
    ))]
    pub async fn with_named_numeric_activation_runtime(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
        identities: RuntimeIdentities,
    ) -> Self {
        Self::try_with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            Some(identities),
            Some((limits, call_wall_millis, None)),
            None,
            None,
            None,
            true,
            false,
            false,
        )
        .await
        .unwrap()
    }

    /// Exact original .NET-v3 authority only; old numeric/general fixtures remain unchanged.
    #[cfg(all(
        feature = "development-test-host",
        target_os = "linux",
        target_arch = "x86_64"
    ))]
    pub async fn with_original_dotnet_v3_numeric_runtime(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
        identities: RuntimeIdentities,
    ) -> Self {
        assert_eq!(identities.tenant.0, "examples");
        assert_eq!(identities.caller.0, "my-greeting");
        assert_eq!(identities.caller, identities.callee);
        assert_eq!(
            packages::release(&provided.1).0,
            "sha256:9c20e7025c9a2672ee256d93fb51efd631b609064953a11dc2491a94639552af"
        );
        assert_eq!(provided.1.layout().digest(), provided.2.layout().digest());
        let mut value = Self::try_with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            Some(identities),
            Some((limits, call_wall_millis, None)),
            None,
            None,
            None,
            true,
            false,
            true,
        )
        .await
        .unwrap();
        assert_eq!(value.backend.resource_snapshot().stores_created, 0);
        value._guest_runtime.configure_original_dotnet_v3_authority(
            &value.policies,
            &value.identities.tenant.0,
            value
                .target
                .publication
                .as_ref()
                .expect("signed original publication"),
        );
        // Plans own sealed policy snapshots. Recompile the same definitions
        // against the updated original policies before any Store exists.
        let definitions = value.store.binding_definitions().unwrap();
        let mut providers = vec![ConfiguredBindingProvider {
            tenant: value.identities.tenant.clone(),
            service: value.identities.callee.clone(),
            reference: value._provider.reference(),
            local_deployment: Some(DeploymentId("callee".into())),
        }];
        providers.extend(value._guest_runtime.providers(&value.identities.tenant.0));
        assert_eq!(providers.len(), 5);
        let (generation, transaction) = value.store.binding_version().unwrap();
        let update = value
            .store
            .prepare_binding_update(
                generation,
                transaction,
                definitions.clone(),
                value.broker.clone(),
                providers,
                latent_control_store::bindings::BindingLimits::default(),
            )
            .await
            .unwrap();
        value.store.commit_binding_update(update).unwrap();
        let current_version = value.store.binding_version().unwrap();
        assert_ne!(current_version, (generation, transaction));
        assert_eq!(value.store.binding_inventory().0, current_version.0);
        assert_eq!(value.target.service.0, "my-greeting");
        let definition_fields = |values: Vec<BindingDefinition>| {
            values
                .into_iter()
                .map(|definition| {
                    (
                        JsonManifestCodec::default()
                            .encode_binding(&definition.manifest)
                            .unwrap(),
                        definition.provider_binding_id,
                        definition.allowed_modes,
                        definition.restriction_json,
                    )
                })
                .collect::<Vec<_>>()
        };
        assert_eq!(
            definition_fields(value.store.binding_definitions().unwrap()),
            definition_fields(definitions)
        );
        assert_eq!(value.backend.resource_snapshot().stores_created, 0);
        value
    }

    #[cfg(all(
        feature = "development-test-host",
        target_os = "linux",
        target_arch = "x86_64"
    ))]
    pub fn original_dotnet_v3_authority_snapshot(&self) -> serde_json::Value {
        assert_eq!(self.backend.resource_snapshot().stores_created, 0);
        self._guest_runtime
            .original_dotnet_v3_authority_snapshot(&self.policies, &self.identities.tenant.0)
    }

    /// Two authenticated tenants share the same node scheduler/backend/cell.
    /// Existing single-tenant fixtures keep the original construction path.
    pub async fn with_two_tenant_activation_runtime(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
    ) -> Self {
        Self::with_two_tenant_admission(
            provided,
            limits,
            call_wall_millis,
            TwoTenantAdmission::RefuseAtOne,
        )
        .await
    }
    pub async fn with_two_tenant_queued_runtime(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
    ) -> Self {
        Self::with_two_tenant_admission(
            provided,
            limits,
            call_wall_millis,
            TwoTenantAdmission::OrdinaryEight {
                single_stream: false,
            },
        )
        .await
    }
    async fn with_two_tenant_admission(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        call_wall_millis: u64,
        admission: TwoTenantAdmission,
    ) -> Self {
        Self::try_with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            Some(RuntimeIdentities {
                tenant: TenantId("tenant-b".into()),
                ..RuntimeIdentities::default()
            }),
            Some((limits, call_wall_millis, None)),
            Some(TenantId("tenant-a".into())),
            Some(admission),
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            None,
            false,
            false,
            false,
        )
        .await
        .unwrap()
    }
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub async fn with_owned_native_threads(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        grant_native: bool,
    ) -> Result<Self, PlatformError> {
        Self::try_with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            None,
            Some((limits, 5000, Some(grant_native))),
            None,
            None,
            None,
            false,
            false,
            false,
        )
        .await
    }
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub async fn with_outbound_streams(
        cells: u32,
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        configuration: latent_streams::StreamProviderConfig,
    ) -> Self {
        Self::with_packages_and_load(
            cells,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            None,
            None,
            Some(Box::new(configuration)),
        )
        .await
    }
    /// Two separately scoped signed callers share the existing node, backend,
    /// scheduler and development stream lifecycle; neither gets the other's
    /// publication or policy authority.
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub async fn with_two_tenant_outbound_streams(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        configuration: latent_streams::StreamProviderConfig,
        cells: u32,
    ) -> Self {
        let admission = match cells {
            1 => TwoTenantAdmission::RefuseAtOne,
            2 => TwoTenantAdmission::OrdinaryEight {
                single_stream: false,
            },
            // Three signed Stores contend for one running slot and one
            // queued slot without ever reaching the node admission cap.
            3 => TwoTenantAdmission::OrdinaryEight {
                single_stream: true,
            },
            _ => panic!("unsupported signed stream schedule"),
        };
        Self::try_with_packages_and_load(
            cells,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            Some(RuntimeIdentities {
                tenant: TenantId("tenant-b".into()),
                ..RuntimeIdentities::default()
            }),
            None,
            Some(TenantId("tenant-a".into())),
            Some(admission),
            Some(Box::new(configuration)),
            false,
            false,
            false,
        )
        .await
        .unwrap()
    }
    /// The same original node/broker owners, with both explicitly granted
    /// managed-runtime imports and the development-only stream provider.
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    #[allow(
        dead_code,
        reason = "the dedicated Go target selects this seam; other targets retain the same shared fixture"
    )]
    pub async fn with_runtime_outbound_streams(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        configuration: latent_streams::StreamProviderConfig,
    ) -> Self {
        Self::with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            None,
            Some((limits, 120_000, None)),
            Some(Box::new(configuration)),
        )
        .await
    }
    /// Explicit factory-time numeric capture for the signed borrow diagnostic only.
    #[cfg(all(
        feature = "development-test-host",
        target_os = "linux",
        target_arch = "x86_64"
    ))]
    pub async fn with_runtime_outbound_streams_and_numeric_trap_observation(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
        limits: latent_core::activation_runtime::RuntimeLimits,
        configuration: latent_streams::StreamProviderConfig,
    ) -> Self {
        Self::try_with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            None,
            Some((limits, 120_000, None)),
            None,
            None,
            Some(Box::new(configuration)),
            true,
            false,
            false,
        )
        .await
        .unwrap()
    }
    /// Closed Go v7 test programme: retain the actual v6 queue16 baseline and
    /// explicitly configure the shared numeric observer before factory creation.
    /// The normal package/deployment/request supply the effective1b fuel budget;
    /// the generic test factory/policy10b upper ceilings remain unchanged.
    #[cfg(all(
        feature = "development-test-host",
        target_os = "linux",
        target_arch = "x86_64"
    ))]
    pub async fn with_go_stack_ceiling_runtime(
        provided: (
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        ),
    ) -> Self {
        assert_eq!(std::env::var("LSF_GUEST_SDK_LANGUAGE").as_deref(), Ok("go"));
        Self::try_with_packages_and_load(
            1,
            false,
            true,
            None,
            Some(provided),
            Arc::new(SyntheticFixtureLoad),
            Some(RuntimeIdentities {
                tenant: TenantId("tests".into()),
                ..RuntimeIdentities::default()
            }),
            Some((
                latent_core::activation_runtime::RuntimeLimits {
                    tasks: 16,
                    executors: 2,
                    queued_work: 16,
                    waits: 4,
                    timers: 2,
                    results: 2,
                    native_owners: 2,
                },
                120_000,
                None,
            )),
            None,
            None,
            None,
            true,
            true,
            false,
        )
        .await
        .unwrap()
    }
    #[expect(
        clippy::too_many_arguments,
        reason = "one explicit real catalog, broker and node ownership composition for integration tests"
    )]
    async fn with_packages_and_load(
        cells: u32,
        foreign: bool,
        permit_target: bool,
        audit: Option<latent_audit::AuditHandle>,
        provided: Option<(
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        )>,
        load: Arc<dyn NodeLoadSource>,
        identities: Option<RuntimeIdentities>,
        activation_runtime: Option<(
            latent_core::activation_runtime::RuntimeLimits,
            u64,
            Option<bool>,
        )>,
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))] outbound_streams: Option<
            Box<latent_streams::StreamProviderConfig>,
        >,
    ) -> Self {
        Self::try_with_packages_and_load(
            cells,
            foreign,
            permit_target,
            audit,
            provided,
            load,
            identities,
            activation_runtime,
            None,
            None,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            outbound_streams,
            false,
            false,
            false,
        )
        .await
        .unwrap()
    }
    #[expect(
        clippy::too_many_arguments,
        reason = "preserve the existing fixture constructor and argument ownership"
    )]
    async fn try_with_packages_and_load(
        cells: u32,
        foreign: bool,
        permit_target: bool,
        audit: Option<latent_audit::AuditHandle>,
        provided: Option<(
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        )>,
        load: Arc<dyn NodeLoadSource>,
        identities: Option<RuntimeIdentities>,
        activation_runtime: Option<(
            latent_core::activation_runtime::RuntimeLimits,
            u64,
            Option<bool>,
        )>,
        additional_runtime_tenant: Option<TenantId>,
        two_tenant_admission: Option<TwoTenantAdmission>,
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))] outbound_streams: Option<
            Box<latent_streams::StreamProviderConfig>,
        >,
        numeric_capture: bool,
        go_stack_ceiling: bool,
        original_provider_configuration: bool,
    ) -> Result<Self, PlatformError> {
        Self::try_with_packages_and_load_controlled(
            cells,
            foreign,
            permit_target,
            audit,
            provided,
            load,
            identities,
            activation_runtime,
            additional_runtime_tenant,
            two_tenant_admission,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            outbound_streams,
            numeric_capture,
            go_stack_ceiling,
            original_provider_configuration,
            None,
        )
        .await
    }

    #[expect(
        clippy::too_many_lines,
        clippy::too_many_arguments,
        reason = "one explicit real catalog, broker and node ownership composition for integration tests"
    )]
    async fn try_with_packages_and_load_controlled(
        cells: u32,
        foreign: bool,
        permit_target: bool,
        audit: Option<latent_audit::AuditHandle>,
        provided: Option<(
            Arc<DirectoryArtifactRepository>,
            latent_packaging::PackageBundle,
            latent_packaging::PackageBundle,
        )>,
        load: Arc<dyn NodeLoadSource>,
        identities: Option<RuntimeIdentities>,
        activation_runtime: Option<(
            latent_core::activation_runtime::RuntimeLimits,
            u64,
            Option<bool>,
        )>,
        additional_runtime_tenant: Option<TenantId>,
        two_tenant_admission: Option<TwoTenantAdmission>,
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))] outbound_streams: Option<
            Box<latent_streams::StreamProviderConfig>,
        >,
        numeric_capture: bool,
        go_stack_ceiling: bool,
        original_provider_configuration: bool,
        zero_clock: Option<Arc<zero_clock::ZeroClock>>,
    ) -> Result<Self, PlatformError> {
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        let stream_enabled = outbound_streams.is_some();
        #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
        let stream_enabled = false;
        if go_stack_ceiling {
            assert!(
                provided.is_some()
                    && activation_runtime.is_some()
                    && additional_runtime_tenant.is_none()
                    && !stream_enabled
            );
        }
        let root = tempfile::tempdir().unwrap();
        let identities = identities.unwrap_or_default();
        assert_eq!(
            additional_runtime_tenant.is_some(),
            two_tenant_admission.is_some()
        );
        if let Some(other) = &additional_runtime_tenant {
            assert!(activation_runtime.is_some() || stream_enabled);
            assert_eq!(identities.tenant.0, "tenant-b");
            assert_eq!(other.0, "tenant-a");
        }
        let tenant = identities.tenant.0.as_str();
        let caller_service = identities.caller.0.as_str();
        let callee_service = identities.callee.0.as_str();
        let caller_principal = latent_core::InvocationPrincipal::local_service_subject(
            &identities.tenant,
            &identities.caller,
        );
        let target_tenant = if foreign { "tenant-b" } else { tenant };
        let (catalog, caller, callee) = if let Some(provided) = provided {
            provided
        } else {
            let caller = packages::caller(foreign.then_some(target_tenant));
            let callee = packages::callee(42);
            let authority = authority::Authority::new_many(vec![
                packages::artifact(&caller),
                packages::artifact(&callee),
            ]);
            let catalog = Arc::new(
                DirectoryArtifactRepository::open_enforced(
                    root.path().join("artifacts"),
                    latent_artifacts::DirectoryArtifactRepositoryConfig::default(),
                    latent_artifacts::AdmissionStorageLimits::default(),
                    authority,
                )
                .unwrap(),
            );
            for (tenant, bundle) in [(tenant, &caller), (target_tenant, &callee)] {
                catalog
                    .admit_package(
                        &TenantId(tenant.into()),
                        PackageAdmissionUpload {
                            manifest: bundle.manifest_bytes().to_vec(),
                            configuration: bundle.config_bytes().to_vec(),
                            layers: bundle
                                .layers()
                                .iter()
                                .map(|blob| (blob.path().into(), blob.bytes().to_vec()))
                                .collect(),
                            signatures: vec![],
                            provenance: vec![],
                            sboms: vec![],
                        },
                        &mut |_| Ok(()),
                    )
                    .await
                    .unwrap();
            }
            (catalog, caller, callee)
        };
        let owned_native_threads =
            activation_runtime.is_some_and(|(_, _, native)| native.is_some());
        let mut config = WasmtimeConfig {
            activation_runtime: activation_runtime.map(|(limits, _, _)| limits),
            owned_native_stacks: owned_native_threads,
            owned_native_threads,
            java_guest: guest_runtime::java(),
            fuel_async_yield_interval: guest_runtime::java().then_some(10_000),
            maximum_memory_bytes: packages::budget().memory_bytes,
            maximum_fuel: packages::budget().cpu_fuel,
            prepared_cache_maximum_entries: 4,
            epoch_tick_interval_millis: 1,
            ..Default::default()
        };
        #[cfg(feature = "development-test-host")]
        {
            config.development_numeric_trap_observation = numeric_capture;
        }
        #[cfg(not(feature = "development-test-host"))]
        assert!(
            !numeric_capture && !go_stack_ceiling,
            "numeric observation requires the test-host feature"
        );
        if owned_native_threads {
            // Same finite 4 MiB activation grant; this WAT mechanism needs no
            // language stack. Keep explicit native stacks below that ceiling.
            config.maximum_wasm_stack_bytes = 64 * 1024;
            config.async_stack_bytes = 256 * 1024;
        }
        let runtime_clocks = activation_runtime.is_some()
            && caller
                .surface()
                .unwrap()
                .imports()
                .iter()
                .any(|import| import.as_ref() == "latent:clock/monotonic@0.1.0");
        let runtime_random = activation_runtime.is_some()
            && caller
                .surface()
                .unwrap()
                .imports()
                .iter()
                .any(|import| import.as_ref() == "latent:random/random@0.1.0");
        let store = Arc::new(
            DirectoryDeploymentRepository::open_with_catalog(
                root.path().join("routes"),
                catalog.clone(),
                latent_control_store::DirectoryDeploymentRepositoryConfig::default(),
                catalog.lifecycle_authority(),
                Arc::new(config.detected_runtime_profile().unwrap()),
            )
            .await
            .unwrap(),
        );
        // The two-tenant fixture has two scoped publications of identical
        // executable bytes. Select the authenticated association explicitly.
        let selected_publication = |bundle: &latent_packaging::PackageBundle| {
            additional_runtime_tenant.as_ref().map(|_| {
                latent_artifacts::PublicationRef::package(
                    latent_artifacts::LifecycleScope::Tenant(identities.tenant.clone()),
                    bundle.layout().digest(),
                )
                .unwrap()
                .id
            })
        };
        let caller_selector = selected_publication(&caller);
        let callee_selector = selected_publication(&callee);
        let caller_publication = catalog
            .execution_eligibility_selected(&packages::release(&caller), caller_selector.as_ref())
            .unwrap()
            .unwrap()
            .publication()
            .clone();
        let callee_publication = catalog
            .execution_eligibility_selected(&packages::release(&callee), callee_selector.as_ref())
            .unwrap()
            .unwrap()
            .publication()
            .clone();
        let mut consumer = deployment("caller", tenant, &caller, &caller_publication);
        consumer.service = identities.caller.clone();
        consumer.resources = if additional_runtime_tenant.is_some() {
            catalog
                .fetch_publication(&latent_artifacts::PublicationRef {
                    scope: latent_artifacts::LifecycleScope::Tenant(identities.tenant.clone()),
                    id: caller_publication.clone(),
                })
                .unwrap()
        } else {
            catalog.fetch(&packages::release(&caller)).await.unwrap()
        }
        .manifest
        .execution
        .resource_budget_ceiling;
        consumer.grants = if activation_runtime.is_some() {
            let mut grants = vec![CapabilityGrantSpec::new(
                latent_core::CapabilityId(guest_runtime::ACTIVATION.into()),
                PolicyId("sdk-runtime-policy-0".into()),
            )];
            if activation_runtime.is_some_and(|(_, _, native)| native == Some(true)) {
                grants.push(CapabilityGrantSpec::new(
                    latent_core::CapabilityId(guest_runtime::NATIVE.into()),
                    PolicyId("sdk-runtime-policy-1".into()),
                ));
            }
            if runtime_clocks {
                for (index, capability) in
                    ["latent:clock/monotonic@0.1.0", "latent:clock/wall@0.1.0"]
                        .iter()
                        .enumerate()
                {
                    grants.push(CapabilityGrantSpec::new(
                        latent_core::CapabilityId((*capability).into()),
                        PolicyId(format!("sdk-runtime-policy-{}", index + 1)),
                    ));
                }
            }
            if runtime_random {
                grants.push(CapabilityGrantSpec::new(
                    latent_core::CapabilityId("latent:random/random@0.1.0".into()),
                    PolicyId("sdk-runtime-policy-3".into()),
                ));
            }
            if caller
                .surface()
                .unwrap()
                .imports()
                .iter()
                .any(|import| import.as_ref() == SERVICE_INVOCATION_CAPABILITY)
            {
                grants.push(CapabilityGrantSpec::new(
                    latent_core::CapabilityId(SERVICE_INVOCATION_CAPABILITY.into()),
                    PolicyId("local-calls".into()),
                ));
            }
            grants
        } else {
            let mut grants = vec![CapabilityGrantSpec::new(
                latent_core::CapabilityId(SERVICE_INVOCATION_CAPABILITY.into()),
                PolicyId("local-calls".into()),
            )];
            grants.extend(guest_runtime::grants());
            grants
        };
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        if stream_enabled {
            if activation_runtime.is_some() {
                consumer.grants.extend(streams::grants());
            } else {
                consumer.grants = streams::grants();
            }
        }
        let mut target = deployment("callee", target_tenant, &callee, &callee_publication);
        target.service = identities.callee.clone();
        target.grants = if activation_runtime.is_some()
            && callee
                .surface()
                .unwrap()
                .imports()
                .iter()
                .any(|import| import.as_ref() == guest_runtime::ACTIVATION)
        {
            consumer
                .grants
                .iter()
                .filter(|grant| grant.capability.0 != SERVICE_INVOCATION_CAPABILITY)
                .cloned()
                .collect()
        } else if activation_runtime.is_some() || stream_enabled {
            vec![]
        } else {
            guest_runtime::grants()
        };
        target.resources = catalog
            .fetch(&packages::release(&callee))
            .await
            .unwrap()
            .manifest
            .execution
            .resource_budget_ceiling;
        if go_stack_ceiling {
            // Both normal publications belong to caller; the second is only
            // preadmitted for the later caller repoint. There is no callee
            // service in this closed zero-child programme.
            for package in [&caller, &callee] {
                let manifest = JsonManifestCodec::default()
                    .decode_capsule(package.blob("capsule.json").unwrap())
                    .unwrap();
                assert_eq!(manifest.metadata.name, caller_service);
                assert_eq!(manifest.execution.resource_budget_ceiling.child_calls, 0);
                assert!(package
                    .surface()
                    .unwrap()
                    .imports()
                    .iter()
                    .all(|import| import.as_ref() != SERVICE_INVOCATION_CAPABILITY));
            }
        } else {
            store.apply(target.clone()).await.unwrap();
        }
        if let Some(other) = &additional_runtime_tenant {
            let mut other_consumer = consumer.clone();
            // Deployment IDs are global; tenant-scoped services still need distinct objects.
            other_consumer.id = DeploymentId(format!("caller-{}", other.0));
            other_consumer.metadata.name = other_consumer.id.0.clone();
            other_consumer.metadata.tenant = Some(other.clone());
            other_consumer.publication = Some(
                latent_artifacts::PublicationRef::package(
                    latent_artifacts::LifecycleScope::Tenant(other.clone()),
                    caller.layout().digest(),
                )
                .unwrap()
                .id,
            );
            store.apply(other_consumer).await.unwrap();
        }
        store.apply(consumer.clone()).await.unwrap();
        let policies = Arc::new(
            PolicyStore::open(
                &root.path().join("policies"),
                latent_policy::capability::PolicyStoreLimits::default(),
                catalog.lifecycle_authority(),
            )
            .unwrap(),
        );
        let digest = format!("sha256:{}", "7".repeat(64));
        let allowed_target = if permit_target {
            callee_publication.as_str()
        } else {
            caller_publication.as_str()
        };
        for (id, kind, document) in [
            (
                "local-calls",
                RecordKind::Policy,
                json!({"formatVersion":1,"tenant":tenant,"rules":[{
                "id":"call","effect":"allow","principals":[{"kind":"user","subject":"alice"}],"services":[caller_service],
                "publications":[caller_publication.as_str()],"capability":SERVICE_INVOCATION_CAPABILITY,"operations":["call"],
                "resources":{"kind":"service","services":[callee_service],"publications":[allowed_target]},
                "ceiling":{"operations":8,"inputBytes":65536,"outputBytes":65536,"wallTimeMillis":packages::budget().wall_time_limit_millis.unwrap_or(5000)},"requireAudit":audit.is_some()}]}),
            ),
            (
                "installed",
                RecordKind::ProviderBinding,
                json!({"formatVersion":1,"tenant":tenant,"capability":SERVICE_INVOCATION_CAPABILITY,
                "providerProfile":LOCAL_SERVICE_INVOCATION_PROFILE,"configurationDigest":digest,"configurationEpoch":1,"restriction":{"operations":[]}}),
            ),
        ] {
            let bytes = serde_json::to_vec(&document).unwrap();
            policies
                .mutate(
                    MutationRequest {
                        tenant,
                        actor: "operator",
                        id,
                        kind,
                        operation_id: id,
                        expected_revision: 0,
                        document: Some(&bytes),
                    },
                    Instant::now() + Duration::from_secs(10),
                    |_| Ok(()),
                )
                .unwrap();
        }
        let clock: Arc<dyn ActivationClock> = match &zero_clock {
            Some(clock) => clock.clone(),
            None => Arc::new(SystemActivationClock),
        };
        let mut broker_limits = CapabilityBrokerLimits::default();
        if two_tenant_admission.is_some() {
            broker_limits.maximum_sessions_per_tenant = Some(broker_limits.maximum_sessions);
        }
        let broker = ActivationCapabilityBroker::new(
            catalog.lifecycle_authority(),
            policies.clone(),
            clock.clone(),
            broker_limits,
        )
        .unwrap();
        let broker = Arc::new(match audit {
            Some(audit) => broker.with_audit(audit, false).unwrap(),
            None => broker,
        });
        let provider = broker
            .register_provider(ProviderConfiguration {
                capability: SERVICE_INVOCATION_CAPABILITY,
                profile: LOCAL_SERVICE_INVOCATION_PROFILE,
                configuration_digest: &digest,
                configuration_epoch: 1,
                restriction_json: br#"{"operations":[]}"#,
                minimum_call_charges: &[],
            })
            .unwrap();
        let stack_caller_services = [caller_service];
        let stack_callee_services = [callee_service];
        let mut scopes = vec![
            guest_runtime::Scope {
                services: &stack_caller_services,
                publications: std::slice::from_ref(&caller_publication),
                principal: ("user", "alice"),
            },
            // Local invocation derives its own service principal.
            guest_runtime::Scope {
                services: &stack_callee_services,
                publications: std::slice::from_ref(&callee_publication),
                principal: ("service", &caller_principal),
            },
        ];
        if go_stack_ceiling {
            // Authorize only the second already-admitted publication for the
            // same original caller/user BEFORE either initializer can execute.
            // The later normal deployment repoint needs no permission reset.
            scopes.push(guest_runtime::Scope {
                services: &stack_caller_services,
                publications: std::slice::from_ref(&callee_publication),
                principal: ("user", "alice"),
            });
            println!(
                "GO_STACK_POLICIES {}",
                json!({
                    "callerPublication":caller_publication.as_str(),
                    "ordinaryPublication":callee_publication.as_str(),
                    "callerRelease":packages::release(&caller).0,
                    "ordinaryRelease":packages::release(&callee).0,
                    "scopes":scopes.iter().map(|scope|json!({"services":scope.services,
                        "publications":scope.publications.iter().map(PublicationId::as_str).collect::<Vec<_>>(),
                        "principalKind":scope.principal.0,"principal":scope.principal.1})).collect::<Vec<_>>(),
                    "grants":consumer.grants.iter().map(|grant|json!({
                        "capability":grant.capability.0,"policy":grant.policy.0,
                        "operations":grant.operations,"constraints":grant.constraints})).collect::<Vec<_>>(),
                    "effectivePackageBudget":{"cpuFuel":consumer.resources.cpu_fuel,
                        "memoryBytes":consumer.resources.memory_bytes,
                        "wallTimeLimitMillis":consumer.resources.wall_time_limit_millis,
                        "childCalls":consumer.resources.child_calls,"outboundRequests":consumer.resources.outbound_requests,
                        "stateReadBytes":consumer.resources.state_read_bytes,"stateWriteBytes":consumer.resources.state_write_bytes,
                        "blobReadBytes":consumer.resources.blob_read_bytes,"blobWriteBytes":consumer.resources.blob_write_bytes,
                        "logBytes":consumer.resources.log_bytes,"effectCount":consumer.resources.effect_count},
                    "factoryFuelUpperCeiling":config.maximum_fuel,
                    "factoryMemoryUpperCeiling":config.maximum_memory_bytes,
                    "runtimeLimits":config.activation_runtime.map(|limits|json!({
                        "tasks":limits.tasks,"executors":limits.executors,"queuedWork":limits.queued_work,
                        "waits":limits.waits,"timers":limits.timers,"results":limits.results,"native":limits.native_owners})),
                })
            );
        }
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        let streams = outbound_streams.map(|configuration| {
            if let Some(other) = &additional_runtime_tenant {
                let other_publication = latent_artifacts::PublicationRef::package(
                    latent_artifacts::LifecycleScope::Tenant(other.clone()),
                    caller.layout().digest(),
                )
                .unwrap();
                assert_ne!(other_publication.id, caller_publication);
                Box::new(streams::Owners::install_for_tenants(
                    &broker,
                    &policies,
                    &[
                        (identities.tenant.clone(), caller_publication.clone()),
                        (other.clone(), other_publication.id),
                    ],
                    &configuration,
                    matches!(
                        two_tenant_admission,
                        Some(TwoTenantAdmission::OrdinaryEight {
                            single_stream: true
                        })
                    ),
                ))
            } else {
                Box::new(streams::Owners::install(
                    &broker,
                    &policies,
                    &caller_publication,
                    &configuration,
                ))
            }
        });
        let guest_runtime = if original_provider_configuration {
            #[cfg(all(
                feature = "development-test-host",
                target_os = "linux",
                target_arch = "x86_64"
            ))]
            {
                let (limits, call_wall_millis, native) =
                    activation_runtime.expect("original v3 runtime");
                assert!(numeric_capture && runtime_clocks && runtime_random && native.is_none());
                assert!(
                    !go_stack_ceiling && additional_runtime_tenant.is_none() && !stream_enabled
                );
                guest_runtime::Runtime::original_dotnet_v3_scoped(
                    &broker,
                    &policies,
                    tenant,
                    &scopes,
                    call_wall_millis,
                    limits,
                )
            }
            #[cfg(not(all(
                feature = "development-test-host",
                target_os = "linux",
                target_arch = "x86_64"
            )))]
            panic!("normal v3 configuration requires the exact test-host observation");
        } else if let Some((_, call_wall_millis, native)) = activation_runtime {
            guest_runtime::Runtime::activation_scoped_with_native(
                &broker,
                &policies,
                tenant,
                &scopes,
                call_wall_millis,
                (runtime_clocks, runtime_random),
                native.is_some(),
            )
        } else {
            guest_runtime::Runtime::scoped(&broker, &policies, tenant, &scopes, false)
        };
        if let (Some(other), Some((_, call_wall_millis, _))) =
            (&additional_runtime_tenant, activation_runtime)
        {
            let publication = latent_artifacts::PublicationRef::package(
                latent_artifacts::LifecycleScope::Tenant(other.clone()),
                caller.layout().digest(),
            )
            .unwrap();
            guest_runtime.authorize_additional_tenant(
                &policies,
                &other.0,
                &[guest_runtime::Scope {
                    services: &[caller_service],
                    publications: std::slice::from_ref(&publication.id),
                    principal: ("user", "alice"),
                }],
                call_wall_millis,
            );
        }
        let callee_contract = callee.surface().unwrap().exports()[0].to_string();
        let definition = BindingDefinition { manifest: JsonManifestCodec::default().decode_binding(&serde_json::to_vec(&json!({
            "apiVersion":"latent.dev/v1alpha1","kind":"Binding","metadata":{"name":"local-call","tenant":tenant},
            "spec":{"consumer":{"service":caller_service,"contract":SERVICE_INVOCATION_CAPABILITY},"provider":{"service":callee_service,"contract":callee_contract,"route":"callee"},"mode":"isolated-local"}})).unwrap()).unwrap(),
            provider_binding_id: "installed".into(), allowed_modes: vec![BindingMode::IsolatedLocal], restriction_json: br#"{"operations":[]}"#.to_vec() };
        let mut definitions = if caller_service == callee_service
            && [&caller, &callee].iter().all(|package| {
                package
                    .surface()
                    .unwrap()
                    .imports()
                    .iter()
                    .all(|import| import.as_ref() != SERVICE_INVOCATION_CAPABILITY)
            }) {
            vec![]
        } else {
            vec![definition]
        };
        let runtime_services = [caller_service, callee_service];
        let runtime_services = if caller_service == callee_service {
            &runtime_services[..1]
        } else {
            &runtime_services[..]
        };
        definitions.extend(guest_runtime.definitions(tenant, runtime_services));
        if let Some(other) = additional_runtime_tenant
            .as_ref()
            .filter(|_| activation_runtime.is_some())
        {
            definitions.extend(guest_runtime.definitions(&other.0, &[caller_service]));
        }
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        if streams.is_some() {
            if let Some(other) = &additional_runtime_tenant {
                definitions.push(streams::Owners::definition_for_tenant(&identities.tenant));
                definitions.push(streams::Owners::definition_for_tenant(other));
            } else {
                definitions.push(streams::Owners::definition());
            }
        }
        let mut providers = vec![ConfiguredBindingProvider {
            tenant: identities.tenant.clone(),
            service: identities.callee.clone(),
            reference: provider.reference(),
            local_deployment: Some(DeploymentId("callee".into())),
        }];
        providers.extend(guest_runtime.providers(tenant));
        if let Some(other) = additional_runtime_tenant
            .as_ref()
            .filter(|_| activation_runtime.is_some())
        {
            providers.extend(guest_runtime.providers(&other.0));
        }
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        if let Some(streams) = &streams {
            if let Some(other) = &additional_runtime_tenant {
                providers.push(streams.provider_for_tenant(&identities.tenant));
                providers.push(streams.provider_for_tenant(other));
            } else {
                providers.push(streams.provider());
            }
        }
        let (generation, transaction) = store.binding_version().unwrap();
        let update = store
            .prepare_binding_update(
                generation,
                transaction,
                definitions,
                broker.clone(),
                providers,
                latent_control_store::bindings::BindingLimits::default(),
            )
            .await?;
        store.commit_binding_update(update).unwrap();
        let capabilities = Arc::new(ActivationCapabilityRuntime::new(
            broker.clone(),
            store.clone(),
        ));
        guest_runtime.install(&capabilities);
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        if let Some(streams) = &streams {
            capabilities
                .install_outbound_streams(streams.lifecycle.clone())
                .unwrap();
        }
        let read_wait = Arc::new(ObservedReadWait {
            active: AtomicU64::new(0),
            entered: tokio::sync::Notify::new(),
            zero_clock,
            late: std::sync::OnceLock::new(),
        });
        let factory = WasmtimeComponentEngineFactory::with_catalog(
            config,
            WasmtimeHostServices {
                clock: clock.clone(),
                capabilities: Some(capabilities.clone()),
                currentness_read_wait: Some(read_wait.clone()),
                log_sink: None,
            },
            catalog.lifecycle_authority(),
        )
        .unwrap();
        let backend = Arc::new(factory.create_backend_instance());
        let mut admission_policy = node_policy(cells, stream_enabled);
        match two_tenant_admission {
            Some(TwoTenantAdmission::RefuseAtOne) => {
                admission_policy.limits.maximum_concurrent_activations = 1;
            }
            Some(TwoTenantAdmission::OrdinaryEight { .. }) => {
                // Assert the original policy instead of expanding any capacity.
                assert_eq!(admission_policy.limits.maximum_concurrent_activations, 8);
                assert_eq!(admission_policy.limits.maximum_queued_activations, 8);
                assert_eq!(
                    admission_policy.limits.maximum_reserved_cpu_fuel,
                    packages::budget().cpu_fuel * 8
                );
                assert_eq!(
                    admission_policy.limits.maximum_reserved_memory_bytes,
                    packages::budget().memory_bytes * 8
                );
            }
            None => {}
        }
        if tenant != "tenant-a" {
            let mut tenant_policy = admission_policy
                .tenants
                .get(&TenantId("tenant-a".into()))
                .unwrap()
                .clone();
            if original_provider_configuration {
                // Match the original authenticated invocation, not the generic
                // fixture's alice/service principals. This grants no authority
                // to other administrators or to the same subject as a User.
                assert_eq!(tenant, "examples");
                tenant_policy.allowed_subjects = ["workflow-operator".into()].into();
                tenant_policy.allowed_principal_kinds = vec![PrincipalKind::Administrator];
            } else {
                tenant_policy.allowed_subjects.insert(caller_principal);
            }
            admission_policy
                .tenants
                .insert(identities.tenant.clone(), tenant_policy);
        }
        let quotas = LocalQuotaProvider::with_profile(
            admission_policy,
            BudgetProfile::Phase3,
            latent_core::DelegationLimits::default(),
        )
        .unwrap();
        let scheduler = Arc::new(
            LocalScheduler::new(
                LocalSchedulerConfig {
                    node: latent_core::NodeId("local-call-node".into()),
                    queue_capacity_per_class: BTreeMap::from([(CellClass::Tiny, 8)]),
                    starvation_after: Duration::from_secs(1),
                },
                quotas.clone(),
            )
            .unwrap(),
        );
        let admission =
            LocalAdmissionController::new(Arc::new(store.pin().unwrap()), quotas.clone(), load);
        let observations = Arc::new(Observations {
            starts: Mutex::new(vec![]),
            terminals: Mutex::new(vec![]),
            child_running: tokio::sync::Notify::new(),
            child_failures: Arc::new(diagnostics::Recorder::default()),
        });
        let manager = LocalActivationManager::with_services(
            latent_node::LocalActivationManagerConfig::default(),
            LocalActivationDependencies {
                catalog: store.clone(),
                admission,
                scheduler: scheduler.clone(),
                artifacts: catalog.clone(),
                backend: backend.clone(),
            },
            LocalActivationServices {
                clock,
                ids: Arc::new(Ids(AtomicU64::new(0))),
                observer: Some(observations.clone()),
                canary: None,
            },
        )
        .unwrap();
        capabilities
            .install_local_services(Arc::new(diagnostics::ObservedInvoker {
                inner: manager.local_service_invoker(packages::budget()).unwrap(),
                recorder: observations.child_failures.clone(),
            }))
            .unwrap();
        Ok(Self {
            identities,
            _guest_runtime: guest_runtime,
            manager,
            scheduler,
            backend,
            _factory: factory,
            store,
            catalog,
            quotas,
            broker,
            maximum_calls_per_session: broker_limits.maximum_calls_per_session,
            policies,
            _provider: provider,
            target,
            observations,
            read_wait,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            streams,
            _root: root,
        })
    }
    pub fn request(&self, id: &str, which: u32) -> ActivationRequest {
        let mut request = admission_fixture::request(id);
        request.target.tenant = self.identities.tenant.clone();
        request.principal.tenant = Some(self.identities.tenant.clone());
        request.target.service = self.identities.caller.clone();
        request.target.contract = ContractId(component::CALLER.into());
        request.target.function = FunctionId("run".into());
        request.budget = packages::budget();
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        if self.streams.is_some() {
            request.budget.outbound_requests = 8;
        }
        request.input = format!("[{which}]").into_bytes();
        request.input_media_type = "application/vnd.latent.wit-values.v1+json".into();
        request
    }
    /// A refused sibling cannot borrow or refund the live original cell.
    pub fn assert_single_cell_occupied_without_queue(&self) {
        let quota = self.quotas.usage().unwrap();
        assert_eq!(quota.active_activations, 1);
        assert_eq!(quota.queued_activations, 0);
        assert_eq!(quota.reserved_cpu_fuel, packages::budget().cpu_fuel);
        assert_eq!(quota.reserved_memory_bytes, packages::budget().memory_bytes);
        let scheduler = self.scheduler.observations(CellClass::Tiny);
        assert_eq!(scheduler.active_leases, 1);
        assert_eq!(scheduler.queue_depth, 0);
        assert_eq!(self.backend.active_instance_reservations(), 1);
        assert_eq!(self.backend.resource_snapshot().live_stores, 1);
        assert!(self.read_wait.active.load(Ordering::Acquire) > 0);
    }
    pub fn queued_cell_requests(&self) -> u32 {
        self.scheduler.observations(CellClass::Tiny).queue_depth
    }
    pub fn assert_one_occupied_cell_with_queued(&self, queued: u32) {
        assert!(queued <= 7);
        let quota = self.quotas.usage().unwrap();
        assert_eq!(quota.active_activations, queued + 1);
        assert_eq!(quota.queued_activations, queued);
        assert_eq!(
            quota.reserved_cpu_fuel,
            packages::budget().cpu_fuel * u64::from(queued + 1)
        );
        assert_eq!(
            quota.reserved_memory_bytes,
            packages::budget().memory_bytes * u64::from(queued + 1)
        );
        let scheduler = self.scheduler.observations(CellClass::Tiny);
        assert_eq!(scheduler.active_leases, 1);
        assert_eq!(scheduler.queue_depth, queued);
        assert_eq!(self.backend.active_instance_reservations(), 1);
        assert_eq!(self.backend.resource_snapshot().live_stores, 1);
        assert!(self.read_wait.active.load(Ordering::Acquire) > 0);
    }
    pub async fn idle(&self) {
        tokio::time::timeout(Duration::from_secs(2), async {
            loop {
                let broker = self.broker.snapshot();
                let scheduler = self.scheduler.observations(CellClass::Tiny);
                if self.quotas.usage().unwrap().active_activations == 0
                    && self.manager.cancellation_snapshot().active_registrations == 0
                    && scheduler.active_leases == 0
                    && scheduler.queue_depth == 0
                    && self.backend.active_instance_reservations() == 0
                    && self.backend.resource_snapshot().live_stores == 0
                    && broker.calls == 0
                    && broker.sessions == 0
                    && broker.handles == 0
                    && broker.results == 0
                    && broker.buffer_bytes == 0
                {
                    return;
                }
                tokio::task::yield_now().await;
            }
        })
        .await
        .expect("all activation, store, call and result owners reclaimed");
    }
    pub fn revoke_target(&self) {
        use latent_artifacts::*;
        let scope = LifecycleScope::Tenant(self.target.metadata.tenant.clone().unwrap());
        self.catalog
            .change_publication_lifecycle(
                ReleaseMutationContext {
                    scope: scope.clone(),
                    actor: ReleaseActor {
                        subject: "local-call-test".into(),
                        kind: ReleaseActorKind::Host,
                    },
                    operation: Some(ReleaseOperationPrecondition {
                        operation_id: "revoke-target".into(),
                        expected_generation: 1,
                    }),
                },
                &PublicationRef {
                    id: self.target.publication.clone().unwrap(),
                    scope,
                },
                ReleaseLifecycleAction::Revoke,
                ReleaseLifecycleReason::OperatorRevocation,
                &mut |_| Ok(()),
            )
            .unwrap();
    }
}
/// This test composition has no production node monitor. Its fixed synthetic
/// healthy profile is sampled at every admission, including nested children
/// after a slow cold parent compile. Real quota accounting and admission's
/// normal freshness checks remain in force; no failed invocation is retried.
pub struct SyntheticFixtureLoad;
impl NodeLoadSource for SyntheticFixtureLoad {
    fn snapshot(&self) -> Result<NodeLoadSnapshot, PlatformError> {
        Ok(NodeLoadSnapshot {
            accepting: true,
            cpu_pressure_milli: 0,
            memory_pressure_milli: 0,
            queue_delay_millis: 0,
            observed_at: Instant::now(),
        })
    }
}

/// The diagnostic load sample must use the same original clock as admission.
/// This retains the existing synthetic healthy load and normal freshness checks.
struct ZeroClockFixtureLoad(Arc<zero_clock::ZeroClock>);
impl NodeLoadSource for ZeroClockFixtureLoad {
    fn snapshot(&self) -> Result<NodeLoadSnapshot, PlatformError> {
        Ok(NodeLoadSnapshot {
            accepting: true,
            cpu_pressure_milli: 0,
            memory_pressure_milli: 0,
            queue_delay_millis: 0,
            observed_at: self.0.monotonic_now(),
        })
    }
}

#[cfg(test)]
mod zero_clock_load_tests {
    use super::*;

    #[test]
    fn fixture_load_uses_the_injected_admission_clock() {
        let clock = Arc::new(zero_clock::ZeroClock::new());
        let origin = clock.monotonic_now();
        // The original live source observes a later domain value than this
        // deliberately frozen clock, which admission must reject as future.
        std::thread::sleep(Duration::from_millis(1));
        let live = SyntheticFixtureLoad.snapshot().unwrap();
        assert!(origin.checked_duration_since(live.observed_at).is_none());

        let load = ZeroClockFixtureLoad(Arc::clone(&clock));
        let initial = load.snapshot().unwrap();
        assert_eq!(
            origin.checked_duration_since(initial.observed_at),
            Some(Duration::ZERO)
        );
        assert!(initial.accepting);
        assert_eq!(
            (
                initial.cpu_pressure_milli,
                initial.memory_pressure_milli,
                initial.queue_delay_millis,
            ),
            (0, 0, 0)
        );

        clock.advance(Duration::from_nanos(5));
        assert_eq!(
            load.snapshot().unwrap().observed_at,
            origin + Duration::from_nanos(5)
        );
    }
}
fn deployment(
    name: &str,
    tenant: &str,
    package: &latent_packaging::PackageBundle,
    publication: &PublicationId,
) -> DeploymentManifest {
    let mut document: serde_json::Value = serde_json::from_slice(include_bytes!(
        "../../../../examples/echo-contract/deployment.json"
    ))
    .unwrap();
    document["metadata"] = json!({"name":name,"tenant":tenant});
    document["spec"]["service"] = json!(name);
    document["spec"]["release"] = json!(packages::release(package).0);
    document["spec"]["publication"] = json!(publication.as_str());
    document["spec"]["resources"] = packages::budget_json();
    document["spec"]["placement"] =
        json!({"trustClass":"sandbox","architectures":[std::env::consts::ARCH]});
    document["spec"]["grants"] = json!([]);
    JsonManifestCodec::default()
        .decode_deployment(&serde_json::to_vec(&document).unwrap())
        .unwrap()
}
fn node_policy(cells: u32, stream_enabled: bool) -> latent_admission::NodeAdmissionPolicy {
    let mut policy = admission_fixture::node_policy(cells);
    policy.budget_ceiling = packages::budget();
    if stream_enabled {
        policy.budget_ceiling.outbound_requests = 8;
    }
    policy.architecture = std::env::consts::ARCH.into();
    policy.limits.maximum_reserved_cpu_fuel = packages::budget().cpu_fuel * 8;
    policy.limits.maximum_reserved_memory_bytes = packages::budget().memory_bytes * 8;
    for tenant in policy.tenants.values_mut() {
        tenant.limits = policy.limits;
        tenant
            .allowed_subjects
            .insert("service:8:tenant-a:6:caller".into());
        tenant.allowed_principal_kinds.push(PrincipalKind::Service);
    }
    // A forwarded user credential cannot satisfy the foreign callee's normal
    // admission policy. It accepts only this exact host-derived service actor.
    let foreign = policy
        .tenants
        .get_mut(&TenantId("tenant-b".into()))
        .unwrap();
    foreign.allowed_subjects = ["service:8:tenant-a:6:caller".into()].into();
    foreign.allowed_principal_kinds = vec![PrincipalKind::Service];
    for trust in policy.trust_classes.values_mut() {
        trust.limits = policy.limits;
    }
    for cell in policy.cell_classes.values_mut() {
        cell.maximum_memory_bytes = packages::budget().memory_bytes;
    }
    policy
}
