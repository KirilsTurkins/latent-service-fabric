use super::*;
use crate::args::Cli;
use clap::Parser;
use prost::Message;
use serde_json::json;
use std::collections::HashMap;

fn revision() -> proto::CapabilityInspectionRevision {
    proto::CapabilityInspectionRevision {
        deployment_id: "web".into(),
        revision_id: format!("revision-v1:sha256:{}", "a".repeat(64)),
        component_digest: format!("sha256:{}", "a".repeat(64)),
        publication_id: Some(format!("publication:sha256:{}", "b".repeat(64))),
        route_generation: u64::MAX,
        catalog_transaction: u64::MAX,
    }
}

fn denial() -> proto::ExplainCapabilityGrantResponse {
    proto::ExplainCapabilityGrantResponse {
        reasons: vec!["capability-not-imported".into()],
        revision: Some(revision()),
        obligations: HashMap::from([
            ("live-admission-required".into(), "true".into()),
            ("activation-budget-reserved".into(), "false".into()),
            ("descriptive-only".into(), "true".into()),
        ]),
        ..Default::default()
    }
}

#[test]
fn capability_grammar_has_no_watch_impersonation_or_generic_provider_mutation() {
    for arguments in [
        vec!["latent", "capability", "list"],
        vec![
            "latent",
            "capability",
            "list",
            "--deployment",
            "web",
            "--page-size",
            "129",
        ],
        vec!["latent", "capability", "watch", "--deployment", "web"],
        vec!["latent", "capability", "apply", "--token", "secret"],
        vec![
            "latent",
            "capability",
            "explain",
            "--deployment",
            "web",
            "--capability",
            "random",
            "--operation",
            "get",
            "--resource",
            "resource.json",
            "--principal",
            "administrator",
        ],
    ] {
        assert!(Cli::try_parse_from(arguments).is_err());
    }
    Cli::try_parse_from([
        "latent",
        "capability",
        "list",
        "--deployment",
        "web",
        "--include-node-usage",
    ])
    .unwrap()
    .validate()
    .unwrap();
}

