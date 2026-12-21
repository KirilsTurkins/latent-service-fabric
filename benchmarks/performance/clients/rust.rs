//! Run inside the extracted SDK like the two Order Draft examples.
mod order_draft;
use latent_core::TenantId;
use latent_sdk::{
    management::{ClientProfile, InvocationTarget, InvokeRequest, PublicationRef, ResourceBudget},
    network::{ClientConfig, ClientLimits, RpcClient},
    transaction::{self as tx, CommandOutcome, TransactionClient},
};
use order_draft::{credential, options, Result, TENANT};
use std::{env, io, time::Duration};
use tokio::time::Instant;

fn request(function: &str, round: u8) -> InvokeRequest {
    let echo = function == "echo";
    let name = if echo { "echo" } else { "native-counter" };
    let (version, payload) = match function {
        "echo" => ("0.1.0", r#"["hello"]"#),
        "update" => ("1.0.0", "[1,false]"),
        _ => ("1.0.0", "[]"),
    };
    InvokeRequest {
        activation_id: Some(format!("external-{function}-{round}")),
        target: Some(InvocationTarget {
            tenant: TENANT.into(),
            service: format!("{TENANT}/{name}"),
            contract: format!("{TENANT}:{name}/api@{version}"),
            function: function.into(),
            route: Some(if echo { "client-echo" } else { name }.into()),
        }),
        payload: payload.as_bytes().to_vec(),
        media_type: "application/vnd.latent.wit-values.v1+json".into(),
        budget: Some(ResourceBudget {
            cpu_fuel: if echo { 1_000_000 } else { 100_000_000 },
            memory_bytes: if echo { 4_194_304 } else { 67_108_864 },
            state_read_bytes: if echo { 0 } else { 4_194_304 },
            state_write_bytes: if function == "update" { 2_097_152 } else { 0 },
            wall_time_limit_millis: Some(10_000),
            ..Default::default()
        }),
        ..Default::default()
    }
}

async fn echo(client: &RpcClient, round: u8) -> Result<()> {
    let value = client
        .invoke(request("echo", round), options())
        .await
        .map_err(|_| "echo")?
        .value;
    if value.success.ok_or("echo disposition")?.payload != br#"[{"ok":"hello"}]"# {
        return Err("echo payload");
    }
    Ok(())
}

async fn run(client: &RpcClient, publication: String) -> Result<()> {
    let namespace = tx::NamespaceSelector {
        tenant: TENANT.into(),
        namespace: "transactional-aggregate".into(),
        incarnation: "1".into(),
    };
    for i in 1..=8 {
        let start = Instant::now();
        echo(client, i).await?;
        let invoked = Instant::now();
        let command = Some(tx::CommandSelector {
            namespace: Some(namespace.clone()),
            operation: "update".into(),
            entity: None,
            client_key: format!("external-{i}"),
            shared_recovery_scope: None,
        });
        let result = client
            .invoke_command(
                tx::InvokeCommandRequest {
                    profile: Some(tx::current_profile()),
                    command: command.clone(),
                    input_format: "lsf-wit-values-v1".into(),
                    invocation: Some(request("update", i)),
                    ..Default::default()
                },
                options(),
            )
            .await
            .map_err(|_| "write")?
            .value;
        let receipt = result.command.ok_or("receipt")?;
        if result.replayed
            || !receipt.metadata_durable
            || !receipt.application_state_committed
            || receipt.outcome != CommandOutcome::COMMITTED
            || receipt.command_id.is_empty()
            || receipt.commit.is_none()
        {
            return Err("fresh commit");
        }
        let written = Instant::now();
        let original = client
            .lookup_command(
                tx::LookupCommandRequest {
                    profile: Some(tx::current_profile()),
                    command,
                    authorization_publication: Some(PublicationRef {
                        tenant: TENANT.into(),
                        id: publication.clone(),
                    }),
                    attempt_id: None,
                },
                options(),
            )
            .await
            .map_err(|_| "lookup")?
            .value
            .command
            .ok_or("original")?;
        let expected = format!(r#"[{{"ok":"{i}"}}]"#).into_bytes();
        if original.command_id != receipt.command_id
            || original.commit != receipt.commit
            || original.success.ok_or("retained")?.payload != expected
        {
            return Err("original result");
        }
        let recovered = Instant::now();
        let read = client
            .query(
                tx::QueryRequest {
                    profile: Some(tx::current_profile()),
                    namespace: Some(namespace.clone()),
                    invocation: Some(request("query", i)),
                    ..Default::default()
                },
                options(),
            )
            .await
            .map_err(|_| "read")?
            .value;
        if read.view.ok_or("view")?.version.is_empty()
            || read
                .invocation
                .and_then(|v| v.success)
                .ok_or("query")?
                .payload
                != expected
        {
            return Err("fresh query");
        }
        println!(
            "{} {} {} {}",
            (invoked - start).as_nanos(),
            (written - invoked).as_nanos(),
            (recovered - written).as_nanos(),
            recovered.elapsed().as_nanos()
        );
    }
    let started = Instant::now();
    tokio::try_join!(echo(client, 9), echo(client, 10))?;
    println!("{}", started.elapsed().as_nanos());
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let mut args = env::args().skip(1);
    let client = RpcClient::new(ClientConfig {
        endpoint: args
            .next()
            .ok_or("endpoint")?
            .parse()
            .map_err(|_| "address")?,
        tenant: TenantId(TENANT.into()),
        credential: credential(&mut io::stdin().lock())?,
        limits: ClientLimits::default(),
    })
    .map_err(|_| "configure")?;
    let result = run(&client, args.next().ok_or("publication")?).await;
    client
        .shutdown(Instant::now() + Duration::from_secs(5))
        .await
        .map_err(|_| "shutdown")?;
    result
}
