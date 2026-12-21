use std::sync::Arc;

use latent_activation::{ActivationEnvelope, ActivationOutcome};
use latent_admission::{AdmissionPermit, AdmissionRequest};
use latent_core::{
    ActivationBudget, ActivationPhase, BudgetConsumption, Metadata, PlatformError,
    PlatformErrorCode,
};
use latent_executor::{
    BoundImport, ExecutionCancellation, ExecutionCancellationProbe, ExecutionCell,
    ExecutionCleanup, ExecutionRequest, PreparedUse,
};
use latent_routing::RevisionPolicySource;
use latent_scheduler::AdmittedSchedulingRequest;
use latent_telemetry::ActivationCleanupDisposition;

use crate::activation_runner::{
    disposition_failure, failure_for_platform_error, map_execution_outcome, outcome_consumption,
};
use crate::transaction_runtime::DEFERRED_GUEST_CLEANUP_DISPOSITION;
use crate::CancellationToken;

use super::control::{cancelled, deadline_error, error, execution, stage};
use super::lifecycle::Lifecycle;
use super::probes::ActivationControl;
use super::Inner;

#[derive(Clone)]
struct ExecutionControl {
    probe: Arc<ActivationControl>,
    accounting: ActivationBudget,
    transaction: Option<Arc<dyn latent_executor::transaction::TransactionHost>>,
}

impl ExecutionCancellation for ExecutionControl {
    fn activation_id(&self) -> &latent_core::ActivationId {
        self.probe.token().activation_id()
    }
    fn is_cancelled(&self) -> bool {
        self.probe.stopped()
            || (self.accounting.profile().supports_descendants()
                && self.accounting.descendant_is_cancelled())
    }
    fn reason(&self) -> Option<String> {
        self.probe.reason().or_else(|| {
            (self.accounting.profile().supports_descendants()
                && self.accounting.descendant_is_cancelled())
            .then(|| "activation ancestor stopped".to_owned())
        })
    }
    fn probe(&self) -> Option<Arc<dyn ExecutionCancellationProbe>> {
        if self.transaction.is_none() && self.accounting.profile().supports_descendants() {
            Some(Arc::new(self.clone()))
        } else {
            // Scoped transactions are roots without child authority. Observe
            // the actual cancellation after spending closes at guest return.
            Some(self.probe.clone())
        }
    }
    fn budget_accounting(&self) -> Option<&ActivationBudget> {
        Some(&self.accounting)
    }
    fn transaction_host(&self) -> Option<Arc<dyn latent_executor::transaction::TransactionHost>> {
        self.transaction.clone()
    }
}

impl ExecutionCancellationProbe for ExecutionControl {
    fn is_cancelled(&self) -> bool {
        ExecutionCancellation::is_cancelled(self)
    }
    fn reason(&self) -> Option<String> {
        ExecutionCancellation::reason(self)
    }
}

impl Inner {
    pub(super) async fn drive(
        &self,
        envelope: ActivationEnvelope,
        lifecycle: &mut Lifecycle,
    ) -> ActivationOutcome {
        let result = self.run(envelope, lifecycle).await;
        lifecycle.observe_cancellation();
        let outcome = result.unwrap_or_else(|error| {
            failure_for_platform_error(error, BudgetConsumption::default())
        });
        if lifecycle.deferred_guest_cleanup {
            return outcome;
        }
        match self.dispose_cell(lifecycle).await {
            Ok(()) => outcome,
            Err((operation, error)) => {
                disposition_failure(operation, error, outcome_consumption(&outcome))
            }
        }
    }

    pub(super) async fn finish_deferred_transaction(
        &self,
        lifecycle: &mut Lifecycle,
        outcome: ActivationOutcome,
    ) -> ActivationOutcome {
        if !lifecycle.deferred_guest_cleanup {
            return outcome;
        }
        if !lifecycle
            .transaction_host
            .as_ref()
            .is_some_and(|host| host.finish_deferred_cleanup())
        {
            lifecycle.quarantine_reason = Some("transaction payload retirement unproven".into());
        }
        // Cell disposal is telemetry after an already durable outcome.
        let _ = self.dispose_cell(lifecycle).await;
        outcome
    }

