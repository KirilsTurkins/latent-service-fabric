//! Recover durable outcomes from the signed Order Draft after restarting the node.
use latent_core::TenantId;
use latent_sdk::{
    management::{CallOptions, InvocationTarget, InvokeRequest, PublicationRef, ResourceBudget},
    network::{ClientConfig, ClientLimits, RpcClient},
    transaction::{self as tx, CommandOutcome, TransactionClient},
};
use std::{
    env,
    io::{self, BufRead, Read},
    net::SocketAddr,
    process::ExitCode,
    time::{Duration, SystemTime},
};
use tokio::time::Instant;
use zeroize::Zeroizing;

const TENANT: &str = "examples";
const ENTITY: &str = "alice";
type Result<T> = std::result::Result<T, &'static str>;

fn credential(input: &mut impl BufRead) -> Result<Zeroizing<String>> {
    let mut line = Zeroizing::new(String::new());
    input
        .take(8193)
        .read_line(&mut line)
        .map_err(|_| "credential input")?;
    if line.pop() != Some('\n') || line.is_empty() || !line.bytes().all(|b| b.is_ascii_graphic()) {
        return Err("invalid credential line");
    }
    Ok(line)
}

fn options() -> CallOptions {
    CallOptions {
        timeout_millis: Some(15_000),
    }
}

struct Draft<'a> {
    namespace: tx::NamespaceSelector,
    publication: PublicationRef,
    route: &'a str,
}

impl Draft<'_> {
    fn lookup(&self, key: &str) -> tx::LookupCommandRequest {
        tx::LookupCommandRequest {
            profile: Some(tx::current_profile()),
            command: Some(tx::CommandSelector {
                namespace: Some(self.namespace.clone()),
                operation: "edit".into(),
                entity: Some(ENTITY.into()),
                client_key: key.into(),
                shared_recovery_scope: None,
            }),
            attempt_id: None,
            authorization_publication: Some(self.publication.clone()),
        }
    }

    fn expired_body(row: &tx::CommandInspection) -> bool {
        row.retention.as_ref().is_some_and(|window| {
            !window.payload_available
                && row.success.is_none()
                && row.business_rejection.is_none()
                && window.required_record_ids.contains(&row.command_id)
                && matches!(
                    (window.payload_expires_at_unix_millis, window.identity_expires_at_unix_millis),
                    (Some(body), Some(identity)) if body < identity
                )
        })
    }

    // lsf-example-begin: recover-order-draft
    async fn recover(
        &self,
        client: &RpcClient,
        other: &RpcClient,
        args: &[String],
    ) -> Result<Vec<u8>> {
        let expired = args.get(8).is_some_and(|mode| mode == "--verify-expired");
        let lookup = self.lookup(&args[3]);
        let original = client
            .lookup_command(lookup.clone(), options())
            .await
            .map_err(|_| "commit lookup")?
            .value
            .command
            .ok_or("original command")?;
        if original.outcome != CommandOutcome::COMMITTED
            || !original.application_state_committed
            || !original.metadata_durable
            || original.command_id != args[5]
            || original.attempt_id != args[6]
            || (expired && !Self::expired_body(&original))
        {
            return Err("committed attempt");
        }
        let receipt = original.commit.ok_or("missing receipt")?;
        let exact = client
            .lookup_commit(
                tx::LookupCommitRequest {
                    profile: lookup.profile.clone(),
                    command: lookup.command.clone(),
                    receipt_id: receipt.receipt_id.clone(),
                    authorization_publication: Some(self.publication.clone()),
                },
                options(),
            )
            .await
            .map_err(|_| "receipt lookup")?
            .value;
        if exact.command.and_then(|c| c.commit).as_ref() != Some(&receipt)
            || receipt.effect_ids.len() != 2
            || receipt.effect_ids[0] == receipt.effect_ids[1]
        {
            return Err("exact commit receipt");
        }
        for id in &receipt.effect_ids {
            let effect = client
                .get_effect(
                    tx::GetEffectRequest {
                        profile: lookup.profile.clone(),
                        command: lookup.command.clone(),
                        effect_id: id.clone(),
                        authorization_publication: Some(self.publication.clone()),
                    },
                    options(),
                )
                .await
                .map_err(|_| "effect lookup")?
                .value
                .effect
                .ok_or("missing effect")?;
            if effect.effect_id != *id
                || effect.command_id != original.command_id
                || effect.command_attempt_id != original.attempt_id
                || (expired && effect.disposition != tx::EffectDisposition::PENDING)
            {
                return Err("effect ownership");
            }
        }
        let rejection = client
            .lookup_command(self.lookup(&args[4]), options())
            .await
            .map_err(|_| "rejection lookup")?
            .value
            .command
            .ok_or("rejected command")?;
        if rejection.outcome != CommandOutcome::REJECTED
            || !rejection.metadata_durable
            || if expired {
                !Self::expired_body(&rejection)
            } else {
                rejection.business_rejection.is_none()
            }
            || rejection.application_state_committed
            || rejection.commit.is_some()
        {
            return Err("durable business rejection");
        }
        match other.lookup_command(lookup, options()).await {
            Err(denied) if denied.transport.grpc_status == Some(7) && denied.observed.is_none() => {
                Ok(receipt.committed_version)
            }
            _ => Err("expected another subject to be denied"),
        }
    }
    // lsf-example-end: recover-order-draft

    // lsf-example-begin: query-order-draft
    async fn query(&self, client: &RpcClient, minimum: Vec<u8>, restored: bool) -> Result<()> {
        let timestamp = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .map_err(|_| "clock")?
            .as_nanos();
        let request = |activation, lower_bound| tx::QueryRequest {
            profile: Some(tx::current_profile()),
            invocation: Some(InvokeRequest {
                activation_id: Some(format!("rust-order-draft-{timestamp}-{activation}")),
                target: Some(InvocationTarget {
                    tenant: TENANT.into(),
                    service: format!("{TENANT}/{}", self.route),
                    contract: "examples:order-draft/api@1.0.0".into(),
                    function: "query".into(),
                    route: Some(self.route.into()),
                }),
                payload: br#"["alice"]"#.to_vec(),
                media_type: "application/vnd.latent.wit-values.v1+json".into(),
                budget: Some(ResourceBudget {
                    cpu_fuel: 1_000_000_000,
                    memory_bytes: 67_108_864,
                    state_read_bytes: 1_048_576,
                    wall_time_limit_millis: Some(10_000),
                    ..Default::default()
                }),
                ..Default::default()
            }),
            namespace: Some(self.namespace.clone()),
            entity: Some(ENTITY.into()),
            minimum_view_version: lower_bound,
        };
        let original = client
            .query(request(1, Some(minimum.clone())), options())
            .await;
        let response = if restored {
            match original {
                Err(conflict)
                    if conflict.transport.grpc_status == Some(10)
                        && conflict.observed.is_none() => {}
                _ => return Err("expected pre-restore minimum conflict"),
            }
            client.query(request(2, None), options()).await
        } else {
            original
        }
        .map_err(|_| "query")?
        .value;
        let view = response.view.ok_or("query view")?;
        let success = response
            .invocation
            .and_then(|i| i.success)
            .ok_or("query result")?;
        let frame: serde_json::Value =
            serde_json::from_slice(&success.payload).map_err(|_| "draft frame")?;
        let projection = &frame[0]["ok"];
        if response.source.as_ref().map(|s| &s.publication_id) != Some(&self.publication.id)
            || view.namespace.as_ref() != Some(&self.namespace)
            || view.version.is_empty()
            || (restored && view.version == minimum)
            || projection["draft-id"] != ENTITY
            || projection["namespace-view"] != serde_json::json!(view.version)
            || success.committed_state_version.is_some()
            || !success.effect_ids.is_empty()
        {
            return Err("fresh read-only view");
        }
        Ok(())
    }
    // lsf-example-end: query-order-draft
}

