use std::time::Duration;

use latent_core::PlatformError;
use latent_node::{LocalActivationJournalConfig, LocalActivationManagerConfig};
use latent_wasmtime::{
    BufferedWebValueProfile, CompilerOptimization, InstanceAllocator, WasmtimeConfig,
};
use latent_wire::invocation::InvocationLimits;
use latent_wire::management::ManagementLimits;

use super::validation::Capacity;
use super::{
    invalid, EngineAllocator, EngineOptimization, NodeConfig, CONTEXT_BYTES, IDENTIFIER_BYTES,
    JOURNAL_RECORD_BYTES, MIB,
};

pub(super) fn wasmtime(
    config: &NodeConfig,
    capacity: &Capacity,
) -> Result<WasmtimeConfig, PlatformError> {
    let mut runtime = WasmtimeConfig {
        execution_isolation_profile: config.security_profile,
        transactional_state: config.state.is_some(),
        instance_allocator: match config.engine.allocator {
            EngineAllocator::OnDemand => InstanceAllocator::OnDemand,
            EngineAllocator::Pooling => InstanceAllocator::Pooling,
        },
        compiler_optimization: match config.engine.optimization {
            EngineOptimization::Speed => CompilerOptimization::Speed,
            EngineOptimization::SpeedAndSize => CompilerOptimization::SpeedAndSize,
            EngineOptimization::FastCompile => CompilerOptimization::FastCompile,
        },
        maximum_component_bytes: config.limits.maximum_component_bytes,
        maximum_memory_bytes: capacity.maximum_memory,
        maximum_fuel: config.execution.maximum_cpu_fuel,
        fuel_async_yield_interval: Some(10_000),
        maximum_active_instances: capacity.cells as usize,
        prepared_cache_maximum_entries: config.cache.entries,
        prepared_cache_maximum_source_bytes: config.cache.source_bytes,
        prepared_cache_maximum_metadata_bytes: config.cache.metadata_bytes,
        prepared_cache_maximum_compiled_image_bytes: config.cache.compiled_image_bytes,
        maximum_concurrent_preparations: config.cache.preparations,
        compiler_workers: config.cache.compiler_workers,
        maximum_preparation_waiters: capacity.reservations as usize,
        maximum_waiters_per_preparation: capacity.reservations as usize,
        maximum_ready_preparations: capacity.reservations as usize,
        maximum_preparation_document_bytes: preparation_documents(config)?,
        // Capture remains positive even if the effective grant denies logging.
        invocation_log_maximum_bytes: 16 * 1024,
        named_outbound_ipv4: config
            .providers
            .as_ref()
            .and_then(|p| p.outbound_streams.as_ref())
            .is_some_and(|s| s.configuration.named_ipv4),
        nonblocking_outbound_streams: config
            .providers
            .as_ref()
            .and_then(|providers| providers.outbound_streams.as_ref())
            .is_some_and(|streams| streams.nonblocking),
        http_phase_timing: config.providers.as_ref().is_some_and(|providers| {
            providers
                .http_streaming_installations()
                .any(|http| http.phase_timing)
        }),
        activation_runtime: config
            .providers
            .as_ref()
            .and_then(|providers| providers.activation_runtime.as_ref())
            .map(super::providers::ActivationRuntimeInstallation::runtime_limits),
        ..WasmtimeConfig::default()
    };
    #[cfg(feature = "development-test-node")]
    if let Some(fixtures) = &config.development_test {
        runtime.development_clock_readings = Some(fixtures.clock_readings(config)?);
    }
    #[cfg(feature = "development-test-node")]
    if let Some(observation) = &config.development_local_service_observation {
        observation.check(config)?;
        runtime.development_local_service_refusals = true;
    }
    if runtime.instance_allocator == InstanceAllocator::Pooling {
        // Capacity has passed checked aggregation across every cell class.
        // Keep the inactive on-demand pool setting at its historical default.
        runtime.pooling_maximum_instances = capacity.cells;
    }
    runtime.value_codec_limits.max_input_bytes = config.limits.maximum_payload_bytes;
    runtime.value_codec_limits.max_output_bytes = config.limits.maximum_payload_bytes;
    if config.engine.java_guest {
        runtime.install_java_guest();
    }
    install_stack_accounting(config, &mut runtime)?;
    if config.renderer_profile.is_some() {
        if config.renderer_profile != Some(latent_manifest::RendererProfile::AngularSsrComponentV1)
        {
            return Err(invalid("rendererProfile"));
        }
        runtime.install_angular_renderer();
    }
    if config.http_ingress.is_some() || config.renderer_profile.is_some() {
        if config.limits.maximum_payload_bytes < latent_ingress::http::MAX_WIRE_BYTES {
            return Err(invalid("limits.maximumPayloadBytes"));
        }
        // Explicit buffered HTTP profile; these settings participate in engine
        // identity before catalog compatibility or authenticated AOT loading.
        let mut limits = runtime.value_codec_limits;
        limits.max_nodes = latent_ingress::http::MAX_JSON_NODES;
        limits.max_string_bytes = 512 * 1024;
        limits.max_lifted_bytes = 64 * MIB;
        runtime.buffered_web_value_profile = Some(BufferedWebValueProfile {
            hostcall_fuel: 2 * MIB,
            limits,
        });
    }
    #[cfg(feature = "development-test-node")]
    if let Some(profile) = &config.development_preparation {
        profile.apply(config, &mut runtime)?;
    }
    runtime.validate().map_err(|_| invalid("wasmtime"))?;
    Ok(runtime)
}

