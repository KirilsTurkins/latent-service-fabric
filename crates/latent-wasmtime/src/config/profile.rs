use latent_core::Metadata;

use super::{DispatchMode, InstanceAllocator, WasmtimeConfig, WASMTIME_VERSION};
use crate::WasmtimeEngineProfile;

impl WasmtimeConfig {
    #[cfg(test)]
    pub(crate) fn configuration_digest(&self, mode: DispatchMode) -> String {
        digest(&self.compatibility_fields(mode))
    }

    #[cfg(test)]
    pub(crate) fn profile(&self, mode: DispatchMode) -> WasmtimeEngineProfile {
        self.profile_with_runtime(mode, None)
    }

    pub(crate) fn profile_with_runtime(
        &self,
        mode: DispatchMode,
        runtime: Option<&latent_manifest::RuntimeCompatibilityProfile>,
    ) -> WasmtimeEngineProfile {
        let mut configuration = self.compatibility_fields(mode);
        if let Some(runtime) = runtime {
            let fingerprint = format!("{:x}", latent_core::digest::HexDigest(runtime.digest()));
            configuration.insert("runtime-compatibility-digest".into(), fingerprint);
        }
        configuration.insert("configuration-digest".to_owned(), digest(&configuration));
        WasmtimeEngineProfile {
            id: mode.backend_id().to_owned(),
            wasmtime_version: WASMTIME_VERSION.to_owned(),
            target_triple: self.target_triple.clone(),
            cpu_feature_set: self.cpu_feature_set.clone(),
            pooling_allocator: matches!(self.instance_allocator, InstanceAllocator::Pooling),
            copy_on_write_images: self.copy_on_write_images,
            async_support: true,
            fuel_enabled: true,
            epoch_interruption_enabled: true,
            configuration,
        }
    }

