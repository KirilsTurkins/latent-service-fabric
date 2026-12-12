use std::{
    sync::Arc,
    time::{Duration, Instant},
};

use super::{ProviderDescriptor, ProviderServices, ProviderShutdownReport};
use latent_artifacts::DirectoryArtifactRepository;
use latent_blobs::{
    local::{LocalBlobLimits, LocalBlobStore},
    provider::LocalBlobProvider,
};
use latent_capabilities::broker::{
    io::{IoLimits, IoRuntime},
    pools::{ProviderPoolLimits, ProviderPools},
    ActivationCapabilityBroker, ActivationCapabilityRuntime, CapabilityBrokerLimits,
    ProviderReference, ProviderRegistration,
};
use latent_control_store::{
    bindings::{BindingLimits, ConfiguredBindingProvider},
    DirectoryDeploymentRepository,
};
use latent_core::{PlatformError, PlatformErrorCode, ServiceId, TenantId};
use latent_policy::capability::PolicyStore;

use crate::config::{NodeSettings, ProviderIdentity};

#[path = "http/runtime.rs"]
mod deferred_http;
#[path = "events.rs"]
mod events;
#[path = "http.rs"]
mod http;
#[path = "local_service.rs"]
mod local_service;
#[path = "scalar.rs"]
mod scalar;
#[path = "secrets.rs"]
mod secrets;
#[path = "startup.rs"]
mod startup;
#[cfg(feature = "development-outbound-streams")]
#[path = "stream_control.rs"]
mod stream_control;
#[path = "streams.rs"]
mod streams;
#[path = "triggers.rs"]
mod triggers;
#[cfg(feature = "development-outbound-streams")]
pub use stream_control::StreamControlStatus;

// A retirement can synchronously wake an arbitrary waiter. Preserve its first
// panic for the caller, but visit the other existing node provider owners.
// Dropping a later panic payload may itself panic and interrupt the walk.
fn attempt_retirement(first: &mut Option<Box<dyn std::any::Any + Send>>, action: impl FnOnce()) {
    if let Err(panic) = std::panic::catch_unwind(std::panic::AssertUnwindSafe(action)) {
        if first.is_none() {
            *first = Some(panic);
        }
    }
}

pub(in crate::standalone) struct ProviderRuntime {
    pub runtime: Arc<ActivationCapabilityRuntime>,
    pools: Arc<ProviderPools>,
    io: Arc<IoRuntime>,
    secrets: Option<latent_secrets::LocalSecretStore>,
    streaming_secrets: Vec<latent_secrets::LocalSecretStore>,
    guest_secrets: Option<latent_secrets::LocalSecretStore>,
    event_secrets: Option<latent_secrets::LocalSecretStore>,
    incoming_secrets: Option<latent_secrets::LocalSecretStore>,
    http: Option<latent_http::HttpProvider>,
    events: Option<latent_nats::NatsPublisher>,
    metrics: Option<Arc<latent_capabilities::broker::metrics::MetricProvider>>,
    streams: Option<Arc<latent_streams::StreamLifecycle>>,
    stream_driver: Option<streams::Driver>,
    blobs: Option<Arc<LocalBlobStore>>,
    registrations: Vec<ProviderRegistration>,
    descriptors: Vec<ProviderDescriptor>,
    #[cfg(feature = "development-outbound-streams")]
    stream_binding_reference: Option<ProviderReference>,
    #[cfg(feature = "development-outbound-streams")]
    stream_catalog: Option<Arc<DirectoryDeploymentRepository>>,
    #[cfg(feature = "development-outbound-streams")]
    stream_reload_binding: Option<[u8; 32]>,
}

impl ProviderRuntime {
    pub(in crate::standalone) async fn inspect_incoming(
        &self,
        settings: &crate::config::triggers::TriggerSettings,
        tenant: &str,
        binding: &str,
        deadline: Instant,
    ) -> Result<latent_nats::triggers::BrokerInputProgress, PlatformError> {
        triggers::inspect(&self.pools, settings, tenant, binding, deadline).await
    }

