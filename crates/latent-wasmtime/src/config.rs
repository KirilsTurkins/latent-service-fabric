//! Explicit node policy shared by generic execution and the Phase 0 facade.

mod compiler;
mod engine;
pub(crate) use engine::CompilerEngineSettings;
mod isolation;
pub use isolation::ExecutionIsolationProfile;
mod java;
pub(crate) use java::JAVA_EXCEPTION_HEAP_BYTES;
mod layout;
mod pooling;
mod profile;
mod renderer;
mod runtime_compatibility;
#[cfg(test)]
mod tests;

use latent_core::{PlatformError, PlatformErrorCode};

use crate::cache::CacheLimits;
use crate::containment::platform_error;
use crate::host::policy::ContextExposurePolicy;
use crate::values::ValueCodecLimits;

pub const WASMTIME_VERSION: &str = "48.0.12";
pub const GENERIC_BACKEND_ID: &str = "wasmtime-component-phase-1";
pub const PHASE0_BACKEND_ID: &str = "wasmtime-component-phase-0";
const MAXIMUM_EPOCH_OBSERVATION_MILLIS: u64 = 1_000;

/// Payload adaptation is part of prepared-state compatibility.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum DispatchMode {
    Generic,
    Phase0,
}

impl DispatchMode {
    pub(crate) const fn backend_id(self) -> &'static str {
        match self {
            Self::Generic => GENERIC_BACKEND_ID,
            Self::Phase0 => PHASE0_BACKEND_ID,
        }
    }
}

/// Node-owned allocation strategy; neither mode retains service instances.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InstanceAllocator {
    OnDemand,
    Pooling,
}

impl InstanceAllocator {
    #[must_use]
    pub const fn name(self) -> &'static str {
        match self {
            Self::OnDemand => "on_demand",
            Self::Pooling => "pooling",
        }
    }
}

/// Compatibility name retained for the Phase 0 profiling facade.
pub type Phase0InstanceAllocator = InstanceAllocator;

/// Explicit test-only guest readings. Admission, budgets, cancellation and
/// provider authority continue to use the independently supplied real clock.
#[cfg(feature = "development-clock-fixture")]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct DevelopmentClockReadings {
    pub monotonic_nanos: u64,
    pub wall_unix_millis: u64,
}

/// Cranelift code generation policies with the same containment requirements.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CompilerOptimization {
    Speed,
    SpeedAndSize,
    /// Favor preparation time over generated-code speed for short handlers.
    FastCompile,
}
pub use engine::NativeThreadProfile;

impl CompilerOptimization {
    #[must_use]
    pub const fn name(self) -> &'static str {
        match self {
            Self::Speed => "speed",
            Self::SpeedAndSize => "speed-and-size",
            Self::FastCompile => "fast-compile",
        }
    }
}

