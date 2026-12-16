//! Explicit lost-response and fresh-client recovery on a provisioned node.
#![cfg(feature = "transport")]

mod phase4_aggregate;
use latent_core::TenantId;
use latent_sdk::{
    management::{CallOptions, InvokeRequest, OutcomeKnowledge, PublicationRef, ResourceBudget},
    network::{ClientConfig, ClientLimits, RpcClient},
    transaction::{
        self, CommandOutcome, CommandSelector, ExpectedVersion, InvokeCommandRequest,
        LookupCommandRequest, NamespaceSelector, TransactionClient,
    },
};
use std::{env, time::Duration};
use tokio::time::Instant;
fn required(name: &str) -> String {
    env::var(name).unwrap_or_else(|_| panic!("missing live fixture field {name}"))
}
fn unhex(value: &str) -> Vec<u8> {
    assert!(!value.is_empty() && value.len() % 2 == 0);
    (0..value.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&value[i..i + 2], 16).expect("hex"))
        .collect()
}
fn command_key() -> &'static str {
    if env::var_os("LSF_401_DRAIN_SIGNAL").is_some() {
        "rust-sdk-shutdown"
    } else if env::var("LSF_401_BEFORE_COMMIT").as_deref() == Ok("1") {
        "rust-sdk-before-commit"
    } else {
        "rust-sdk-lost-response"
    }
}
fn selector() -> CommandSelector {
    CommandSelector {
        namespace: Some(NamespaceSelector {
            tenant: required("LSF_401_TENANT"),
            namespace: required("LSF_401_NAMESPACE"),
            incarnation: required("LSF_401_INCARNATION"),
        }),
        operation: "update".into(),
        entity: None,
        client_key: command_key().into(),
        shared_recovery_scope: None,
    }
}
fn client() -> RpcClient {
    RpcClient::new(ClientConfig {
        endpoint: required("LSF_401_ENDPOINT").parse().expect("endpoint"),
        tenant: TenantId(required("LSF_401_TENANT")),
        credential: required("LSF_401_TOKEN").into(),
        limits: ClientLimits::default(),
    })
    .expect("bounded client")
}
async fn retire(client: &RpcClient) {
    assert!(client
        .shutdown(Instant::now() + Duration::from_secs(5))
        .await
        .is_ok());
    let usage = client.usage();
    assert_eq!(
        (
            usage.active_calls,
            usage.reserved_message_bytes,
            usage.sockets,
            usage.executor_tasks
        ),
        (0, 0, 0, 0)
    );
}
async fn shut_down_held_call(
    client: &RpcClient,
    request: InvokeCommandRequest,
    signal: &std::path::Path,
) {
    let identity = request.command.clone();
    let preconditions = request.expected_versions.clone();
    let close = async {
        let deadline = Instant::now() + Duration::from_secs(10);
        while !signal.try_exists().unwrap() {
            assert!(Instant::now() < deadline, "missing held command");
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        assert_eq!(client.usage().active_calls, 1);
        retire(client).await;
    };
    let (result, ()) = tokio::join!(
        client.invoke_command(request, CallOptions::default()),
        close
    );
    let error = result.expect_err("the node did not receive the held body");
    assert!(error.transport.dispatched);
    assert_eq!(error.transport.outcome, OutcomeKnowledge::UNKNOWN);
    assert!(error.observed.is_none());
    assert_eq!(error.identity.command, identity);
    assert_eq!(error.identity.expected_versions, preconditions);
    println!("SHUTDOWN_COMMIT_UNKNOWN");
    println!("LOST_RESPONSE_UNKNOWN");
}

#[tokio::test]
#[ignore = "requires a separate node and response-blocking fault fixture"]
async fn lost_committed_response_reports_unknown() {
    let tenant = required("LSF_401_TENANT");
    let key = command_key();
    let request = InvokeCommandRequest {
        profile: Some(transaction::current_profile()),
        invocation: Some(InvokeRequest {
            activation_id: Some(key.into()),
            target: Some(phase4_aggregate::target(tenant, "update")),
            payload: br#"[{"delta":1,"reject":false}]"#.to_vec(),
            media_type: "application/vnd.latent.wit-values.v1+json".into(),
            budget: Some(ResourceBudget {
                cpu_fuel: 1_000_000_000,
                memory_bytes: 67_108_864,
                state_read_bytes: 4_194_304,
                state_write_bytes: 2_097_152,
                effect_count: 1,
                wall_time_limit_millis: Some(phase4_aggregate::wall_limit_millis()),
                ..Default::default()
            }),
            ..Default::default()
        }),
        command: Some(selector()),
        input_format: "lsf-wit-values-v1".into(),
        expected_versions: vec![ExpectedVersion {
            key: b"aggregate/count".to_vec(),
            absent: None,
            version: Some(unhex(&required("LSF_401_EXPECTED_VERSION_HEX"))),
        }],
        retry_attempt: None,
    };
    let client = client();
    if let Some(path) = env::var_os("LSF_401_DRAIN_SIGNAL") {
        shut_down_held_call(&client, request, std::path::Path::new(&path)).await;
        return;
    }
    if env::var("LSF_401_CANCEL_AFTER_DISPATCH").as_deref() == Ok("1") {
        use latent_sdk::management::FailureCategory;

        let options = CallOptions::default();
        let early = client
            .invoke_command_cancellable(request.clone(), options.clone(), std::future::ready(()))
            .await
            .expect_err("already cancelled before submission");
        assert_eq!(early.transport.category, FailureCategory::LOCAL_CANCELLED);
        assert_eq!(early.transport.outcome, OutcomeKnowledge::NOT_DISPATCHED);
        assert_eq!(client.usage().sockets, 0);

        let command = request.command.clone();
        let preconditions = request.expected_versions.clone();
        let late = client
            .invoke_command_cancellable(
                request,
                options,
                tokio::time::sleep(Duration::from_secs(5)),
            )
            .await
            .expect_err("the response must be held until the caller cancels");
        assert_eq!(late.transport.category, FailureCategory::LOCAL_CANCELLED);
        assert_eq!(late.transport.outcome, OutcomeKnowledge::UNKNOWN);
        assert!(late.transport.dispatched);
        assert!(late.observed.is_none());
        assert_eq!(late.identity.command, command);
        assert_eq!(late.identity.expected_versions, preconditions);
        retire(&client).await;
        println!("CANCELLED_COMMIT_UNKNOWN");
        println!("LOST_RESPONSE_UNKNOWN");
        return;
    }
    if env::var("LSF_401_DROP_AFTER_DISPATCH").as_deref() == Ok("1") {
        assert!(
            tokio::time::timeout(
                Duration::from_secs(5),
                client.invoke_command(request, CallOptions::default())
            )
            .await
            .is_err(),
            "withheld committed response must outlive the local waiter"
        );
        retire(&client).await;
        println!("DROPPED_COMMIT_UNKNOWN");
        println!("LOST_RESPONSE_UNKNOWN");
        return;
    }
    let failure = client
        .invoke_command(request, CallOptions::default())
        .await
        .expect_err("response must be withheld");
    assert!(failure.transport.dispatched);
    assert_eq!(failure.transport.outcome, OutcomeKnowledge::UNKNOWN);
    assert_eq!(
        failure
            .identity
            .command
            .as_ref()
            .expect("original selector")
            .client_key,
        key
    );
    assert!(failure.observed.is_none());
    retire(&client).await;
    println!("LOST_RESPONSE_UNKNOWN");
}
#[tokio::test]
#[ignore = "requires the original committed command and a fresh node connection"]
async fn recover_original_commit_after_lost_response() {
    let tenant = required("LSF_401_TENANT");
    let client = client();
    let request = LookupCommandRequest {
        profile: Some(transaction::current_profile()),
        command: Some(selector()),
        attempt_id: None,
        authorization_publication: Some(PublicationRef {
            tenant,
            id: required("LSF_401_PUBLICATION"),
        }),
    };
    let command = client
        .lookup_command(request, CallOptions::default())
        .await
        .expect("lookup")
        .value
        .command
        .expect("original command");
    assert_eq!(command.outcome, CommandOutcome::COMMITTED);
    assert!(command.metadata_durable && command.application_state_committed);
    assert_eq!(command.command_id, required("LSF_401_ORIGINAL_ID"));
    assert_eq!(command.attempt_id, required("LSF_401_ORIGINAL_ATTEMPT"));
    assert_eq!(
        command.fingerprint_sha256,
        unhex(&required("LSF_401_ORIGINAL_FINGERPRINT"))
    );
    let commit = command.commit.expect("commit receipt");
    assert_eq!(commit.receipt_id, required("LSF_401_ORIGINAL_RECEIPT"));
    assert_eq!(commit.effect_ids, vec![required("LSF_401_ORIGINAL_EFFECT")]);
    retire(&client).await;
    println!("LOST_COMMIT_RECOVERED");
}

#[tokio::test]
#[ignore = "requires an acknowledged commit and the real node fixture"]
async fn fresh_query_after_commit() {
    let namespace = selector().namespace.expect("namespace");
    let minimum = unhex(&required("LSF_401_QUERY_MINIMUM_HEX"));
    let count = env::var("LSF_401_QUERY_EXPECTED_COUNT").unwrap_or_else(|_| "2".into());
    assert_eq!(
        count
            .parse::<u64>()
            .expect("expected query count")
            .to_string(),
        count
    );
    let expected = env::var("LSF_401_QUERY_EXPECTED_HEX")
        .ok()
        .filter(|value| !value.is_empty())
        .map_or_else(|| minimum.clone(), |value| unhex(&value));
    let client = client();
    for index in 0..3 {
        let result = client
            .query(
                transaction::QueryRequest {
                    profile: Some(transaction::current_profile()),
                    invocation: Some(InvokeRequest {
                        activation_id: Some(format!("rust-sdk-fresh-query-{index}")),
                        target: Some(phase4_aggregate::target(namespace.tenant.clone(), "query")),
                        payload: b"[]".to_vec(),
                        media_type: "application/vnd.latent.wit-values.v1+json".into(),
                        budget: Some(ResourceBudget {
                            cpu_fuel: 1_000_000_000,
                            memory_bytes: 67_108_864,
                            state_read_bytes: 4_194_304,
                            wall_time_limit_millis: Some(phase4_aggregate::wall_limit_millis()),
                            ..Default::default()
                        }),
                        ..Default::default()
                    }),
                    namespace: Some(namespace.clone()),
                    entity: None,
                    minimum_view_version: Some(minimum.clone()),
                },
                CallOptions::default(),
            )
            .await
            .expect("query")
            .value;
        let view = result.view.expect("query view");
        assert_eq!(view.namespace, Some(namespace.clone()));
        assert_eq!(view.version, expected);
        assert!(result.source.is_some());
        let success = result
            .invocation
            .expect("invocation")
            .success
            .expect("success");
        assert!(success.committed_state_version.is_none() && success.effect_ids.is_empty());
        let frame: serde_json::Value = serde_json::from_slice(&success.payload).expect("JSON");
        let array = frame.as_array().expect("result frame");
        assert_eq!(array.len(), 1);
        let aggregate = &array[0]["ok"];
        assert_eq!(aggregate["count"].as_str(), Some(count.as_str()));
        let view_bytes: Vec<u8> =
            serde_json::from_value(aggregate["view-version"].clone()).expect("view bytes");
        assert_eq!(view_bytes, expected);
    }
    retire(&client).await;
    println!("FRESH_QUERY_AFTER_COMMIT");
}