    #[cfg(test)]
    pub(in crate::standalone) async fn install_control_test_poller(
        &self,
        directory: std::path::PathBuf,
        configuration: latent_nats::triggers::TriggerConfig,
    ) -> (
        latent_nats::triggers::NatsTriggers,
        latent_secrets::LocalSecretStore,
    ) {
        use latent_capabilities::broker::secrets::TlsCredentialScope;
        use latent_secrets::{
            SecretLimits, SecretPurpose, SecretSource, SecretSpec, SystemSecretClock,
        };
        let deadline = Instant::now() + Duration::from_secs(5);
        let store = latent_secrets::LocalSecretStore::open_before(
            Arc::clone(&self.pools),
            directory,
            SecretLimits::default(),
            Vec::new(),
            Arc::new(SystemSecretClock),
            deadline,
        )
        .unwrap()
        .await
        .unwrap();
        let destination = configuration.endpoint.credential_destination();
        store
            .reload_before(
                0,
                vec![SecretSpec {
                    tenant: TenantId("tests".into()),
                    reference: "input-control".into(),
                    source: SecretSource::File {
                        name: "credential".into(),
                    },
                    purpose: SecretPurpose::TlsProviderCredential {
                        provider_id: "input-control".into(),
                        destination: destination.clone(),
                    },
                    media_type: "text/plain".into(),
                    version: "1".into(),
                    expires_at_unix_millis: None,
                }],
                deadline,
            )
            .unwrap()
            .await
            .unwrap();
        let secret = store
            .bind_tls_credential(
                TlsCredentialScope {
                    tenant: TenantId("tests".into()),
                    provider_id: "input-control".into(),
                    destination,
                },
                "input-control".into(),
            )
            .unwrap();
        let poller = latent_nats::triggers::NatsTriggers::install(
            Arc::clone(&self.pools),
            "input-control",
            1,
            0,
            configuration,
            vec![latent_nats::NatsCredential {
                username: None,
                secret,
            }],
        )
        .unwrap();
        (poller, store)
    }

    pub async fn install_incoming(
        &mut self,
        settings: &crate::config::triggers::TriggerSettings,
        admission: Arc<dyn latent_nats::triggers::InboxAdmissionFactory>,
        deadline: Instant,
    ) -> Result<latent_nats::triggers::NatsTriggers, PlatformError> {
        if self.incoming_secrets.is_some() {
            return Err(unavailable());
        }
        let store = latent_secrets::LocalSecretStore::open_before(
            Arc::clone(&self.pools),
            settings.installation.credential_directory.clone(),
            latent_secrets::SecretLimits::default(),
            Vec::new(),
            Arc::new(latent_secrets::SystemSecretClock),
            deadline,
        )
        .map_err(|_| unavailable())?
        .await
        .map_err(|_| unavailable())?;
        self.incoming_secrets = Some(store);
        triggers::install(
            &self.pools,
            self.incoming_secrets.as_ref().ok_or_else(unavailable)?,
            settings,
            admission,
            deadline,
        )
        .await
    }

