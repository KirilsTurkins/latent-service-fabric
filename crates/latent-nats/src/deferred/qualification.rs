use crate::{config::text, protocol, EventError, NatsConfig, Result, TopicMapping};
use serde::{Deserialize, Serialize};

/// Operator-measured stream configuration. No guest supplies this record.
/// The narrow profile forbids purge/deletion and eviction of accepted history;
/// changing any qualified field requires a new retained dispatch profile.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct JetStreamQualification {
    pub format_version: u32,
    /// Exact qualified software version, observed inside the authenticated TLS INFO.
    pub server_version: String,
    pub stream_created: String,
    pub maximum_messages: u64,
    pub maximum_bytes: u64,
    /// Zero means no age eviction. A finite value must cover the duplicate window.
    pub maximum_age_millis: u64,
    pub maximum_message_bytes: u32,
}

impl JetStreamQualification {
    pub fn validate(&self, mapping: &TopicMapping, config: &NatsConfig) -> Result<()> {
        self.validate_limits(
            config.maximum_payload_bytes,
            mapping.duplicate_window_millis,
        )
    }

    pub(crate) fn validate_limits(
        &self,
        maximum_payload_bytes: usize,
        minimum_retention_millis: u64,
    ) -> Result<()> {
        if self.format_version != 1
            || !text(&self.server_version, 64)
            || self.server_version.capacity() > 64
            || !text(&self.stream_created, 64)
            || self.stream_created.capacity() > 64
            || !created_at(&self.stream_created)
            || !(1..=100_000).contains(&self.maximum_messages)
            || !(4096..=64 * 1024 * 1024).contains(&self.maximum_bytes)
            || (self.maximum_age_millis != 0
                && (self.maximum_age_millis < minimum_retention_millis
                    || self.maximum_age_millis > 604_800_000))
            || u64::from(self.maximum_message_bytes) > self.maximum_bytes
            || usize::try_from(self.maximum_message_bytes)
                .is_ok_and(|maximum| maximum < maximum_payload_bytes + 4096)
            || self.maximum_message_bytes > 1024 * 1024
        {
            return Err(EventError::InvalidEvent);
        }
        Ok(())
    }
}

pub(crate) fn created_at(value: &str) -> bool {
    let bytes = value.as_bytes();
    if !(20..=30).contains(&bytes.len())
        || bytes[4] != b'-'
        || bytes[7] != b'-'
        || bytes[10] != b'T'
        || bytes[13] != b':'
        || bytes[16] != b':'
        || bytes.last() != Some(&b'Z')
        || bytes[..19]
            .iter()
            .enumerate()
            .any(|(i, byte)| !matches!(i, 4 | 7 | 10 | 13 | 16) && !byte.is_ascii_digit())
        || (bytes.len() > 20
            && (bytes[19] != b'.'
                || bytes.len() == 21
                || !bytes[20..bytes.len() - 1].iter().all(u8::is_ascii_digit)))
    {
        return false;
    }
    let number = |start, end| value[start..end].parse::<u32>().unwrap_or(0);
    let year = number(0, 4);
    let month = number(5, 7);
    let days = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 if year % 4 == 0 && (year % 100 != 0 || year % 400 == 0) => 29,
        2 => 28,
        _ => return false,
    };
    year != 0
        && (1..=days).contains(&number(8, 10))
        && number(11, 13) < 24
        && number(14, 16) < 60
        && number(17, 19) < 60
}

#[derive(Deserialize)]
struct StreamInfo<'a> {
    #[serde(rename = "type", borrow)]
    kind: &'a str,
    #[serde(borrow)]
    created: &'a str,
    #[serde(borrow)]
    config: StreamConfig<'a>,
    state: Option<StreamHistory>,
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq)]
pub(crate) struct StreamHistory {
    pub(crate) messages: u64,
    pub(crate) first_seq: u64,
    pub(crate) last_seq: u64,
}

impl StreamHistory {
    fn validate(self, limit: u64) -> Result<Self> {
        let consistent = if self.messages == 0 {
            (self.first_seq == 0 && self.last_seq == 0)
                || self.first_seq == self.last_seq.saturating_add(1)
        } else {
            self.first_seq != 0
                && self
                    .last_seq
                    .checked_sub(self.first_seq)
                    .is_some_and(|span| self.messages - 1 <= span)
        };
        if !consistent || self.messages > limit {
            return Err(EventError::PermissionDenied);
        }
        Ok(self)
    }

    pub(crate) fn require_in_range(self, sequence: u64) -> Result<()> {
        if self.messages == 0 || !(self.first_seq..=self.last_seq).contains(&sequence) {
            return Err(EventError::Unavailable);
        }
        Ok(())
    }
}