/// Hard node limits for compilation, retained preparation and fresh stores.
///
/// Component Model async execution, fuel and epoch interruption are required;
/// this policy cannot disable those containment mechanisms. Native host CPU
/// detection is retained. `cpu_feature_set` is a bounded compatibility label,
/// not a request to enable arbitrary compiler features or load portable AOT.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WasmtimeConfig {
    /// Required immutable owners and compatibility; never a grant by itself.
    pub execution_isolation_profile: ExecutionIsolationProfile,
    #[cfg(feature = "development-clock-fixture")]
    pub development_clock_readings: Option<DevelopmentClockReadings>,
    /// Explicit disposable local-service rejection observation; no authority.
    #[cfg(feature = "development-local-service-fixture")]
    pub development_local_service_refusals: bool,
    /// Test-host-only factory-time numeric trap capture, fixed at sixteen frames.
    #[cfg(feature = "development-test-host")]
    pub development_numeric_trap_observation: bool,
    /// Explicit installation of the closed Angular profile. Ordinary defaults
    /// never imply support for a JavaScript runtime or an ambient host surface.
    pub angular_renderer: bool,
    /// Explicit TeaVM C profile: standard Wasm exceptions, no Wasm GC values.
    /// Its fixed exception heap is charged before every activation Store.
    pub java_guest: bool,
    /// Installs the scoped Phase 4 linker. Actual access still requires an
    /// activation-owned transaction host with the same ledger and identity.
    pub transactional_state: bool,
    /// Additive V7 HTTP phase interface; no provider or destination is implied.
    pub http_phase_timing: bool,
    /// Enable the V8 companion on the installed development TCP provider.
    pub nonblocking_outbound_streams: bool,
    /// Enable the separately versioned named IPv4 companion for outbound TCP.
    pub named_outbound_ipv4: bool,
    pub target_triple: String,
    pub cpu_feature_set: String,
    pub maximum_component_bytes: usize,
    pub maximum_memory_bytes: u64,
    pub maximum_fuel: u64,
    /// Optional positive fuel interval for cooperative async yields. It does
    /// not replenish fuel or change the activation's granted CPU allowance.
    pub fuel_async_yield_interval: Option<u64>,
    pub maximum_wasm_stack_bytes: usize,
    pub async_stack_bytes: usize,
    pub prepared_cache_maximum_entries: usize,
    pub prepared_cache_maximum_source_bytes: usize,
    /// False selects the legacy runner-scoped, non-reusable profiling slot.
    pub prepared_cache_enabled: bool,
    pub invocation_log_maximum_entries: usize,
    pub invocation_log_maximum_bytes: usize,
    pub retained_log_maximum_entries: usize,
    pub retained_log_maximum_bytes: usize,
    pub epoch_deadline_ticks: u64,
    /// Interval and interval-times-ticks are both bounded to one second.
    pub epoch_tick_interval_millis: u64,
    pub instance_allocator: InstanceAllocator,
    pub compiler_optimization: CompilerOptimization,
    pub copy_on_write_images: bool,
    pub pooling_maximum_instances: u32,
    pub maximum_artifact_metadata_bytes: usize,
    pub prepared_cache_maximum_metadata_bytes: usize,
    /// Compiled image address ranges, not total compiler heap or process RSS.
    pub prepared_cache_maximum_compiled_image_bytes: usize,
    pub maximum_concurrent_preparations: usize,
    /// Fixed generic compiler workers; None resolves to min(2, job capacity).
    pub compiler_workers: Option<usize>,
    pub maximum_preparation_waiters: usize,
    pub maximum_waiters_per_preparation: usize,
    pub maximum_ready_preparations: usize,
    /// Aggregate reserved encoded documents and fixed reader scratch.
    pub maximum_preparation_document_bytes: usize,
    /// Shared across all backends created by one factory, including on-demand.
    pub maximum_active_instances: usize,
    pub maximum_instances_per_store: usize,
    pub maximum_memories_per_store: usize,
    pub maximum_tables_per_store: usize,
    pub maximum_table_elements: usize,
    pub pooling_maximum_component_instance_bytes: usize,
    pub pooling_maximum_core_instance_bytes: usize,
    pub pooling_maximum_core_instances_per_component: u32,
    pub pooling_maximum_memories_per_component: u32,
    pub pooling_maximum_tables_per_component: u32,
    /// Per-transfer Component Model lifting allowance for generic execution.
    pub hostcall_fuel: usize,
    pub value_codec_limits: ValueCodecLimits,
    /// An independently bounded buffered-web transfer profile. Selected only
    /// for an actual web application export; never inherited by local children.
    pub buffered_web_value_profile: Option<BufferedWebValueProfile>,
    pub context_policy: ContextExposurePolicy,
    /// Opt-in logical-runtime limits; recognition and clock-read permission
    /// alone do not install or grant language scheduling/timer operations.
    pub activation_runtime: Option<latent_core::activation_runtime::RuntimeLimits>,
    /// Controlled Linux/on-demand root-stack ownership. Additional native stack
    /// allocation and canonical thread creation remain explicitly unsupported.
    pub owned_native_stacks: bool,
    /// Captured native-thread support. Preparation additionally requires the
    /// exact authenticated canonical-thread shim; recognition grants no work.
    pub owned_native_threads: bool,
    /// Trusted explicit ABI selection. This grants no Task/Native authority.
    pub native_thread_profile: NativeThreadProfile,
}

/// Host-owned bounds for the buffered web ABI, separate from service values.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct BufferedWebValueProfile {
    pub hostcall_fuel: usize,
    pub limits: ValueCodecLimits,
}

/// Compatibility name retaining every old field and its default value.
pub type Phase0WasmtimeConfig = WasmtimeConfig;