fn install_stack_accounting(
    config: &NodeConfig,
    runtime: &mut WasmtimeConfig,
) -> Result<(), PlatformError> {
    if config.engine.activation_stack_accounting
        == super::model::EngineActivationStackAccounting::ActivationOwnedV1
    {
        if runtime.activation_runtime.is_none() {
            return Err(invalid(
                "engine.activationStackAccounting.activationRuntime",
            ));
        }
        // This selects the existing root-only affine byte/physical stack owner.
        // It installs no native-thread provider and creates no extra limit.
        runtime.owned_native_stacks = true;
    }
    let selected = match config.engine.threading_profile {
        super::model::EngineThreadingProfile::SingleThreaded => None,
        super::model::EngineThreadingProfile::CContext144SyncCooperativeV1 => {
            Some(latent_wasmtime::NativeThreadProfile::CContext144SyncCooperativeV1)
        }
        #[cfg(feature = "development-c-library-verification")]
        super::model::EngineThreadingProfile::CContext144LargeLibraryV1 => {
            Some(latent_wasmtime::NativeThreadProfile::CContext144LargeLibraryV1)
        }
        super::model::EngineThreadingProfile::RustContext40SyncCooperativeV1 => {
            Some(latent_wasmtime::NativeThreadProfile::RustContext40SyncCooperativeV1)
        }
        #[cfg(feature = "development-rust-http-combined")]
        super::model::EngineThreadingProfile::RustContext40CombinedHttpDiagnosticV1 => {
            Some(latent_wasmtime::NativeThreadProfile::RustContext40CombinedHttpDiagnosticV1)
        }
        #[cfg(feature = "development-rust-worker-http")]
        super::model::EngineThreadingProfile::RustContext40WorkerHttpV1 => {
            Some(latent_wasmtime::NativeThreadProfile::RustContext40WorkerHttpV1)
        }
    };
    if let Some(selected) = selected {
        let installation = config
            .providers
            .as_ref()
            .and_then(|p| p.activation_runtime.as_ref())
            .ok_or_else(|| invalid("engine.threadingProfile.activationRuntime"))?;
        if !installation.native_threads {
            return Err(invalid("engine.threadingProfile.nativeThreads"));
        }
        runtime.owned_native_stacks = true;
        runtime.owned_native_threads = true;
        runtime.native_thread_profile = selected;
    }
    Ok(())
}