    #[expect(
        clippy::too_many_lines,
        reason = "bounded provider owners are installed and rolled back in one transaction"
    )]
    pub async fn open(
        settings: &NodeSettings,
        artifacts: &Arc<DirectoryArtifactRepository>,
        deployments: &Arc<DirectoryDeploymentRepository>,
        policies: Arc<PolicyStore>,
        services: ProviderServices,
        mut state_bootstrap: Option<&mut crate::standalone::state::StateBootstrap>,
    ) -> Result<Self, PlatformError> {
        let empty;
        let config = if let Some(config) = &settings.providers {
            config.as_ref()
        } else if settings.transactional_triggers.is_some() {
            empty = crate::config::ConfiguredProviders::incoming_only();
            &empty
        } else {
            return Err(unavailable());
        };
        let broker = Arc::new(
            ActivationCapabilityBroker::new(
                artifacts.lifecycle_authority(),
                policies,
                services.clock,
                CapabilityBrokerLimits {
                    maximum_sessions_per_tenant: config.maximum_sessions_per_tenant,
                    ..Default::default()
                },
            )?
            .with_audit(services.audit, true)?,
        );
        let io = Arc::new(IoRuntime::new(IoLimits::default())?);
        let stream_control = services.control.clone();
        let pools = Arc::new(ProviderPools::new(
            broker.clone(),
            io.clone(),
            services.control,
            ProviderPoolLimits::default(),
        )?);
        let runtime = Arc::new(ActivationCapabilityRuntime::new(
            broker.clone(),
            deployments.clone(),
        ));
        let mut owner = Self {
            runtime,
            pools,
            io,
            secrets: None,
            streaming_secrets: Vec::with_capacity(config.http_streaming_installations().count()),
            guest_secrets: None,
            event_secrets: None,
            incoming_secrets: None,
            http: None,
            events: None,
            metrics: None,
            streams: None,
            stream_driver: None,
            blobs: None,
            registrations: Vec::with_capacity(6),
            descriptors: Vec::with_capacity(14),
            #[cfg(feature = "development-outbound-streams")]
            stream_binding_reference: None,
            #[cfg(feature = "development-outbound-streams")]
            stream_catalog: None,
            #[cfg(feature = "development-outbound-streams")]
            stream_reload_binding: settings.stream_reload_binding,
        };
        let deadline = Instant::now() + Duration::from_secs(30);
        let installed = tokio::time::timeout_at(deadline.into(), async {
            let mut providers = Vec::with_capacity(14);
            if let Some(installation) = &config.activation_runtime {
                let registration = scalar::activation_runtime(&broker, installation)?;
                owner.record_scalar(
                    config,
                    &installation.identity,
                    &registration.reference(),
                    &mut providers,
                );
                owner.registrations.push(registration);
                if installation.native_threads {
                    let registration = scalar::native_threads(&broker, installation)?;
                    owner.record_scalar(
                        config,
                        &installation.identity,
                        &registration.reference(),
                        &mut providers,
                    );
                    owner.registrations.push(registration);
                }
            }
            for (installation, logging) in [(&config.context, false), (&config.log, true)] {
                if let Some(installation) = installation {
                    let registration = scalar::core(&broker, installation.identity.epoch, logging)?;
                    owner.record_scalar(
                        config,
                        &installation.identity,
                        &registration.reference(),
                        &mut providers,
                    );
                    owner.registrations.push(registration);
                }
            }
            for (installation, monotonic) in
                [(&config.clock_monotonic, true), (&config.clock_wall, false)]
            {
                if let Some(installation) = installation {
                    let registration =
                        scalar::clock(&broker, installation.identity.epoch, monotonic)?;
                    owner.record_scalar(
                        config,
                        &installation.identity,
                        &registration.reference(),
                        &mut providers,
                    );
                    owner.registrations.push(registration);
                }
            }
            if let Some(installation) = &config.random {
                let provider = latent_capabilities::broker::random::RandomProvider::system(
                    &broker,
                    installation.identity.epoch,
                    latent_capabilities::broker::random::RandomLimits::default(),
                )?;
                owner.record_scalar(
                    config,
                    &installation.identity,
                    &provider.reference(),
                    &mut providers,
                );
                owner.runtime.install_random(provider)?;
            }
            if let Some(http) = &config.http {
                let (provider, secrets) = http::install(&owner.pools, http, deadline).await?;
                owner.secrets = secrets;
                providers.push(owner.record(&http.identity, provider.reference()));
                owner.http = Some(provider.clone());
                owner.runtime.install_http(Arc::new(provider))?;
            }
            if let Some(config) = &config.outbound_streams {
                let provider = Arc::new(streams::install(&owner.pools, config)?);
                #[cfg(feature = "development-outbound-streams")]
                {
                    owner.stream_binding_reference =
                        Some(provider.reference().map_err(|_| unavailable())?);
                    owner.stream_catalog = Some(Arc::clone(deployments));
                }
                providers.push(owner.record(
                    &config.identity,
                    provider.reference().map_err(|_| unavailable())?,
                ));
                owner.runtime.install_outbound_streams(provider.clone())?;
                // Retain the concrete manager before driver admission so an
                // admission failure explicitly retires it during rollback.
                owner.streams = Some(provider.clone());
                owner.stream_driver = Some(streams::Driver::start(&provider, &stream_control)?);
            }
            let mut streaming = Vec::with_capacity(config.http_streaming_installations().count());
            let mut phase = Vec::with_capacity(config.http_streaming_installations().count());
            for http in config.http_streaming_installations() {
                let (references, secrets) = http::credential_references(
                    &owner.pools,
                    &http.identity,
                    &http.configuration,
                    http.credential_directory.as_deref(),
                    &http.credentials,
                    deadline,
                )
                .await?;
                // Retain the actual store before any later installation/binding
                // can fail. Startup rollback uses the same retirement/join path.
                if let Some(secrets) = secrets {
                    owner.streaming_secrets.push(secrets);
                }
                let install = if http.phase_timing {
                    latent_http::StreamingHttpProvider::install_phase_timing_with_secret_references
                } else {
                    latent_http::StreamingHttpProvider::install_with_secret_references
                };
                let provider = install(
                    owner.pools.clone(),
                    &http.identity.id,
                    http.identity.epoch,
                    0,
                    http.configuration.clone(),
                    http.limits,
                    references,
                )
                .map_err(|_| unavailable())?;
                providers.push(owner.record(&http.identity, provider.reference()));
                let selected = (TenantId(http.identity.tenant.clone()), provider);
                if http.phase_timing {
                    phase.push(selected);
                } else {
                    streaming.push(selected);
                }
            }
            if let Some(provider) = http::StreamingDispatcher::compose(streaming)? {
                owner.runtime.install_streaming_http(provider)?;
            }
            if let Some(provider) = http::StreamingDispatcher::compose(phase)? {
                owner.runtime.install_phase_http(provider)?;
            }
            if let Some(blob) = &config.blob {
                let recovery_only = state_bootstrap
                    .as_ref()
                    .is_some_and(|state| state.recovery_only);
                let root = settings
                    .data_directory
                    .join(format!("provider-blobs-{}", blob.identity.id));
                let job = startup::admit(
                    || {
                        let root = root.clone();
                        let namespace = blob.namespace.clone();
                        owner.pools.control_blocking(move || {
                            let open = if recovery_only {
                                LocalBlobStore::reopen_with_checkpoint
                            } else {
                                LocalBlobStore::open_with_checkpoint
                            };
                            open(&root, &namespace, LocalBlobLimits::default(), &|| {
                                if Instant::now() >= deadline {
                                    Err(latent_blobs::local::LocalBlobError::DeadlineExceeded)
                                } else {
                                    Ok(())
                                }
                            })
                        })
                    },
                    deadline,
                )
                .await?;
                let store = job.wait().await?.map_err(|_| unavailable())?;
                let store = if let Some(bootstrap) = state_bootstrap.as_deref_mut() {
                    bootstrap
                        .open_store_with_local_payloads(
                            settings.state.as_ref().ok_or_else(unavailable)?,
                            store,
                            blob.identity.clone(),
                            root.clone(),
                            blob.durable_retention,
                        )
                        .await?
                } else {
                    if blob.durable_retention {
                        return Err(unavailable());
                    }
                    store
                };
                let provider = LocalBlobProvider::install(
                    owner.pools.clone(),
                    &blob.identity.id,
                    blob.identity.epoch,
                    0,
                    store.clone(),
                )
                .map_err(|_| unavailable())?;
                owner.blobs = Some(store);
                providers.push(owner.record(&blob.identity, provider.reference()));
                owner.runtime.install_blobs(Arc::new(provider))?;
            }
            if let Some(config) = &config.events {
                let (provider, store) = events::install(&owner.pools, config, deadline).await?;
                owner.event_secrets = Some(store);
                providers.push(owner.record(&config.identity, provider.reference()));
                owner.events = Some(provider.clone());
                owner.runtime.install_events(Arc::new(provider))?;
            }
            if let Some(config) = &config.secrets {
                let (provider, store) = secrets::install(&owner.pools, config, deadline).await?;
                owner.guest_secrets = Some(store);
                providers.push(owner.record(&config.identity, provider.reference()));
                owner.runtime.install_secrets(Arc::new(provider))?;
            }
            if let Some(config) = &config.metrics {
                let provider = latent_capabilities::broker::metrics::MetricProvider::install(
                    &broker,
                    services.telemetry.ok_or_else(unavailable)?,
                    config.identity.epoch,
                    config.configuration(),
                    latent_capabilities::broker::metrics::MetricActivationLimits {
                        maximum_observations: 32,
                        maximum_series: 16,
                        maximum_record_bytes: 1024 * 1024,
                    },
                )?;
                providers.push(owner.record(&config.identity, provider.reference()));
                owner.metrics = Some(provider.clone());
                owner.runtime.install_metrics(provider)?;
            }
            if let Some(config) = &config.local_service {
                let registration = local_service::install(&broker, config)?;
                let mut provider = owner.record(&config.identity, registration.reference());
                provider.local_deployment =
                    Some(latent_core::DeploymentId(config.deployment.clone()));
                providers.push(provider);
                owner.registrations.push(registration);
            }
            deployments
                .activate_configured_bindings(
                    config.definitions()?,
                    broker,
                    providers,
                    BindingLimits::default(),
                )
                .await
        })
        .await
        .unwrap_or_else(|_| Err(unavailable()));
        if let Err(failure) = installed {
            let _ = owner
                .shutdown(Instant::now() + settings.shutdown_grace)
                .await;
            return Err(failure);
        }
        Ok(owner)
    }

    fn record_scalar(
        &mut self,
        config: &crate::config::ConfiguredProviders,
        identity: &ProviderIdentity,
        reference: &ProviderReference,
        providers: &mut Vec<ConfiguredBindingProvider>,
    ) {
        providers.push(self.record(identity, reference.clone()));
        for alias in &config.scalar_aliases {
            if alias.source == identity.id
                && alias.native_threads_only
                    == (reference.capability() == "latent:runtime-native/threads@0.1.0")
            {
                providers.push(self.record(&alias.identity, reference.clone()));
            }
        }
    }

    fn record(
        &mut self,
        identity: &ProviderIdentity,
        reference: ProviderReference,
    ) -> ConfiguredBindingProvider {
        self.descriptors.push(ProviderDescriptor {
            id: identity.id.clone(),
            tenant: identity.tenant.clone(),
            service: identity.service.clone(),
            capability: reference.capability().to_owned(),
            profile: reference.profile().to_owned(),
            configuration_digest: reference.configuration_digest().to_owned(),
            configuration_epoch: reference.configuration_epoch().to_string(),
        });
        ConfiguredBindingProvider {
            tenant: TenantId(identity.tenant.clone()),
            service: ServiceId(identity.service.clone()),
            reference,
            local_deployment: None,
        }
    }

    /// Reuses the exact installed immediate publisher, TLS and protected secret
    /// owner. The transaction runtime supplies one positively qualified clock.
    pub fn deferred_event_adapters(
        &self,
        installation: &crate::config::providers::EventInstallation,
        time: Arc<dyn latent_effects::runtime::EffectTimeSource>,
    ) -> Result<Vec<Arc<dyn latent_effects::runtime::DeferredEffectAdapter>>, PlatformError> {
        self.typed_deferred_event_adapters(installation, time)
            .map(|adapters| {
                adapters
                    .into_iter()
                    .map(|adapter| {
                        adapter as Arc<dyn latent_effects::runtime::DeferredEffectAdapter>
                    })
                    .collect()
            })
    }

    /// Retain the actual installed event owner for signed rule installation.
    /// Holding this adapter does not itself grant staging or dispatch authority.
    pub fn typed_deferred_event_adapters(
        &self,
        installation: &crate::config::providers::EventInstallation,
        time: Arc<dyn latent_effects::runtime::EffectTimeSource>,
    ) -> Result<Vec<Arc<latent_nats::deferred::JetStreamEffectAdapter>>, PlatformError> {
        if installation.deferred.is_empty() {
            return Ok(Vec::new());
        }
        if installation.deferred.capacity() > 16 {
            return Err(unavailable());
        }
        let publisher = self.events.as_ref().ok_or_else(unavailable)?;
        let adapters = installation
            .deferred
            .iter()
            .map(|deferred| {
                publisher
                    .deferred_adapter(
                        &installation.identity.tenant,
                        &deferred.topic,
                        deferred.qualification.clone(),
                        Arc::clone(&time),
                    )
                    .map(Arc::new)
                    .map_err(|_| unavailable())
            })
            .collect();
        // Each adapter retains the same original clock owner.
        drop(time);
        adapters
    }

    /// Read-only test observation of the actual provider I/O owner after stop.
    #[cfg(test)]
    pub(in crate::standalone) fn io_observer(&self) -> Arc<IoRuntime> {
        Arc::clone(&self.io)
    }

    pub fn descriptors(&self) -> &[ProviderDescriptor] {
        &self.descriptors
    }

    pub fn metric_observation(
        &self,
        sink: &latent_telemetry::StructuredLocalSink,
    ) -> Result<Option<super::MetricObservation>, PlatformError> {
        self.metrics
            .as_ref()
            .map(|provider| super::metrics::observe(provider, sink))
            .transpose()
    }

    pub fn retire(&self) {
        let mut first_panic = None;
        attempt_retirement(&mut first_panic, || self.runtime.retire());
        if let Some(driver) = &self.stream_driver {
            attempt_retirement(&mut first_panic, || driver.stop());
        }
        if let Some(streams) = &self.streams {
            attempt_retirement(&mut first_panic, || streams.retire());
        }
        for registration in &self.registrations {
            attempt_retirement(&mut first_panic, || registration.retire());
        }
        attempt_retirement(&mut first_panic, || self.pools.retire());
        if let Some(secrets) = &self.secrets {
            attempt_retirement(&mut first_panic, || secrets.close());
        }
        for secrets in &self.streaming_secrets {
            attempt_retirement(&mut first_panic, || secrets.close());
        }
        if let Some(secrets) = &self.guest_secrets {
            attempt_retirement(&mut first_panic, || secrets.close());
        }
        if let Some(secrets) = &self.event_secrets {
            attempt_retirement(&mut first_panic, || secrets.close());
        }
        if let Some(secrets) = &self.incoming_secrets {
            attempt_retirement(&mut first_panic, || secrets.close());
        }
        if let Some(metrics) = &self.metrics {
            attempt_retirement(&mut first_panic, || metrics.retire());
        }
        if let Some(blobs) = &self.blobs {
            attempt_retirement(&mut first_panic, || blobs.close());
        }
        if let Some(panic) = first_panic {
            std::panic::resume_unwind(panic);
        }
    }

    pub async fn shutdown(
        &self,
        deadline: Instant,
    ) -> Result<ProviderShutdownReport, PlatformError> {
        self.retire();
        let stream_driver_clean = match &self.stream_driver {
            Some(driver) => driver.join(deadline).await,
            None => true,
        };
        let pools = self.pools.shutdown(deadline).await?;
        let mut secret_generations = 0;
        let mut secret_references = 0;
        let mut secrets_closed = true;
        for store in [
            &self.secrets,
            &self.guest_secrets,
            &self.event_secrets,
            &self.incoming_secrets,
        ]
        .into_iter()
        .flatten()
        .chain(self.streaming_secrets.iter())
        {
            store.close();
            let snapshot = store.snapshot().map_err(|_| unavailable())?;
            secret_generations += snapshot.retained_generations;
            secret_references += snapshot.references;
            secrets_closed &= snapshot.closed && !snapshot.loading;
        }
        let broker = self.runtime.broker().snapshot();
        let io = self.io.snapshot();
        let streams = self
            .streams
            .as_ref()
            .map(|owner| owner.status())
            .transpose()
            .map_err(|_| unavailable())?;
        let stream_owners_drained = streams
            .as_ref()
            .is_none_or(latent_streams::StreamStatus::tracked_owners_drained);
        let (streams, stream_maintenance_owners) = streams
            .map(|status| (status.usage, status.maintenance_owners))
            .unwrap_or_default();
        let blob = self
            .blobs
            .as_ref()
            .map(|store| store.snapshot())
            .transpose()
            .map_err(|_| unavailable())?
            .unwrap_or_default();
        let clean = pools.is_clean()
            && stream_driver_clean
            && stream_maintenance_owners == 0
            && stream_owners_drained
            && secrets_closed
            && secret_generations == 0
            && secret_references == 0
            && broker.sessions == 0
            && broker.handles == 0
            && broker.calls == 0
            && broker.results == 0
            && broker.buffer_bytes == 0
            && io.calls == 0
            && io.occupied_running_slots == 0
            && io.queued_calls == 0
            && io.staged_bytes == 0
            && io.result_bytes == 0
            && io.metadata_bytes == 0
            && io.buffers == 0
            && io.streams == 0
            && blob_quiescent(&blob);
        Ok(ProviderShutdownReport {
            clean,
            control_owners: pools.control_owners,
            connections: pools.connections,
            pending_requests: pools.pending_requests,
            running_requests: pools.running_requests,
            workers: pools.workers,
            cleanup_jobs: pools.cleanup_jobs,
            failed_cleanup: pools.failed_cleanup,
            sessions: broker.sessions,
            handles: broker.handles,
            calls: broker.calls,
            results: broker.results,
            io_calls: io.calls,
            io_retained_bytes: io.staged_bytes + io.result_bytes + io.metadata_bytes,
            blob_stages: blob.stages,
            blob_handles: blob.handles,
            blob_work: blob.active_work,
            secret_generations,
            secret_references,
            stream_owners: streams.owners,
            stream_connections: streams.connections,
            stream_pending_operations: streams.pending_operations,
            stream_retained_chunks: streams.retained_chunks,
            stream_maintenance_owners,
        })
    }
}

