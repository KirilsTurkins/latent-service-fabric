use super::{NativeTransactionAdmission, TransactionAdmissionResult, TransactionCompletionResult};
use crate::activation_runner::{failure_for_platform_error, outcome_consumption};
use crate::transaction_runtime::{CommandCompletion, CommandCompletionDisposition};
use crate::TransactionCommitControl;
use latent_activation::{ActivationOutcome, ActivationSuccess};
use latent_commit::atomic::{AtomicError, Outcome};
use latent_core::{BudgetConsumption, DeclaredError, Metadata, PlatformError, PlatformErrorCode};
use latent_executor::transaction::TransactionHost;
use std::sync::Arc;

#[cfg(test)]
mod tests;

impl NativeTransactionAdmission {
    #[expect(
        clippy::too_many_lines,
        reason = "Keep the original affine completion and its optional cancellation metadata proof in one explicit disposition match"
    )]
    pub(super) async fn complete_native(
        &self,
        outcome: ActivationOutcome,
        control: TransactionCommitControl,
    ) -> ActivationOutcome {
        use latent_core::measurement::{Sample, Stage};
        let sample = Sample::current();
        let _completion = sample.span(Stage::TxCompletion);
        // Release after disposition, including every early return. A detached
        // physical job still owns its ordinary writer and authorization fences.
        let _turn = self
            .publication_turn
            .lock()
            .ok()
            .and_then(|mut slot| slot.take());
        let outcome = match self.validator.as_ref().map(|v| v.validate(&outcome)) {
            Some(Err(error)) => failure_for_platform_error(error, outcome_consumption(&outcome)),
            _ => outcome,
        };
        let consumption = outcome_consumption(&outcome);
        let original_failure = original_failed_outcome(&outcome);
        let admitted = match self.take_result() {
            Ok(Some(admitted)) => admitted,
            Ok(None) => return outcome,
            Err(_) => return unavailable(consumption),
        };
        let Ok(retained) = self.retained_capacity() else {
            return unavailable(consumption);
        };
        let (result, observation) = match admitted {
            TransactionAdmissionResult::Command { claim, host } => {
                let identity = claim.record().clone();
                let lane = match host
                    .authorization
                    .role
                    .as_ref()
                    .map(|role| role.retain_lane())
                    .transpose()
                {
                    Ok(lane) => lane.flatten(),
                    Err(_) => return unavailable(consumption),
                };
                let completion = CommandCompletion::new(
                    claim,
                    host.clone(),
                    self.owners.effects.clone(),
                    self.owners.time.clone(),
                    control.clone(),
                );
                let disposition = match completion {
                    Ok(completion) => completion.finish(outcome).await,
                    Err(_) => CommandCompletionDisposition::RecoveryRequired {
                        command: identity,
                        retained_native: Some(Arc::clone(&retained)),
                        cleanup_failure: host.retire().await.err(),
                    },
                };
                let failure_code = original_failure.as_ref().and_then(platform_failure_code);
                let disposition = self
                    .persist_terminal_abort(
                        disposition,
                        &host,
                        failure_code,
                        &control,
                        original_failure.as_ref(),
                        lane,
                    )
                    .await;
                let observation = command_observation(&disposition, consumption, original_failure);
                (
                    TransactionCompletionResult::Command(disposition),
                    observation,
                )
            }
            TransactionAdmissionResult::Query { host } => {
                let view = host.identity();
                let retiring = sample.span(Stage::TxRetire);
                let retired = host.retire().await.is_ok();
                drop(retiring);
                // Recheck after actual native destruction; guest calls and
                // ledger spending stay closed throughout this completion.
                let current = !host
                    .technical_fault
                    .load(std::sync::atomic::Ordering::Acquire)
                    && control.matches(host.activation_id(), host.budget())
                    && control.is_current()
                    && host.authorization.authorize_query_completion().is_ok()
                    && retained.check_current().is_ok();
                let outcome = if current && retired {
                    outcome
                } else {
                    unavailable(consumption.clone())
                };
                let observation = bodyless_observation(&outcome);
                (
                    TransactionCompletionResult::Query {
                        outcome,
                        view,
                        retained: Arc::clone(&host.memory),
                        native: Arc::clone(&retained),
                    },
                    observation,
                )
            }
            TransactionAdmissionResult::Existing { command, retained } => {
                let (command, result) = match self.replay_existing(&command).await {
                    Ok((command, result)) => (command, Ok(result)),
                    Err(error) => (command, Err(error)),
                };
                (
                    TransactionCompletionResult::Existing {
                        command,
                        result,
                        retained,
                    },
                    outcome,
                )
            }
            TransactionAdmissionResult::Pending(pending) => {
                let result = self
                    .complete_pre_host(pending, &outcome, &control, Arc::clone(&retained))
                    .await;
                let observation = match &result {
                    TransactionCompletionResult::Command(disposition) => {
                        command_observation(disposition, consumption, original_failure)
                    }
                    _ => outcome,
                };
                (result, observation)
            }
        };
        self.publish_completion(result, observation)
    }

    fn publish_completion(
        &self,
        result: TransactionCompletionResult,
        observation: ActivationOutcome,
    ) -> ActivationOutcome {
        with_completion_binding(
            self.bind_completion_retention(&result),
            observation,
            |observation| match self.completion.lock() {
                Ok(mut slot) if slot.is_none() => {
                    *slot = Some(result);
                    // The actual view/work and result now retain this same guard.
                    // The admission shell adds no lifetime after physical completion.
                    if let Ok(mut retention) = self.retention.lock() {
                        retention.take();
                    }
                    observation
                }
                _ => unavailable(outcome_consumption(&observation)),
            },
        )
    }
}