pub(super) fn manager(config: &NodeConfig, capacity: &Capacity) -> LocalActivationManagerConfig {
    LocalActivationManagerConfig {
        requests: latent_activation::ActivationRequestLimits {
            maximum_identifier_bytes: IDENTIFIER_BYTES,
            maximum_context_bytes: CONTEXT_BYTES,
            maximum_input_bytes: config.limits.maximum_payload_bytes,
        },
        journal: LocalActivationJournalConfig {
            maximum_active: capacity.tracked_requests,
            maximum_terminal: config.retention.terminal_entries,
            maximum_record_bytes: JOURNAL_RECORD_BYTES,
            maximum_retained_bytes: config.retention.bytes,
            terminal_retention: Duration::from_millis(config.retention.terminal_ttl_millis),
        },
        maximum_cancellation_reason_bytes: 256,
        cleanup_grace: Duration::from_millis(100),
    }
}

pub(super) fn invocation(
    config: &NodeConfig,
    capacity: &Capacity,
) -> Result<InvocationLimits, PlatformError> {
    let budget = super::policy::budget(config, capacity.maximum_memory);
    let limits = InvocationLimits {
        budget_profile: config.budget_profile.profile(),
        max_child_calls: budget.child_calls,
        max_outbound_requests: budget.outbound_requests,
        max_state_read_bytes: budget.state_read_bytes,
        max_state_write_bytes: budget.state_write_bytes,
        max_effect_count: budget.effect_count,
        max_blob_read_bytes: budget.blob_read_bytes,
        max_blob_write_bytes: budget.blob_write_bytes,
        max_payload_bytes: config.limits.maximum_payload_bytes,
        max_id_bytes: IDENTIFIER_BYTES,
        max_cancel_reason_bytes: 256,
        max_timeout_millis: config.execution.maximum_wall_time_millis,
        max_cpu_fuel: config.execution.maximum_cpu_fuel,
        max_memory_bytes: capacity.maximum_memory,
        max_log_bytes: config.execution.maximum_log_bytes,
        ..InvocationLimits::default()
    };
    limits.validate().map_err(|_| invalid("invocation"))?;
    Ok(limits)
}

pub(super) fn management(
    config: &NodeConfig,
    invocation: &InvocationLimits,
) -> Result<ManagementLimits, PlatformError> {
    let limits = ManagementLimits {
        auth: invocation.clone(),
        max_request_bytes: config
            .limits
            .maximum_component_bytes
            .checked_add(4 * MIB)
            .ok_or_else(|| invalid("limits.maximumComponentBytes"))?,
        max_component_bytes: config.limits.maximum_component_bytes,
        max_id_bytes: IDENTIFIER_BYTES,
        // Artifact tokens are fixed 101 bytes; deployment tokens embed three
        // hex-encoded identifiers plus a fixed bounded protocol envelope.
        max_page_token_bytes: (64 + 6 * IDENTIFIER_BYTES).max(101),
        ..ManagementLimits::default()
    };
    limits.validate().map_err(|_| invalid("management"))?;
    Ok(limits)
}

fn preparation_documents(config: &NodeConfig) -> Result<usize, PlatformError> {
    // These are the same repository/codec defaults used by standalone startup.
    // The limit covers encoded inputs plus fixed reader/job allowance, not the
    // allocator's transient JSON decoder or Wasmtime compiler heap usage.
    latent_artifacts::DirectoryArtifactRepositoryConfig::default()
        .max_metadata_bytes
        .checked_add(latent_manifest::ManifestLimits::default().max_document_bytes)
        .and_then(|bytes| bytes.checked_add(64 * 1024))
        .and_then(|bytes| bytes.checked_mul(config.cache.preparations))
        .ok_or_else(|| invalid("cache.preparations"))
}