impl Default for WasmtimeConfig {
    fn default() -> Self {
        Self {
            execution_isolation_profile: ExecutionIsolationProfile::LocalExperimental,
            #[cfg(feature = "development-clock-fixture")]
            development_clock_readings: None,
            #[cfg(feature = "development-local-service-fixture")]
            development_local_service_refusals: false,
            #[cfg(feature = "development-test-host")]
            development_numeric_trap_observation: false,
            angular_renderer: false,
            java_guest: false,
            transactional_state: false,
            http_phase_timing: false,
            nonblocking_outbound_streams: false,
            named_outbound_ipv4: false,
            activation_runtime: None,
            owned_native_stacks: false,
            owned_native_threads: false,
            native_thread_profile: NativeThreadProfile::RustContext40SoleConsumerOneTaskStartV1,
            target_triple: env!("LATENT_WASMTIME_HOST_TARGET").to_owned(),
            cpu_feature_set: "host-baseline".to_owned(),
            maximum_component_bytes: 16 * 1024 * 1024,
            maximum_memory_bytes: 64 * 1024 * 1024,
            maximum_fuel: 100_000_000,
            fuel_async_yield_interval: None,
            maximum_wasm_stack_bytes: 512 * 1024,
            async_stack_bytes: 2 * 1024 * 1024,
            prepared_cache_maximum_entries: 8,
            prepared_cache_maximum_source_bytes: 64 * 1024 * 1024,
            prepared_cache_enabled: true,
            invocation_log_maximum_entries: 8,
            invocation_log_maximum_bytes: 16 * 1024,
            retained_log_maximum_entries: 256,
            retained_log_maximum_bytes: 512 * 1024,
            epoch_deadline_ticks: 1,
            epoch_tick_interval_millis: 5,
            instance_allocator: InstanceAllocator::OnDemand,
            compiler_optimization: CompilerOptimization::Speed,
            copy_on_write_images: true,
            pooling_maximum_instances: 1,
            maximum_artifact_metadata_bytes: 1024 * 1024,
            prepared_cache_maximum_metadata_bytes: 8 * 1024 * 1024,
            prepared_cache_maximum_compiled_image_bytes: 128 * 1024 * 1024,
            maximum_concurrent_preparations: 2,
            compiler_workers: None,
            maximum_preparation_waiters: 64,
            maximum_waiters_per_preparation: 64,
            maximum_ready_preparations: 64,
            maximum_preparation_document_bytes: 64 * 1024 * 1024,
            maximum_active_instances: 64,
            maximum_instances_per_store: 128,
            maximum_memories_per_store: 16,
            maximum_tables_per_store: 128,
            maximum_table_elements: 12_000,
            pooling_maximum_component_instance_bytes: 1024 * 1024,
            pooling_maximum_core_instance_bytes: 1024 * 1024,
            pooling_maximum_core_instances_per_component: 4,
            pooling_maximum_memories_per_component: 2,
            pooling_maximum_tables_per_component: 2,
            hostcall_fuel: 128 * 1024,
            value_codec_limits: ValueCodecLimits::default(),
            buffered_web_value_profile: None,
            context_policy: ContextExposurePolicy::default(),
        }
    }
}

