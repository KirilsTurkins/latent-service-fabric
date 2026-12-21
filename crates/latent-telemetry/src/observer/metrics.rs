use latent_core::{ActivationPhase, BudgetConsumption, ResourceBudget};

use crate::{
    ActivationObservation, ActivationObservationKind, ActivationOutcomeClass,
    ActivationTerminalObservation, MetricKind,
};

use super::{formatting, Correlation, SharedActivationObserver};
use crate::pipeline::{ActivationMetric, Labels};

impl SharedActivationObserver {
    pub(super) fn emit_lifecycle(&self, correlation: &Correlation, event: &ActivationObservation) {
        self.phase_duration(correlation, event);
        if let ActivationObservationKind::AdmittedGrant(grant) = &event.kind {
            self.grants(grant, event.occurred_at_unix_millis);
            return;
        }
        let stage = formatting::stage(&event.kind);
        match &event.kind {
            ActivationObservationKind::Cancellation(disposition) => {
                let result = formatting::cancellation(*disposition);
                self.emit_metric(
                    "latent.activation.cancellations",
                    MetricKind::Counter,
                    1.0,
                    "1",
                    Labels::one("result", result),
                    event.occurred_at_unix_millis,
                );
            }
            ActivationObservationKind::Cleanup(disposition) => {
                let disposition = formatting::cleanup(*disposition);
                self.emit_metric(
                    "latent.execution.cleanup",
                    MetricKind::Counter,
                    1.0,
                    "1",
                    Labels::one("disposition", disposition),
                    event.occurred_at_unix_millis,
                );
            }
            ActivationObservationKind::Terminal(terminal) => {
                self.terminal_metrics(correlation, terminal, event);
                if terminal.class != ActivationOutcomeClass::GuestSuccess {
                    self.lifecycle_count("failure", event.occurred_at_unix_millis);
                    self.lifecycle_log(correlation, event, "failure");
                }
            }
            ActivationObservationKind::Phase { .. }
            | ActivationObservationKind::Received
            | ActivationObservationKind::AdmittedGrant(_) => {}
        }
        self.lifecycle_count(stage, event.occurred_at_unix_millis);
        self.lifecycle_log(correlation, event, stage);
    }

    fn lifecycle_count(&self, stage: &'static str, timestamp: u64) {
        self.emit_metric(
            "latent.activation.lifecycle.events",
            MetricKind::Counter,
            1.0,
            "1",
            Labels::one("stage", stage),
            timestamp,
        );
    }

    fn phase_duration(&self, correlation: &Correlation, event: &ActivationObservation) {
        let Some((phase, duration)) = correlation.previous_phase else {
            return;
        };
        let kind = ActivationObservationKind::Phase { phase, sequence: 0 };
        self.emit_metric(
            "latent.activation.lifecycle.duration",
            MetricKind::Histogram,
            number(micros(duration)),
            "us",
            Labels::one("stage", formatting::stage(&kind)),
            event.occurred_at_unix_millis,
        );
        if phase == ActivationPhase::Queued {
            self.emit_metric(
                "latent.scheduler.queue.wait",
                MetricKind::Histogram,
                number(micros(duration)),
                "us",
                Labels::default(),
                event.occurred_at_unix_millis,
            );
        }
    }

    fn grants(&self, grant: &ResourceBudget, timestamp: u64) {
        for (resource, value) in [
            ("cpu_fuel", grant.cpu_fuel),
            ("memory_bytes", grant.memory_bytes),
            ("log_bytes", grant.log_bytes),
        ] {
            self.resource_metric(
                "latent.activation.budget.granted",
                resource,
                value,
                None,
                timestamp,
            );
        }
        if let Some(millis) = grant.wall_time_limit_millis {
            self.resource_metric(
                "latent.activation.budget.granted",
                "wall_time_micros",
                millis.saturating_mul(1000),
                None,
                timestamp,
            );
        }
    }

    fn terminal_metrics(
        &self,
        correlation: &Correlation,
        terminal: &ActivationTerminalObservation,
        event: &ActivationObservation,
    ) {
        let labels = Labels::one("outcome", terminal.class.as_str()).with_optional(
            "error_code",
            terminal
                .platform_code
                .map(latent_core::PlatformErrorCode::wire_code),
        );
        self.emit_metric(
            "latent.activation.outcomes",
            MetricKind::Counter,
            1.0,
            "1",
            labels,
            event.occurred_at_unix_millis,
        );
        self.emit_metric(
            "latent.activation.latency",
            MetricKind::Histogram,
            number(micros(event.elapsed)),
            "us",
            labels,
            event.occurred_at_unix_millis,
        );
        for (resource, value) in consumption(&terminal.consumption) {
            self.resource_metric(
                "latent.activation.budget.consumed",
                resource,
                value,
                Some(terminal.class.as_str()),
                event.occurred_at_unix_millis,
            );
        }
        if let Some(grant) = &correlation.granted {
            for (resource, used, limit) in [
                ("cpu_fuel", terminal.consumption.cpu_fuel, grant.cpu_fuel),
                (
                    "memory_bytes",
                    terminal.consumption.peak_memory_bytes,
                    grant.memory_bytes,
                ),
                ("log_bytes", terminal.consumption.log_bytes, grant.log_bytes),
            ] {
                if used > 0 && used >= limit {
                    self.emit_metric(
                        "latent.activation.budget.limit_reached",
                        MetricKind::Counter,
                        1.0,
                        "1",
                        Labels::one("resource", resource),
                        event.occurred_at_unix_millis,
                    );
                }
            }
        }
    }

    fn resource_metric(
        &self,
        name: &'static str,
        resource: &'static str,
        value: u64,
        outcome: Option<&'static str>,
        timestamp: u64,
    ) {
        let labels = Labels::one("resource", resource).with_optional("outcome", outcome);
        self.emit_metric(
            name,
            MetricKind::Histogram,
            number(value),
            "1",
            labels,
            timestamp,
        );
    }

    pub(super) fn emit_metric(
        &self,
        name: &'static str,
        kind: MetricKind,
        value: f64,
        unit: &'static str,
        attributes: Labels,
        timestamp: u64,
    ) {
        self.submitted(&self.telemetry.try_activation_metric(ActivationMetric {
            name,
            kind,
            value,
            unit,
            attributes,
            observed_at_unix_millis: timestamp,
        }));
    }
}

pub(super) fn consumption(value: &BudgetConsumption) -> [(&'static str, u64); 4] {
    [
        ("cpu_fuel", value.cpu_fuel),
        ("memory_bytes", value.peak_memory_bytes),
        ("wall_time_micros", value.wall_time_micros),
        ("log_bytes", value.log_bytes),
    ]
}

pub(super) fn micros(value: std::time::Duration) -> u64 {
    u64::try_from(value.as_micros()).unwrap_or(u64::MAX)
}

#[allow(
    clippy::cast_precision_loss,
    reason = "MetricPoint stores approximate floating point observations; lifecycle logs retain exact integer values."
)]
fn number(value: u64) -> f64 {
    value as f64
}