async fn run(args: &[String]) -> Result<()> {
    let endpoint: SocketAddr = args[0]
        .strip_prefix("http://")
        .ok_or("endpoint scheme")?
        .parse()
        .map_err(|_| "endpoint")?;
    if !endpoint.ip().is_loopback() {
        return Err("loopback required");
    }
    let (caller, foreign) = {
        let mut input = io::stdin().lock();
        (credential(&mut input)?, credential(&mut input)?)
    };
    let connect = |credential| {
        RpcClient::new(ClientConfig {
            endpoint,
            tenant: TenantId(TENANT.into()),
            credential,
            limits: ClientLimits::default(),
        })
        .map_err(|_| "client initialization")
    };
    let draft = Draft {
        namespace: tx::NamespaceSelector {
            tenant: TENANT.into(),
            namespace: "order-drafts-alice".into(),
            incarnation: args[1].clone(),
        },
        publication: PublicationRef {
            tenant: TENANT.into(),
            id: args[2].clone(),
        },
        route: &args[7],
    };
    let client = connect(caller)?;
    let result = async {
        let other = connect(foreign)?;
        let minimum = draft.recover(&client, &other, args).await;
        other
            .shutdown(Instant::now() + Duration::from_secs(5))
            .await
            .map_err(|_| "second client shutdown")?;
        draft
            .query(
                &client,
                minimum?,
                args.get(8).is_some_and(|mode| mode == "--verify-restored"),
            )
            .await
    }
    .await;
    client
        .shutdown(Instant::now() + Duration::from_secs(5))
        .await
        .map_err(|_| "client shutdown")?;
    result
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    let args: Vec<_> = env::args().skip(1).collect();
    if args.len() != 8
        && !(args.len() == 9
            && matches!(args[8].as_str(), "--verify-restored" | "--verify-expired"))
    {
        eprintln!(
            "Usage: order_draft_recovery ENDPOINT INCARNATION PUBLICATION COMMITTED_KEY REJECTED_KEY COMMAND ATTEMPT ROUTE [--verify-restored | --verify-expired]"
        );
        return 2.into();
    }
    match run(&args).await {
        Ok(()) => {
            println!(
                "Recovered commit, effects and rejection, verified subject isolation and queried the draft."
            );
            ExitCode::SUCCESS
        }
        Err(stage) => {
            eprintln!("Order Draft recovery failed at {stage}.");
            ExitCode::FAILURE
        }
    }
}