#[derive(Deserialize)]
#[expect(
    clippy::struct_excessive_bools,
    reason = "immutable literal broker configuration flags"
)]
struct StreamConfig<'a> {
    #[serde(borrow)]
    name: &'a str,
    #[serde(borrow)]
    subjects: Vec<&'a str>,
    storage: &'a str,
    #[serde(default, borrow)]
    persist_mode: Option<&'a str>,
    retention: &'a str,
    discard: &'a str,
    num_replicas: u32,
    max_msgs: i64,
    max_msgs_per_subject: i64,
    max_bytes: i64,
    max_age: u64,
    max_msg_size: i32,
    duplicate_window: u64,
    #[serde(default)]
    no_ack: bool,
    #[serde(default)]
    deny_delete: bool,
    #[serde(default)]
    deny_purge: bool,
    #[serde(default)]
    sealed: bool,
    #[serde(default)]
    allow_rollup_hdrs: bool,
    #[serde(default)]
    discard_new_per_subject: bool,
    #[serde(default)]
    allow_msg_ttl: bool,
    #[serde(default)]
    allow_atomic: bool,
    #[serde(default)]
    allow_msg_counter: bool,
    #[serde(default)]
    allow_msg_schedules: bool,
    subject_transform: Option<serde::de::IgnoredAny>,
    republish: Option<serde::de::IgnoredAny>,
    mirror: Option<serde::de::IgnoredAny>,
    sources: Option<serde::de::IgnoredAny>,
}

pub(super) fn validate_response(
    bytes: &[u8],
    qualification: &JetStreamQualification,
    mapping: &TopicMapping,
    config: &NatsConfig,
) -> Result<()> {
    protocol::guard(bytes)?;
    let expected: Vec<_> = config
        .topics
        .iter()
        .filter(|topic| topic.stream == mapping.stream)
        .map(|topic| topic.subject.as_str())
        .collect();
    validate_stream_response(
        bytes,
        qualification,
        &mapping.stream,
        &expected,
        mapping.duplicate_window_millis,
        true,
    )
    .map(|_| ())
}

pub(crate) fn validate_stream_response(
    bytes: &[u8],
    qualification: &JetStreamQualification,
    name: &str,
    expected: &[&str],
    duplicate_window_millis: u64,
    require_publish_ack: bool,
) -> Result<Option<StreamHistory>> {
    protocol::guard(bytes)?;
    let info: StreamInfo<'_> =
        serde_json::from_slice(bytes).map_err(|_| EventError::Unavailable)?;
    let stream = info.config;
    // 8192-byte framing bounds decoding before allocation; the admitted
    // request prepays 128 KiB of protocol/descriptor scratch as well as its body.
    if info.kind != "io.nats.jetstream.api.v1.stream_info_response"
        || info.created != qualification.stream_created
        || stream.name != name
        || stream.subjects.len() > 16
        || stream
            .subjects
            .iter()
            .any(|subject| !expected.contains(subject))
        || expected
            .iter()
            .any(|subject| !stream.subjects.contains(subject))
        || stream.storage != "file"
        || stream.persist_mode.is_some_and(|mode| mode != "default")
        || stream.retention != "limits"
        || stream.discard != "new"
        || stream.num_replicas != 1
        || u64::try_from(stream.max_msgs).ok() != Some(qualification.maximum_messages)
        // A tighter subject limit can evict accepted history before the
        // global discard-new limit is reached. The broker must report it.
        || (stream.max_msgs_per_subject != -1
            && stream.max_msgs_per_subject <= stream.max_msgs)
        || u64::try_from(stream.max_bytes).ok() != Some(qualification.maximum_bytes)
        || stream.max_age != qualification.maximum_age_millis * 1_000_000
        || u32::try_from(stream.max_msg_size).ok() != Some(qualification.maximum_message_bytes)
        || stream.duplicate_window != duplicate_window_millis * 1_000_000
        || (require_publish_ack && stream.no_ack)
        || !stream.deny_delete
        || !stream.deny_purge
        || stream.sealed
        || stream.allow_rollup_hdrs
        || stream.discard_new_per_subject
        || stream.allow_msg_ttl
        || stream.allow_atomic
        || stream.allow_msg_counter
        || stream.allow_msg_schedules
        || stream.subject_transform.is_some()
        || stream.republish.is_some()
        || stream.mirror.is_some()
        || stream.sources.is_some()
    {
        return Err(EventError::PermissionDenied);
    }
    if require_publish_ack {
        // The publish profile has no reason to interpret stream occupancy.
        return Ok(None);
    }
    let history = info.state.ok_or(EventError::Unavailable)?;
    history.validate(qualification.maximum_messages).map(Some)
}

#[cfg(test)]
mod tests;
