//! Represent lifecycle records by immutable fields until an exporter or a
//! reader needs the public strings. Each event and span retains its own full
//! charge, even where an identical snapshot is shared between them.
use super::{
    formatting,
    metrics::{consumption, micros},
    Correlation, SharedActivationObserver,
};
use crate::pipeline::{record, TelemetryPipelineConfig};
use crate::{
    ActivationObservation, ActivationObservationContext, ActivationObservationKind as Kind,
    ActivationOutcomeClass, ActivationTerminalObservation, LogRecord, LogSeverity, SpanRecord,
    TelemetryRecord,
};
use std::sync::Arc;

const SPAN: &str = "latent.activation";

#[derive(Debug, Clone)]
enum Details {
    Received,
    Transition(u64),
    Result(&'static str, &'static str),
    Terminal(Arc<ActivationTerminalObservation>),
}

#[derive(Debug, Clone)]
enum Entry {
    Log {
        body: String,
        severity: LogSeverity,
        timestamp: u64,
    },
    Span {
        status: &'static str,
        started: u64,
        ended: u64,
    },
}

#[derive(Debug, Clone)]
pub(crate) struct LifecycleRecord {
    context: Arc<ActivationObservationContext>,
    stage: &'static str,
    elapsed: u64,
    details: Details,
    entry: Entry,
}

enum Value {
    Text(&'static str),
    Number(u64),
}
impl Value {
    fn width(&self) -> usize {
        match self {
            Self::Text(s) => s.len(),
            Self::Number(n) => digits(*n),
        }
    }
    fn render(self) -> String {
        match self {
            Self::Text(s) => s.to_owned(),
            Self::Number(n) => n.to_string(),
        }
    }
}

fn digits(value: u64) -> usize {
    value.checked_ilog10().unwrap_or(0) as usize + 1
}

impl LifecycleRecord {
    pub(super) fn log(
        context: &Arc<ActivationObservationContext>,
        stage: &'static str,
        event: &ActivationObservation,
    ) -> Self {
        let (severity, _) = outcome(&event.kind);
        let details = match &event.kind {
            Kind::Phase { sequence, .. } => Details::Transition(*sequence),
            Kind::Cancellation(v) => Details::Result("result", formatting::cancellation(*v)),
            Kind::Cleanup(v) => Details::Result("cleanup", formatting::cleanup(*v)),
            Kind::Terminal(t) => Details::Terminal(Arc::new(t.clone())),
            Kind::Received | Kind::AdmittedGrant(_) => Details::Received,
        };
        Self {
            context: Arc::clone(context),
            stage,
            elapsed: micros(event.elapsed),
            details,
            entry: Entry::Log {
                body: format!("activation {stage}"),
                severity,
                timestamp: event.occurred_at_unix_millis,
            },
        }
    }

    pub(super) fn span(&self, received_at: u64, event: &ActivationObservation) -> Self {
        // Anchor elapsed monotonic time at receipt, even across a wall rollback.
        let started = received_at.saturating_mul(1_000_000);
        let elapsed = u64::try_from(event.elapsed.as_nanos()).unwrap_or(u64::MAX);
        let (_, status) = outcome(&event.kind);
        Self {
            context: Arc::clone(&self.context),
            stage: self.stage,
            elapsed: self.elapsed,
            details: self.details.clone(),
            entry: Entry::Span {
                started,
                ended: started.saturating_add(elapsed),
                status,
            },
        }
    }

    pub(super) fn fits(&self, maximum: usize) -> bool {
        self.context.trace_id.0.len() <= maximum
            && self.context.span_id.0.len() <= maximum
            && formatting::fields(&self.context).all(|(_, v)| v.len() <= maximum)
    }

