use super::{
    consumer::Ack, driver::stopped, InboxDelivery, InboxHoldReason, TriggerBinding, TriggerTerminal,
};
use crate::EventError;
use latent_activation::{ActivationOutcome, ActivationRequest, TraceContext};
use latent_commit::atomic::Outcome;
use latent_core::ClockSample;
use latent_core::{
    ActivationId, ContractId, FunctionId, IncomingDeadline, Metadata, PlatformErrorCode, ServiceId,
    SpanId, TenantId, TraceId,
};
use latent_node::transaction_runtime::{NativeTransactionAdmission, OwnedTransactionCompletion};
use latent_node::{
    ActivationTransportInterruption, InboundActivationReservation, LocalActivationManager,
};
use latent_routing::InvocationTarget;
use std::{sync::Arc, time::Duration};
use tokio::sync::watch;

pub(super) struct DeliveryOutcome {
    pub terminal: TriggerTerminal,
    pub acknowledgement: Ack,
    pub completion: Option<OwnedTransactionCompletion>,
    pub hold_reason: Option<InboxHoldReason>,
    pub stopping: bool,
}

impl DeliveryOutcome {
    pub fn new(terminal: TriggerTerminal, acknowledgement: Ack) -> Self {
        Self {
            terminal,
            acknowledgement,
            completion: None,
            hold_reason: None,
            stopping: false,
        }
    }

    pub fn hold(reason: InboxHoldReason) -> Self {
        Self {
            hold_reason: Some(reason),
            ..Self::new(TriggerTerminal::RecoveryRequired, Ack::Hold)
        }
    }
}

pub(super) async fn execute(
    mut reservation: InboundActivationReservation,
    payload: &[u8],
    stop: &mut watch::Receiver<bool>,
    transaction: Option<(&InboxDelivery, Arc<NativeTransactionAdmission>)>,
) -> DeliveryOutcome {
    reservation.input_buffer()[..payload.len()].copy_from_slice(payload);
    let Ok(mut activation) = reservation.start(payload.len()) else {
        return if transaction.is_some() {
            DeliveryOutcome::hold(InboxHoldReason::AdmissionRefused)
        } else {
            DeliveryOutcome::new(TriggerTerminal::Rejected, Ack::Retry)
        };
    };
    let receipt = tokio::select! {
        biased;
        ()=stopped(stop)=>{
            let cleanup = activation.interrupt_for_cleanup(ActivationTransportInterruption::Disconnected);
            let _ = tokio::time::timeout(Duration::from_secs(3), cleanup).await;
            let (terminal, ack) = interrupted(transaction.is_some());
            return DeliveryOutcome {
                stopping: true,
                hold_reason: transaction.is_some().then_some(InboxHoldReason::OutcomeUnconfirmed),
                ..DeliveryOutcome::new(terminal, ack)
            };
        },
        receipt=&mut activation=>receipt,
    };
    if let Some((delivery, admission)) = transaction {
        let completion = admission.take_owned_completion().ok().flatten();
        transaction_outcome(completion, delivery)
    } else {
        let (terminal, ack) = outcome(&receipt.outcome);
        DeliveryOutcome::new(terminal, ack)
    }
}

pub(super) fn interrupted(transactional: bool) -> (TriggerTerminal, Ack) {
    if transactional {
        // A detached cleanup does not prove whether the durable owner committed.
        (TriggerTerminal::RecoveryRequired, Ack::Hold)
    } else {
        (TriggerTerminal::Cancelled, Ack::Retry)
    }
}
pub(super) fn root_request(
    binding: &TriggerBinding,
    id: ActivationId,
    deadline: IncomingDeadline,
) -> ActivationRequest {
    ActivationRequest {
        activation_id: Some(id.clone()),
        parent_activation_id: None,
        root_activation_id: None,
        principal: binding.principal(),
        target: InvocationTarget {
            tenant: TenantId(binding.tenant.clone()),
            service: ServiceId(binding.service.clone()),
            contract: ContractId(binding.contract.clone()),
            function: FunctionId(binding.function.clone()),
            route: binding.route.clone(),
        },
        deadline_unix_millis: Some(deadline.unix_millis()),
        priority: 0,
        trace: TraceContext {
            trace_id: TraceId(id.0.clone()),
            span_id: SpanId(id.0),
            trace_flags: 0,
            baggage: Metadata::new(),
        },
        idempotency_key: None,
        retry_attempt: 0,
        budget: binding.activation_budget(),
        // Display names are not part of the durable input identity. Including
        // them in transaction metadata would change the command fingerprint on
        // a compatible trigger rename and prevent recovery of a redelivery.
        metadata: if binding.transaction.is_some() {
            Metadata::new()
        } else {
            Metadata::from([("trigger.id".into(), binding.id.clone())])
        },
        input: Vec::new(),
        input_media_type: "application/vnd.latent.wit-values.v1+json".into(),
    }
}
pub(super) fn outcome(outcome: &ActivationOutcome) -> (TriggerTerminal, Ack) {
    match outcome {
        ActivationOutcome::Succeeded(_) => (TriggerTerminal::Succeeded, Ack::Success),
        ActivationOutcome::DeclaredError { .. } => {
            (TriggerTerminal::DeclaredFailure, Ack::Terminate)
        }
        ActivationOutcome::Failed { error, .. } => match error.code {
            PlatformErrorCode::PermissionDenied
            | PlatformErrorCode::Unauthenticated
            | PlatformErrorCode::InvalidArgument
            | PlatformErrorCode::IncompatibleContract => {
                (TriggerTerminal::Rejected, Ack::Terminate)
            }
            PlatformErrorCode::DeadlineExceeded => (TriggerTerminal::TimedOut, Ack::Retry),
            PlatformErrorCode::Cancelled => (TriggerTerminal::Cancelled, Ack::Retry),
            _ => (TriggerTerminal::Failed, Ack::Retry),
        },
    }
}