    async fn dispose_cell(
        &self,
        lifecycle: &mut Lifecycle,
    ) -> Result<(), (&'static str, PlatformError)> {
        let Some(scheduled) = lifecycle.scheduled.take() else {
            return Ok(());
        };
        let quarantined = lifecycle.quarantine_reason.is_some();
        use latent_core::measurement::{Sample, Stage};
        let _disposition =
            Sample::for_activation(&lifecycle.activation_id().0).span(if quarantined {
                Stage::Quarantine
            } else {
                Stage::Disposition
            });
        let quarantine_reason = lifecycle.quarantine_reason.take();
        let disposition = async move {
            if let Some(reason) = quarantine_reason {
                scheduled.quarantine(reason).await
            } else {
                scheduled.release().await
            }
        };
        let result = tokio::time::timeout(self.config.cleanup_grace, disposition).await;
        let failure = match result {
            Ok(Ok(())) => {
                lifecycle.observe_cleanup(if quarantined {
                    ActivationCleanupDisposition::Quarantined
                } else {
                    ActivationCleanupDisposition::Released
                });
                return Ok(());
            }
            Ok(Err(error)) => error,
            Err(_) => error(PlatformErrorCode::Internal, "cell disposition timed out"),
        };
        lifecycle.observe_cleanup(ActivationCleanupDisposition::Failed);
        Err((if quarantined { "quarantine" } else { "release" }, failure))
    }

