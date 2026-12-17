//! Offline application input. Does not open a node, issuer, broker or store.
use super::Failure;
use latent_core::PlatformErrorCode;
use latent_nats::{
    deferred::{event_idempotency_profile, JetStreamQualification},
    NatsConfig,
};
use std::io::{Read, Write};

const MAX_INPUT: usize = 131_072;

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Selection {
    format_version: u32,
    configuration: NatsConfig,
    qualification: JetStreamQualification,
    tenant: String,
    topic: String,
}

pub(super) fn run() -> Result<(), Failure> {
    let id = compute(std::io::stdin().lock())
        .ok_or_else(|| Failure::new("event-profile-input", PlatformErrorCode::InvalidArgument))?;
    let result = serde_json::json!({"schemaVersion": "latent.event-profile-input.v1",
        "idempotencyProfile": id, "authorityInstalled": false, "brokerObserved": false});
    writeln!(std::io::stdout().lock(), "{result}")
        .map_err(|_| Failure::new("event-profile-output", PlatformErrorCode::Unavailable))
}

fn compute(input: impl Read) -> Option<String> {
    let mut data = Vec::new();
    input
        .take(MAX_INPUT as u64 + 1)
        .read_to_end(&mut data)
        .ok()?;
    if data.len() > MAX_INPUT || data.iter().find(|c| !c.is_ascii_whitespace()) != Some(&b'{') {
        return None;
    }
    let selection: Selection = serde_json::from_slice(&data).ok()?;
    if selection.format_version != 1 {
        return None;
    }
    event_idempotency_profile(
        &selection.configuration,
        &selection.tenant,
        &selection.topic,
        &selection.qualification,
    )
    .ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn input() -> serde_json::Value {
        json!({"formatVersion": 1, "tenant":"examples", "topic":"updated",
            "configuration":{"formatVersion":1, "publicRoots":true, "extraRoots":[],
                "endpoint":{"serverName":"broker.example","peer":"1.1.1.1:4222","allowNonPublicPeer":false},
                "topics":[{"tenant":"examples","topic":"updated","subject":"updates","stream":"DURABLE",
                           "duplicateWindowMillis":30000}],
                "idempotencyNamespace":"example","maximumPayloadBytes":8192,"timeoutMillis":5000},
            "qualification":{"formatVersion":1,"serverVersion":"2.14.6","streamCreated":"2026-10-12T12:31:29Z",
                "maximumMessages":64,"maximumBytes":1_048_576,"maximumAgeMillis":0,"maximumMessageBytes":65536}})
    }

    #[test]
    fn exact_topic_and_stream_incarnation_are_required_before_selecting_a_profile() {
        let mut selection = input();
        let original = compute(selection.to_string().as_bytes()).unwrap();
        assert_eq!(original.len(), "js-window-v1:".len() + 64);
        selection["qualification"]["streamCreated"] = json!("2026-10-12T12:31:30Z");
        let later = compute(selection.to_string().as_bytes()).unwrap();
        assert_ne!(original, later);
        selection["tenant"] = json!("other");
        assert!(compute(selection.to_string().as_bytes()).is_none());
    }

    #[test]
    fn offline_profile_refuses_secret_fields_bad_limits_and_oversize_documents() {
        let mut extra = input();
        extra["credentialFile"] = json!("untrusted");
        assert!(compute(extra.to_string().as_bytes()).is_none());
        let mut invalid = input();
        invalid["qualification"]["maximumMessageBytes"] = json!(0);
        assert!(compute(invalid.to_string().as_bytes()).is_none());
        let oversized = " ".repeat(MAX_INPUT) + &input().to_string();
        assert!(compute(oversized.as_bytes()).is_none());
        assert!(compute(b"[]".as_slice()).is_none());
    }
}
