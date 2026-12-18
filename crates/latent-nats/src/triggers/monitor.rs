use crate::EventError;
use latent_capabilities::broker::pools::ProviderMetadata;
use std::sync::{
    atomic::{AtomicU64, Ordering},
    Arc, Mutex,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum TriggerTerminal {
    Succeeded,
    DeclaredFailure,
    ReviewedPoison,
    Rejected,
    TimedOut,
    Cancelled,
    Failed,
    Exhausted,
    RecoveryRequired,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum Acknowledgement {
    Accepted,
    RetryScheduled,
    Terminated,
    NotSent,
    Uncertain,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum InboxHoldReason {
    DeliveryUnqualified,
    PayloadTooLarge,
    AdmissionRefused,
    DeliveryLimit,
    AbortProven,
    OutcomeUnconfirmed,
    SettlementRefused,
    AcknowledgementUnconfirmed,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TriggerStep {
    #[serde(serialize_with = "uint_text")]
    pub configuration_epoch: u64,
    pub trigger_index: usize,
    #[serde(serialize_with = "uint_text")]
    pub stream_sequence: u64,
    pub delivery_count: u32,
    /// Remaining configured broker deliveries for an observed transactional pull.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub delivery_allowance_remaining: Option<u32>,
    #[serde(serialize_with = "uint_text")]
    pub route_generation: u64,
    pub terminal: TriggerTerminal,
    /// A current-authorized terminal command was recovered from retained history.
    pub recovered_terminal: bool,
    pub acknowledgement: Acknowledgement,
    /// Why an original transactional delivery remains unsettled.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub inbox_hold_reason: Option<InboxHoldReason>,
    /// Closed error category; never contains broker text, credentials or payload.
    pub error: Option<EventError>,
}

#[expect(
    clippy::trivially_copy_pass_by_ref,
    reason = "Serde passes a borrowed field"
)]
fn uint_text<S: serde::Serializer>(value: &u64, serializer: S) -> Result<S::Ok, S::Error> {
    serializer.collect_str(value)
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct TriggerSnapshot {
    pub configuration_epoch: u64,
    pub triggers: usize,
    pub active_deliveries: u64,
    pub pulls: u64,
    /// Deliveries sent through activation admission, including deduplication.
    pub executions: u64,
    /// Settled activation handles that reached backend invocation.
    pub backend_starts: u64,
    pub recovered_terminal_deliveries: u64,
    pub acknowledged: u64,
    pub retries: u64,
    pub terminated: u64,
    pub exhausted: u64,
    pub uncertain_acknowledgements: u64,
    pub delivery_errors: u64,
    pub connection_attempts: u64,
    pub connection_reuses: u64,
}
#[derive(Clone)]
pub struct TriggerMonitor(pub(super) Arc<Counters>);
pub(super) struct Counters {
    pub epoch: u64,
    pub triggers: usize,
    pub active: AtomicU64,
    pub pulls: AtomicU64,
    pub executions: AtomicU64,
    pub backend_starts: AtomicU64,
    pub recovered_terminal: AtomicU64,
    pub acknowledged: AtomicU64,
    pub retries: AtomicU64,
    pub terminated: AtomicU64,
    pub exhausted: AtomicU64,
    pub uncertain: AtomicU64,
    pub rejected: AtomicU64,
    pub attempts: AtomicU64,
    pub reuses: AtomicU64,
    pub observations: Mutex<Observations>,
    pub _metadata: ProviderMetadata,
}

pub(super) struct Observations {
    last: Option<TriggerStep>,
    inbox_holds: Box<[Option<TriggerStep>]>,
}

impl Observations {
    pub(super) fn new(bindings: usize) -> Self {
        Self {
            last: None,
            inbox_holds: vec![None; bindings].into_boxed_slice(),
        }
    }

    fn record(&mut self, step: TriggerStep) {
        self.last = Some(step);
        let hold = &mut self.inbox_holds[step.trigger_index];
        if step.inbox_hold_reason.is_some() {
            *hold = Some(step);
        } else if matches!(
            step.acknowledgement,
            Acknowledgement::Accepted | Acknowledgement::Terminated
        ) && hold.is_some_and(|held| held.stream_sequence == step.stream_sequence)
        {
            *hold = None;
        }
    }

    fn snapshot(&self, limit: usize) -> (Option<TriggerStep>, usize, Vec<TriggerStep>) {
        let holds = self.inbox_holds.iter().flatten();
        (
            self.last,
            holds.clone().count(),
            holds.take(limit).copied().collect(),
        )
    }
}

impl TriggerMonitor {
    /// Most recent terminal delivery or rejected poll. Idle polls do not erase it.
    pub fn last_step(&self) -> Option<TriggerStep> {
        self.0
            .observations
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .last
    }
    /// Latest step, total observed holds, and up to `limit` held binding observations.
    /// These observations do not establish durable disposition or broker custody.
    pub fn delivery_observations(
        &self,
        limit: usize,
    ) -> (Option<TriggerStep>, usize, Vec<TriggerStep>) {
        self.0
            .observations
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .snapshot(limit)
    }
    pub(super) fn record(&self, step: TriggerStep) {
        self.0
            .observations
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .record(step);
    }
    #[must_use]
    pub fn snapshot(&self) -> TriggerSnapshot {
        let c = &self.0;
        let n = |v: &AtomicU64| v.load(Ordering::Acquire);
        TriggerSnapshot {
            configuration_epoch: c.epoch,
            triggers: c.triggers,
            active_deliveries: n(&c.active),
            pulls: n(&c.pulls),
            executions: n(&c.executions),
            backend_starts: n(&c.backend_starts),
            recovered_terminal_deliveries: n(&c.recovered_terminal),
            acknowledged: n(&c.acknowledged),
            retries: n(&c.retries),
            terminated: n(&c.terminated),
            exhausted: n(&c.exhausted),
            uncertain_acknowledgements: n(&c.uncertain),
            delivery_errors: n(&c.rejected),
            connection_attempts: n(&c.attempts),
            connection_reuses: n(&c.reuses),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_confirmed_settlement_for_the_same_binding_and_sequence_clears_a_hold() {
        let held = TriggerStep {
            configuration_epoch: 7,
            trigger_index: 0,
            stream_sequence: u64::MAX - 1,
            delivery_count: 2,
            delivery_allowance_remaining: Some(1),
            route_generation: 9,
            terminal: TriggerTerminal::RecoveryRequired,
            recovered_terminal: false,
            acknowledgement: Acknowledgement::NotSent,
            inbox_hold_reason: Some(InboxHoldReason::PayloadTooLarge),
            error: Some(EventError::InvalidEvent),
        };
        let mut observations = Observations::new(2);
        observations.record(held);
        let accepted = TriggerStep {
            terminal: TriggerTerminal::Succeeded,
            acknowledgement: Acknowledgement::Accepted,
            inbox_hold_reason: None,
            error: None,
            ..held
        };
        let other_binding = TriggerStep {
            trigger_index: 1,
            ..accepted
        };
        observations.record(other_binding);
        assert_eq!(observations.last, Some(other_binding));
        assert_eq!(&*observations.inbox_holds, &[Some(held), None]);

        observations.record(TriggerStep {
            stream_sequence: u64::MAX,
            ..accepted
        });
        assert_eq!(&*observations.inbox_holds, &[Some(held), None]);

        let unconfirmed = TriggerStep {
            acknowledgement: Acknowledgement::Uncertain,
            inbox_hold_reason: Some(InboxHoldReason::AcknowledgementUnconfirmed),
            ..accepted
        };
        observations.record(unconfirmed);
        assert_eq!(&*observations.inbox_holds, &[Some(unconfirmed), None]);
        observations.record(accepted);
        assert_eq!(&*observations.inbox_holds, &[None, None]);

        observations.record(held);
        let other_hold = TriggerStep {
            trigger_index: 1,
            ..held
        };
        observations.record(other_hold);
        assert_eq!(observations.snapshot(1), (Some(other_hold), 2, vec![held]));
    }
}