    async fn run(
        &self,
        mut envelope: ActivationEnvelope,
        lifecycle: &mut Lifecycle,
    ) -> Result<ActivationOutcome, PlatformError> {
        use latent_core::measurement::{Sample, Stage};
        let sample = Sample::for_activation(&envelope.activation_id.0);
        let token = lifecycle.registration().token();
        let transport = Arc::clone(&lifecycle.transport_stop);
        if token.is_cancelled() {
            return Err(cancelled(&token));
        }
        if lifecycle
            .incoming_deadline
            .is_some_and(|deadline| self.clock.monotonic_now() >= deadline.monotonic())
        {
            return Err(deadline_error());
        }
        if let Some(failure) = transport.failure() {
            return Err(failure);
        }
        let child_control = lifecycle.child_control.take();
        let permit = if child_control.is_some() {
            None
        } else if let Some(permit) = lifecycle.inbound_permit.take() {
            Some(permit)
        } else {
            let wait = super::admission_wait::Window::new(
                &token,
                lifecycle
                    .incoming_deadline
                    .map(|deadline| deadline.monotonic()),
                &self.clock,
                &transport,
            );
            let select = sample.span(Stage::Select);
            let catalog = self.dependencies.catalog.pin()?;
            let resolved = wait
                .check(|| catalog.resolve(&envelope.target, Some(&envelope.activation_id.0)))
                .await?;
            drop(select);
            // The common case transfers the selection directly into admission.
            // A busy policy source may retry against only the original pin.
            let mut selected = Some(resolved);
            Some(
                wait.check(|| {
                    let resolved = selected
                        .take()
                        .or_else(|| {
                            sample.record(Stage::ResolveRetry, 1);
                            lifecycle.resolved.clone()
                        })
                        .ok_or_else(|| {
                            error(PlatformErrorCode::Internal, "missing admission pin")
                        })?;
                    self.resolve_and_admit_input(
                        &mut envelope,
                        lifecycle,
                        &token,
                        None,
                        None,
                        Some((resolved, catalog.clone())),
                    )
                    .map(|admitted| admitted.0)
                })
                .await?,
            )
        };
        let budget = lifecycle.budget.as_ref().expect("admitted budget").clone();
        let control = child_control.unwrap_or_else(|| {
            Arc::new(ActivationControl::new(
                lifecycle.registration(),
                transport.clone(),
                self.clock.clone(),
                budget.profile().supports_descendants(),
            ))
        });
        if let Some(permit) = &permit {
            if budget.profile().supports_descendants() {
                // Transaction admission and code preparation already consume
                // original authority. Bind the real cancellation owner before
                // either can inspect the lineage, without occupying a cell.
                budget.enable_descendants(permit.delegation_limits(), control.clone())?;
            }
        }
        let canonical_required = lifecycle
            .transaction_admission
            .as_ref()
            .is_some_and(|a| a.requires_prepared_input());
        let mut early_ready = if canonical_required {
            let (key, ready) = self
                .prepare_ready(&envelope, &token, &budget, &transport)
                .await?;
            let (ready, input) = self
                .canonicalize_input(ready, &envelope, &token, &budget, &transport)
                .await?;
            let (bytes, memory) = input.into_parts();
            envelope.input = bytes;
            lifecycle.canonical_input_memory = Some(memory);
            Some((key, ready))
        } else {
            None
        };
        if let Some(admission) = &lifecycle.transaction_admission {
            if budget.profile() != latent_core::BudgetProfile::Phase4
                || envelope.parent_activation_id.is_some()
                || budget.granted().child_calls != 0
                || budget.granted().outbound_requests != 0
            {
                return Err(error(
                    PlatformErrorCode::PermissionDenied,
                    "strict transaction admission required",
                ));
            }
            let admission_control = super::TransactionAdmissionControl::new(
                token.clone(),
                transport.clone(),
                self.clock.clone(),
                &budget,
            );
            let host = admission
                .admit_controlled(&envelope, &budget, admission_control)
                .await?;
            if host.activation_id() != &envelope.activation_id
                || !host.budget().is_same_instance(&budget)
            {
                return Err(error(
                    PlatformErrorCode::PermissionDenied,
                    "transaction admission owner mismatch",
                ));
            }
            if host.mode() == latent_executor::transaction::Mode::Query
                && (budget.granted().state_write_bytes != 0 || budget.granted().effect_count != 0)
            {
                return Err(error(
                    PlatformErrorCode::PermissionDenied,
                    "query write budget denied",
                ));
            }
            lifecycle.transaction_host = Some(Arc::clone(&host));
            if let Some(original) = admission.original_command_cancellation()? {
                lifecycle.bind_original_command_cancellation(original)?;
            }
            if let Some(identity) = host.staging_identity() {
                let observer = lifecycle.staging_observer(identity)?;
                host.bind_staging_observer(observer).map_err(|_| {
                    error(
                        PlatformErrorCode::PermissionDenied,
                        "transaction staging observer refused",
                    )
                })?;
            }
        }
        if permit.is_some() {
            lifecycle.advance(ActivationPhase::Queued, Metadata::new())?;
        }
        let expiry = budget.deadline().monotonic();
        // Keep the original admission reservation and deadline while code is
        // prepared. A cold request does not occupy an execution cell.
        let (key, ready) = match early_ready.take() {
            Some(prepared) => prepared,
            None => {
                self.prepare_ready(&envelope, &token, &budget, &transport)
                    .await?
            }
        };
        let scheduled = if let Some(permit) = permit {
            let _queue = sample.span(Stage::Queue);
            stage(
                self.dependencies
                    .scheduler
                    .enqueue(AdmittedSchedulingRequest {
                        permit,
                        cancellation: control.clone(),
                    }),
                &token,
                expiry,
                &self.clock,
                &transport,
            )
            .await?
        } else {
            // Nested calls reserve one existing cell synchronously. No child
            // can queue behind a parent which holds the capacity it needs.
            lifecycle.scheduled.take().expect("admitted child cell")
        };
        lifecycle.assigned = true;
        // An implementation cannot substitute another reservation or target.
        if scheduled.permit().admission().activation_id() != &envelope.activation_id
            || scheduled.permit().admission().revision()
                != envelope
                    .resolved_revision
                    .as_ref()
                    .expect("pinned revision")
        {
            drop(scheduled);
            return Err(error(
                PlatformErrorCode::IncompatibleContract,
                "scheduler changed the admitted activation",
            ));
        }
        lifecycle.scheduled = Some(scheduled);
        lifecycle.advance(ActivationPhase::Materializing, Metadata::new())?;
        let (prepared, imports) = self
            .materialize(&envelope, &control, &budget, &key, ready)
            .await?;
        self.execute(envelope, lifecycle, control, budget, prepared, imports)
            .await
    }

