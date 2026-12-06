//! Native helper composition opens the real current catalogs without transport.
use super::{Catalogs, StandaloneNode};
use crate::{
    config::NodeSettings,
    standalone::{state, transport, NativeRecoveryReport, NativeRecoveryRequest},
};
use latent_core::{PlatformError, PrincipalKind, TenantId};
use std::sync::Arc;

mod retirement;

impl StandaloneNode {
    pub async fn inspect_configured_http_effects(
        settings: NodeSettings,
        control_runtime: tokio::runtime::Handle,
    ) -> Result<state::ConfiguredHttpEffectInspection, PlatformError> {
        use latent_core::native_capacity::{
            NativeAdmissionClass, NativeBufferClass, NativeReservationRequest,
        };
        use latent_effects::runtime::DeferredEffectAdapter;
        let catalogs = Catalogs::open_with_control(&settings, &control_runtime).await?;
        let bootstrap = catalogs.state.as_ref().ok_or_else(super::mode_error)?;
        let original = Arc::new(
            bootstrap
                .native
                .reserve(
                    NativeAdmissionClass::Recovery,
                    NativeReservationRequest {
                        response_bytes: 1024 * 1024,
                        ..NativeReservationRequest::default()
                    },
                    bootstrap.deadline,
                )
                .map_err(|_| super::mode_error())?,
        );
        let response = original
            .reserve_buffer(NativeBufferClass::Response, 1024 * 1024)
            .map_err(|_| super::mode_error())?;
        let adapters = match (
            catalogs.providers.as_deref(),
            settings
                .providers
                .as_ref()
                .and_then(|providers| providers.http.as_ref()),
        ) {
            (Some(provider), Some(http)) => provider
                .typed_deferred_http_adapters(http, Arc::new(state::inspection::UnadmittedTime))?,
            (_, None) => Vec::new(),
            _ => return Err(super::mode_error()),
        };
        let rows = adapters
            .iter()
            .map(|adapter| state::inspection::ConfiguredHttpEffectProfile {
                endpoint_incarnation: adapter.endpoint().endpoint_incarnation.clone(),
                profile: adapter.profile().clone(),
            })
            .collect();
        drop(adapters);
        let report = state::ConfiguredHttpEffectInspection {
            schema_version: "latent.configured-http-effect-inspection.v1",
            adapters: rows,
            response,
        };
        #[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
        retirement::observe_inspection(&catalogs, &report.response);
        if !catalogs.retire_recovery(&settings).await {
            return Err(super::mode_error());
        }
        Ok(report)
    }

    /// Inspect only the installed event provider profile; this does not grant dispatch.
    pub async fn inspect_configured_event_effects(
        settings: NodeSettings,
        control_runtime: tokio::runtime::Handle,
    ) -> Result<state::ConfiguredEventEffectInspection, PlatformError> {
        use latent_core::native_capacity::{
            NativeAdmissionClass, NativeBufferClass, NativeReservationRequest,
        };
        let catalogs = Catalogs::open_with_control(&settings, &control_runtime).await?;
        let report = (|| {
            let bootstrap = catalogs.state.as_ref().ok_or_else(super::mode_error)?;
            let original = Arc::new(
                bootstrap
                    .native
                    .reserve(
                        NativeAdmissionClass::Recovery,
                        NativeReservationRequest {
                            response_bytes: 1024 * 1024,
                            ..NativeReservationRequest::default()
                        },
                        bootstrap.deadline,
                    )
                    .map_err(|_| super::mode_error())?,
            );
            let response = original
                .reserve_buffer(NativeBufferClass::Response, 1024 * 1024)
                .map_err(|_| super::mode_error())?;
            #[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
            retirement::observe_inspection(&catalogs, &response);
            let adapters = match (
                catalogs.providers.as_deref(),
                settings
                    .providers
                    .as_ref()
                    .and_then(|providers| providers.events.as_ref()),
            ) {
                (Some(provider), Some(events)) => provider.typed_deferred_event_adapters(
                    events,
                    Arc::new(state::inspection::UnadmittedTime),
                )?,
                (_, None) => Vec::new(),
                _ => return Err(super::mode_error()),
            };
            let rows = adapters
                .iter()
                .map(|adapter| state::inspection::configured_event(adapter))
                .collect();
            drop(adapters);
            let report = state::ConfiguredEventEffectInspection {
                schema_version: "latent.configured-event-effect-inspection.v1",
                adapters: rows,
                response,
            };
            Ok::<_, PlatformError>(report)
        })();
        if !catalogs.retire_recovery(&settings).await {
            return Err(super::mode_error());
        }
        report
    }