    fn compatibility_fields(&self, mode: DispatchMode) -> Metadata {
        let mut fields = Metadata::from([
            ("component-model".to_owned(), "enabled".to_owned()),
            ("component-model-async".to_owned(), "enabled".to_owned()),
            ("fuel".to_owned(), "enabled".to_owned()),
            ("epoch-interruption".to_owned(), "enabled".to_owned()),
            (
                "memory-accounting".to_owned(),
                "aggregate-linear-memory".to_owned(),
            ),
            ("ambient-wasi-authority".to_owned(), "none".to_owned()),
            (
                "cpu-feature-policy".to_owned(),
                "native-host-detection".to_owned(),
            ),
            ("dispatch-policy".to_owned(), mode.backend_id().to_owned()),
            ("target".to_owned(), self.target_triple.clone()),
            ("cpu".to_owned(), self.cpu_feature_set.clone()),
            (
                "instance-allocation-strategy".to_owned(),
                self.instance_allocator.name().to_owned(),
            ),
            (
                "copy-on-write-images".to_owned(),
                self.copy_on_write_images.to_string(),
            ),
            (
                "prepared-cache-enabled".to_owned(),
                self.prepared_cache_enabled.to_string(),
            ),
            (
                "hostcall-fuel".to_owned(),
                match mode {
                    DispatchMode::Generic => "configured-bounded-transfer-v1",
                    DispatchMode::Phase0 => "per-call-echo-world-max-transfer",
                }
                .to_owned(),
            ),
            ("value-codec".to_owned(), "canonical-json-v1".to_owned()),
            (
                "dynamic-value-memory".to_owned(),
                wasmtime::component::DYNAMIC_VALUE_MEMORY_COHORT.to_owned(),
            ),
        ]);
        self.include_resource_policy(&mut fields);
        self.include_engine_policy(&mut fields);
        #[cfg(feature = "development-test-host")]
        if self.development_numeric_trap_observation {
            fields.insert("development-numeric-trap-frames".into(), "16".into());
        }
        if self.owned_native_stacks {
            fields.insert(
                "native-stack-accounting".into(),
                "original-lease-physical-drop-v1".into(),
            );
        }
        if self.owned_native_threads {
            fields.insert(
                "component-thread-authentication".into(),
                self.native_thread_profile.name().into(),
            );
            fields.insert(
                "native-thread-root-abi".into(),
                match self.native_thread_profile {
                    super::NativeThreadProfile::RustContext40SoleConsumerOneTaskStartV1 => {
                        "async-stackful-v1"
                    }
                    super::NativeThreadProfile::CContext144SyncCooperativeV1 => {
                        "sync-cooperative-c-abi-v1"
                    }
                    #[cfg(feature = "development-c-library-verification")]
                    super::NativeThreadProfile::CContext144LargeLibraryV1 => {
                        "sync-cooperative-c-abi-v1"
                    }
                    super::NativeThreadProfile::RustContext40SyncCooperativeV1 => {
                        "sync-cooperative-rust-abi-v1"
                    }
                    #[cfg(feature = "development-rust-http-combined")]
                    super::NativeThreadProfile::RustContext40CombinedHttpDiagnosticV1 => {
                        "sync-cooperative-rust-abi-v1"
                    }
                    #[cfg(feature = "development-rust-worker-http")]
                    super::NativeThreadProfile::RustContext40WorkerHttpV1 => {
                        "sync-cooperative-rust-abi-v1"
                    }
                }
                .into(),
            );
            fields.insert(
                "native-thread-profile".into(),
                crate::host::native::PROFILE.into(),
            );
            fields.insert(
                "native-thread-metadata-escrow".into(),
                crate::native_stacks::CHILD_METADATA_ESCROW.to_string(),
            );
        }
        if let Some(limits) = self.activation_runtime {
            fields.insert(
                "activation-import-cancellation".into(),
                "subtask-cancel-async-v1".into(),
            );
            fields.insert(
                "activation-runtime-profile".into(),
                latent_core::activation_runtime::PROFILE.into(),
            );
            fields.insert("activation-runtime-limits".into(), format!("{limits:?}"));
        }
        if mode == DispatchMode::Generic {
            if self.angular_renderer {
                fields.insert(
                    "renderer-profile-digest".into(),
                    latent_manifest::RendererRequirement::angular().profile_digest,
                );
            }
            fields.insert(
                "execution-isolation-profile".into(),
                self.execution_isolation_profile.name().into(),
            );
            let abi = if self.nonblocking_outbound_streams {
                fields.insert(
                    "http-phase-timing".into(),
                    self.http_phase_timing.to_string(),
                );
                if self.named_outbound_ipv4 {
                    latent_core::PHASE3_HOST_ABI_V9
                } else {
                    latent_core::PHASE3_HOST_ABI_V8
                }
            } else if self.http_phase_timing {
                latent_core::PHASE3_HOST_ABI_V7
            } else if self.owned_native_threads {
                latent_core::PHASE3_HOST_ABI_V6
            } else {
                latent_core::PHASE3_HOST_ABI_CURRENT
            };
            let abi_digest = if self.nonblocking_outbound_streams
                || self.http_phase_timing
                || self.owned_native_threads
            {
                crate::bindings::host_abi_digest_for(abi)
            } else {
                crate::bindings::host_abi_digest()
            };
            fields.insert("host-abi-profile".into(), abi.id.into());
            fields.insert(
                "host-abi-digest".into(),
                format!("{:x}", latent_core::digest::HexDigest(abi_digest)),
            );
            if self.transactional_state {
                fields.insert(
                    "transaction-host-profile".into(),
                    latent_core::PHASE4_HOST_ABI_V1.id.into(),
                );
                fields.insert(
                    "transaction-host-digest".into(),
                    latent_manifest::phase4_host_abi_digest(),
                );
            }
            for (name, value) in [
                ("compiler-workers", self.effective_compiler_workers()),
                (
                    "maximum-preparation-waiters",
                    self.maximum_preparation_waiters,
                ),
                (
                    "maximum-waiters-per-preparation",
                    self.maximum_waiters_per_preparation,
                ),
                (
                    "maximum-ready-preparations",
                    self.maximum_ready_preparations,
                ),
                (
                    "maximum-preparation-document-bytes",
                    self.maximum_preparation_document_bytes,
                ),
            ] {
                fields.insert(name.to_owned(), value.to_string());
            }
        }
        self.include_value_policy(&mut fields);
        #[cfg(feature = "development-clock-fixture")]
        if let Some(readings) = self.development_clock_readings {
            fields.insert(
                "development-clock-fixture".into(),
                format!(
                    "fixed-v1:{}:{}",
                    readings.monotonic_nanos, readings.wall_unix_millis
                ),
            );
        }
        #[cfg(feature = "development-local-service-fixture")]
        if self.development_local_service_refusals {
            fields.insert(
                "development-local-service-refusals".into(),
                "first-per-activation-v1".into(),
            );
        }
        self.context_policy.append_profile_fields(&mut fields);
        fields
    }

