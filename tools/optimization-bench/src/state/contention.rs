//! Same-key pressure, an unrelated query and a fenced retry on one connection.
use super::{drive::issue, elapsed, Call, Client, Instant, Kind, Result, Row};
use latent_rpc::{phase4, transaction::v1 as t};
use serde::Serialize;
use std::sync::Arc;
use tokio::{sync::Barrier, task::JoinSet};

#[derive(Serialize)]
pub(super) struct Observations {
    simultaneous: Vec<Row>,
    post_burst: Row,
    settled: Vec<Row>,
    abort_ns: u64,
    retry_ns: u64,
    replay_ns: u64,
}

async fn abort(
    client: &Client,
    expected: Option<t::AbortFence>,
    replay: bool,
) -> Result<(t::AbortFence, u64)> {
    let command = Call {
        kind: Kind::Stale,
        index: 1,
        entity: 0,
        warmup: false,
    };
    let attempt = if expected.is_some() { "2" } else { "1" };
    let retry = expected.map(|proof| t::RetryAttempt {
        request_id: "explicit-counter-retry".into(),
        expected_abort: Some(proof),
    });
    let started = Instant::now();
    let phase4::Response::InvokeCommand(response) = client.exchange(command, None, retry).await?
    else {
        return Err("wrong-abort-operation");
    };
    let record = response.command.ok_or("abort-not-recorded")?;
    client.source(record.source.as_ref())?;
    if response.replayed != replay
        || record.attempt_id != attempt
        || record.outcome() != t::CommandOutcome::Aborted
        || record.application_state_committed
        || !record.metadata_durable
        || record.commit.is_some()
        || record.cleanup_failure.is_some()
    {
        return Err("unexpected-retry-state");
    }
    let proof = record.proven_abort.ok_or("unproven-abort")?;
    if proof.attempt_id != attempt
        || proof.command_id != record.command_id
        || proof.owner_fence.len() != 32
    {
        return Err("invalid-retry-proof");
    }
    Ok((proof, elapsed(started)))
}

pub(super) async fn exercise(client: &Client, count: u32) -> Result<Observations> {
    let start = Instant::now();
    let command = Call {
        kind: Kind::Update,
        index: 0,
        entity: 0,
        warmup: false,
    };
    let other = Call {
        kind: Kind::Query,
        entity: 1,
        ..command
    };
    let barrier = Arc::new(Barrier::new(count as usize + 1));
    let mut tasks = JoinSet::new();
    for index in 0..=count {
        let client = client.clone();
        let launch = barrier.clone();
        tasks.spawn(async move {
            let call = if index == count { other } else { command };
            launch.wait().await;
            issue(client, call, None, start, 0).await
        });
    }
    let mut simultaneous = Vec::new();
    while let Some(row) = tasks.join_next().await {
        simultaneous.push(row.map_err(|_| "contention-task")?);
    }
    let post_burst = issue(client.clone(), other, None, start, elapsed(start)).await;
    let (first, abort_ns) = abort(client, None, false).await?;
    let (second, retry_ns) = abort(client, Some(first.clone()), false).await?;
    let (third, replay_ns) = abort(client, Some(first.clone()), true).await?;
    if first.command_id != second.command_id
        || first.transaction_id == second.transaction_id
        || first.owner_fence == second.owner_fence
        || second != third
    {
        return Err("retry-attempt-changed");
    }
    let mut settled = Vec::new();
    for call in [
        Call {
            kind: Kind::Lookup,
            ..command
        },
        command,
        Call {
            entity: 1,
            ..command
        },
        Call {
            kind: Kind::Query,
            ..command
        },
        other,
    ] {
        settled.push(issue(client.clone(), call, None, start, elapsed(start)).await);
    }
    Ok(Observations {
        simultaneous,
        post_burst,
        settled,
        abort_ns,
        retry_ns,
        replay_ns,
    })
}
