use std::path::{Path, PathBuf};

use latent_control_store::bindings::BindingDefinition;
use latent_core::{BudgetProfile, PlatformError};
use latent_manifest::{BindingMode, JsonManifestCodec, ManifestCodec};
use serde::{Deserialize, Deserializer};

use super::{invalid, NodeConfig};

#[path = "providers/secrets.rs"]
mod secrets;
pub use secrets::SecretInstallation;
#[path = "providers/metrics.rs"]
mod metrics;
pub use metrics::MetricsInstallation;
#[path = "providers/local_service.rs"]
mod local_service;
pub use local_service::LocalServiceInstallation;
#[path = "providers/events.rs"]
mod events;
pub use events::EventInstallation;
#[path = "providers/streams.rs"]
mod streams;
pub use streams::StreamInstallation;
#[path = "providers/http.rs"]
mod http;
#[path = "providers/http_streaming.rs"]
mod http_streaming;
pub use http_streaming::HttpStreamingInstallation;
#[path = "providers/activation_runtime.rs"]
mod activation_runtime;
pub use activation_runtime::{ActivationRuntimeInstallation, ActivationRuntimeLimits};
#[path = "providers/scalar_aliases.rs"]
mod scalar_aliases;
pub use scalar_aliases::ScalarAlias;

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ConfiguredProviders {
    pub format_version: u32,
    #[serde(default, deserialize_with = "present")]
    pub http: Option<HttpInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub outbound_streams: Option<StreamInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub http_streaming: Option<HttpStreamingInstallation>,
    /// Additional independent installations; all share the original node ceilings.
    #[serde(default)]
    pub additional_http_streaming: Vec<HttpStreamingInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub activation_runtime: Option<ActivationRuntimeInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub blob: Option<BlobInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub secrets: Option<SecretInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub metrics: Option<MetricsInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub local_service: Option<LocalServiceInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub events: Option<EventInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub clock_monotonic: Option<ScalarInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub clock_wall: Option<ScalarInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub random: Option<ScalarInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub context: Option<ScalarInstallation>,
    #[serde(default, deserialize_with = "present")]
    pub log: Option<ScalarInstallation>,
    #[serde(default)]
    pub scalar_aliases: Vec<ScalarAlias>,
    pub bindings: Vec<HostBinding>,
}

impl ConfiguredProviders {
    /// The incoming consumer shares the node broker even when no guest-facing
    /// provider was configured. This installs no guest bindings or providers.
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    pub(crate) fn incoming_only() -> Self {
        Self {
            format_version: 1,
            http: None,
            outbound_streams: None,
            http_streaming: None,
            additional_http_streaming: Vec::new(),
            activation_runtime: None,
            blob: None,
            secrets: None,
            metrics: None,
            local_service: None,
            events: None,
            clock_monotonic: None,
            clock_wall: None,
            random: None,
            context: None,
            log: None,
            scalar_aliases: Vec::new(),
            bindings: Vec::new(),
        }
    }
}