    async fn execute(
        &self,
        envelope: ActivationEnvelope,
        lifecycle: &mut Lifecycle,
        control: Arc<ActivationControl>,
        budget: ActivationBudget,
        prepared: PreparedUse,
        imports: Vec<BoundImport>,
    ) -> Result<ActivationOutcome, PlatformError> {
        use latent_core::measurement::{Sample, Stage};
        let sample = Sample::for_activation(&envelope.activation_id.0);
        let checks = sample.span(Stage::FinalChecks);
        let expiry = budget.deadline().monotonic();
        if control.token().is_cancelled() {
            return Err(cancelled(control.token()));
        }
        if budget.deadline().is_expired_at(self.clock.monotonic_now()) {
            return Err(deadline_error());
        }
        if let Some(failure) = control.transport().failure() {
            return Err(failure);
        }
        let scheduled = lifecycle
            .scheduled
            .as_ref()
            .expect("assigned execution cell");
        let lease = scheduled.lease();
        let cell_id = lease.id.0.clone();
        let cell = ExecutionCell {
            id: lease.id.clone(),
            class: scheduled
                .permit()
                .admission()
                .obligations()
                .cell_class
                .clone(),
            maximum_memory_bytes: lease.granted_budget.memory_bytes,
            metadata: Metadata::new(),
        };
        let request = ExecutionRequest {
            activation: envelope,
            prepared: prepared.descriptor().clone(),
            cell,
            imports,
            budget: budget.granted().clone(),
        };
        let cancellation = ExecutionControl {
            probe: control.clone(),
            accounting: budget,
            transaction: lifecycle.transaction_host.clone(),
        };
        lifecycle.advance(ActivationPhase::Running, Metadata::new())?;
        lifecycle.transport_stop.mark_backend_started();
        drop(checks);
        let running = sample.span(Stage::Execution);
        let report = execution(
            self.dependencies
                .backend
                .invoke_prepared_contained(request, prepared, &cancellation),
            control.token(),
            expiry,
            &self.clock,
            self.config.cleanup_grace,
            control.transport(),
        )
        .await;
        drop(running);
        if let Some(host) = lifecycle.transaction_host.as_ref() {
            host.observe_host_result(report.host_result);
        }
        let disposition = match report.cleanup {
            ExecutionCleanup::Reusable => "released",
            ExecutionCleanup::AwaitingTransactionCompletion
                if lifecycle.transaction_admission.is_some() =>
            {
                lifecycle.deferred_guest_cleanup = true;
                DEFERRED_GUEST_CLEANUP_DISPOSITION
            }
            ExecutionCleanup::AwaitingTransactionCompletion => {
                lifecycle.quarantine_reason = Some("unowned transaction completion custody".into());
                "quarantined"
            }
            ExecutionCleanup::Quarantine { reason } => {
                let mut end = reason.len().min(256);
                while !reason.is_char_boundary(end) {
                    end -= 1;
                }
                lifecycle.quarantine_reason = Some(reason[..end].to_owned());
                "quarantined"
            }
        };
        Ok(map_execution_outcome(report.outcome, &cell_id, disposition))
    }

    pub(super) fn resolve_and_admit(
        &self,
        envelope: &mut ActivationEnvelope,
        lifecycle: &mut Lifecycle,
        token: &CancellationToken,
        child: Option<super::local_service::ChildAdmission>,
    ) -> Result<(AdmissionPermit, Option<latent_core::ChildBudgetOwner>), PlatformError> {
        self.resolve_and_admit_input(envelope, lifecycle, token, child, None, None)
    }