pub(super) fn transaction_outcome(
    completion: Option<OwnedTransactionCompletion>,
    delivery: &InboxDelivery,
) -> DeliveryOutcome {
    use latent_node::transaction_runtime::{
        CommandCompletionDisposition, TransactionCompletionResult,
    };
    let Some(completion) = completion else {
        return DeliveryOutcome::hold(InboxHoldReason::OutcomeUnconfirmed);
    };
    let (record, retained) = match &completion.result {
        TransactionCompletionResult::Command(CommandCompletionDisposition::Durable {
            command,
            result,
            cleanup_failure: None,
            ..
        }) => (Some(command), Some(result.as_ref())),
        TransactionCompletionResult::Existing {
            command,
            result: Ok(result),
            ..
        } => (Some(command), result.as_deref()),
        _ => (None, None),
    };
    let disposition = record
        .filter(|record| delivery.matches(record))
        .and_then(|record| terminal_broker_disposition(record.outcome()));
    if let Some((terminal, acknowledgement)) = disposition {
        if completion.authority.with_current(&mut || {}).is_ok() {
            return DeliveryOutcome {
                completion: Some(completion),
                ..DeliveryOutcome::new(terminal, acknowledgement)
            };
        }
    }
    let aborted = match &completion.result {
        TransactionCompletionResult::Command(CommandCompletionDisposition::Retired {
            command,
            ..
        })
        | TransactionCompletionResult::PendingRetired {
            command,
            proof: Ok(_),
            ..
        } => Some(command),
        // A newly persisted technical abort has the same positive disposition
        // as a recovered abort. Both still require original identity and
        // current authority, and neither permits a terminal acknowledgement.
        _ => record.filter(|command| command.outcome() == Outcome::Aborted),
    };
    if let Some(command) = aborted.filter(|command| {
        delivery.matches(command) && completion.authority.with_current(&mut || {}).is_ok()
    }) {
        return DeliveryOutcome::hold(abort_hold_reason(
            command.outcome(),
            retained.and_then(latent_commit::atomic::DurableResult::code),
        ));
    }
    DeliveryOutcome::hold(InboxHoldReason::OutcomeUnconfirmed)
}

pub(super) fn abort_hold_reason(outcome: Outcome, retained_code: Option<&str>) -> InboxHoldReason {
    match (outcome, retained_code) {
        (Outcome::Aborted, Some("invalid-argument")) => InboxHoldReason::PoisonInputRetained,
        _ => InboxHoldReason::AbortProven,
    }
}

pub(super) fn terminal_broker_disposition(outcome: Outcome) -> Option<(TriggerTerminal, Ack)> {
    match outcome {
        Outcome::Committed => Some((TriggerTerminal::Succeeded, Ack::Success)),
        Outcome::Rejected => Some((TriggerTerminal::DeclaredFailure, Ack::Terminate)),
        Outcome::Pending | Outcome::Aborted => None,
    }
}

impl super::NatsTriggers {
    pub(super) fn reserve(
        &mut self,
        manager: &LocalActivationManager,
        index: usize,
    ) -> crate::Result<(InboundActivationReservation, IncomingDeadline, String)> {
        self.sequence = self
            .sequence
            .checked_add(1)
            .ok_or(EventError::BudgetExhausted)?;
        let inbox = format!("{}.{:016x}", self.namespace, self.sequence);
        let id = ActivationId(format!(
            "trigger-{}-{:016x}",
            &self.namespace[11..],
            self.sequence
        ));
        let binding = &self.config.bindings[index];
        let arrival = ClockSample::system_now();
        let duration = Duration::from_millis(self.config.operation_timeout_millis);
        let deadline = IncomingDeadline::new(
            arrival.monotonic() + duration,
            arrival.unix_millis() + self.config.operation_timeout_millis,
        );
        let reservation = manager.reserve_inbound(
            root_request(binding, id, deadline),
            self.config.maximum_payload_bytes,
            deadline,
        )?;
        reservation.publication_eligibility()?;
        Ok((reservation, deadline, inbox))
    }
}
