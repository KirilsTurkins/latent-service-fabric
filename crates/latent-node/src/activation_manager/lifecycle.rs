use std::sync::Arc;

use latent_activation::{ActivationEnvelope, ActivationOutcome};
use latent_core::{
    ActivationBudget, ActivationClock, ActivationId, ActivationPhase, ActivationTerminalState,
    BudgetConsumption, CancelDisposition, IncomingDeadline, Metadata, PlatformError,
    PlatformErrorCode,
};
use latent_routing::ResolvedRevision;
use latent_scheduler::ScheduledActivation;
use latent_telemetry::ActivationCleanupDisposition;

use crate::activation_runner::{failure_for_platform_error, outcome_consumption};
use crate::budgeted_activation::{outcome_terminal_state, replace_consumption};
use crate::journal::JournalOwner;
use crate::CancellationRegistration;

use super::control::error;
use super::observation::{Observation, ObservationServices};
use super::transport_stop::{ActivationTransportInterruption, TransportStop};

/// Owns cleanup and terminal publication once. Every execution future borrows
/// this guard and is destroyed before its Drop can finalize accounting.
pub(super) struct Lifecycle {
    journal: Option<JournalOwner>,
    cancellation: Option<CancellationRegistration>,
    clock: Arc<dyn ActivationClock>,
    pub(super) transport_stop: Arc<TransportStop>,
    pub(super) incoming_deadline: Option<IncomingDeadline>,
    pub(super) budget: Option<ActivationBudget>,
    pub(super) inbound_permit: Option<latent_admission::AdmissionPermit>,
    pub(super) resolved: Option<ResolvedRevision>,
    pub(super) scheduled: Option<ScheduledActivation>,
    pub(super) child_control: Option<Arc<super::probes::ActivationControl>>,
    pub(super) transaction_admission: Option<Arc<dyn super::TransactionActivationAdmission>>,
    pub(super) transaction_host: Option<Arc<dyn latent_executor::transaction::TransactionHost>>,
    pub(super) canonical_input_memory: Option<latent_core::HostMemoryReservation>,
    pub(super) quarantine_reason: Option<String>,
    pub(super) deferred_guest_cleanup: bool,
    pub(super) assigned: bool,
    observation: Option<Observation>,
}

impl Lifecycle {
    pub(super) fn new(
        journal: JournalOwner,
        cancellation: CancellationRegistration,
        clock: Arc<dyn ActivationClock>,
        transport_stop: Arc<TransportStop>,
        incoming_deadline: Option<IncomingDeadline>,
    ) -> Self {
        Self {
            journal: Some(journal),
            cancellation: Some(cancellation),
            clock,
            transport_stop,
            incoming_deadline,
            budget: None,
            inbound_permit: None,
            resolved: None,
            scheduled: None,
            child_control: None,
            transaction_admission: None,
            transaction_host: None,
            canonical_input_memory: None,
            quarantine_reason: None,
            deferred_guest_cleanup: false,
            assigned: false,
            observation: None,
        }
    }

    pub(super) fn begin_observation(
        &mut self,
        services: Option<&ObservationServices>,
        envelope: &ActivationEnvelope,
    ) {
        if let Some(services) = services {
            let journal = self.journal.as_ref().expect("accepted journal owner");
            self.observation = Some(Observation::new(
                services.clone(),
                journal.serial(),
                envelope,
                journal.stamp(),
            ));
        }
    }

    pub(super) fn observe_cancellation(&mut self) {
        if self.registration().token().is_cancelled() {
            if let Some(observation) = &mut self.observation {
                observation.cancellation(CancelDisposition::Accepted);
            }
        }
    }

    pub(super) fn observe_cleanup(&mut self, disposition: ActivationCleanupDisposition) {
        if let Some(observation) = &mut self.observation {
            observation.cleanup(disposition);
        }
    }

    pub(super) fn registration(&self) -> &CancellationRegistration {
        self.cancellation
            .as_ref()
            .expect("live cancellation registration")
    }
    pub(super) fn activation_id(&self) -> &ActivationId {
        self.registration().activation_id()
    }

    pub(super) fn staging_observer(
        &self,
        identity: latent_executor::transaction::TransactionStagingIdentity,
    ) -> Result<Arc<dyn latent_executor::transaction::TransactionStagingObserver>, PlatformError>
    {
        self.journal
            .as_ref()
            .expect("original journal owner")
            .staging_observer(identity)
    }

    pub(super) fn bind_original_command_cancellation(
        &self,
        original: crate::transaction_runtime::OriginalCommandCancellation,
    ) -> Result<(), PlatformError> {
        self.journal
            .as_ref()
            .expect("original journal owner")
            .bind_original_command_cancellation(original, self.registration().weak_owner())
    }

