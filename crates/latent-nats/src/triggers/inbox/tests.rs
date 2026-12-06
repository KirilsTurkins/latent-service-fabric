use super::*;
use latent_activation::{ActivationOutcome, ActivationSuccess};
use latent_core::{ActivationId, BudgetConsumption, Metadata};
use serde_json::json;

fn config() -> TriggerConfig {
    let mut config = super::super::tests::config();
    config.bindings[0].transaction = Some(TransactionalBinding {
        processing_scope: "order-processing".into(),
        namespace: "orders".into(),
        incarnation: 1,
        entity: None,
        qualification: JetStreamQualification {
            format_version: 1,
            server_version: "2.14.6".into(),
            stream_created: "2026-10-06T00:00:00Z".into(),
            maximum_messages: 10_000,
            maximum_bytes: 64 * 1024 * 1024,
            maximum_age_millis: 0,
            maximum_message_bytes: 16_384,
        },
        duplicate_window_millis: 30_000,
        state_read_bytes: 4096,
        state_write_bytes: 4096,
        effect_count: 4,
        approved_retry: None,
    });
    config
}

fn delivery(
    provider: &str,
    binding: &TriggerBinding,
    sequence: u64,
    bytes: &[u8],
) -> InboxDelivery {
    capture(
        provider,
        binding,
        QualifiedStream {
            binding: binding_identity(binding).unwrap(),
            history: qualification::StreamHistory {
                messages: 1,
                first_seq: sequence,
                last_seq: sequence,
            },
        },
        sequence,
        bytes,
    )
    .unwrap()
}

#[test]
fn transactional_consumer_observation_requires_an_exact_creation_identity() {
    let config = config();
    let binding = &config.bindings[0];
    let mut info = super::super::tests::consumer_info();
    info["type"] = json!("io.nats.jetstream.api.v1.consumer_info_response");
    for (created, expected) in [
        (
            json!("2026-10-06T00:00:00.1Z"),
            Some("2026-10-06T00:00:00.1Z"),
        ),
        (
            json!("2026-10-06T00:00:00.2Z"),
            Some("2026-10-06T00:00:00.2Z"),
        ),
        (json!("2026-10-06T00:00:00.0000000000Z"), None),
        (serde_json::Value::Null, None),
    ] {
        info["created"] = created;
        let bytes = serde_json::to_vec(&info).unwrap();
        let observed = consumer::validate(&bytes, binding, &config);
        assert_eq!(
            observed,
            expected.map_or(Err(EventError::PermissionDenied), |value| Ok(Some(value)))
        );
    }
}

#[test]
fn input_identity_survives_consumer_and_binding_display_changes_but_refuses_payload_drift() {
    let mut config = config();
    let original = delivery("input-broker", &config.bindings[0], 42, b"input");
    config.bindings[0].consumer = "REPLACEMENT".into();
    config.bindings[0].id = "rotated-display".into();
    let rotated = delivery("input-broker", &config.bindings[0], 42, b"input");
    assert_eq!(original.client_id(), rotated.client_id());
    assert_eq!(original.identity(), rotated.identity());
    let changed = delivery("input-broker", &config.bindings[0], 42, b"other");
    assert_eq!(original.client_id(), changed.client_id());
    assert_eq!(original.identity().binding, changed.identity().binding);
    assert_eq!(original.identity().message, changed.identity().message);
    assert_ne!(
        original.identity().payload_digest,
        changed.identity().payload_digest
    );
}

#[test]
fn qualified_delivery_exposes_exact_origin_without_changing_existing_binding() {
    let config = config();
    let binding = &config.bindings[0];
    let transaction = binding.transaction.as_ref().unwrap();
    let original = delivery("input-broker", binding, 42, b"input");
    let incarnation = transaction.incarnation.to_le_bytes();
    let expected = identity(
        b"lsf-jetstream-input-scope-v1\0",
        &[
            binding.tenant.as_bytes(),
            b"input-broker",
            binding.stream.as_bytes(),
            transaction.qualification.stream_created.as_bytes(),
            transaction.processing_scope.as_bytes(),
            transaction.namespace.as_bytes(),
            &incarnation,
        ],
    );
    assert_eq!(original.identity().binding, expected.hex());
    assert_eq!(original.scope().input_binding().unwrap(), expected.hex());
    assert_eq!(original.scope().provider, "input-broker");
    assert_eq!(original.scope().stream, binding.stream);
    assert_eq!(
        original.scope().stream_created,
        transaction.qualification.stream_created
    );
}