    fn fields(&self, mut visit: impl FnMut(&'static str, Value)) {
        use Value::{Number, Text};
        visit("stage", Text(self.stage));
        visit("elapsed_micros", Number(self.elapsed));
        match &self.details {
            Details::Received => {}
            Details::Transition(seq) => visit("sequence", Number(*seq)),
            Details::Result(name, result) => visit(name, Text(result)),
            Details::Terminal(t) => {
                visit("outcome", Text(t.class.as_str()));
                visit(
                    "terminal_state",
                    Text(formatting::terminal(t.terminal_state)),
                );
                visit("sequence", Number(t.sequence));
                if let Some(code) = t.platform_code {
                    visit("error_code", Text(code.wire_code()));
                }
                for (name, value) in consumption(&t.consumption) {
                    visit(name, Number(value));
                }
            }
        }
    }

    fn widths(&self, mut visit: impl FnMut(&'static str, usize)) {
        for (key, value) in formatting::fields(&self.context) {
            visit(key, value.len());
        }
        if let Some(id) = self.context.route_generation {
            visit("route_generation", digits(id.0));
        }
        self.fields(|key, value| visit(key, value.width()));
    }

    pub(crate) fn bytes(&self) -> Option<usize> {
        let size = match &self.entry {
            Entry::Log { body, .. } => body.capacity(),
            Entry::Span { status, .. } => SPAN.len() + status.len(),
        };
        let mut bytes = size_of::<TelemetryRecord>()
            .checked_add(size)?
            .checked_add(self.context.trace_id.0.len())?
            .checked_add(self.context.span_id.0.len())?
            .checked_add(record::map_allowance(0)?)?; // empty trace baggage
        let mut count = 0;
        self.widths(|key, len| {
            bytes = bytes.saturating_add(key.len()).saturating_add(len);
            count += 1;
        });
        bytes.checked_add(record::map_allowance(count)?)
    }

    pub(crate) fn valid(&self, config: &TelemetryPipelineConfig) -> bool {
        let limit = config.maximum_attribute_value_bytes;
        let mut valid =
            self.context.trace_id.0.len() <= limit && self.context.span_id.0.len() <= limit;
        if let Entry::Span { status, .. } = self.entry {
            valid &= SPAN.len() <= limit && status.len() <= limit;
        }
        let mut count = 0;
        self.widths(|name, len| {
            count += 1;
            valid &= name.len() <= config.maximum_attribute_name_bytes && len <= limit;
        });
        valid
            && count <= config.maximum_attributes
            && self
                .bytes()
                .is_some_and(|b| b <= config.maximum_record_bytes)
    }

    pub(crate) fn materialize(self, maximum: usize) -> TelemetryRecord {
        let mut attributes = formatting::attributes(&self.context, maximum);
        self.fields(|name, value| {
            attributes.insert(name.to_owned(), value.render());
        });
        let trace = formatting::trace(&self.context, maximum);
        match self.entry {
            Entry::Log {
                body,
                severity,
                timestamp,
            } => TelemetryRecord::Log(LogRecord {
                severity,
                body,
                trace: Some(trace),
                attributes,
                observed_at_unix_millis: timestamp,
            }),
            Entry::Span {
                started,
                ended,
                status,
            } => TelemetryRecord::Span(SpanRecord {
                name: SPAN.to_owned(),
                trace,
                parent_span_id: None,
                started_at_unix_nanos: started,
                ended_at_unix_nanos: ended,
                status: status.to_owned(),
                attributes,
            }),
        }
    }
}

impl SharedActivationObserver {
    pub(super) fn lifecycle_log(
        &self,
        correlation: &Correlation,
        event: &ActivationObservation,
        stage: &'static str,
    ) {
        let log = LifecycleRecord::log(&correlation.context, stage, event);
        let span = (stage == "completion" && matches!(event.kind, Kind::Terminal(_)))
            .then(|| log.span(correlation.received_at, event));
        let maximum = self.config.maximum_field_value_bytes;
        let compact = log.fits(maximum);
        for record in [Some(log), span].into_iter().flatten() {
            // Never queue a field that the log policy would have truncated.
            let result = if compact {
                self.telemetry.try_lifecycle_record(record)
            } else {
                match record.materialize(maximum) {
                    TelemetryRecord::Log(log) => self.telemetry.try_emit_log(log),
                    TelemetryRecord::Span(span) => self.telemetry.try_emit_span(span),
                    _ => unreachable!("lifecycle records only contain spans or logs"),
                }
            };
            self.submitted(&result);
        }
    }
}

fn outcome(kind: &Kind) -> (LogSeverity, &'static str) {
    match kind {
        Kind::Terminal(t) => match t.class {
            ActivationOutcomeClass::GuestSuccess => (LogSeverity::Info, "ok"),
            ActivationOutcomeClass::GuestDomainError => (LogSeverity::Warn, "declared_error"),
            ActivationOutcomeClass::PlatformFailure => (LogSeverity::Error, "error"),
        },
        _ => (LogSeverity::Info, "ok"),
    }
}