impl Drop for ProviderRuntime {
    fn drop(&mut self) {
        self.retire();
    }
}

pub(super) fn unavailable() -> PlatformError {
    crate::standalone::error(
        PlatformErrorCode::Unavailable,
        "configured-provider-unavailable",
    )
}

fn blob_quiescent(snapshot: &latent_blobs::local::LocalBlobSnapshot) -> bool {
    snapshot.handles == 0 && snapshot.active_work == 0 && !snapshot.poisoned
}

#[cfg(test)]
mod tests {
    use super::blob_quiescent;
    use latent_blobs::local::LocalBlobSnapshot;

    #[test]
    fn shutdown_retains_charged_durable_stages_without_claiming_live_handle_reclamation() {
        let mut snapshot = LocalBlobSnapshot {
            stages: 2,
            reserved_stage_bytes: 8192,
            accounted_disk_bytes: 32768,
            closed: true,
            ..LocalBlobSnapshot::default()
        };
        assert!(blob_quiescent(&snapshot));
        snapshot.handles = 1;
        assert!(!blob_quiescent(&snapshot));
        snapshot.handles = 0;
        snapshot.active_work = 1;
        assert!(!blob_quiescent(&snapshot));
        snapshot.active_work = 0;
        snapshot.poisoned = true;
        assert!(!blob_quiescent(&snapshot));
    }
}