#[test]
fn transactional_request_metadata_survives_trigger_display_rename() {
    let mut config = config();
    let deadline = latent_core::IncomingDeadline::new(
        std::time::Instant::now() + std::time::Duration::from_secs(2),
        1234,
    );
    let before = super::super::execution::root_request(
        &config.bindings[0],
        ActivationId("before".into()),
        deadline,
    );
    config.bindings[0].id = "rotated-display".into();
    let after = super::super::execution::root_request(
        &config.bindings[0],
        ActivationId("after".into()),
        deadline,
    );
    assert_eq!(before.metadata, after.metadata);
    assert!(before.metadata.is_empty());
    config.bindings[0].transaction = None;
    let stateless = super::super::execution::root_request(
        &config.bindings[0],
        ActivationId("stateless".into()),
        deadline,
    );
    assert_eq!(
        stateless.metadata.get("trigger.id").unwrap(),
        "rotated-display"
    );
}

#[test]
fn trigger_principal_and_recovery_scope_match_the_dispatched_request() {
    use latent_capabilities::namespace::{CallerScope, RecoverySelection};
    use latent_core::{PrincipalKind, TenantId};
    use latent_policy::capability::RecoveryScopeKind;

    let mut config = config();
    let binding = &mut config.bindings[0];
    let principal = binding.principal();
    assert_eq!(principal.subject, "orders-ingress");
    assert_eq!(principal.tenant, Some(TenantId("tenant-a".into())));
    assert_eq!(principal.kind, PrincipalKind::Trigger);
    assert!(principal.service.is_none());
    assert!(principal.claims.is_empty());
    let scope = CallerScope::derive(&principal, &RecoverySelection::OriginalCaller).unwrap();
    assert_eq!(scope.owner_kind, "trigger");
    assert_eq!(scope.kind, RecoveryScopeKind::OriginalCaller);
    let deadline = latent_core::IncomingDeadline::new(
        std::time::Instant::now() + std::time::Duration::from_secs(2),
        1234,
    );
    let request = super::super::execution::root_request(
        binding,
        ActivationId("original-caller".into()),
        deadline,
    );
    assert_eq!(request.principal, principal);
    assert_eq!(request.target.tenant, TenantId("tenant-a".into()));

    binding.id = "renamed-input".into();
    binding.consumer = "REPLACEMENT".into();
    let replay = super::super::execution::root_request(
        binding,
        ActivationId("recovered-caller".into()),
        deadline,
    );
    assert_eq!(replay.principal, principal);
    assert_eq!(
        CallerScope::derive(&replay.principal, &RecoverySelection::OriginalCaller).unwrap(),
        scope
    );
    for (tenant, subject) in [
        ("tenant-b", "orders-ingress"),
        ("tenant-a", "other-ingress"),
    ] {
        binding.tenant = tenant.into();
        binding.principal_subject = subject.into();
        let request = super::super::execution::root_request(
            binding,
            ActivationId("different-caller".into()),
            deadline,
        );
        assert_eq!(request.principal, binding.principal());
        assert_eq!(request.target.tenant, TenantId(tenant.into()));
        assert_ne!(
            CallerScope::derive(&request.principal, &RecoverySelection::OriginalCaller).unwrap(),
            scope
        );
    }
}

#[test]
fn transactional_configuration_refuses_callers_that_cannot_recover_their_results() {
    for value in [
        "input+alias",
        "input*",
        "input%alias",
        "input?alias",
        "input#alias",
    ] {
        for tenant in [false, true] {
            let mut selected = config();
            if tenant {
                selected.bindings[0].tenant = value.into();
            } else {
                selected.bindings[0].principal_subject = value.into();
            }
            assert_eq!(
                selected.validate(),
                Err(EventError::InvalidEvent),
                "{value}"
            );
            let bytes = serde_json::to_vec(&selected).unwrap();
            assert!(TriggerConfig::from_json(&bytes).is_err(), "{value}");

            // Do not impose transactional result-ownership rules on the existing
            // stateless trigger profile, which has no durable recovery caller.
            selected.bindings[0].transaction = None;
            assert!(selected.validate().is_ok(), "{value}");
        }
    }
}