    pub(super) fn advance(
        &mut self,
        phase: ActivationPhase,
        attributes: Metadata,
    ) -> Result<(), PlatformError> {
        if phase == ActivationPhase::Admitted {
            if let Some(budget) = &self.budget {
                self.journal
                    .as_ref()
                    .expect("live lifecycle journal")
                    .record_grant(budget);
            }
        }
        let stamp = self
            .journal
            .as_mut()
            .expect("live lifecycle journal")
            .advance(phase, attributes)?;
        if let Some(observer) = self.clock.deadline_diagnostic_observer() {
            observer.record_for_activation(
                &self.activation_id().0,
                latent_core::DeadlineDiagnosticObservation::LifecyclePhase {
                    observed_at: self.clock.monotonic_now(),
                    phase,
                },
            );
        }
        if let Some(observation) = &mut self.observation {
            observation.advance(
                stamp,
                self.resolved.as_ref(),
                self.budget.as_ref().map(ActivationBudget::granted),
            );
        }
        Ok(())
    }

    fn reclaim(&mut self) {
        if !self.transport_stop.backend_started() {
            if let Some(host) = &self.transaction_host {
                // No guest Store or accepted continuation entered the backend.
                // Native I/O still needs its independent retirement witness.
                host.finish_guest_access();
            }
        }
        // An unfilled inbound reservation has never received an execution cell.
        drop(self.inbound_permit.take());
        self.observe_cancellation();
        let mut disposition = if self.assigned {
            ActivationCleanupDisposition::Abandoned
        } else {
            ActivationCleanupDisposition::NoCell
        };
        if let Some(scheduled) = self.scheduled.take() {
            if self.transport_stop.backend_started() {
                // The backend/pool has not completed a reusable disposition.
                drop(scheduled);
            } else {
                scheduled.reclaim_before_execution();
                disposition = ActivationCleanupDisposition::ReclaimedBeforeExecution;
            }
        }
        self.observe_cleanup(disposition);
    }

    pub(super) fn complete(mut self, outcome: ActivationOutcome) -> ActivationOutcome {
        self.reclaim();
        self.publish(outcome)
    }

    pub(super) fn receipt(mut self, outcome: ActivationOutcome) -> super::ActivationReceipt {
        let activation_id = self.activation_id().clone();
        self.reclaim();
        let outcome = self.publish(outcome);
        // Terminal observation needs the pin. The receipt is its final owner.
        super::ActivationReceipt {
            activation_id,
            resolved_revision: self.resolved.take(),
            outcome,
        }
    }

    pub(super) async fn complete_transaction(
        &mut self,
        mut outcome: ActivationOutcome,
    ) -> ActivationOutcome {
        let Some(admission) = self.transaction_admission.clone() else {
            return outcome;
        };
        let Some(budget) = self.budget.clone() else {
            return outcome;
        };
        if !self.transport_stop.backend_started() {
            if let Some(host) = &self.transaction_host {
                host.finish_guest_access();
            }
        }
        // Observe actual guest consumption before a business result becomes
        // eligible for commit. Finalization closes spending, while the opaque
        // completion control retains only the original acceptance fences.
        if let Some(stop) = self.transport_stop.failure() {
            outcome = failure_for_platform_error(stop, outcome_consumption(&outcome));
        }
        let now = self.clock.monotonic_now();
        let deadline = budget.check_deadline_at(now).err();
        self.record_deadline_decision(now, budget.deadline().monotonic(), deadline.is_some());
        let finalized = budget.finalize_at(Some(&outcome_consumption(&outcome)), now);
        let consumption = finalized.consumption().clone();
        outcome = if let Some(error) = deadline.or_else(|| finalized.violation().cloned()) {
            failure_for_platform_error(error.to_platform_error(), consumption)
        } else {
            replace_consumption(outcome, consumption)
        };
        let control = super::TransactionCommitControl::new(
            self.registration().handle(),
            self.transport_stop.clone(),
            self.clock.clone(),
            budget,
        );
        admission.complete(outcome, control).await
    }

