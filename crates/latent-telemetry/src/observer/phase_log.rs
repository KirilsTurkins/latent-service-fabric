//! Phase events have only bounded, fixed-schema fields. Queue their immutable
//! snapshot, reserving the full public log size even if the data is shared.
use super::formatting;
use crate::pipeline::{record, TelemetryPipelineConfig};
use crate::{ActivationObservationContext, LogRecord, LogSeverity, TelemetryRecord};
use std::sync::Arc;

#[derive(Debug, Clone)]
pub(crate) struct PhaseLog {
    context: Arc<ActivationObservationContext>,
    stage: &'static str,
    sequence: u64,
    elapsed: u64,
    timestamp: u64,
    body: String,
}

fn digits(value: u64) -> usize {
    value.checked_ilog10().unwrap_or(0) as usize + 1
}

impl PhaseLog {
    pub(super) fn new(
        context: &Arc<ActivationObservationContext>,
        maximum: usize,
        stage: &'static str,
        sequence: u64,
        elapsed: u64,
        timestamp: u64,
    ) -> Option<Self> {
        // Never keep a field that the log policy would have truncated.
        if context.trace_id.0.len() > maximum
            || context.span_id.0.len() > maximum
            || formatting::fields(context).any(|(_, v)| v.len() > maximum)
        {
            return None;
        }
        Some(Self {
            context: Arc::clone(context),
            stage,
            sequence,
            elapsed,
            timestamp,
            body: format!("activation {stage}"),
        })
    }

    fn widths(&self) -> impl Iterator<Item = (&'static str, usize)> + '_ {
        formatting::fields(&self.context)
            .map(|(key, value)| (key, value.len()))
            .chain(
                self.context
                    .route_generation
                    .map(|id| ("route_generation", digits(id.0))),
            )
            .chain([
                ("stage", self.stage.len()),
                ("elapsed_micros", digits(self.elapsed)),
                ("sequence", digits(self.sequence)),
            ])
    }

    pub(crate) fn bytes(&self) -> Option<usize> {
        let mut bytes = size_of::<TelemetryRecord>()
            .checked_add(self.body.capacity())?
            .checked_add(self.context.trace_id.0.len())?
            .checked_add(self.context.span_id.0.len())?
            .checked_add(record::map_allowance(0)?)?; // empty trace baggage
        let mut count = 0;
        for (key, length) in self.widths() {
            bytes = bytes.checked_add(key.len())?.checked_add(length)?;
            count += 1;
        }
        bytes.checked_add(record::map_allowance(count)?)
    }

    pub(crate) fn valid(&self, config: &TelemetryPipelineConfig) -> bool {
        self.context.trace_id.0.len() <= config.maximum_attribute_value_bytes
            && self.context.span_id.0.len() <= config.maximum_attribute_value_bytes
            && self
                .bytes()
                .is_some_and(|bytes| bytes <= config.maximum_record_bytes)
            && self.widths().enumerate().all(|(i, (name, value))| {
                i < config.maximum_attributes
                    && name.len() <= config.maximum_attribute_name_bytes
                    && value <= config.maximum_attribute_value_bytes
            })
    }

    pub(crate) fn materialize(self) -> LogRecord {
        let mut attributes = formatting::attributes(&self.context, usize::MAX);
        attributes.insert("stage".to_owned(), self.stage.to_owned());
        attributes.insert("elapsed_micros".to_owned(), self.elapsed.to_string());
        attributes.insert("sequence".to_owned(), self.sequence.to_string());
        LogRecord {
            severity: LogSeverity::Info,
            body: self.body,
            trace: Some(formatting::trace(&self.context, usize::MAX)),
            attributes,
            observed_at_unix_millis: self.timestamp,
        }
    }
}
