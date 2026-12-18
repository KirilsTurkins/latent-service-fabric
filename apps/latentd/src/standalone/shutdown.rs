use latent_core::Metadata;
use latent_telemetry::{LogRecord, LogSeverity};
use latent_wasmtime::PreparationCompilerSnapshot;
use latent_wire::invocation::ActivationCleanupSnapshot;
use serde::Serialize;

use super::{error, transport, Duration, PlatformError, PlatformErrorCode, StandaloneNode};

// Stop callbacks may wake arbitrary owners. Preserve the first panic while
// visiting the remaining original admission fences in their established order.
// A later panic payload whose destructor panics can still interrupt this walk.
fn attempt_stop(first: &mut Option<Box<dyn std::any::Any + Send>>, stop: impl FnOnce()) {
    if let Err(panic) = std::panic::catch_unwind(std::panic::AssertUnwindSafe(stop)) {
        if first.is_none() {
            *first = Some(panic);
        }
    }
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ShutdownReport {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub audit: Option<super::AuditShutdownReport>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rollouts: Option<super::RolloutShutdownReport>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub policies: Option<super::PolicyShutdownReport>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub providers: Option<super::ProviderShutdownReport>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub effects: Option<super::EffectShutdownReport>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub state: Option<super::StateRetirementReport>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub metrics: Option<super::providers::MetricObservation>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub http: Option<super::http::HttpSnapshot>,
    #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub triggers: Option<super::TriggerShutdownReport>,
    pub clean: bool,
    pub active_connections: usize,
    pub active_rpcs: usize,
    pub active_control_jobs: usize,
    pub active_activations: usize,
    pub cancellation_registrations: u64,
    pub observer_correlations: usize,
    pub quota_reservations: u32,
    pub queued_reservations: u32,
    pub reserved_cpu_fuel: u64,
    pub reserved_memory_bytes: u64,
    pub active_leases: u64,
    pub queued_activations: u64,
    pub quarantined_cells: u64,
    pub active_backend_invocations: u64,
    pub instance_reservations: usize,
    pub preparing_components: usize,
    pub preparing_source_bytes: usize,
    pub preparing_metadata_bytes: usize,
    pub live_stores: u64,
    pub live_host_states: u64,
    pub live_instances: u64,
    pub live_temporary_buffers: u64,
    pub live_cancellation_probes: u64,
    pub telemetry_retained_entries: usize,
    pub telemetry_flushed: bool,
    pub epoch_helper_joined: bool,
    /// Separate compiler ownership population; thread joins are observed after
    /// consuming factory shutdown, never inferred from quiescent user code.
    pub compiler: PreparationCompilerSnapshot,
    pub cleanup: ActivationCleanupSnapshot,
}

impl ShutdownReport {
    fn reclaimed(&self) -> bool {
        self.audit.is_none_or(super::AuditShutdownReport::clean)
            && self.http.is_none_or(super::http::HttpSnapshot::clean)
            && self.policies.is_none_or(super::PolicyShutdownReport::clean)
            && self.providers.is_none_or(|report| report.clean)
            && self.effects.is_none_or(|report| report.clean)
            && self.state.is_none_or(|report| report.clean)
            && {
                #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
                {
                    self.triggers.as_ref().is_none_or(|report| report.clean)
                }
                #[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
                {
                    true
                }
            }
            && self
                .rollouts
                .is_none_or(super::RolloutShutdownReport::clean)
            && self.active_connections == 0
            && self.active_rpcs == 0
            && self.active_control_jobs == 0
            && self.active_activations == 0
            && self.cancellation_registrations == 0
            && self.observer_correlations == 0
            && self.quota_reservations == 0
            && self.queued_reservations == 0
            && self.reserved_cpu_fuel == 0
            && self.reserved_memory_bytes == 0
            && self.active_leases == 0
            && self.queued_activations == 0
            && self.active_backend_invocations == 0
            && self.instance_reservations == 0
            && self.preparing_components == 0
            && self.preparing_source_bytes == 0
            && self.preparing_metadata_bytes == 0
            && self.live_stores == 0
            && self.live_host_states == 0
            && self.live_instances == 0
            && self.live_temporary_buffers == 0
            && self.live_cancellation_probes == 0
            && compiler_reclaimed(&self.compiler)
            && cleanup_reclaimed(&self.cleanup)
    }
}

impl StandaloneNode {
    /// Stops admission, gives accepted activations a bounded drain interval, then
    /// cancels outstanding owners and verifies cleanup before joining helpers.
    #[expect(
        clippy::too_many_lines,
        reason = "one ordered teardown keeps forced cleanup, resource observations and native joins together"
    )]
    pub async fn shutdown(mut self) -> Result<ShutdownReport, PlatformError> {
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        let trigger_result = if let Some(triggers) = self.triggers.take() {
            let proposed = std::time::Instant::now() + self.shutdown_grace;
            let deadline = self
                .startup_deadline
                .map_or(proposed, |old| proposed.min(old));
            Some(triggers.shutdown(deadline).await)
        } else {
            None
        };
        if let Some(effects) = &self.effects {
            effects.close();
        }
        self.supply_chain.close_admission();
        self.capabilities.retire();
        let mut first_panic = None;
        if let Some(providers) = &self.providers {
            attempt_stop(&mut first_panic, || providers.retire());
        }
        if let Some(factory) = &self.factory {
            attempt_stop(&mut first_panic, || factory.retire_capabilities());
        }
        if let Some(policies) = &self.policies {
            attempt_stop(&mut first_panic, || policies.handle().retire());
        }
        attempt_stop(&mut first_panic, || self.load.stop_accepting());
        if let Some(rollouts) = &self.rollouts {
            attempt_stop(&mut first_panic, || rollouts.handle().close());
        }
        let mut handle = None;
        attempt_stop(&mut first_panic, || {
            handle = self
                .transport
                .as_ref()
                .map(super::transport::Transport::handle);
            if let Some(handle) = &handle {
                handle.stop_accepting();
            }
        });
        let mut http_handle = None;
        attempt_stop(&mut first_panic, || {
            http_handle = self.http.as_ref().map(super::http::HttpOwner::handle);
            if let Some(handle) = &http_handle {
                handle.stop_accepting();
            }
        });
        let mut cleanup_handle = None;
        attempt_stop(&mut first_panic, || {
            let cleanup = self.cleanup.as_ref().expect("owned cleanup driver");
            cleanup_handle = Some(cleanup.handle());
            cleanup.stop_accepting();
        });
        if let Some(panic) = first_panic {
            std::panic::resume_unwind(panic);
        }
        let cleanup = self.cleanup.take().expect("owned cleanup driver");
        let cleanup_handle = cleanup_handle.expect("owned cleanup handle");
        let proposed = tokio::time::Instant::now() + self.shutdown_grace;
        let drain_deadline = self
            .startup_deadline
            .map_or(proposed, |original| proposed.min(original.into()));
        while self.manager.journal().snapshot().active != 0 {
            if tokio::time::Instant::now() >= drain_deadline {
                break;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        // This phase begins after natural drain. One cutoff covers all forced
        // handoffs and driver scheduling; no invocation deadline is renewed.
        let proposed = forced_cleanup_deadline(tokio::time::Instant::now(), self.cleanup_grace)?;
        let forced_deadline = self
            .startup_deadline
            .map_or(proposed, |original| proposed.min(original.into()));
        // Seal compiler admission at the drain cutoff, before transport or
        // sampler cleanup can hide a native job that finishes after its grace.
        let factory = self.factory.take().expect("owned engine factory");
        let compiler_observer = factory.compiler_observer();
        let compiler_quiescence = factory.quiesce_compiler();
        self.scheduler.shutdown();
        let transport = self.transport.take();
        let http = self.http.take();
        let (transport_result, cleanup_result, http_result) = tokio::join!(
            Box::pin(async {
                if let Some(transport) = transport {
                    transport.shutdown().await.map(|_| ())
                } else {
                    Ok(())
                }
            }),
            Box::pin(cleanup.shutdown(forced_deadline)),
            Box::pin(async {
                if let Some(http) = http {
                    http.shutdown(forced_deadline).await
                } else {
                    Ok(())
                }
            })
        );
        let mut failure = transport_result.err();
        #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
        let trigger_report = match trigger_result {
            Some(Ok(report)) => {
                if !report.clean {
                    failure.get_or_insert_with(|| {
                        error(
                            PlatformErrorCode::DeadlineExceeded,
                            "incoming owner did not retire cleanly",
                        )
                    });
                }
                Some(report)
            }
            Some(Err(error)) => {
                failure.get_or_insert(error);
                None
            }
            None => None,
        };
        if let Err(error) = http_result {
            failure.get_or_insert(error);
        }
        if let Err(error) = cleanup_result {
            failure.get_or_insert(error);
        }
        if let Some(sampler) = self.sampler.take() {
            if let Err(error) = sampler.shutdown(self.shutdown_grace).await {
                failure.get_or_insert(error);
            }
        }
        // Native jobs cannot be preempted. Their owned completion must precede
        // observations and final joins, even when it makes shutdown unsuccessful.
        // Idle thread wake/exit scheduling is not additional invocation work.
        if let Err(error) = compiler_quiescence.await {
            failure.get_or_insert(error);
        }
        if compiler_observer
            .last_work_completed_at()
            .is_some_and(|completed| completed > drain_deadline.into_std())
        {
            failure.get_or_insert_with(|| {
                error(
                    PlatformErrorCode::DeadlineExceeded,
                    "compiler work exceeded shutdown grace",
                )
            });
        }
        let provider_report = if let Some(providers) = &self.providers {
            match providers.shutdown(drain_deadline.into_std()).await {
                Ok(report) => Some(report),
                Err(error) => {
                    failure.get_or_insert(error);
                    None
                }
            }
        } else {
            None
        };
        // Accepted deferred work keeps using the protected state owner until
        // receipt persistence and physical cleanup. The original drain cutoff
        // also applies here; a timeout retains the scheduling/root owners.
        let effect_report = if let Some(effects) = &mut self.effects {
            match effects.shutdown(drain_deadline.into_std()).await {
                Ok(report) => {
                    if !report.clean {
                        failure.get_or_insert_with(|| {
                            error(
                                PlatformErrorCode::DeadlineExceeded,
                                "deferred effect work did not stop cleanly",
                            )
                        });
                    }
                    Some(report)
                }
                Err(error) => {
                    failure.get_or_insert(error);
                    None
                }
            }
        } else {
            None
        };
        // The original covered clock and ledger must remain owned until the
        // accepted effects have finished recording receipts or timed out.
        self.supply_chain.retire();
        // Effects have positively observed their scheduling/provider cleanup
        // before their final metadata source releases the shared store role.
        // Lower state retirement remains truthful if any physical owner lives.
        drop(self.effects.take());
        let state_report = if let Some(state) = self.state.take() {
            match state.shutdown(drain_deadline.into_std()).await {
                Ok(report) => {
                    if !report.clean {
                        failure.get_or_insert_with(|| {
                            error(
                                PlatformErrorCode::DeadlineExceeded,
                                "state ownership did not retire cleanly",
                            )
                        });
                    }
                    Some(report)
                }
                Err(error) => {
                    failure.get_or_insert(error);
                    None
                }
            }
        } else {
            None
        };
        let policies = self.policies.take();
        let policy_report = if let Some(policies) = &policies {
            let report = policies.shutdown(drain_deadline.into_std()).await;
            if !report.work_completed || report.active_jobs != 0 {
                failure.get_or_insert_with(|| {
                    error(
                        PlatformErrorCode::DeadlineExceeded,
                        "capability policy work did not stop cleanly",
                    )
                });
            }
            Some(report)
        } else {
            None
        };
        let rollout_report = if let Some(rollouts) = &self.rollouts {
            match rollouts.shutdown(self.shutdown_grace).await {
                Ok(report) => {
                    if !report.clean() {
                        failure.get_or_insert_with(|| {
                            error(
                                PlatformErrorCode::DeadlineExceeded,
                                "rollout coordinator did not stop cleanly",
                            )
                        });
                    }
                    Some(report)
                }
                Err(error) => {
                    failure.get_or_insert(error);
                    None
                }
            }
        } else {
            None
        };
        let coordinator_joined = match &self.rollouts {
            Some(owner) => owner.worker_joined().await,
            None => true,
        };
        let audit_report = if let Some(audit) = self.audit.as_ref().filter(|_| coordinator_joined) {
            match audit.shutdown(self.shutdown_grace).await {
                Ok(report) => {
                    if !report.clean() {
                        failure.get_or_insert_with(|| {
                            error(
                                PlatformErrorCode::DeadlineExceeded,
                                "durable audit did not stop cleanly",
                            )
                        });
                    }
                    Some(report)
                }
                Err(error) => {
                    failure.get_or_insert(error);
                    None
                }
            }
        } else {
            None
        };
        let mut report = self.shutdown_observations(
            handle.as_ref().map_or_else(
                transport::TransportSnapshot::default,
                transport::TransportHandle::snapshot,
            ),
            cleanup_handle.snapshot(),
        );
        if let Ok(report) = &mut report {
            report.audit = audit_report;
            report.rollouts = rollout_report;
            report.policies = policy_report;
            report.providers = provider_report;
            report.effects = effect_report;
            report.state = state_report;
            report.http = http_handle.as_ref().map(super::http::HttpHandle::snapshot);
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            {
                report.triggers = trigger_report;
            }
        }
        // This diagnostic contains no caller identifiers, payload, or private error.
        let _ = self.telemetry.try_emit_log(LogRecord {
            severity: if failure.is_none() && report.is_ok() {
                LogSeverity::Info
            } else {
                LogSeverity::Error
            },
            body: "standalone shutdown resource check".to_owned(),
            trace: None,
            attributes: Metadata::new(),
            observed_at_unix_millis: self.clock.sample().unix_millis(),
        });
        if let Err(error) = self
            .telemetry_runtime
            .take()
            .expect("owned telemetry")
            .shutdown()
            .await
        {
            failure.get_or_insert(error);
        } else if let Ok(report) = &mut report {
            report.telemetry_flushed = true;
            report.telemetry_retained_entries = self.sink.snapshot().entries;
            if let Some(providers) = &self.providers {
                match providers.metric_observation(&self.sink) {
                    Ok(observation) => report.metrics = observation,
                    Err(error) => {
                        failure.get_or_insert(error);
                    }
                }
            }
        }
        // Inventory, manager, and backend are the remaining runtime owners. Their
        // destruction precedes the factory's unique-owner shutdown barrier.
        drop(self);
        if let Err(error) = factory.shutdown() {
            failure.get_or_insert(error);
        } else if let Ok(report) = &mut report {
            report.epoch_helper_joined = true;
        }
        if let Ok(report) = &mut report {
            report.compiler = compiler_observer.snapshot();
            if let (Some(policies), Some(previous)) = (&policies, policy_report) {
                report.policies = Some(policies.snapshot(previous.work_completed));
            }
        }
        if report.as_ref().is_ok_and(|report| !report.reclaimed()) {
            failure.get_or_insert_with(|| {
                error(
                    PlatformErrorCode::Internal,
                    "node resources were not reclaimed",
                )
            });
        }
        if let Some(error) = failure {
            return Err(error);
        }
        let mut report = report?;
        report.clean = report.reclaimed()
            && report.telemetry_flushed
            && report.epoch_helper_joined
            && report.compiler.workers_joined == report.compiler.maximum_workers as u64;
        Ok(report)
    }

    fn shutdown_observations(
        &self,
        transport: transport::TransportSnapshot,
        cleanup: ActivationCleanupSnapshot,
    ) -> Result<ShutdownReport, PlatformError> {
        let quota = self.quotas.usage()?;
        let mut active_leases = 0_u64;
        let mut queued_activations = 0_u64;
        let mut quarantined_cells = 0_u64;
        for class in &self.classes {
            let snapshot = self.scheduler.observations(*class);
            active_leases += u64::from(snapshot.active_leases);
            queued_activations += u64::from(snapshot.queue_depth);
            quarantined_cells += u64::from(snapshot.quarantined);
        }
        let backend = self.backend.resource_snapshot();
        let cache = self.backend.cache_snapshot();
        Ok(ShutdownReport {
            audit: None,
            rollouts: None,
            policies: None,
            providers: None,
            effects: None,
            state: None,
            http: None,
            #[cfg(all(target_os = "linux", target_arch = "x86_64"))]
            triggers: None,
            clean: false,
            active_connections: transport.active_connections,
            active_rpcs: transport.active_rpcs,
            active_control_jobs: transport.active_control_jobs,
            active_activations: self.manager.journal().snapshot().active,
            cancellation_registrations: self.manager.cancellation_snapshot().active_registrations,
            observer_correlations: self.observer.snapshot().active_correlations,
            quota_reservations: quota.active_activations,
            queued_reservations: quota.queued_activations,
            reserved_cpu_fuel: quota.reserved_cpu_fuel,
            reserved_memory_bytes: quota.reserved_memory_bytes,
            active_leases,
            queued_activations,
            quarantined_cells,
            active_backend_invocations: backend.active_invocations,
            instance_reservations: self.backend.active_instance_reservations(),
            preparing_components: cache.preparing,
            preparing_source_bytes: cache.preparing_source_bytes,
            preparing_metadata_bytes: cache.preparing_metadata_bytes,
            live_stores: backend.live_stores,
            live_host_states: backend.live_host_states,
            live_instances: backend.live_component_instances,
            live_temporary_buffers: backend.live_temporary_buffers,
            live_cancellation_probes: backend.live_cancellation_probes,
            telemetry_retained_entries: 0,
            metrics: None,
            telemetry_flushed: false,
            epoch_helper_joined: false,
            compiler: self.backend.compiler_snapshot(),
            cleanup,
        })
    }
}

fn forced_cleanup_deadline(
    now: tokio::time::Instant,
    grace: Duration,
) -> Result<tokio::time::Instant, PlatformError> {
    grace
        .checked_mul(2)
        .and_then(|duration| now.checked_add(duration))
        .ok_or_else(|| {
            error(
                PlatformErrorCode::InvalidArgument,
                "cleanup deadline exceeds its bound",
            )
        })
}

fn cleanup_reclaimed(cleanup: &ActivationCleanupSnapshot) -> bool {
    !cleanup.accepting
        && !cleanup.driver_alive
        && cleanup.driver_joined
        && cleanup.reserved == 0
        && cleanup.queued == 0
        && cleanup.running == 0
        && cleanup.timed_out == 0
        && cleanup.panicked == 0
        && cleanup.fallbacks == 0
        && cleanup.handoffs == cleanup.completed
        && !cleanup.failed
}

#[cfg(test)]
mod tests;

fn compiler_reclaimed(compiler: &PreparationCompilerSnapshot) -> bool {
    !compiler.accepting
        && !compiler.failed
        && compiler.assigned_jobs == 0
        && compiler.running_jobs == 0
        && compiler.queued_jobs == 0
        && compiler.waiting_callers == 0
        && compiler.ready_preparations == 0
        && compiler.ready_metadata_bytes == 0
        && compiler.ready_compiled_image_bytes == 0
        && compiler.reserved_document_bytes == 0
        && compiler.workers_live == 0
        && compiler.workers_quiescent == compiler.maximum_workers as u64
}