    fn publish(&mut self, mut outcome: ActivationOutcome) -> ActivationOutcome {
        let _publish = latent_core::measurement::Sample::for_activation(&self.activation_id().0)
            .span(latent_core::measurement::Stage::Retirement);
        let commit_accepted = self.registration().commit_accepted();
        if let Some(stop) = self.transport_stop.failure().filter(|_| !commit_accepted) {
            // Raw interruption is provisional, not an accepted explicit Cancel.
            // Existing deadline/finalization checks and the registry winner below
            // keep their authority. Cleanup disposition was already observed.
            outcome = failure_for_platform_error(stop, outcome_consumption(&outcome));
        }
        if let Some(budget) = &self.budget {
            let now = self.clock.monotonic_now();
            let deadline = (!commit_accepted)
                .then(|| budget.check_deadline_at(now).err())
                .flatten();
            self.record_deadline_decision(now, budget.deadline().monotonic(), deadline.is_some());
            let finalized = budget.finalize_at(Some(&outcome_consumption(&outcome)), now);
            let consumption = finalized.consumption().clone();
            outcome = if let Some(error) = deadline.or_else(|| {
                (!commit_accepted)
                    .then(|| finalized.violation().cloned())
                    .flatten()
            }) {
                failure_for_platform_error(error.to_platform_error(), consumption)
            } else {
                replace_consumption(outcome, consumption)
            };
        } else if let Some(deadline) = self.incoming_deadline {
            let now = self.clock.monotonic_now();
            let expired = now >= deadline.monotonic();
            self.record_deadline_decision(now, Some(deadline.monotonic()), expired);
            // Resolution/admission failure and unpolled abandonment can precede
            // ledger construction. They still retain the original ingress limit;
            // an accepted explicit cancellation keeps its registry winner below.
            if expired {
                outcome = failure_for_platform_error(
                    super::control::deadline_error(),
                    outcome_consumption(&outcome),
                );
            }
        }
        let journal = self.journal.as_ref().expect("one terminal publication");
        if let Err(failure) = journal.validate_terminal(&outcome) {
            outcome = failure_for_platform_error(failure, outcome_consumption(&outcome));
        }
        // Linearize the winner before recording the result. Registration stays
        // present until the journal's status and terminal event are committed.
        let publication = self
            .registration()
            .publish_terminal(outcome_terminal_state(&outcome));
        let cancellation_accepted = publication.cancellation_reason.is_some();
        if publication.state == ActivationTerminalState::Cancelled {
            if let Some(reason) = publication.cancellation_reason {
                outcome = failure_for_platform_error(
                    error(PlatformErrorCode::Cancelled, &reason),
                    outcome_consumption(&outcome),
                );
            }
        }
        let (outcome, stamp) = self
            .journal
            .take()
            .expect("live terminal reservation")
            .finish_with_stamp(outcome);
        if let Some(observer) = self.clock.deadline_diagnostic_observer() {
            observer.record_for_activation(
                &self.activation_id().0,
                latent_core::DeadlineDiagnosticObservation::TerminalWinner {
                    observed_at: self.clock.monotonic_now(),
                    terminal_state: outcome_terminal_state(&outcome),
                },
            );
        }
        drop(self.cancellation.take());
        if let Some(observation) = &mut self.observation {
            if cancellation_accepted {
                observation.cancellation(CancelDisposition::Accepted);
            }
            observation.terminal(&outcome, stamp, self.resolved.as_ref());
        }
        outcome
    }

    fn record_deadline_decision(
        &self,
        now: std::time::Instant,
        expires_at: Option<std::time::Instant>,
        expired: bool,
    ) {
        if let Some(observer) = self.clock.deadline_diagnostic_observer() {
            observer.record_for_activation(
                &self.activation_id().0,
                latent_core::DeadlineDiagnosticObservation::TerminalDecision {
                    observed_at: now,
                    expires_at,
                    decision: if expired {
                        latent_core::DeadlineDiagnosticDecision::DeadlineExceeded
                    } else {
                        latent_core::DeadlineDiagnosticDecision::Accepted
                    },
                },
            );
        }
    }
}

impl Drop for Lifecycle {
    fn drop(&mut self) {
        if self.journal.is_none() {
            return;
        }
        // Inner async work (including a Wasmtime store and prepared-use token)
        // has already been dropped. Dispose cell then quota before accounting.
        self.reclaim();
        let code = if self.registration().commit_accepted() {
            PlatformErrorCode::Unavailable
        } else if std::thread::panicking() {
            PlatformErrorCode::Internal
        } else if self.transport_stop.cause()
            == Some(ActivationTransportInterruption::DeadlineExceeded)
        {
            PlatformErrorCode::DeadlineExceeded
        } else {
            PlatformErrorCode::Cancelled
        };
        let message = if code == PlatformErrorCode::Unavailable {
            "transaction completion owner abandoned after commit acceptance"
        } else if code == PlatformErrorCode::DeadlineExceeded {
            "activation transport deadline exceeded"
        } else {
            "activation handle abandoned before terminal completion"
        };
        let outcome =
            failure_for_platform_error(error(code, message), BudgetConsumption::default());
        let _ = self.publish(outcome);
    }
}