fn platform_failure_code(outcome: &ActivationOutcome) -> Option<PlatformErrorCode> {
    match outcome {
        ActivationOutcome::Failed { error, .. } => Some(error.code),
        _ => None,
    }
}

fn original_failed_outcome(outcome: &ActivationOutcome) -> Option<ActivationOutcome> {
    platform_failure_code(outcome).map(|_| outcome.clone())
}

fn with_completion_binding(
    binding: Result<(), PlatformError>,
    observation: ActivationOutcome,
    publish: impl FnOnce(ActivationOutcome) -> ActivationOutcome,
) -> ActivationOutcome {
    match binding {
        Ok(()) => publish(observation),
        // An explicit data refusal cannot become recovery uncertainty. No owned
        // completion is published, so the ordinary wire path forwards this same
        // platform failure before disclosing command metadata or a result body.
        Err(error) => failure_for_platform_error(error, outcome_consumption(&observation)),
    }
}

fn command_observation(
    disposition: &CommandCompletionDisposition,
    consumption: BudgetConsumption,
    original_failure: Option<ActivationOutcome>,
) -> ActivationOutcome {
    match disposition {
        CommandCompletionDisposition::Durable { result, .. } => match result.outcome() {
            Outcome::Committed if original_failure.is_none() => empty_success(consumption),
            Outcome::Rejected if original_failure.is_none() => ActivationOutcome::DeclaredError {
                error: DeclaredError {
                    code: result.code().unwrap_or("rejected").into(),
                    message: String::new(),
                    payload: (Vec::new()).into(),
                    media_type: String::new(),
                    metadata: Metadata::new(),
                },
                consumption,
            },
            Outcome::Aborted => aborted_observation(result.code(), consumption, original_failure),
            _ => unavailable(consumption),
        },
        CommandCompletionDisposition::Retired {
            reason: AtomicError::Conflict,
            ..
        } => conflict_observation(consumption, original_failure.as_ref()),
        _ => unavailable(consumption),
    }
}

fn conflict_observation(
    consumption: BudgetConsumption,
    original_failure: Option<&ActivationOutcome>,
) -> ActivationOutcome {
    if original_failure.is_some() {
        return unavailable(consumption);
    }
    failure_for_platform_error(
        super::error(
            PlatformErrorCode::StateConflict,
            "transaction-state-conflict",
        ),
        consumption,
    )
}

fn aborted_observation(
    code: Option<&str>,
    consumption: BudgetConsumption,
    original_failure: Option<ActivationOutcome>,
) -> ActivationOutcome {
    match original_failure {
        Some(ActivationOutcome::Failed {
            terminal_state,
            error,
            ..
        }) if code == Some(error.code.wire_code()) => ActivationOutcome::Failed {
            terminal_state,
            error,
            consumption,
        },
        None if code == Some("state-conflict") => failure_for_platform_error(
            super::error(
                PlatformErrorCode::StateConflict,
                "transaction-state-conflict",
            ),
            consumption,
        ),
        None if code == Some(PlatformErrorCode::ResourceExhausted.wire_code()) => {
            failure_for_platform_error(
                super::error(
                    PlatformErrorCode::ResourceExhausted,
                    "transaction-resource-exhausted",
                ),
                consumption,
            )
        }
        _ => unavailable(consumption),
    }
}

fn bodyless_observation(outcome: &ActivationOutcome) -> ActivationOutcome {
    let consumption = outcome_consumption(outcome);
    match outcome {
        ActivationOutcome::Succeeded(_) => empty_success(consumption),
        ActivationOutcome::DeclaredError { error, .. } => ActivationOutcome::DeclaredError {
            error: DeclaredError {
                code: error.code.clone(),
                message: String::new(),
                payload: (Vec::new()).into(),
                media_type: String::new(),
                metadata: Metadata::new(),
            },
            consumption,
        },
        ActivationOutcome::Failed {
            terminal_state,
            error,
            ..
        } => ActivationOutcome::Failed {
            terminal_state: *terminal_state,
            error: error.clone(),
            consumption,
        },
    }
}
fn empty_success(consumption: BudgetConsumption) -> ActivationOutcome {
    ActivationOutcome::Succeeded(ActivationSuccess {
        output: (Vec::new()).into(),
        output_media_type: String::new(),
        consumption,
        committed_state_version: None,
        effect_ids: Vec::new(),
        metadata: Metadata::new(),
    })
}
fn unavailable(consumption: BudgetConsumption) -> ActivationOutcome {
    failure_for_platform_error(
        super::error(
            PlatformErrorCode::Unavailable,
            "transaction-recovery-required",
        ),
        consumption,
    )
}