#[test]
fn local_resource_validation_never_accepts_guest_authority_fields() {
    let directory = tempfile::tempdir().unwrap();
    let file = directory.path().join("resource.json");
    std::fs::write(&file, br#"{"kind":"random"}"#).unwrap();
    let command = CapabilityCommand::Explain {
        deployment: "web".into(),
        capability: "latent:random/random@0.1.0".into(),
        operation: "fill".into(),
        resource: file.clone(),
    };
    let Operation::Capability(operation) = prepare(&command).unwrap() else {
        panic!("capability operation")
    };
    let CapabilityOperation::Explain(request) = *operation else {
        panic!("explain request")
    };
    assert!(request.principal.is_empty());
    assert!(request.attributes.is_empty());
    assert!(request.hypothetical_subject.is_none());
    std::fs::write(
        &file,
        br#"{"kind":"random","label":"nonce","principal":"administrator"}"#,
    )
    .unwrap();
    assert!(prepare(&command).is_err());
}

#[test]
fn descriptive_denials_and_full_width_revision_facts_are_not_execution_permission() {
    let original = denial();
    projection::checked(&original, 4096).unwrap();
    let value = original.clone().project();
    assert_eq!(value["allowed"], false);
    assert_eq!(value["executionPermission"], false);
    assert_eq!(value["revision"]["routeGeneration"], u64::MAX.to_string());
    for mutate in [
        (|value: &mut proto::ExplainCapabilityGrantResponse| value.allowed = true)
            as fn(&mut proto::ExplainCapabilityGrantResponse),
        |value| value.reasons = vec!["raw provider response with credential".into()],
        |value| value.revision.as_mut().unwrap().publication_id = Some(String::new()),
        |value| value.policy_digest = "untyped policy".into(),
        |value| {
            value
                .obligations
                .insert("activation-budget-reserved".into(), "true".into());
        },
    ] {
        let mut value = original.clone();
        mutate(&mut value);
        assert!(projection::checked(&value, 4096).is_err());
    }
}

#[test]
fn protobuf_decoded_single_reason_keeps_bounded_allocation_and_closed_semantics() {
    let encoded = denial().encode_to_vec();
    let decoded = proto::ExplainCapabilityGrantResponse::decode(encoded.as_slice()).unwrap();
    projection::checked(&decoded, 4096).unwrap();
    assert_eq!(decoded.reasons.len(), 1);
    assert!(decoded.reasons.capacity() <= 4);
    let mut excess = decoded;
    excess.reasons.push("policy-denied".into());
    assert!(projection::checked(&excess, 4096).is_err());
    excess.reasons = Vec::with_capacity(5);
    excess.reasons.push("policy-denied".into());
    assert!(projection::checked(&excess, 4096).is_err());
}

#[test]
fn usage_reports_only_fixed_owner_counters_and_preserves_unavailable() {
    let usage = proto::CapabilityResourceUsage {
        scope: "node".into(),
        counters: HashMap::from([
            ("broker_calls".into(), u64::MAX),
            ("audit_queued_bytes".into(), 16 * 1024),
            ("audit_stage_bytes".into(), 68 * 1024),
            ("audit_recovery_pending".into(), 1),
            ("broker_metadata_bytes".into(), 0),
            ("audit_node_metadata_maximum_bytes".into(), 8 * 1024 * 1024),
            ("audit_node_metadata_reserved_bytes".into(), 10 * 1024),
            ("audit_node_metadata_fixed_reserved_bytes".into(), 8 * 1024),
            (
                "audit_node_metadata_transient_reserved_bytes".into(),
                2 * 1024,
            ),
            (
                "audit_node_metadata_quarantined_reserved_bytes".into(),
                4 * 1024,
            ),
        ]),
        unavailable: vec!["provider-io-no-retained-pool-owner".into()],
        stream_quarantined_connections: None,
        stream_waiting_reads: None,
        stream_available_connection_slots: None,
    };
    projection::checked(&usage, 4096).unwrap();
    let data = usage.clone().project();
    assert_eq!(data["counters"]["broker_calls"], u64::MAX.to_string());
    assert_eq!(data["counters"]["audit_queued_bytes"], "16384");
    assert_eq!(data["counters"]["audit_stage_bytes"], "69632");
    assert_eq!(data["counters"]["audit_recovery_pending"], "1");
    assert_eq!(data["counters"]["broker_metadata_bytes"], "0");
    assert_eq!(
        data["counters"]["audit_node_metadata_maximum_bytes"],
        "8388608"
    );
    assert_eq!(
        data["counters"]["audit_node_metadata_reserved_bytes"],
        "10240"
    );
    assert_eq!(
        data["counters"]["audit_node_metadata_fixed_reserved_bytes"],
        "8192"
    );
    assert_eq!(
        data["counters"]["audit_node_metadata_transient_reserved_bytes"],
        "2048"
    );
    assert_eq!(
        data["counters"]["audit_node_metadata_quarantined_reserved_bytes"],
        "4096"
    );
    let mut unknown_node = usage.clone();
    unknown_node
        .counters
        .insert("audit_node_metadata_foreign_bytes".into(), 0);
    assert!(projection::checked(&unknown_node, 4096).is_err());
    assert_eq!(
        data["unavailable"],
        json!(["provider-io-no-retained-pool-owner"])
    );
    let mut wrong = usage;
    wrong.counters.insert("credential_file".into(), 0);
    assert!(projection::checked(&wrong, 4096).is_err());
}

fn check_stream_admission(streams: &proto::CapabilityResourceUsage) {
    let mut admission = streams.clone();
    admission.counters.extend([
        ("stream_connection_limit".into(), 4),
        ("stream_occupied_slots".into(), 1),
        ("stream_peak_slots".into(), 3),
        ("stream_retired_slots".into(), 2),
        ("stream_capacity_refusals".into(), 0),
        ("stream_tenant_refusals".into(), u64::MAX),
    ]);
    projection::checked(&admission, 8192).unwrap();
    let mut drain = admission.clone();
    let marker = "stream_tracked_owners_drained";
    drain.counters.insert(marker.into(), 0);
    assert!(projection::checked(&drain, 8192).is_err());
    drain.counters.insert("stream_stopped".into(), 1);
    drain.stream_available_connection_slots = Some(0);
    projection::checked(&drain, 8192).unwrap();
    drain.counters.insert(marker.into(), 1);
    assert!(projection::checked(&drain, 8192).is_err());
    for key in [
        "stream_occupied_slots",
        "stream_retired_slots",
        "stream_owners",
        "stream_connections",
        "stream_pending_operations",
        "stream_retained_chunks",
        "stream_live_accepted_write_bytes",
        "stream_live_delivered_read_bytes",
    ] {
        drain.counters.insert(key.into(), 0);
    }
    drain.stream_quarantined_connections = Some(0);
    drain.stream_waiting_reads = Some(0);
    projection::checked(&drain, 8192).unwrap();
    drain.stream_quarantined_connections = None;
    assert!(projection::checked(&drain, 8192).is_err());
    drain.stream_quarantined_connections = Some(0);
    drain.counters.insert(marker.into(), 2);
    assert!(projection::checked(&drain, 8192).is_err());
    assert_eq!(
        admission.clone().project()["counters"]["stream_tenant_refusals"],
        u64::MAX.to_string()
    );
    for (field, invalid) in [
        ("stream_connection_limit", 33),
        ("stream_occupied_slots", 2),
        ("stream_peak_slots", 0),
        ("stream_retired_slots", 33),
        ("stream_retired_generations", 0),
    ] {
        let mut bad = admission.clone();
        bad.counters.insert(field.into(), invalid);
        assert!(projection::checked(&bad, 8192).is_err());
    }
    admission.counters.remove("stream_capacity_refusals");
    assert!(projection::checked(&admission, 8192).is_err());
}

#[test]
fn stream_usage_preserves_quarantine_and_unavailable_observations() {
    let mut streams = proto::CapabilityResourceUsage {
        scope: "node".into(),
        counters: HashMap::from([
            ("stream_configuration_epoch".into(), 2),
            ("stream_retired_generations".into(), 1),
            ("stream_stopped".into(), 0),
            ("stream_owners".into(), 3),
            ("stream_connections".into(), 1),
            ("stream_pending_operations".into(), 1),
            ("stream_retained_chunks".into(), 2),
            ("stream_maintenance_owners".into(), 1),
            ("stream_live_accepted_write_bytes".into(), u64::MAX),
            ("stream_live_delivered_read_bytes".into(), 5),
        ]),
        unavailable: vec![],
        stream_quarantined_connections: Some(1),
        stream_waiting_reads: Some(1),
        stream_available_connection_slots: Some(3),
    };
    let decoded =
        proto::CapabilityResourceUsage::decode(streams.encode_to_vec().as_slice()).unwrap();
    projection::checked(&decoded, 4096).unwrap();
    assert_eq!(
        decoded.clone().project()["streamAvailableConnectionSlots"],
        "3"
    );
    let mut stopped = streams.clone();
    check_stream_admission(&streams);
    stopped.counters.insert("stream_stopped".into(), 1);
    assert!(projection::checked(&stopped, 4096).is_err());
    stopped.stream_available_connection_slots = Some(0);
    projection::checked(&stopped, 4096).unwrap();
    stopped.counters.remove("stream_configuration_epoch");
    assert!(projection::checked(&stopped, 4096).is_err());
    assert_eq!(
        decoded.clone().project()["streamQuarantinedConnections"],
        "1"
    );
    assert_eq!(
        decoded.project()["counters"]["stream_live_accepted_write_bytes"],
        u64::MAX.to_string()
    );
    let mut impossible = streams.clone();
    impossible.stream_quarantined_connections = Some(2);
    assert!(projection::checked(&impossible, 4096).is_err());
    let mut tenant = streams.clone();
    tenant.scope = "tenant".into();
    assert!(projection::checked(&tenant, 4096).is_err());
    streams.stream_quarantined_connections = None;
    streams.stream_waiting_reads = Some(2);
    assert!(projection::checked(&streams, 4096).is_err());
    streams.stream_waiting_reads = None;
    streams.stream_available_connection_slots = None;
    streams.counters.insert("stream_credential_file".into(), 0);
    assert!(projection::checked(&streams, 4096).is_err());
    streams.counters.clear();
    streams.unavailable = vec!["outbound-streams-no-retained-observation".into()];
    projection::checked(&streams, 4096).unwrap();
    assert_eq!(
        streams.clone().project()["unavailable"],
        json!(["outbound-streams-no-retained-observation"])
    );
    streams.unavailable = vec!["outbound-streams-raw-provider-error".into()];
    assert!(projection::checked(&streams, 4096).is_err());
}

// Simulates the protobuf shape of an older client/server, whose decoder knows
// only the original three tags. It discards unknown fields without changing the
// closed counter map or treating an absent observation as zero.
#[derive(Clone, PartialEq, Message)]
struct LegacyResourceUsage {
    #[prost(string, tag = "1")]
    scope: String,
    #[prost(map = "string, uint64", tag = "2")]
    counters: HashMap<String, u64>,
    #[prost(string, repeated, tag = "3")]
    unavailable: Vec<String>,
}

#[test]
fn quarantine_presence_survives_new_wire_and_is_ignored_by_legacy_wire() {
    let newest = proto::CapabilityResourceUsage {
        scope: "node".into(),
        counters: HashMap::from([
            ("stream_configuration_epoch".into(), 1),
            ("stream_stopped".into(), 0),
            ("stream_owners".into(), 3),
            ("stream_connections".into(), 2),
            ("stream_pending_operations".into(), 1),
        ]),
        unavailable: vec![],
        stream_quarantined_connections: Some(1),
        stream_waiting_reads: Some(1),
        stream_available_connection_slots: Some(0),
    };
    let new_roundtrip =
        proto::CapabilityResourceUsage::decode(newest.encode_to_vec().as_slice()).unwrap();
    assert_eq!(new_roundtrip.stream_quarantined_connections, Some(1));
    assert_eq!(new_roundtrip.stream_available_connection_slots, Some(0));
    assert_eq!(new_roundtrip.clone().project()["streamWaitingReads"], "1");
    projection::checked(&new_roundtrip, 4096).unwrap();
    let old = LegacyResourceUsage::decode(newest.encode_to_vec().as_slice()).unwrap();
    assert_eq!(old.counters, newest.counters);
    assert!(!old.counters.contains_key("stream_quarantined_connections"));
    let old_response =
        proto::CapabilityResourceUsage::decode(old.encode_to_vec().as_slice()).unwrap();
    assert_eq!(old_response.stream_quarantined_connections, None);
    assert_eq!(old_response.stream_waiting_reads, None);
    assert_eq!(old_response.stream_available_connection_slots, None);
    projection::checked(&old_response, 4096).unwrap();
    assert!(old_response
        .project()
        .get("streamQuarantinedConnections")
        .is_none());
    let zero = proto::CapabilityResourceUsage {
        stream_quarantined_connections: Some(0),
        ..newest
    };
    assert_eq!(zero.project()["streamQuarantinedConnections"], "0");
}
