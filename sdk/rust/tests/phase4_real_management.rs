//! Explicit separate-node probes for original effect and operator identities.
#![cfg(feature = "transport")]
use latent_core::TenantId;
use latent_sdk::{
    management::PublicationRef,
    network::{ClientConfig, ClientLimits, RpcClient},
    transaction::{self as tx, CallOptions, TransactionClient},
};
use std::{env, time::Duration};
use tokio::time::Instant;

fn field(name: &str) -> String {
    env::var(format!("LSF_401_{name}")).unwrap_or_else(|_| panic!("missing live field {name}"))
}

fn scope() -> tx::NamespaceSelector {
    tx::NamespaceSelector {
        tenant: field("TENANT"),
        namespace: field("NAMESPACE"),
        incarnation: field("INCARNATION"),
    }
}

fn publication() -> PublicationRef {
    PublicationRef {
        tenant: field("TENANT"),
        id: field("PUBLICATION"),
    }
}

fn command() -> tx::CommandSelector {
    tx::CommandSelector {
        namespace: Some(scope()),
        operation: "update".into(),
        client_key: field("COMMAND_KEY"),
        ..Default::default()
    }
}

fn identity(row: &tx::EffectReceipt) {
    assert_eq!(row.command_id, field("ORIGINAL_ID"));
    assert_eq!(row.command_attempt_id, field("ORIGINAL_ATTEMPT"));
    assert_eq!(row.effect_id, field("ORIGINAL_EFFECT"));
}

async fn inspect_effect(client: &RpcClient, settled: bool) {
    let effect = tx::GetEffectRequest {
        profile: Some(tx::current_profile()),
        command: Some(command()),
        effect_id: field("ORIGINAL_EFFECT"),
        authorization_publication: Some(publication()),
    };
    let row = client
        .get_effect(effect.clone(), CallOptions::default())
        .await
        .unwrap()
        .value
        .effect
        .unwrap();
    identity(&row);
    assert_eq!(
        row.disposition,
        if settled {
            tx::EffectDisposition::PROVIDER_ACKNOWLEDGED
        } else {
            tx::EffectDisposition::PENDING
        }
    );
    assert_eq!(row.provider_receipt.is_some(), settled);

    let mut cursor = None;
    let mut history = Vec::new();
    for _ in 0..8 {
        let response = client
            .list_effect_history(
                tx::ListEffectHistoryRequest {
                    effect: Some(effect.clone()),
                    page: Some(tx::PageRequest {
                        limit: 1,
                        cursor: cursor.take(),
                    }),
                },
                CallOptions::default(),
            )
            .await
            .unwrap()
            .value;
        let page = response.page.unwrap();
        assert_eq!(page.returned_count as usize, response.receipts.len());
        assert!(page.returned_count <= 1 && page.encoded_bytes > 0);
        for item in response.receipts {
            identity(&item);
            history.push(item.disposition);
        }
        cursor = page.next_cursor;
        if cursor.is_none() {
            assert_eq!(
                history.last().copied(),
                settled.then_some(tx::EffectDisposition::PROVIDER_ACKNOWLEDGED)
            );
            return;
        }
    }
    panic!("live effect history did not terminate");
}

async fn original(client: &RpcClient) {
    let lookup = client
        .lookup_commit(
            tx::LookupCommitRequest {
                profile: Some(tx::current_profile()),
                command: Some(command()),
                receipt_id: field("ORIGINAL_RECEIPT"),
                authorization_publication: Some(publication()),
            },
            CallOptions::default(),
        )
        .await
        .unwrap()
        .value
        .command
        .unwrap();
    assert_eq!(lookup.command_id, field("ORIGINAL_ID"));
    assert_eq!(lookup.attempt_id, field("ORIGINAL_ATTEMPT"));
    assert_eq!(lookup.outcome, tx::CommandOutcome::COMMITTED);
    assert_eq!(lookup.commit.unwrap().receipt_id, field("ORIGINAL_RECEIPT"));
    let cancel = client
        .cancel_command(
            tx::CancelCommandRequest {
                command: Some(tx::LookupCommandRequest {
                    profile: Some(tx::current_profile()),
                    command: Some(command()),
                    attempt_id: Some(field("ORIGINAL_ATTEMPT")),
                    authorization_publication: Some(publication()),
                }),
                reason: "external-observed-commit".into(),
            },
            CallOptions::default(),
        )
        .await
        .unwrap()
        .value;
    assert_eq!(
        cancel.disposition,
        tx::CommandCancelDisposition::ALREADY_COMMITTED
    );
    assert_eq!(cancel.command.unwrap().command_id, field("ORIGINAL_ID"));
    let denied = client
        .inspect_dispatcher(dispatcher(), CallOptions::default())
        .await
        .unwrap_err();
    assert_eq!(denied.transport.grpc_status, Some(7));
}