impl WasmtimeConfig {
    pub(crate) fn selected_thread_profile(&self) -> Option<NativeThreadProfile> {
        self.owned_native_threads
            .then_some(self.native_thread_profile)
    }
    pub(crate) fn thread_verification_bytes(&self) -> usize {
        self.selected_thread_profile()
            .map_or(0, NativeThreadProfile::verification_bytes)
    }
    pub fn validate(&self) -> Result<(), PlatformError> {
        if !self.owned_native_threads
            && self.native_thread_profile
                != NativeThreadProfile::RustContext40SoleConsumerOneTaskStartV1
        {
            return Err(invalid_config());
        }
        let sync_context = match self.native_thread_profile {
            NativeThreadProfile::CContext144SyncCooperativeV1
            | NativeThreadProfile::RustContext40SyncCooperativeV1 => true,
            #[cfg(feature = "development-c-library-verification")]
            NativeThreadProfile::CContext144LargeLibraryV1 => true,
            #[cfg(feature = "development-rust-http-combined")]
            NativeThreadProfile::RustContext40CombinedHttpDiagnosticV1 => true,
            #[cfg(feature = "development-rust-worker-http")]
            NativeThreadProfile::RustContext40WorkerHttpV1 => true,
            _ => false,
        };
        if sync_context && self.angular_renderer {
            return Err(invalid_config());
        }
        #[cfg(feature = "development-rust-http-combined")]
        if self.native_thread_profile == NativeThreadProfile::RustContext40CombinedHttpDiagnosticV1
            && self.execution_isolation_profile != ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid_config());
        }
        #[cfg(feature = "development-rust-worker-http")]
        if self.native_thread_profile == NativeThreadProfile::RustContext40WorkerHttpV1
            && self.execution_isolation_profile != ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid_config());
        }
        #[cfg(feature = "development-c-library-verification")]
        if self.native_thread_profile == NativeThreadProfile::CContext144LargeLibraryV1
            && self.execution_isolation_profile != ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid_config());
        }
        self.execution_isolation_profile.validate_platform()?;
        #[cfg(feature = "development-clock-fixture")]
        if self.development_clock_readings.is_some()
            && self.execution_isolation_profile != ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid_config());
        }
        #[cfg(feature = "development-local-service-fixture")]
        if self.development_local_service_refusals
            && self.execution_isolation_profile != ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid_config());
        }
        if self.owned_native_stacks
            && (self.activation_runtime.is_none()
                || self.instance_allocator != InstanceAllocator::OnDemand
                || !cfg!(all(target_os = "linux", target_arch = "x86_64")))
        {
            return Err(invalid_config());
        }
        if self.owned_native_threads
            && (!self.owned_native_stacks || self.java_guest || self.transactional_state)
        {
            return Err(invalid_config());
        }
        if self.nonblocking_outbound_streams
            && (!cfg!(target_os = "linux") || self.transactional_state)
        {
            return Err(invalid_config());
        }
        if self.named_outbound_ipv4 && !self.nonblocking_outbound_streams {
            return Err(invalid_config());
        }
        if self.http_phase_timing && self.transactional_state {
            return Err(invalid_config());
        }
        self.validate_renderer()?;
        self.validate_java()?;
        let positive = [
            self.maximum_component_bytes,
            self.maximum_wasm_stack_bytes,
            self.async_stack_bytes,
            self.maximum_artifact_metadata_bytes,
            self.maximum_active_instances,
            self.maximum_instances_per_store,
            self.invocation_log_maximum_entries,
            self.invocation_log_maximum_bytes,
            self.retained_log_maximum_entries,
            self.retained_log_maximum_bytes,
            self.hostcall_fuel,
        ];
        if self.target_triple != env!("LATENT_WASMTIME_HOST_TARGET")
            || self.cpu_feature_set.is_empty()
            || self.cpu_feature_set.len() > 256
            || positive.contains(&0)
            || self.maximum_memory_bytes == 0
            || usize::try_from(self.maximum_memory_bytes).is_err()
            || self.maximum_fuel == 0
            || self.fuel_async_yield_interval == Some(0)
            || self.async_stack_bytes < self.maximum_wasm_stack_bytes
            || self.epoch_deadline_ticks == 0
            || self.epoch_tick_interval_millis == 0
            || self
                .epoch_deadline_ticks
                .checked_mul(self.epoch_tick_interval_millis)
                .is_none_or(|millis| millis > MAXIMUM_EPOCH_OBSERVATION_MILLIS)
        {
            return Err(invalid_config());
        }
        if matches!(self.instance_allocator, InstanceAllocator::Pooling) {
            self.validate_pooling()?;
        }
        self.cache_limits().validate()?;
        self.validate_compiler()?;
        self.context_policy.validate()?;
        if let Some(limits) = self.activation_runtime {
            limits.validate()?;
        }
        if let Some(web) = self.buffered_web_value_profile {
            if web.hostcall_fuel == 0 {
                return Err(invalid_config());
            }
            web.limits.validate()?;
        }
        self.value_codec_limits.validate()
    }

    pub(crate) fn cache_limits(&self) -> CacheLimits {
        CacheLimits {
            maximum_entries: self.prepared_cache_maximum_entries,
            maximum_source_bytes: self.prepared_cache_maximum_source_bytes,
            maximum_metadata_bytes: self.prepared_cache_maximum_metadata_bytes,
            maximum_compiled_image_bytes: self.prepared_cache_maximum_compiled_image_bytes,
            maximum_concurrent_preparations: self.maximum_concurrent_preparations,
        }
    }

    pub(crate) fn active_instance_limit(&self) -> usize {
        match self.instance_allocator {
            InstanceAllocator::OnDemand => self.maximum_active_instances,
            InstanceAllocator::Pooling => self
                .maximum_active_instances
                .min(usize::try_from(self.pooling_maximum_instances).unwrap_or(usize::MAX)),
        }
    }

    fn validate_pooling(&self) -> Result<(), PlatformError> {
        if self.pooling_maximum_instances == 0
            || self.pooling_maximum_component_instance_bytes == 0
            || self.pooling_maximum_core_instance_bytes == 0
            || self.pooling_maximum_core_instances_per_component == 0
            || [
                self.pooling_maximum_core_instances_per_component,
                self.pooling_maximum_memories_per_component,
                self.pooling_maximum_tables_per_component,
            ]
            .into_iter()
            .any(|count| self.pooling_maximum_instances.checked_mul(count).is_none())
        {
            return Err(invalid_config());
        }
        self.validate_pooling_products()?;
        Ok(())
    }
}

fn invalid_config() -> PlatformError {
    platform_error(
        PlatformErrorCode::InvalidArgument,
        "invalid Wasmtime configuration",
        false,
    )
}