    pub async fn inspect_transaction_hosts(
        settings: NodeSettings,
        control_runtime: tokio::runtime::Handle,
    ) -> Result<state::NativeTransactionHostInspection, PlatformError> {
        let configuration = settings.state.as_ref().ok_or_else(super::mode_error)?;
        let catalogs = Catalogs::open_with_control(&settings, &control_runtime).await?;
        let report =
            Self::capture_transaction_hosts(&settings, configuration, &catalogs, &control_runtime)
                .await;
        let retired = catalogs.retire_recovery(&settings).await;
        report.and_then(|report| {
            if retired {
                Ok(report)
            } else {
                Err(state::inspection::host_failure(
                    "catalog-retirement-unconfirmed",
                ))
            }
        })
    }

    #[expect(
        clippy::too_many_lines,
        reason = "Keep the exact signed capture and native response reservation in one visible scope"
    )]
    async fn capture_transaction_hosts(
        settings: &NodeSettings,
        configuration: &crate::config::state::StateSettings,
        catalogs: &Catalogs,
        control_runtime: &tokio::runtime::Handle,
    ) -> Result<state::NativeTransactionHostInspection, PlatformError> {
        use latent_core::native_capacity::{
            NativeAdmissionClass, NativeBufferClass, NativeReservationRequest,
        };
        let (profile, digest) = configuration
            .store
            .inspection_profile()
            .map_err(|_| super::mode_error())?;
        let (http_callers, transport_callers) = state::inspection::callers(settings)?;
        let trigger_callers = state::inspection::trigger_callers(settings)?;
        let bootstrap = catalogs.state.as_ref().ok_or_else(super::mode_error)?;
        let original = Arc::new(
            bootstrap
                .native
                .reserve(
                    NativeAdmissionClass::Recovery,
                    NativeReservationRequest {
                        request_bytes: 32 * 1024,
                        work_bytes: 6 * 1024 * 1024,
                        response_bytes: 8 * 1024 * 1024,
                    },
                    bootstrap.deadline,
                )
                .map_err(|_| super::mode_error())?,
        );
        let response = original
            .reserve_buffer(NativeBufferClass::Response, 1024 * 1024)
            .map_err(|_| super::mode_error())?;
        let adapters = match (
            catalogs.providers.as_deref(),
            settings
                .providers
                .as_ref()
                .and_then(|providers| providers.http.as_ref()),
        ) {
            (Some(provider), Some(http)) => provider
                .typed_deferred_http_adapters(http, Arc::new(state::inspection::UnadmittedTime))?,
            (_, None) => Vec::new(),
            _ => return Err(super::mode_error()),
        };
        let event_adapters = match (
            catalogs.providers.as_deref(),
            settings
                .providers
                .as_ref()
                .and_then(|providers| providers.events.as_ref()),
        ) {
            (Some(provider), Some(events)) => provider.typed_deferred_event_adapters(
                events,
                Arc::new(state::inspection::UnadmittedTime),
            )?,
            (_, None) => Vec::new(),
            _ => return Err(super::mode_error()),
        };
        let repository = Arc::clone(&catalogs.artifacts);
        let operations = configuration.operations.clone();
        let native = bootstrap.native.clone();
        let worker_original = Arc::clone(&original);
        #[cfg(all(test, target_os = "linux", target_arch = "x86_64"))]
        retirement::observe_inspection(catalogs, &response);
        let mut capture = control_runtime.spawn_blocking(move || {
            let mut captured: Vec<(
                latent_core::PublicationId,
                latent_core::native_capacity::NativeBuffer<
                    latent_artifacts::SelectedTransactionAsset,
                >,
            )> = Vec::new();
            let mut effects = Vec::new();
            let mut event_effects = Vec::new();
            for operation in operations {
                if !captured
                    .iter()
                    .any(|(publication, _)| publication == &operation.publication)
                {
                    let asset = repository.capture_selected_transaction_asset_profile(
                        &operation.tenant,
                        &operation.component,
                        &operation.publication,
                        &native,
                        Arc::clone(&worker_original),
                        latent_artifacts::TransactionAssetProfile::Compact,
                    )?;
                    captured.push((operation.publication.clone(), asset));
                }
                let asset = captured
                    .iter()
                    .find(|(publication, _)| publication == &operation.publication)
                    .ok_or_else(super::mode_error)?
                    .1
                    .get();
                asset
                    .declaration()
                    .check_links(
                        &asset.metadata().manifest().metadata.name,
                        &operation.deployment,
                        &operation.binding,
                    )
                    .map_err(|_| super::mode_error())?;
                if asset.asset_digest().to_string() != operation.companion_digest
                    || !asset
                        .declaration()
                        .operations
                        .iter()
                        .any(|export| export.operation == operation.function)
                {
                    return Err(super::mode_error());
                }
                if let Some(effect) = state::inspection::deferred(asset, &operation, &adapters)? {
                    effects.push(effect);
                }
                if let Some(effect) =
                    state::inspection::deferred_event(asset, &operation, &event_adapters)?
                {
                    event_effects.push(effect);
                }
            }
            Ok::<_, PlatformError>((effects, event_effects))
        });
        let (effects, event_effects) =
            match tokio::time::timeout_at(bootstrap.deadline.into(), &mut capture).await {
                Ok(joined) => joined
                    .map_err(|_| state::inspection::host_failure("artifact-worker-failed"))??,
                Err(_) => {
                    // Tokio can cancel a queued blocking job. A running job
                    // keeps its original catalog and reservation until it exits.
                    capture.abort();
                    return Err(state::inspection::host_failure("artifact-capture-deadline"));
                }
            };
        let report = state::NativeTransactionHostInspection {
            schema_version: "latent.transaction-host-inspection.v1",
            configured_providers: catalogs
                .providers
                .as_ref()
                .map_or_else(Vec::new, |provider| provider.descriptors().to_vec()),
            configured_http_callers: http_callers,
            configured_transport_callers: transport_callers,
            configured_trigger_callers: trigger_callers,
            state_provider_profile: profile.into(),
            state_configuration_digest: format!(
                "sha256:{:x}",
                latent_core::digest::HexDigest(digest)
            ),
            state_configuration_epoch: configuration.configuration_epoch,
            deferred_http: effects,
            deferred_event: event_effects,
            response,
        };
        Ok(report)
    }

    pub async fn recover_namespace(
        settings: NodeSettings,
        credential: &str,
        tenant: &TenantId,
        request: NativeRecoveryRequest,
        control_runtime: tokio::runtime::Handle,
    ) -> Result<NativeRecoveryReport, PlatformError> {
        let principal = transport::credential_principal(&settings.transport, credential)
            .ok_or_else(super::mode_error)?;
        if !settings.credentials_from_protected_file
            || principal.kind != PrincipalKind::Administrator
            || principal.tenant.as_ref() != Some(tenant)
            || settings.state.is_none()
        {
            return Err(super::mode_error());
        }
        let mut catalogs = Catalogs::open_for_recovery(&settings, &control_runtime).await?;
        let bootstrap = catalogs.state.take().ok_or_else(super::mode_error)?;
        let policy = Arc::clone(
            catalogs
                .policies
                .as_ref()
                .ok_or_else(super::mode_error)?
                .handle()
                .store(),
        );
        let result = state::recover(
            &settings,
            principal,
            request,
            state::RecoveryOwners {
                artifacts: &catalogs.artifacts,
                deployments: &catalogs.deployments,
                policy: &policy,
                supply_chain: Arc::clone(
                    catalogs
                        .supply_chain
                        .as_ref()
                        .ok_or_else(super::mode_error)?,
                ),
                clock: Arc::clone(&catalogs.clock),
                providers: catalogs.providers.as_deref(),
                http: settings
                    .providers
                    .as_ref()
                    .and_then(|providers| providers.http.as_ref()),
                events: settings
                    .providers
                    .as_ref()
                    .and_then(|providers| providers.events.as_ref()),
            },
            bootstrap,
        )
        .await;
        let (mut report, failure) = match result {
            Ok(report) => (Some(report), None),
            Err(error) => (None, Some(error)),
        };
        if let Some(report) = &mut report {
            report.retire_catalog_pins();
        }
        drop(policy);
        let clean = catalogs.retire_recovery(&settings).await;
        let mut report = report.ok_or_else(|| failure.unwrap_or_else(super::mode_error))?;
        report.catalogs_retired = clean;
        Ok(report)
    }
}