fn dispatcher() -> tx::InspectDispatcherRequest {
    tx::InspectDispatcherRequest {
        profile: Some(tx::current_profile()),
        scope: tx::DispatcherScope::NODE,
    }
}

async fn manage(client: &RpcClient) {
    let namespace = client
        .inspect_namespace(
            tx::InspectNamespaceRequest {
                profile: Some(tx::current_profile()),
                namespace: Some(scope()),
                authorization_publication: Some(publication()),
            },
            CallOptions::default(),
        )
        .await
        .unwrap()
        .value
        .namespace
        .unwrap();
    assert_eq!(namespace.command_count, 19);
    assert_eq!(namespace.pending_effect_count, 7);
    let status = client
        .inspect_dispatcher(dispatcher(), CallOptions::default())
        .await
        .unwrap()
        .value;
    assert!(status.audit_ack.is_some());
    let owner = status.dispatcher.unwrap();
    let before = tx::DispatcherGeneration {
        owner_epoch: field("OWNER_EPOCH").parse().unwrap(),
        revision: field("REVISION").parse().unwrap(),
    };
    assert!(
        owner.paused && owner.pending_effects == 7 && owner.generation.as_ref() == Some(&before)
    );
    let request = tx::ControlDispatcherRequest {
        profile: Some(tx::current_profile()),
        scope: tx::DispatcherScope::NODE,
        action: tx::DispatcherAction::PAUSE,
        operation_id: field("CONTROL_ID"),
        expected_generation: Some(before.clone()),
    };
    let mut stale = request.clone();
    stale.profile.as_mut().unwrap().profile = "lsf-transaction-invalid".into();
    assert!(client
        .control_dispatcher(stale, CallOptions::default())
        .await
        .is_err());
    let result = client
        .control_dispatcher(request.clone(), CallOptions::default())
        .await
        .unwrap()
        .value;
    assert!(result.paused && result.published && !result.replayed && result.audit_ack.is_some());
    let receipt = result.receipt.unwrap();
    assert_eq!(receipt.operation_id, request.operation_id);
    assert_eq!(receipt.before_generation, Some(before.clone()));
    assert_eq!(
        receipt.after_generation,
        Some(tx::DispatcherGeneration {
            owner_epoch: before.owner_epoch,
            revision: before.revision + 1,
        })
    );
    let recovered = client
        .get_dispatcher_operation(
            tx::GetDispatcherOperationRequest {
                original: Some(request),
            },
            CallOptions::default(),
        )
        .await
        .unwrap()
        .value;
    assert_eq!(recovered.receipt, Some(receipt));
    assert!(recovered.audit_ack.is_some());
}

#[tokio::test]
#[ignore = "requires an isolated signed installation and an explicitly selected role"]
async fn original_effects_and_guarded_dispatcher() {
    let client = RpcClient::new(ClientConfig {
        endpoint: field("ENDPOINT").parse().expect("node endpoint"),
        tenant: TenantId(field("TENANT")),
        credential: field("TOKEN").into(),
        limits: ClientLimits::default(),
    })
    .unwrap();
    let marker = match field("MODE").as_str() {
        "pending" => {
            original(&client).await;
            inspect_effect(&client, false).await;
            "ORIGINAL_EFFECT_PENDING"
        }
        "management" => {
            manage(&client).await;
            "GUARDED_PAUSE_RECOVERED"
        }
        "settled" => {
            inspect_effect(&client, true).await;
            "EFFECT_HISTORY_ACKNOWLEDGED"
        }
        _ => panic!("missing explicit live mode"),
    };
    client
        .shutdown(Instant::now() + Duration::from_secs(5))
        .await
        .unwrap();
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
    println!("{marker}");
}
