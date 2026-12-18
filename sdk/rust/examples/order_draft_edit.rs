//! Submit one create-only edit, or inspect a previously submitted identity.
mod order_draft;
use latent_core::TenantId;
use latent_sdk::{
    management::{InvocationTarget, InvokeRequest, PublicationRef, ResourceBudget},
    network::{ClientConfig, ClientLimits, RpcClient},
    transaction::{self as tx, CommandOutcome, TransactionClient},
};
use order_draft::{credential, options, Result, ENTITY, TENANT};
use std::{env, io, net::SocketAddr, process::ExitCode, time::Duration};
use tokio::time::Instant;

struct Edit<'a> {
    incarnation: &'a str,
    route: &'a str,
    key: &'a str,
    action: Action<'a>,
}

enum Action<'a> {
    Submit { units: u32, reject: bool },
    Lookup(&'a str),
}

// lsf-example-begin: edit-order-draft
async fn submit_or_lookup(client: &RpcClient, edit: Edit<'_>) -> Result<tx::CommandInspection> {
    let command = Some(tx::CommandSelector {
        namespace: Some(tx::NamespaceSelector {
            tenant: TENANT.into(),
            namespace: "order-drafts-alice".into(),
            incarnation: edit.incarnation.into(),
        }),
        operation: "edit".into(),
        entity: Some(ENTITY.into()),
        client_key: edit.key.into(),
        shared_recovery_scope: None,
    });
    let profile = Some(tx::current_profile());
    let row = match edit.action {
        Action::Lookup(id) => {
            let request = tx::LookupCommandRequest {
                profile,
                command,
                attempt_id: None,
                authorization_publication: Some(PublicationRef {
                    tenant: TENANT.into(),
                    id: id.into(),
                }),
            };
            client
                .lookup_command(request, options())
                .await
                .map_err(|_| "lookup")?
                .value
                .command
        }
        Action::Submit { units, reject } => {
            let input = serde_json::json!([{"draft-id": ENTITY, "expected-revision": "0", "units": units, "reject": reject}]);
            let request = tx::InvokeCommandRequest {
                profile,
                command,
                retry_attempt: None,
                input_format: "lsf-wit-values-v1".into(),
                expected_versions: ["draft", "summary"]
                    .map(|name| tx::ExpectedVersion {
                        key: format!("drafts/alice/{name}").into_bytes(),
                        absent: Some(true),
                        version: None,
                    })
                    .into(),
                invocation: Some(InvokeRequest {
                    activation_id: Some(edit.key.into()),
                    target: Some(InvocationTarget {
                        tenant: TENANT.into(),
                        service: format!("{TENANT}/{}", edit.route),
                        contract: "examples:order-draft/api@1.0.0".into(),
                        function: "edit".into(),
                        route: Some(edit.route.into()),
                    }),
                    payload: serde_json::to_vec(&input).map_err(|_| "encode")?,
                    media_type: "application/vnd.latent.wit-values.v1+json".into(),
                    budget: Some(ResourceBudget {
                        cpu_fuel: 1_000_000_000,
                        memory_bytes: 67_108_864,
                        state_read_bytes: 4_194_304,
                        state_write_bytes: 2_097_152,
                        effect_count: 2,
                        wall_time_limit_millis: Some(10_000),
                        ..Default::default()
                    }),
                    ..Default::default()
                }),
            };
            client
                .invoke_command(request, options())
                .await
                .map_err(|_| "invoke")?
                .value
                .command
        }
    };
    row.ok_or("no command")
}
// lsf-example-end: edit-order-draft

fn parse(args: &[String]) -> Option<(SocketAddr, Edit<'_>)> {
    let [endpoint, incarnation, route, key, mode, value] = args else {
        return None;
    };
    let address: SocketAddr = endpoint.strip_prefix("http://")?.parse().ok()?;
    if address.ip() != std::net::Ipv4Addr::LOCALHOST
        || address.port() == 0
        || key.len() > 63
        || !key.as_bytes().first()?.is_ascii_lowercase()
        || !key
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
    {
        return None;
    }
    let action = match mode.as_str() {
        "--lookup" if !value.is_empty() => Action::Lookup(value),
        "--create" | "--reject" => {
            let units = value.parse::<u32>().ok()?;
            if units > 10000 || units.to_string() != *value {
                return None;
            }
            Action::Submit {
                units,
                reject: mode == "--reject",
            }
        }
        _ => return None,
    };
    Some((
        address,
        Edit {
            incarnation,
            route,
            key,
            action,
        },
    ))
}

async fn run(endpoint: SocketAddr, edit: Edit<'_>) -> Result<()> {
    let client = RpcClient::new(ClientConfig {
        endpoint,
        tenant: TenantId(TENANT.into()),
        credential: credential(&mut io::stdin().lock())?,
        limits: ClientLimits::default(),
    })
    .map_err(|_| "connect")?;
    let result = submit_or_lookup(&client, edit).await;
    client
        .shutdown(Instant::now() + Duration::from_secs(5))
        .await
        .map_err(|_| "shutdown")?;
    let row = result?;
    if !row.metadata_durable || row.command_id.is_empty() || row.attempt_id.is_empty() {
        return Err("unconfirmed");
    }
    let outcome = match row.outcome {
        CommandOutcome::COMMITTED
            if row.application_state_committed
                && row.commit.as_ref().is_some_and(|c| c.effect_ids.len() == 2) =>
        {
            "committed"
        }
        CommandOutcome::REJECTED if !row.application_state_committed && row.commit.is_none() => {
            "rejected"
        }
        _ => return Err("unresolved"),
    };
    println!("{outcome} {} {}", row.command_id, row.attempt_id);
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> ExitCode {
    let args: Vec<_> = env::args().skip(1).collect();
    let Some((endpoint, edit)) = parse(&args) else {
        eprintln!("Usage: order_draft_edit ENDPOINT INCARNATION ROUTE CLIENT_KEY (--create UNITS | --reject UNITS | --lookup PUBLICATION)");
        return 2.into();
    };
    if run(endpoint, edit).await.is_err() {
        eprintln!("No confirmed result. Keep the original key and input. Use --lookup before any further edit.");
        return ExitCode::FAILURE;
    }
    ExitCode::SUCCESS
}