#[test]
fn transactional_configuration_preserves_the_recovery_identity_alphabet_and_bound() {
    for subject in ["input-A_0.part:handler/v1@node".to_owned(), "x".repeat(128)] {
        let mut selected = config();
        selected.bindings[0].principal_subject = subject;
        let bytes = selected.to_json().unwrap();
        let decoded = TriggerConfig::from_json(&bytes).unwrap();
        let principal = decoded.bindings[0].principal();
        assert_eq!(principal, selected.bindings[0].principal());
        assert!(CallerScope::derive(&principal, &RecoverySelection::OriginalCaller).is_ok());
    }
    let mut excessive = config();
    excessive.bindings[0].principal_subject = "x".repeat(129);
    assert_eq!(excessive.validate(), Err(EventError::InvalidEvent));
}

#[test]
fn trusted_input_identity_separates_tenant_provider_stream_birth_scope_and_namespace() {
    let original = config();
    let baseline = delivery("input-broker", &original.bindings[0], 42, b"input");
    assert_ne!(
        baseline.client_id(),
        delivery("other-broker", &original.bindings[0], 42, b"input").client_id()
    );
    assert_ne!(
        baseline.client_id(),
        delivery("input-broker", &original.bindings[0], 43, b"input").client_id()
    );
    for field in [
        "tenant",
        "namespace",
        "incarnation",
        "scope",
        "stream",
        "birth",
    ] {
        let mut changed = original.clone();
        let binding = &mut changed.bindings[0];
        let selected = binding.transaction.as_mut().unwrap();
        match field {
            "tenant" => binding.tenant = "tenant-b".into(),
            "namespace" => selected.namespace = "another".into(),
            "incarnation" => selected.incarnation = 2,
            "scope" => selected.processing_scope = "approved-replay".into(),
            "stream" => binding.stream = "OTHER".into(),
            "birth" => selected.qualification.stream_created = "2026-10-07T00:00:00Z".into(),
            _ => unreachable!(),
        }
        assert_ne!(
            baseline.client_id(),
            delivery("input-broker", binding, 42, b"input").client_id(),
            "{field}"
        );
    }
}

#[test]
fn transaction_opt_in_preserves_stateless_bytes_and_refuses_unbounded_or_immediate_work() {
    let stateless = super::super::tests::config();
    let bytes = stateless.to_json().unwrap();
    assert!(
        !serde_json::from_slice::<serde_json::Value>(&bytes).unwrap()["bindings"][0]
            .as_object()
            .unwrap()
            .contains_key("transaction")
    );
    assert_eq!(
        TriggerConfig::from_json(&bytes).unwrap().to_json().unwrap(),
        bytes
    );
    let config = config();
    config.validate().unwrap();
    let budget = config.bindings[0].activation_budget();
    assert_eq!(
        (
            budget.state_read_bytes,
            budget.state_write_bytes,
            budget.effect_count
        ),
        (4096, 4096, 4)
    );
    for field in [
        "child",
        "outbound",
        "scope",
        "incarnation",
        "read",
        "write",
        "effects",
        "retention",
    ] {
        let mut changed = config.clone();
        let binding = &mut changed.bindings[0];
        let selected = binding.transaction.as_mut().unwrap();
        match field {
            "child" => binding.budget.child_calls = 1,
            "outbound" => binding.budget.outbound_requests = 1,
            "scope" => selected.processing_scope = "wild.>".into(),
            "incarnation" => selected.incarnation = 0,
            "read" => selected.state_read_bytes = 8 * 1024 * 1024 + 1,
            "write" => selected.state_write_bytes = 8 * 1024 * 1024 + 1,
            "effects" => selected.effect_count = 33,
            "retention" => {
                selected.qualification.maximum_age_millis = INBOX_IDENTITY_RETENTION_MILLIS - 1;
            }
            _ => unreachable!(),
        }
        assert_eq!(changed.validate(), Err(EventError::InvalidEvent), "{field}");
    }
}