    pub(super) fn resolve_and_admit_input(
        &self,
        envelope: &mut ActivationEnvelope,
        lifecycle: &mut Lifecycle,
        token: &CancellationToken,
        child: Option<super::local_service::ChildAdmission>,
        maximum_inbound_bytes: Option<usize>,
        selected: Option<(
            latent_routing::ResolvedRevision,
            Arc<dyn latent_routing::ActivationCatalog>,
        )>,
    ) -> Result<(AdmissionPermit, Option<latent_core::ChildBudgetOwner>), PlatformError> {
        let _admit = latent_core::measurement::Sample::for_activation(&envelope.activation_id.0)
            .span(latent_core::measurement::Stage::Admit);
        // A single immutable catalog view supplies both revision selection and
        // policy, even if a deployment changes while this invocation is queued.
        let (resolved, catalog) = if let Some(selected) = selected {
            selected
        } else {
            let catalog = self.dependencies.catalog.pin()?;
            let resolved = catalog.resolve(&envelope.target, Some(&envelope.activation_id.0))?;
            (resolved, catalog)
        };
        if resolved.target != envelope.target || resolved.route_generation != catalog.generation() {
            return Err(error(
                PlatformErrorCode::IncompatibleContract,
                "resolved activation does not match its pinned target",
            ));
        }
        if let Some(child) = &child {
            child.check_target(&resolved)?;
        }
        if let Some(previous) = &lifecycle.resolved {
            if previous != &resolved || lifecycle.budget.is_some() {
                return Err(error(
                    PlatformErrorCode::IncompatibleContract,
                    "admission cannot replace or repeat an accepted revision",
                ));
            }
        } else {
            lifecycle.resolved = Some(resolved.clone());
            lifecycle.advance(
                ActivationPhase::Resolved,
                Metadata::from([
                    ("revision".to_owned(), resolved.revision.0.clone()),
                    ("release".to_owned(), resolved.release.0.clone()),
                    (
                        "route-generation".to_owned(),
                        resolved.route_generation.0.to_string(),
                    ),
                ]),
            )?;
        }
        if token.is_cancelled() {
            return Err(cancelled(token));
        }
        let policy: Arc<dyn RevisionPolicySource> = catalog;
        let admission = self.dependencies.admission.with_policy_source(policy);
        let request = AdmissionRequest {
            activation_id: envelope.activation_id.clone(),
            principal: envelope.principal.clone(),
            revision: resolved,
            requested_budget: envelope.budget.clone(),
            deadline_unix_millis: envelope.deadline_unix_millis,
            payload_bytes: u64::try_from(maximum_inbound_bytes.unwrap_or(envelope.input.len()))
                .map_err(|_| {
                    error(
                        PlatformErrorCode::ResourceExhausted,
                        "activation input size overflow",
                    )
                })?,
            priority: envelope.priority,
            attributes: Metadata::new(),
        };
        // Policy and quota work may consume part of a short allowance. Resample
        // the same live clock at reservation without reanchoring ingress expiry.
        let permit = admission.admit_with_clock(
            request,
            lifecycle.incoming_deadline.as_ref(),
            self.clock.as_ref(),
        )?;
        let child_owner = child
            .map(|child| {
                if !permit.budget_profile().supports_descendants() {
                    return Err(error(
                        PlatformErrorCode::PermissionDenied,
                        "local service requires Phase 3 admission",
                    ));
                }
                child.delegation.accept(
                    permit.effective_budget(),
                    child.control,
                    self.clock.monotonic_now(),
                )
            })
            .transpose()?;
        let budget = if let Some(child) = &child_owner {
            child.accounting().clone()
        } else {
            ActivationBudget::with_profile(
                permit.effective_budget().clone(),
                permit.budget_profile(),
            )
            .map_err(|error| error.to_platform_error())?
        };
        if let Some(observer) = self.clock.deadline_diagnostic_observer() {
            observer.record_for_activation(
                &envelope.activation_id.0,
                latent_core::DeadlineDiagnosticObservation::AdmittedLedger {
                    observed_at: self.clock.monotonic_now(),
                    deadline: permit.deadline().clone(),
                    budget: permit.granted_budget().clone(),
                },
            );
        }
        envelope.budget = permit.granted_budget().clone();
        envelope.deadline_unix_millis = permit.deadline().unix_millis();
        envelope.priority = permit.obligations().priority;
        envelope.resolved_revision = Some(permit.revision().clone());
        // The permit retains this exact revision, stripping caller metadata.
        // Match that sanitization without re-copying all identity fields.
        if let Some(revision) = &mut lifecycle.resolved {
            revision.attributes.clear();
        }
        lifecycle.budget = Some(budget);
        lifecycle.advance(ActivationPhase::Admitted, Metadata::new())?;
        Ok((permit, child_owner))
    }
}
