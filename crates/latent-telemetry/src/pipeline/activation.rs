//! Lifecycle metric dimensions come from finite enums. Keep the static names in
//! the bounded queue and local history. Materialize owned strings only when a
//! reader or an external sink requests the public `MetricPoint`.
use super::{dimensions::valid_metric_dimension, record, TelemetryPipelineConfig};
use crate::{MetricKind, MetricPoint, TelemetryRecord};

type Label = (&'static str, &'static str);

#[derive(Debug, Default, Clone, Copy)]
pub(crate) struct Labels {
    first: Option<Label>,
    second: Option<Label>,
}

impl Labels {
    pub fn one(key: &'static str, value: &'static str) -> Self {
        Self {
            first: Some((key, value)),
            second: None,
        }
    }

    pub fn with_optional(self, name: &'static str, value: Option<&'static str>) -> Self {
        Self {
            second: value.map(|v| (name, v)),
            ..self
        }
    }

    fn iter(self) -> impl Iterator<Item = Label> {
        self.first.into_iter().chain(self.second)
    }
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct ActivationMetric {
    pub name: &'static str,
    pub kind: MetricKind,
    pub value: f64,
    pub unit: &'static str,
    pub attributes: Labels,
    pub observed_at_unix_millis: u64,
}

impl ActivationMetric {
    pub fn materialize(self) -> MetricPoint {
        MetricPoint {
            name: self.name.to_owned(),
            kind: self.kind,
            value: self.value,
            unit: self.unit.to_owned(),
            attributes: self
                .attributes
                .iter()
                .map(|(key, value)| (key.to_owned(), value.to_owned()))
                .collect(),
            observed_at_unix_millis: self.observed_at_unix_millis,
        }
    }

    // Reserve exactly the public representation's cost. Compact storage must
    // neither increase effective retention nor permit a previously invalid point.
    pub fn bytes(&self) -> usize {
        let attributes = self.attributes.iter();
        size_of::<TelemetryRecord>()
            + self.name.len()
            + self.unit.len()
            + record::map_allowance(attributes.count()).expect("at most two dimensions")
            + self
                .attributes
                .iter()
                .map(|(k, v)| k.len() + v.len())
                .sum::<usize>()
    }

    pub fn valid(&self, config: &TelemetryPipelineConfig) -> bool {
        !self.name.is_empty()
            && self.name.len() <= config.maximum_attribute_value_bytes
            && self.unit.len() <= config.maximum_attribute_name_bytes
            && self.value.is_finite()
            && self.bytes() <= config.maximum_record_bytes
            && self.attributes.iter().count() <= config.maximum_attributes
            && self.attributes.iter().all(|(k, v)| {
                !k.is_empty()
                    && k.len() <= config.maximum_attribute_name_bytes
                    && v.len() <= config.maximum_attribute_value_bytes
                    && valid_metric_dimension(k, v)
            })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compact_points_match_public_record_limits_and_accounting() {
        for attributes in [
            Labels::default(),
            Labels::one("stage", "receipt"),
            Labels::one("resource", "memory_bytes").with_optional("outcome", Some("guest_success")),
            Labels::one("tenant", "invalid"),
        ] {
            let metric = ActivationMetric {
                name: "latent.activation.budget.consumed",
                value: 42.0,
                unit: "1",
                kind: MetricKind::Histogram,
                attributes,
                observed_at_unix_millis: 17,
            };
            let record = TelemetryRecord::Metric(metric.materialize());
            let bytes = record::retained_bytes(&record, usize::MAX).unwrap();
            assert_eq!(metric.bytes(), bytes);
            for maximum_record_bytes in [bytes - 1, bytes, bytes + 1] {
                for maximum_attributes in [1, 2, 8] {
                    let config = TelemetryPipelineConfig {
                        maximum_record_bytes,
                        maximum_attributes,
                        ..Default::default()
                    };
                    assert_eq!(metric.valid(&config), record::valid(&record, &config));
                }
            }
        }
    }
}