#[test]
fn literal_input_stream_requires_original_incarnation_and_protected_finite_history() {
    let config = config();
    let binding = &config.bindings[0];
    let selected = binding.transaction.as_ref().unwrap();
    let response = json!({"type":"io.nats.jetstream.api.v1.stream_info_response",
        "created":selected.qualification.stream_created,
        "state":{"messages":1,"first_seq":42,"last_seq":42},
        "config":{
            "name":"ORDERS", "subjects":["orders.new"], "storage":"file", "retention":"limits", "discard":"new",
            "num_replicas":1,"max_msgs":10_000,"max_msgs_per_subject":-1,"max_bytes":64*1024*1024,"max_age":0,"max_msg_size":16_384,
            "duplicate_window":30_000_000_000u64,"deny_delete":true,"deny_purge":true}});
    let check = |value: &serde_json::Value| {
        qualification::validate_stream_response(
            &serde_json::to_vec(value).unwrap(),
            &selected.qualification,
            &binding.stream,
            &[&binding.filter_subject],
            selected.duplicate_window_millis,
            false,
        )
    };
    let history = check(&response).unwrap().unwrap();
    assert_eq!(history.require_in_range(42), Ok(()));
    assert_eq!(history.require_in_range(41), Err(EventError::Unavailable));
    assert_eq!(history.require_in_range(43), Err(EventError::Unavailable));
    let mut invalid_state = response.clone();
    invalid_state["state"]["messages"] = 2.into();
    assert_eq!(check(&invalid_state), Err(EventError::PermissionDenied));
    invalid_state["state"] = json!({"messages":0,"first_seq":43,"last_seq":42});
    assert_eq!(
        check(&invalid_state).unwrap().unwrap().require_in_range(42),
        Err(EventError::Unavailable)
    );
    let mut without_publish_ack = response.clone();
    without_publish_ack["config"]["no_ack"] = json!(true);
    check(&without_publish_ack).unwrap();
    for (field, value) in [
        ("subjects", json!(["orders.>"])),
        ("storage", json!("memory")),
        ("persist_mode", json!("async")),
        ("retention", json!("workqueue")),
        ("discard", json!("old")),
        ("max_msgs", json!(-1)),
        ("max_msgs_per_subject", json!(1)),
        ("deny_delete", json!(false)),
        ("deny_purge", json!(false)),
        ("max_age", json!(1)),
        ("sources", json!([])),
    ] {
        let mut changed = response.clone();
        changed["config"][field] = value;
        assert!(check(&changed).is_err(), "{field}");
    }
    let mut recreated = response;
    recreated["created"] = json!("2026-10-07T00:00:00Z");
    assert_eq!(check(&recreated), Err(EventError::PermissionDenied));
}

#[test]
fn broker_qualification_cannot_be_reused_for_a_different_configured_binding() {
    let mut config = config();
    let qualified = QualifiedStream {
        binding: binding_identity(&config.bindings[0]).unwrap(),
        history: qualification::StreamHistory {
            messages: 1,
            first_seq: 42,
            last_seq: 42,
        },
    };
    config.bindings[0]
        .transaction
        .as_mut()
        .unwrap()
        .processing_scope = "approved-replay".into();
    assert!(matches!(
        capture("input-broker", &config.bindings[0], qualified, 42, b"input"),
        Err(EventError::PermissionDenied)
    ));
}

#[test]
fn ordinary_activation_success_never_acknowledges_a_transactional_input() {
    let config = config();
    let input = delivery("input-broker", &config.bindings[0], 42, b"input");
    let receipt = latent_node::ActivationReceipt {
        activation_id: ActivationId("ordinary".into()),
        resolved_revision: None,
        outcome: ActivationOutcome::Succeeded(ActivationSuccess {
            output: b"success".to_vec().into(),
            output_media_type: "application/octet-stream".into(),
            consumption: BudgetConsumption::default(),
            committed_state_version: None,
            effect_ids: vec![],
            metadata: Metadata::new(),
        }),
    };
    assert!(matches!(receipt.outcome, ActivationOutcome::Succeeded(_)));
    let delivery = super::super::execution::transaction_outcome(None, &input);
    assert_eq!(
        delivery.terminal,
        super::super::TriggerTerminal::RecoveryRequired
    );
    assert_eq!(delivery.acknowledgement, super::super::consumer::Ack::Hold);
    assert_eq!(
        delivery.hold_reason,
        Some(super::super::InboxHoldReason::OutcomeUnconfirmed)
    );
}

