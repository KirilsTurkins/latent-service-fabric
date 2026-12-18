mod association;
mod inventory;
mod preparation;
mod publications;
mod validation;

use latent_control_store::VersionedDeployment;
use latent_manifest::ManifestCodec;
use latent_wire::management::{deployment_to_proto, proto};

use super::{bounds, node, prepare, response};

fn release() -> proto::ReleaseDescriptor {
    proto::ReleaseDescriptor {
        package_digest: None,
        publication: None,
        digest: format!("sha256:{}", "a".repeat(64)),
        artifact_reference: "local:release:opaque".to_owned(),
        service: "examples/echo".to_owned(),
        semantic_version: "0.1.0".to_owned(),
        world: "examples:echo/service@0.1.0".to_owned(),
        publisher: String::new(),
        media_type: "application/wasm".to_owned(),
        size_bytes: u64::MAX,
        created_at_unix_millis: 0,
        admitted: true,
        annotations: [("purpose".to_owned(), "quoted\n\"value".to_owned())].into(),
        tenant: Some("examples".to_owned()),
    }
}

#[test]
fn activation_tree_preserves_future_enums_numeric_presence_and_history_gaps() {
    let reply = proto::InspectActivationTreeResponse {
        schema_version: 1,
        retained_history_only: true,
        history_available: true,
        page: Some(proto::PageResponse::default()),
        nodes: vec![proto::ActivationTreeNode {
            activation_id: "child".into(),
            root_activation_id: "root".into(),
            parent_activation_id: Some("root".into()),
            phase: "materializing".into(),
            principal_kind: "service".into(),
            last_updated_unix_millis: u64::MAX,
            diagnostic: Some(proto::ActivationDiagnostic {
                schema_version: 1,
                stage: 777,
                reason: 778,
                profile: Some(779),
                configured_bound: Some(0),
                calculated_requirement: Some(u64::MAX),
                ..proto::ActivationDiagnostic::default()
            }),
            ..proto::ActivationTreeNode::default()
        }],
        ..proto::InspectActivationTreeResponse::default()
    };
    bounds::checked(&reply, 64 * 1024).unwrap();
    let value = response::activation_tree(reply).unwrap().data;
    assert_eq!(value["externalCompletion"], "unknown");
    let node = &value["nodes"][0];
    assert_eq!(node["lastUpdatedUnixMillis"], u64::MAX.to_string());
    assert!(node["grantedBudget"].is_null());
    assert!(node["transactionStaging"].is_null());
    assert!(!node["diagnosticIsTerminal"].as_bool().unwrap());
    let diagnostic = &node["diagnostic"];
    assert_eq!(diagnostic["stage"], 777);
    assert!(diagnostic["stageName"].is_null());
    assert_eq!(diagnostic["reason"], 778);
    assert_eq!(diagnostic["profile"], 779);
    assert_eq!(diagnostic["configuredBound"], "0");
    assert_eq!(diagnostic["calculatedRequirement"], u64::MAX.to_string());
    assert!(diagnostic["fixedBytes"].is_null());
    assert!(diagnostic.get("outstandingOwners").is_none());
    let gap = response::activation_tree(proto::InspectActivationTreeResponse {
        schema_version: 1,
        page: Some(proto::PageResponse::default()),
        retained_history_only: true,
        cursor_expired: true,
        ..proto::InspectActivationTreeResponse::default()
    })
    .unwrap()
    .data;
    assert_eq!(gap["historyAvailable"], false);
    assert_eq!(gap["cursorExpired"], true);
    assert_eq!(gap["externalCompletion"], "unknown");
}

