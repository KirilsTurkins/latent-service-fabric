//! Explicit finite activation ownership installation. Configuration grants no
//! clock, scheduling, HTTP or stream authority and creates no language executor.
use latent_core::{activation_runtime::RuntimeLimits, ArtifactBlobDigest, PlatformError};
use serde::{Deserialize, Serialize};

use super::super::{model::EngineThreadingProfile, NodeConfig};
use super::{invalid, ConfiguredProviders, ProviderIdentity};

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ActivationRuntimeInstallation {
    pub identity: ProviderIdentity,
    pub limits: ActivationRuntimeLimits,
    #[serde(default)]
    pub native_threads: bool,
}

/// Every category is required, including deliberately disabled zero categories.
/// There is no default, implicit expansion or new activation budget dimension.
#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ActivationRuntimeLimits {
    pub tasks: u32,
    pub executors: u32,
    pub queued_work: u32,
    pub waits: u32,
    pub timers: u32,
    pub results: u32,
    pub native_owners: u32,
}

impl ActivationRuntimeInstallation {
    pub(super) fn validate_installation(
        &self,
        config: &NodeConfig,
        providers: &ConfiguredProviders,
    ) -> Result<(), PlatformError> {
        let native_profile = match config.engine.threading_profile {
            EngineThreadingProfile::CContext144SyncCooperativeV1
            | EngineThreadingProfile::RustContext40SyncCooperativeV1 => true,
            #[cfg(feature = "development-c-library-verification")]
            EngineThreadingProfile::CContext144LargeLibraryV1 => true,
            #[cfg(feature = "development-rust-http-combined")]
            EngineThreadingProfile::RustContext40CombinedHttpDiagnosticV1 => true,
            #[cfg(feature = "development-rust-worker-http")]
            EngineThreadingProfile::RustContext40WorkerHttpV1 => true,
            _ => false,
        };
        if self.native_threads && !native_profile {
            return Err(invalid("providers.activationRuntime.nativeThreads.profile"));
        }
        if config.security_profile != latent_wasmtime::ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid("providers.activationRuntime.securityProfile"));
        }
        self.identity.validate()?;
        self.runtime_limits()
            .validate()
            .map_err(|_| invalid("providers.activationRuntime.limits"))?;
        for identity in [
            providers.http.as_ref().map(|v| &v.identity),
            providers.outbound_streams.as_ref().map(|v| &v.identity),
            providers.http_streaming.as_ref().map(|v| &v.identity),
            providers.blob.as_ref().map(|v| &v.identity),
            providers.secrets.as_ref().map(|v| &v.identity),
            providers.metrics.as_ref().map(|v| &v.identity),
            providers.local_service.as_ref().map(|v| &v.identity),
            providers.events.as_ref().map(|v| &v.identity),
            providers.clock_monotonic.as_ref().map(|v| &v.identity),
            providers.clock_wall.as_ref().map(|v| &v.identity),
            providers.random.as_ref().map(|v| &v.identity),
        ]
        .into_iter()
        .flatten()
        {
            if identity.id == self.identity.id
                || (identity.tenant == self.identity.tenant
                    && identity.service == self.identity.service)
            {
                return Err(invalid("providers.identity"));
            }
        }
        Ok(())
    }

    pub(crate) const fn runtime_limits(&self) -> RuntimeLimits {
        RuntimeLimits {
            tasks: self.limits.tasks,
            executors: self.limits.executors,
            queued_work: self.limits.queued_work,
            waits: self.limits.waits,
            timers: self.limits.timers,
            results: self.limits.results,
            native_owners: self.limits.native_owners,
        }
    }

    /// Fixed interface/profile plus all operator limits define the immutable
    /// provider identity. The epoch remains a separately pinned currentness key.
    pub(crate) fn configuration_digest(&self) -> Result<ArtifactBlobDigest, PlatformError> {
        let document = latent_capabilities::broker::scalar_configuration::activation_configuration(
            self.limits,
            self.native_threads,
        );
        let bytes =
            serde_json::to_vec(&document).map_err(|_| invalid("providers.activationRuntime"))?;
        Ok(latent_artifacts::package::artifact_blob_digest(&bytes))
    }

    pub(crate) fn native_configuration_digest(&self) -> Result<ArtifactBlobDigest, PlatformError> {
        if !self.native_threads {
            return Err(invalid("providers.activationRuntime.nativeThreads"));
        }
        let bytes = serde_json::to_vec(&serde_json::json!({
            "formatVersion": 1, "capability": "latent:runtime-native/threads@0.1.0",
            "profile": "conservative-native-total-starts-v1", "operations": ["start"],
            "activationRuntimeConfiguration": self.configuration_digest()?.as_str(),
            "hostAbi": latent_core::host_profile::PHASE3_HOST_ABI_V6.id,
        }))
        .map_err(|_| invalid("providers.activationRuntime.nativeThreads"))?;
        Ok(latent_artifacts::package::artifact_blob_digest(&bytes))
    }
}