#[test]
fn durable_business_rejection_selects_terminal_broker_acknowledgement() {
    use super::super::{consumer::Ack, execution::terminal_broker_disposition, TriggerTerminal};
    use latent_commit::atomic::Outcome;

    assert_eq!(
        terminal_broker_disposition(Outcome::Committed),
        Some((TriggerTerminal::Succeeded, Ack::Success))
    );
    assert_eq!(
        terminal_broker_disposition(Outcome::Rejected),
        Some((TriggerTerminal::DeclaredFailure, Ack::Terminate))
    );
    assert_eq!(terminal_broker_disposition(Outcome::Pending), None);
    assert_eq!(terminal_broker_disposition(Outcome::Aborted), None);
}

#[test]
fn retained_poison_is_a_hold_and_requires_an_original_durable_invalid_input_abort() {
    use super::super::{
        consumer::Ack,
        execution::{abort_hold_reason, DeliveryOutcome},
        InboxHoldReason,
    };
    use latent_commit::atomic::Outcome;

    let reason = abort_hold_reason(Outcome::Aborted, Some("invalid-argument"));
    assert_eq!(reason, InboxHoldReason::PoisonInputRetained);
    assert_eq!(DeliveryOutcome::hold(reason).acknowledgement, Ack::Hold);
    for (outcome, code) in [
        (Outcome::Aborted, None),
        (Outcome::Aborted, Some("unavailable")),
        (Outcome::Aborted, Some("state-conflict")),
        (Outcome::Pending, Some("invalid-argument")),
    ] {
        assert_eq!(
            abort_hold_reason(outcome, code),
            InboxHoldReason::AbortProven
        );
    }
}

#[test]
fn simultaneous_scope_cannot_claim_different_stream_origins() {
    let mut config = config();
    let mut duplicate = config.bindings[0].clone();
    duplicate.id = "second-binding".into();
    duplicate.consumer = "second-consumer".into();
    config.bindings.push(duplicate);
    assert!(config.validate().is_ok(), "same origin can share a scope");

    config.bindings[1].stream = "OTHER".into();
    assert_eq!(config.validate(), Err(EventError::InvalidEvent));
    config.bindings[1].stream = config.bindings[0].stream.clone();
    config.bindings[1]
        .transaction
        .as_mut()
        .unwrap()
        .qualification
        .stream_created = "2026-10-07T00:00:00Z".into();
    assert_eq!(config.validate(), Err(EventError::InvalidEvent));
    config.bindings[1]
        .transaction
        .as_mut()
        .unwrap()
        .processing_scope = "approved-replay".into();
    assert!(
        config.validate().is_ok(),
        "explicit new scope can use another origin"
    );
}

#[test]
fn explicit_retry_applies_only_to_the_selected_authenticated_sequence() {
    let mut cfg = config();
    let original = delivery("input-broker", &cfg.bindings[0], u64::MAX, b"input");
    assert!(original.retry_selection().unwrap().is_none());
    let mut plan = json!({
        "streamSequence": u64::MAX.to_string(),
        "attemptGeneration": "2",
        "requestId": "approved-operation",
        "commandId": "a1".repeat(32),
        "transactionId": "b2".repeat(32),
        "ownerFence": "c3".repeat(32),
    });
    cfg.bindings[0].transaction.as_mut().unwrap().approved_retry =
        Some(serde_json::from_value(plan.clone()).unwrap());
    cfg.validate().unwrap();
    let selected = delivery("input-broker", &cfg.bindings[0], u64::MAX, b"input");
    assert_eq!(original.identity(), selected.identity());
    assert_eq!(original.client_id(), selected.client_id());
    let retry = selected.retry_selection().unwrap().unwrap();
    assert_eq!(retry.command.hex(), "a1".repeat(32));
    assert_eq!(retry.transaction.hex(), "b2".repeat(32));
    assert_eq!(retry.request.expected_abort.hex(), "c3".repeat(32));
    assert_eq!(retry.attempt, 2);
    assert_eq!(retry.request.request_id, "approved-operation");
    assert!(
        delivery("input-broker", &cfg.bindings[0], u64::MAX - 1, b"input")
            .retry_selection()
            .unwrap()
            .is_none()
    );

    plan["streamSequence"] = "02".into();
    cfg.bindings[0].transaction.as_mut().unwrap().approved_retry =
        Some(serde_json::from_value(plan).unwrap());
    assert!(cfg.validate().is_err());
}