#[test]
fn activation_tree_reports_original_bucket_counts_for_a_retirement_refusal() {
    let diagnostic = proto::ActivationDiagnostic {
        schema_version: 1,
        stage: 7,
        reason: 27,
        configured_bound: Some(0),
        calculated_requirement: Some(4),
        outstanding_owners: Some(proto::RuntimeOwnerCounts {
            tasks: 1,
            waits: 2,
            native: 1,
            ..Default::default()
        }),
        ..Default::default()
    };
    let reply = proto::InspectActivationTreeResponse {
        schema_version: 1,
        history_available: true,
        retained_history_only: true,
        page: Some(proto::PageResponse::default()),
        nodes: vec![proto::ActivationTreeNode {
            activation_id: "original".into(),
            root_activation_id: "original".into(),
            phase: "terminal".into(),
            principal_kind: "service".into(),
            terminal_state: Some("guest-trap".into()),
            diagnostic: Some(diagnostic),
            diagnostic_is_terminal: true,
            ..Default::default()
        }],
        ..Default::default()
    };
    bounds::checked(&reply, 64 * 1024).unwrap();
    let mut invalid = reply.clone();
    invalid.nodes[0]
        .diagnostic
        .as_mut()
        .unwrap()
        .calculated_requirement = Some(3);
    assert!(bounds::checked(&invalid, 64 * 1024).is_err());
    let value = response::activation_tree(reply).unwrap().data;
    let node = &value["nodes"][0];
    assert_eq!(node["diagnosticIsTerminal"], true);
    assert_eq!(node["diagnostic"]["calculatedRequirement"], "4");
    assert_eq!(
        node["diagnostic"]["outstandingOwners"],
        serde_json::json!({
            "tasks": 1, "executors": 0, "queuedWork": 0, "waits": 2, "timers": 0, "results": 0, "native": 1
        })
    );
}

#[test]
fn activation_tree_staging_preserves_original_claim_and_full_width_unsigned_progress() {
    let witness = proto::TransactionStagingWitness {
        schema_version: 1,
        activation_serial: u64::MAX,
        command_id: "1".repeat(64),
        attempt_id: "2".into(),
        transaction_id: "3".repeat(64),
        publication_id: format!("publication:sha256:{}", "4".repeat(64)),
        staged_mutations: 2,
        captured_intents: 2,
        state_write_bytes: u64::MAX,
        observed_at_unix_millis: u64::MAX,
    };
    let value = response::activation_tree(proto::InspectActivationTreeResponse {
        schema_version: 1,
        retained_history_only: true,
        history_available: true,
        page: Some(proto::PageResponse::default()),
        nodes: vec![proto::ActivationTreeNode {
            activation_id: "command".into(),
            root_activation_id: "command".into(),
            transaction_staging: Some(witness.clone()),
            ..proto::ActivationTreeNode::default()
        }],
        ..proto::InspectActivationTreeResponse::default()
    })
    .unwrap()
    .data;
    let actual = &value["nodes"][0]["transactionStaging"];
    assert_eq!(actual["schemaVersion"], 1);
    assert_eq!(actual["activationSerial"], u64::MAX.to_string());
    assert_eq!(actual["commandId"], witness.command_id);
    assert_eq!(actual["attemptId"], witness.attempt_id);
    assert_eq!(actual["transactionId"], witness.transaction_id);
    assert_eq!(actual["publicationId"], witness.publication_id);
    assert_eq!(actual["stagedMutations"], 2);
    assert_eq!(actual["capturedIntents"], 2);
    assert_eq!(actual["stateWriteBytes"], u64::MAX.to_string());
    assert_eq!(actual["observedAtUnixMillis"], u64::MAX.to_string());
    assert_eq!(value["externalCompletion"], "unknown");
}

fn deployment() -> proto::Deployment {
    let manifest = prepare::codec()
        .decode_deployment(include_bytes!(
            "../../../../examples/echo-contract/deployment.json"
        ))
        .unwrap();
    deployment_to_proto(&VersionedDeployment {
        publication: None,
        manifest,
        generation: u64::MAX,
    })
    .unwrap()
}

#[test]
fn release_receipt_keeps_exact_decimal_size_and_optional_publisher() {
    let expected = release();
    bounds::checked(&expected, 4096).unwrap();
    let value = response::release(expected).unwrap();
    assert_eq!(value["sizeBytes"], u64::MAX.to_string());
    assert_eq!(value["publisher"], serde_json::Value::Null);
    assert_eq!(value["createdAtUnixMillis"], "0");
    assert_eq!(value["admitted"], true);
    assert_eq!(value["annotations"]["purpose"], "quoted\n\"value");
    let encoded = serde_json::to_string(&value).unwrap();
    assert!(!encoded.contains('\n'));
}

#[test]
fn unrepresentable_publication_receipts_are_rejected_without_coercion() {
    let mut value = release();
    value.created_at_unix_millis = 1;
    assert!(response::release(value).is_err());
    let mut value = release();
    value.admitted = false;
    assert!(response::release(value).is_err());
    assert!(response::published(proto::PublishReleaseResponse::default()).is_err());
}

