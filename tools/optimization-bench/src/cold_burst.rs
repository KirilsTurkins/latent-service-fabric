//! Same offers through one established channel on a fresh component cache.
use super::{elapsed, proto, verify, Channel, InvocationServiceClient, Principal, Result};
use serde::Deserialize;
use serde_json::{json, Value};
use std::time::Instant;
use tokio::task::JoinSet;

const NAMES: [&str; 8] = [
    "perftenant01",
    "perftenant02",
    "perftenant03",
    "perftenant04",
    "perftenant05",
    "perftenant06",
    "perftenant07",
    "perftenant08",
];

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Input {
    distinct: bool,
    serial: bool,
    tokens: [String; 8],
}

async fn attempt(channel: Channel, who: Principal, id: String, start: Instant) -> Result<Value> {
    let mut client = InvocationServiceClient::new(channel);
    let request = who.echo(&id, "first");
    let payload = request.payload.clone();
    let dispatch = elapsed(start)?;
    let reply = client
        .invoke(who.authenticate(request))
        .await
        .map_err(|_| "cold RPC")?
        .into_inner();
    let end = elapsed(start)?;
    if reply.activation_id != id || reply.consumption.is_none() {
        return Err("unidentified cold response");
    }
    let outcome =
        if let Some(proto::invoke_response::Result::PlatformFailure(failure)) = &reply.result {
            match failure.code.as_str() {
                "unavailable" | "capacity-exceeded" | "resource-exhausted"
                | "deadline-exceeded" => failure.code.as_str(),
                _ => return Err("unexpected cold refusal"),
            }
        } else {
            verify(reply, &id, &payload)?;
            if end > 1_000_000_000 {
                "late"
            } else {
                "success"
            }
        };
    Ok(json!({"id":id, "dispatch": dispatch, "end":end, "outcome":outcome}))
}

pub(super) async fn exercise(input: Input, channel: Channel) -> Result<Value> {
    let mut calls = Vec::new();
    for (index, token) in input.tokens.iter().enumerate() {
        let tenant = NAMES[if input.distinct { index } else { 0 }];
        let who = Principal::new(tenant, token)?;
        let id = format!(
            "cold-{}-{index}",
            if input.serial { "serial" } else { "burst" }
        );
        calls.push((who, id));
    }
    let mut jobs = JoinSet::new();
    let mut results = Vec::new();
    let start = Instant::now();
    for (who, id) in calls {
        if input.serial {
            results.push(attempt(channel.clone(), who, id, Instant::now()).await?);
        } else {
            jobs.spawn(attempt(channel.clone(), who, id, start));
        }
    }
    while let Some(row) = jobs.join_next().await {
        results.push(row.map_err(|_| "cold driver task")??);
    }
    let elapsed = elapsed(start)?;
    Ok(json!({"calls":results, "elapsed_ns":elapsed}))
}