/// Explicit node-owned scalar installation. Limits and implementation are fixed
/// by the maintained profile; configuration cannot inject a test provider.
#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ScalarInstallation {
    pub identity: ProviderIdentity,
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProviderIdentity {
    pub id: String,
    pub tenant: String,
    pub service: String,
    pub epoch: u64,
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct HttpInstallation {
    pub identity: ProviderIdentity,
    pub configuration: latent_http::HttpProviderConfig,
    #[serde(default, deserialize_with = "present")]
    pub credential_directory: Option<PathBuf>,
    #[serde(default)]
    pub credentials: Vec<ProviderSecretFile>,
    #[serde(default)]
    pub deferred: Vec<latent_http::deferred::QualifiedHttpEndpoint>,
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProviderSecretFile {
    pub reference: String,
    pub file: String,
    pub destination: usize,
    pub header: String,
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct BlobInstallation {
    pub identity: ProviderIdentity,
    pub namespace: String,
    #[serde(default)]
    pub durable_retention: bool,
}

#[derive(Clone, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct HostBinding {
    pub name: String,
    pub tenant: String,
    pub consumer_service: String,
    pub provider_service: String,
    pub contract: String,
    pub provider_binding: String,
    #[serde(default, deserialize_with = "present")]
    pub route: Option<String>,
}

pub(super) fn present<'de, Document: Deserialize<'de>, Input: Deserializer<'de>>(
    input: Input,
) -> Result<Option<Document>, Input::Error> {
    Document::deserialize(input).map(Some)
}

pub(super) fn derive(
    config: &NodeConfig,
) -> Result<Option<Box<ConfiguredProviders>>, PlatformError> {
    let Some(providers) = &config.providers else {
        return Ok(None);
    };
    if !config.credentials_from_protected_file
        || !cfg!(all(target_os = "linux", target_arch = "x86_64"))
        || config.capability_policies.is_none()
        || config.audit.is_none()
        || !matches!(
            config.budget_profile.profile(),
            BudgetProfile::Phase3 | BudgetProfile::Phase4
        )
        || providers.format_version != 1
        || providers.no_installations()
        || (providers.bindings.is_empty() && !providers.has_stateful_deferred_provider(config))
        || providers.bindings.capacity() > 16
    {
        return Err(invalid("providers"));
    }
    if let Some(streams) = &providers.outbound_streams {
        streams.validate_installation(providers)?;
    }
    if let Some(http) = &providers.http {
        http.validate_installation()?;
    }
    providers.validate_http_streaming_installations()?;
    if let Some(runtime) = &providers.activation_runtime {
        let native_profile = match config.engine.threading_profile {
            super::model::EngineThreadingProfile::CContext144SyncCooperativeV1
            | super::model::EngineThreadingProfile::RustContext40SyncCooperativeV1 => true,
            #[cfg(feature = "development-rust-http-combined")]
            super::model::EngineThreadingProfile::RustContext40CombinedHttpDiagnosticV1 => true,
            _ => false,
        };
        if runtime.native_threads && !native_profile {
            return Err(invalid("providers.activationRuntime.nativeThreads.profile"));
        }
        if config.security_profile != latent_wasmtime::ExecutionIsolationProfile::LocalExperimental
        {
            return Err(invalid("providers.activationRuntime.securityProfile"));
        }
        runtime.validate_installation(providers)?;
    }
    if let Some(blob) = &providers.blob {
        blob.identity.validate()?;
        if blob.durable_retention && config.state.is_none() {
            return Err(invalid("providers.blob.durableRetention"));
        }
        if !token(&blob.namespace, 128) {
            return Err(invalid("providers.blob.namespace"));
        }
        if providers.http.as_ref().is_some_and(|http| {
            http.identity.id == blob.identity.id
                || (http.identity.tenant == blob.identity.tenant
                    && http.identity.service == blob.identity.service)
        }) {
            return Err(invalid("providers.identity"));
        }
    }
    if let Some(secrets) = &providers.secrets {
        secrets.validate()?;
        for identity in [
            providers.http.as_ref().map(|v| &v.identity),
            providers.http_streaming.as_ref().map(|v| &v.identity),
            providers.blob.as_ref().map(|v| &v.identity),
        ]
        .into_iter()
        .flatten()
        {
            if identity.id == secrets.identity.id
                || (identity.tenant == secrets.identity.tenant
                    && identity.service == secrets.identity.service)
            {
                return Err(invalid("providers.identity"));
            }
        }
    }
    if let Some(metrics) = &providers.metrics {
        metrics.validate()?;
    }
    if let Some(local) = &providers.local_service {
        local.validate_installation(providers)?;
    }
    if let Some(events) = &providers.events {
        events.validate_installation(providers)?;
    }
    for scalar in [
        &providers.clock_monotonic,
        &providers.clock_wall,
        &providers.random,
        &providers.context,
        &providers.log,
    ]
    .into_iter()
    .flatten()
    {
        scalar.identity.validate()?;
    }
    providers.definitions()?;
    Ok(Some(Box::new(providers.clone())))
}

impl ProviderIdentity {
    fn validate(&self) -> Result<(), PlatformError> {
        if !token(&self.id, 128)
            || !token(&self.tenant, 128)
            || !token(&self.service, 128)
            || self.epoch == 0
            || self.id.contains(['/', '\\', ':'])
            || matches!(self.id.as_str(), "." | "..")
        {
            return Err(invalid("providers.identity"));
        }
        Ok(())
    }
}

impl ConfiguredProviders {
    fn has_stateful_deferred_provider(&self, config: &NodeConfig) -> bool {
        matches!(config.budget_profile.profile(), BudgetProfile::Phase4)
            && config.state.is_some()
            && (self
                .http
                .as_ref()
                .is_some_and(|http| !http.deferred.is_empty())
                || self
                    .events
                    .as_ref()
                    .is_some_and(|events| !events.deferred.is_empty()))
    }

    fn no_installations(&self) -> bool {
        self.http.is_none()
            && self.activation_runtime.is_none()
            && self.outbound_streams.is_none()
            && self.http_streaming.is_none()
            && self.additional_http_streaming.is_empty()
            && self.activation_runtime.is_none()
            && self.blob.is_none()
            && self.secrets.is_none()
            && self.metrics.is_none()
            && self.local_service.is_none()
            && self.events.is_none()
            && self.clock_monotonic.is_none()
            && self.clock_wall.is_none()
            && self.random.is_none()
            && self.context.is_none()
            && self.log.is_none()
    }

    pub(crate) fn definitions(&self) -> Result<Vec<BindingDefinition>, PlatformError> {
        self.validate_scalar_aliases()?;
        self.bindings.iter().enumerate().map(|(index, binding)| {
            if [&binding.name, &binding.tenant, &binding.consumer_service,
                &binding.provider_service, &binding.provider_binding, &binding.contract]
                .iter().any(|value| !token(value, 128))
                || binding.route.as_ref().is_some_and(|route| !token(route, 128))
                || self.bindings[..index].iter().any(|previous| {
                    previous.tenant == binding.tenant && previous.name == binding.name
                })
            {
                return Err(invalid("providers.bindings"));
            }
            let installed = match binding.contract.as_str() {
                "latent:http/client@0.2.0" => self.http.as_ref().map(|http| &http.identity),
                "latent:network/streams@0.1.0" => self.outbound_streams.as_ref().map(|v| &v.identity),
                "latent:http/streaming@0.3.0" => self.http_streaming_binding(binding, false),
                "latent:http/phase-timing@0.4.0" => self.http_streaming_binding(binding, true),
                latent_core::activation_runtime::CAPABILITY => self.activation_runtime.as_ref().map(|runtime| &runtime.identity),
                "latent:runtime-native/threads@0.1.0" => self.activation_runtime.as_ref().filter(|r| r.native_threads).map(|r| &r.identity),
                "latent:blob/blob@0.2.0" => self.blob.as_ref().map(|blob| &blob.identity),
                "latent:secrets/reader@0.1.0" => self.secrets.as_ref().map(|v| &v.identity),
                "latent:telemetry/custom@0.1.0" => self.metrics.as_ref().map(|v| &v.identity),
                "latent:service/invoke@0.1.0" => self.local_service.as_ref().map(|v| &v.identity),
                "latent:events/publisher@0.2.0" => self.events.as_ref().map(|v| &v.identity),
                "latent:clock/monotonic@0.1.0" => self.clock_monotonic.as_ref().map(|v| &v.identity),
                "latent:clock/wall@0.1.0" => self.clock_wall.as_ref().map(|v| &v.identity),
                "latent:random/random@0.1.0" => self.random.as_ref().map(|v| &v.identity),
                "latent:context/context@0.1.0" => self.context.as_ref().map(|v| &v.identity),
                "latent:log/log@0.1.0" => self.log.as_ref().map(|v| &v.identity),
                _ => None,
            };
            let installed = self.scalar_alias_binding(binding)?.or(installed)
                .ok_or_else(|| invalid("providers.bindings.contract"))?;
            if installed.tenant != binding.tenant || installed.service != binding.provider_service {
                return Err(invalid("providers.bindings.scope"));
            }
            let mut consumer = serde_json::json!({"service":binding.consumer_service,"contract":binding.contract});
            if let Some(route) = &binding.route {
                consumer["route"] = serde_json::json!(route);
            }
            let (provider, mode, allowed) = if binding.contract == latent_capabilities::broker::SERVICE_INVOCATION_CAPABILITY {
                let local = self.local_service.as_ref().ok_or_else(|| invalid("providers.localService"))?;
                local.validate()?;
                if binding.consumer_service == local.identity.service {
                    return Err(invalid("providers.localService.selfBinding"));
                }
                (serde_json::json!({"service":local.identity.service,"contract":local.contract,"route":local.deployment}),
                    "isolated-local", BindingMode::IsolatedLocal)
            } else {
                (serde_json::json!({"service":binding.provider_service,"contract":binding.contract}), "host", BindingMode::Host)
            };
            let document = serde_json::json!({"apiVersion":latent_manifest::MANIFEST_API_VERSION,
                "kind":"Binding","metadata":{"name":binding.name,"tenant":binding.tenant},
                "spec":{"consumer":consumer,"provider":provider,"mode":mode}});
            let bytes = serde_json::to_vec(&document).map_err(|_| invalid("providers.bindings"))?;
            Ok(BindingDefinition {
                manifest: JsonManifestCodec::default().decode_binding(&bytes)
                    .map_err(|_| invalid("providers.bindings"))?,
                provider_binding_id: binding.provider_binding.clone(),
                allowed_modes: vec![allowed],
                restriction_json: br#"{"operations":[]}"#.to_vec(),
            })
        }).collect()
    }
}

pub(super) fn anchor(config: &mut ConfiguredProviders, parent: &Path) -> Result<(), PlatformError> {
    if let Some(streams) = &mut config.outbound_streams {
        streams.anchor(parent)?;
    }
    for http in config
        .http_streaming
        .iter_mut()
        .chain(&mut config.additional_http_streaming)
    {
        http.anchor(parent)?;
    }
    if let Some(events) = &mut config.events {
        events.anchor(parent)?;
    }
    if let Some(secrets) = &mut config.secrets {
        secrets.anchor(parent)?;
    }
    if let Some(directory) = config
        .http
        .as_mut()
        .and_then(|http| http.credential_directory.as_mut())
    {
        if directory.as_os_str().is_empty() || directory.as_os_str().len() > 4096 {
            return Err(invalid("providers.http.credentialDirectory"));
        }
        if directory.is_relative() {
            *directory = parent
                .canonicalize()
                .map_err(|_| invalid("configurationPath"))?
                .join(&*directory);
        }
    }
    Ok(())
}

fn validate_http_credentials(
    configuration: &latent_http::HttpProviderConfig,
    has_directory: bool,
    credentials: &Vec<ProviderSecretFile>,
    field: &'static str,
) -> Result<(), PlatformError> {
    if credentials.capacity() > 8 || has_directory == credentials.is_empty() {
        return Err(invalid(field));
    }
    for (index, credential) in credentials.iter().enumerate() {
        if !token(&credential.reference, 128)
            || !token(&credential.file, 128)
            || credential.file.contains(['/', '\\', ':'])
            || matches!(credential.file.as_str(), "." | "..")
            || !token(&credential.header, 64)
            || credential.destination >= configuration.destinations.len()
            || credentials[..index].iter().any(|previous| {
                previous.reference == credential.reference
                    || previous.destination == credential.destination
            })
        {
            return Err(invalid(field));
        }
    }
    Ok(())
}

fn token(value: &String, maximum: usize) -> bool {
    !value.is_empty()
        && value.capacity() <= maximum
        && value
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || b"-_.:/@".contains(&byte))
}