#[test]
fn deployment_version_is_exact_and_manifest_numeric_fields_stay_canonical() {
    let expected = deployment();
    bounds::checked(&expected, 4096).unwrap();
    let value = response::deployment(
        expected,
        latent_manifest::ManifestValidationProfile::default(),
    )
    .unwrap();
    assert_eq!(value["generation"], u64::MAX.to_string());
    assert_eq!(value["manifest"]["metadata"]["name"], "echo-production");
    assert_eq!(value["manifest"]["spec"]["resources"]["cpuFuel"], 1_000_000);
    assert!(value.get("catalogGeneration").is_none());
}

#[test]
fn transaction_deployment_projection_requires_selected_profile_without_relaxing_identity() {
    use clap::Parser;
    let profile = crate::args::Cli::try_parse_from(["latent", "--phase4", "node", "list"])
        .unwrap_or_else(|_| panic!("test command"))
        .manifest_profile()
        .unwrap();
    let mut expected = deployment();
    expected.resources.as_mut().unwrap().state_read_bytes = 4096;
    expected.resources.as_mut().unwrap().state_write_bytes = 8192;
    assert!(response::deployment(
        expected.clone(),
        latent_manifest::ManifestValidationProfile::default()
    )
    .is_err());
    let value = response::deployment(expected.clone(), profile).unwrap();
    assert_eq!(
        value["manifest"]["spec"]["resources"]["stateReadBytes"],
        4096
    );
    assert_eq!(
        value["manifest"]["spec"]["resources"]["stateWriteBytes"],
        8192
    );
    assert_eq!(value["generation"], u64::MAX.to_string());
    expected.id = "different-deployment".to_owned();
    assert!(response::deployment(expected, profile).is_err());
}

#[test]
fn malformed_deployment_identity_and_missing_budget_fail_conversion() {
    let mut value = deployment();
    value.id = "another-deployment".to_owned();
    assert!(
        response::deployment(value, latent_manifest::ManifestValidationProfile::default()).is_err()
    );
    let mut value = deployment();
    value.resources = None;
    assert!(
        response::deployment(value, latent_manifest::ManifestValidationProfile::default()).is_err()
    );
    let mut value = deployment();
    value.generation = 0;
    assert!(bounds::checked(&value, 4096).is_err());
}

#[test]
fn bounded_traversal_rejects_large_collections_strings_and_page_tokens() {
    let mut value = proto::ListReleasesResponse {
        releases: vec![release()],
        page: Some(proto::PageResponse::default()),
    };
    assert!(bounds::checked(&value, 1).is_err());
    value.releases[0]
        .annotations
        .insert("large".to_owned(), "x".repeat(4097));
    assert!(bounds::checked(&value, 1024 * 1024).is_err());
    value.releases.clear();
    value.page.as_mut().unwrap().next_page_token = Some("x".repeat(8193));
    assert!(bounds::checked(&value, 1024 * 1024).is_err());
    value.page = Some(proto::PageResponse::default());
    value.releases = vec![proto::ReleaseDescriptor::default(); 4097];
    assert!(bounds::checked(&value, 1024 * 1024).is_err());
}

#[test]
fn route_scope_mismatch_is_not_rendered_as_a_successful_projection() {
    let value = proto::GetRouteSnapshotResponse {
        snapshot: Some(proto::RouteSnapshot {
            tenant: Some("examples".to_owned()),
            snapshot_digest: format!("sha256:{}", "a".repeat(64)),
            services: vec![proto::ServiceRoute {
                route_id: "route".to_owned(),
                service: "examples/echo".to_owned(),
                tenant: "foreign".to_owned(),
                revisions: Vec::new(),
            }],
            ..proto::RouteSnapshot::default()
        }),
    };
    assert!(bounds::checked(&value, 4096).is_err());
}

#[test]
fn unsolicited_receipts_are_validated_even_without_a_managed_request() {
    let mut applied = proto::ApplyDeploymentResponse {
        deployment: Some(deployment()),
        ..proto::ApplyDeploymentResponse::default()
    };
    bounds::checked(&applied, 1024 * 1024).unwrap();
    applied.receipt = Some(proto::DeploymentOperationReceipt {
        action: 999,
        ..proto::DeploymentOperationReceipt::default()
    });
    assert!(bounds::checked(&applied, 1024 * 1024).is_err());

    let mut published = proto::PublishReleaseResponse {
        release: Some(release()),
        ..proto::PublishReleaseResponse::default()
    };
    bounds::checked(&published, 1024 * 1024).unwrap();
    published.operation = Some(proto::ReleaseOperationReceipt {
        action: 999,
        ..proto::ReleaseOperationReceipt::default()
    });
    assert!(bounds::checked(&published, 1024 * 1024).is_err());
}