    fn include_resource_policy(&self, fields: &mut Metadata) {
        macro_rules! include {
            ($name:literal, $value:expr) => {
                fields.insert($name.to_owned(), $value.to_string());
            };
        }
        include!("maximum-component-bytes", self.maximum_component_bytes);
        include!("maximum-memory-bytes", self.maximum_memory_bytes);
        include!("maximum-fuel", self.maximum_fuel);
        fields.insert(
            "fuel-async-yield-interval".to_owned(),
            self.fuel_async_yield_interval
                .map_or_else(|| "disabled".to_owned(), |interval| interval.to_string()),
        );
        include!("maximum-wasm-stack-bytes", self.maximum_wasm_stack_bytes);
        include!("async-stack-bytes", self.async_stack_bytes);
        include!(
            "prepared-cache-maximum-entries",
            self.prepared_cache_maximum_entries
        );
        include!(
            "prepared-cache-maximum-source-bytes",
            self.prepared_cache_maximum_source_bytes
        );
        include!(
            "prepared-cache-maximum-metadata-bytes",
            self.prepared_cache_maximum_metadata_bytes
        );
        include!(
            "prepared-cache-maximum-compiled-image-bytes",
            self.prepared_cache_maximum_compiled_image_bytes
        );
        include!(
            "maximum-artifact-metadata-bytes",
            self.maximum_artifact_metadata_bytes
        );
        include!(
            "maximum-concurrent-preparations",
            self.maximum_concurrent_preparations
        );
        include!("maximum-active-instances", self.maximum_active_instances);
        include!(
            "maximum-instances-per-store",
            self.maximum_instances_per_store
        );
        include!(
            "maximum-memories-per-store",
            self.maximum_memories_per_store
        );
        include!("maximum-tables-per-store", self.maximum_tables_per_store);
        include!("maximum-table-elements", self.maximum_table_elements);
        include!(
            "invocation-log-maximum-entries",
            self.invocation_log_maximum_entries
        );
        include!(
            "invocation-log-maximum-bytes",
            self.invocation_log_maximum_bytes
        );
        include!(
            "retained-log-maximum-entries",
            self.retained_log_maximum_entries
        );
        include!(
            "retained-log-maximum-bytes",
            self.retained_log_maximum_bytes
        );
        include!("epoch-ticks", self.epoch_deadline_ticks);
        include!(
            "epoch-tick-interval-millis",
            self.epoch_tick_interval_millis
        );
        include!("pooling-maximum-instances", self.pooling_maximum_instances);
        include!(
            "pooling-maximum-component-instance-bytes",
            self.pooling_maximum_component_instance_bytes
        );
        include!(
            "pooling-maximum-core-instance-bytes",
            self.pooling_maximum_core_instance_bytes
        );
        include!(
            "pooling-maximum-core-instances-per-component",
            self.pooling_maximum_core_instances_per_component
        );
        include!(
            "pooling-maximum-memories-per-component",
            self.pooling_maximum_memories_per_component
        );
        include!(
            "pooling-maximum-tables-per-component",
            self.pooling_maximum_tables_per_component
        );
        include!("hostcall-fuel-bytes", self.hostcall_fuel);
    }

    fn include_value_policy(&self, fields: &mut Metadata) {
        macro_rules! include {
            ($name:literal, $value:expr) => {
                fields.insert($name.to_owned(), $value.to_string());
            };
        }
        let values = self.value_codec_limits;
        include!("value-max-input-bytes", values.max_input_bytes);
        include!("value-max-output-bytes", values.max_output_bytes);
        include!("value-max-depth", values.max_depth);
        include!("value-max-nodes", values.max_nodes);
        include!("value-max-string-bytes", values.max_string_bytes);
        include!("value-max-collection-items", values.max_collection_items);
        include!("value-max-type-nodes", values.max_type_nodes);
        include!("value-max-type-name-bytes", values.max_type_name_bytes);
        include!("value-max-lifted-bytes", values.max_lifted_bytes);
        include!(
            "value-max-decoded-value-bytes",
            values.max_decoded_value_bytes
        );
        // Selection is an authenticated component-surface decision, not a
        // caller hint. Both policies and the selection version bind every
        // prepared/native artifact even when the selected component is small.
        include!("value-profile-selection", "actual-web-export-v1");
        include!("structural-type-imports", "resource-free-values-v1");
        if let Some(web) = self.buffered_web_value_profile {
            include!("buffered-web-profile", "bounded-buffered-web-v1");
            include!("buffered-web-hostcall-fuel", web.hostcall_fuel);
            include!("buffered-web-max-input-bytes", web.limits.max_input_bytes);
            include!("buffered-web-max-output-bytes", web.limits.max_output_bytes);
            include!("buffered-web-max-depth", web.limits.max_depth);
            include!("buffered-web-max-nodes", web.limits.max_nodes);
            include!("buffered-web-max-string-bytes", web.limits.max_string_bytes);
            include!(
                "buffered-web-max-collection-items",
                web.limits.max_collection_items
            );
            include!("buffered-web-max-type-nodes", web.limits.max_type_nodes);
            include!(
                "buffered-web-max-type-name-bytes",
                web.limits.max_type_name_bytes
            );
            include!("buffered-web-max-lifted-bytes", web.limits.max_lifted_bytes);
            include!(
                "buffered-web-max-decoded-value-bytes",
                web.limits.max_decoded_value_bytes
            );
        } else {
            include!("buffered-web-profile", "absent");
        }
    }
}

fn digest(fields: &Metadata) -> String {
    let mut digest = blake3::Hasher::new();
    digest.update(b"latent-wasmtime-policy-v1");
    for (name, value) in fields {
        // Length framing prevents labels containing separators from aliasing.
        digest.update(&(name.len() as u64).to_le_bytes());
        digest.update(name.as_bytes());
        digest.update(&(value.len() as u64).to_le_bytes());
        digest.update(value.as_bytes());
    }
    format!("blake3:{}", digest.finalize().to_hex())
}
