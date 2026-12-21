//! Exercise blocked replies, tenant changes, delivery cancellation and recovery on real HTTP/2 streams.
use latent_optimization_workloads::MEDIA_TYPE;
use latent_wire::invocation::proto::{self, invocation_service_client::InvocationServiceClient};
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::Read;
use std::net::SocketAddrV4;
use std::time::{Duration, Instant};
use tonic::metadata::{Ascii, MetadataValue};
use tonic::transport::{Channel, Endpoint};
use tonic::{Code, Request};

#[path = "../cold_burst.rs"]
mod cold_burst;

type Result<T> = std::result::Result<T, &'static str>;
const QUIET: &str = "perftenant01";
const PRIMARY: &str = "optimization";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    address: SocketAddrV4,
    primary: String,
    alternate: String,
    burst: Option<cold_burst::Input>,
}

struct Principal {
    tenant: &'static str,
    bearer: MetadataValue<Ascii>,
}

impl Principal {
    fn new(tenant: &'static str, token: &str) -> Result<Self> {
        if token.is_empty() || token.len() > 256 {
            return Err("fixture credential");
        }
        let mut bearer =
            MetadataValue::try_from(format!("Bearer {token}")).map_err(|_| "credential")?;
        bearer.set_sensitive(true);
        Ok(Self { tenant, bearer })
    }

    fn authenticate<T>(&self, body: T) -> Request<T> {
        let mut request = Request::new(body);
        request
            .metadata_mut()
            .insert("authorization", self.bearer.clone());
        request.set_timeout(Duration::from_secs(3));
        request
    }

    fn echo(&self, activation: &str, data: &str) -> proto::InvokeRequest {
        proto::InvokeRequest {
            activation_id: Some(activation.into()),
            target: Some(proto::InvocationTarget {
                tenant: self.tenant.into(),
                service: format!("{}/workloads", self.tenant),
                function: "echo".into(),
                contract: format!("{}:benchmark/workloads@0.1.0", self.tenant),
                route: None,
            }),
            media_type: MEDIA_TYPE.into(),
            payload: serde_json::to_vec(&[data]).expect("string payload"),
            budget: Some(proto::ResourceBudget {
                cpu_fuel: 10_000_000_000,
                memory_bytes: 67_108_864,
                log_bytes: 16_384,
                wall_time_limit_millis: Some(1000),
                ..Default::default()
            }),
            ..Default::default()
        }
    }

    async fn checked(&self, connection: &Channel, id: &str) -> Result<u64> {
        let mut client = InvocationServiceClient::new(connection.clone());
        let message = self.echo(id, id);
        let expected = message.payload.clone();
        let start = Instant::now();
        let reply = client
            .invoke(self.authenticate(message))
            .await
            .map_err(|_| "echo RPC")?
            .into_inner();
        let nanos = elapsed(start)?;
        verify(reply, id, &expected)?;
        Ok(nanos)
    }

    async fn status(&self, channel: &Channel, id: &str) -> Result<Option<proto::ActivationStatus>> {
        let mut client = InvocationServiceClient::new(channel.clone());
        let message = proto::GetActivationRequest {
            activation_id: id.into(),
        };
        match client.get_activation(self.authenticate(message)).await {
            Ok(reply) if reply.get_ref().activation_id == id => Ok(Some(reply.into_inner())),
            Err(error) if error.code() == Code::NotFound => Ok(None),
            _ => Err("status RPC"),
        }
    }
}

fn verify(reply: proto::InvokeResponse, id: &str, expected: &[u8]) -> Result<()> {
    let Some(proto::invoke_response::Result::Success(value)) = reply.result else {
        return Err("non-success echo");
    };
    if reply.activation_id != id
        || reply.consumption.is_none()
        || reply.revision_id.is_empty()
        || reply.release_digest.is_empty()
        || value.media_type != MEDIA_TYPE
        || value.payload != expected
    {
        return Err("wrong activation or payload");
    }
    Ok(())
}

fn elapsed(started: Instant) -> Result<u64> {
    u64::try_from(started.elapsed().as_nanos()).map_err(|_| "elapsed time")
}

async fn refused(
    who: &Principal,
    channel: &Channel,
    message: proto::InvokeRequest,
    code: Code,
    expected: &str,
) -> Result<()> {
    let mut client = InvocationServiceClient::new(channel.clone());
    match client.invoke(who.authenticate(message)).await {
        Err(status) if status.code() == code => Ok(()),
        Ok(reply)
            if matches!(&reply.get_ref().result,
            Some(proto::invoke_response::Result::PlatformFailure(failure)) if failure.code == expected) =>
        {
            Ok(())
        }
        _ => Err("unexpected refusal"),
    }
}

async fn blocked(
    channel: &Channel,
    primary: &Principal,
    quiet: &Principal,
    abort: bool,
) -> Result<Vec<u64>> {
    // Use the ordinary unary route and defer consumption of the body.
    // The response exceeds the fixed stream window. A different stream
    // must be usable without returning the first stream's flow credit.
    let id = if abort { "flow-abort" } else { "flow-complete" };
    let message = primary.echo(id, &"v".repeat(98_304));
    let expected = message.payload.clone();
    let mut client = tonic::client::Grpc::new(channel.clone());
    client.ready().await.map_err(|_| "blocked channel")?;
    let path = tonic::codegen::http::uri::PathAndQuery::from_static(
        "/latent.invocation.v1.InvocationService/Invoke",
    );
    let mut stream = client
        .server_streaming(
            primary.authenticate(message),
            path,
            tonic_prost::ProstCodec::<proto::InvokeRequest, proto::InvokeResponse>::default(),
        )
        .await
        .map_err(|_| "response headers")?
        .into_inner();
    let mut samples = Vec::with_capacity(64);
    for index in 0..64 {
        samples.push(
            quiet
                .checked(channel, &format!("{id}-quiet-{index}"))
                .await?,
        );
    }
    if !abort {
        let reply = stream
            .message()
            .await
            .map_err(|_| "body")?
            .ok_or("missing response")?;
        verify(reply, id, &expected)?;
        if stream.message().await.map_err(|_| "trailer")?.is_some() {
            return Err("extra reply");
        }
    }
    drop(stream);
    primary.checked(channel, &format!("{id}-after")).await?;
    Ok(samples)
}

async fn interrupt(
    channel: &Channel,
    primary: &Principal,
    quiet: &Principal,
    index: usize,
) -> Result<Value> {
    let id = format!("interrupt-{index}");
    let mut message = primary.echo(&id, "");
    message.target.as_mut().expect("target").function = "compute".into();
    message.payload = b"[17,1000000]".to_vec();
    let mut client = InvocationServiceClient::new(channel.clone());
    let request = primary.authenticate(message);
    let task = tokio::spawn(async move { client.invoke(request).await });
    let mut in_flight = false;
    for _ in 0..64 {
        if let Some(status) = primary.status(channel, &id).await? {
            in_flight = status.terminal_state.is_none();
            break;
        }
        if task.is_finished() {
            break;
        }
        tokio::task::yield_now().await;
    }
    let started = Instant::now();
    task.abort();
    let aborted = match task.await {
        Err(reason) => reason.is_cancelled(),
        Ok(Ok(reply)) => {
            let value =
                latent_optimization_workloads::compute(17, 1_000_000).map_err(|_| "compute")?;
            verify(reply.into_inner(), &id, format!("[{value}]").as_bytes())?;
            false
        }
        _ => return Err("compute call failed"),
    };
    let neighbor = quiet.checked(channel, &format!("neighbor-{index}")).await?;
    let until_recovery = elapsed(started)?;
    for _ in 0..128 {
        if let Some(status) = primary.status(channel, &id).await? {
            if let Some(terminal) = status.terminal_state {
                if status.final_consumption.is_none() {
                    return Err("missing final consumption");
                }
                return Ok(
                    json!({"activeBeforeDrop":in_flight, "futureDropped":aborted,
                    "terminal":terminal,"quietNs":neighbor,"recoveryNs":until_recovery,
                    "terminalObservedNs":elapsed(started)?}),
                );
            }
        }
        tokio::time::sleep(Duration::from_millis(1)).await;
    }
    Err("missing terminal state")
}

/// Compare the same two principals on one channel with and without readers.
/// The previous terminal result has to survive the next admission intact.
async fn status_traffic(
    channel: &Channel,
    primary: &Principal,
    alternate: &Principal,
    observe: bool,
) -> Result<Value> {
    let name = if observe { "observed" } else { "ordinary" };
    let mut previous = format!("{name}-seed");
    alternate.checked(channel, &previous).await?;
    let mut times = Vec::with_capacity(128);
    let mut reads = Vec::with_capacity(128);
    for index in 0..128 {
        let (current, prior) = if index % 2 == 0 {
            (primary, alternate)
        } else {
            (alternate, primary)
        };
        let id = format!("{name}-{index}");
        if observe {
            let start = Instant::now();
            let read = async {
                let (a, b, c, foreign) = tokio::try_join!(
                    prior.status(channel, &previous),
                    prior.status(channel, &previous),
                    prior.status(channel, &previous),
                    current.status(channel, &previous),
                )?;
                let cost = elapsed(start)?;
                let verified = a.as_ref().ok_or("lost terminal status")?;
                if foreign.is_some()
                    || a != b
                    || a != c
                    || verified.terminal_state.as_deref() != Some("completed")
                    || verified.terminal_at_unix_millis.is_none()
                    || verified.final_consumption.is_none()
                    || !matches!(
                        verified.terminal_outcome,
                        Some(proto::activation_status::TerminalOutcome::Succeeded(_))
                    )
                {
                    return Err("wrong tenant or inconsistent terminal accounting");
                }
                Ok(cost)
            };
            let (nanos, status_ns) = tokio::try_join!(current.checked(channel, &id), read)?;
            times.push(nanos);
            reads.push(status_ns);
        } else {
            times.push(current.checked(channel, &id).await?);
        }
        previous = id;
    }
    Ok(json!({"echoNs":times,"readerBatchNs":reads}))
}

async fn run(plan: Plan) -> Result<Value> {
    if !plan.address.ip().is_loopback() || plan.address.port() == 0 {
        return Err("loopback fixture required");
    }
    let primary = Principal::new(PRIMARY, &plan.primary)?;
    let quiet = Principal::new(QUIET, &plan.alternate)?;
    let endpoint = Endpoint::from_shared(format!("http://{}", plan.address))
        .map_err(|_| "endpoint")?
        .initial_connection_window_size(1_048_576)
        .initial_stream_window_size(16_384)
        .http2_adaptive_window(false)
        .connect_timeout(Duration::from_secs(3));
    let channel = endpoint.connect().await.map_err(|_| "dial")?;
    if let Some(burst) = plan.burst {
        return cold_burst::exercise(burst, channel).await;
    }
    primary.checked(&channel, "warm-primary").await?;
    quiet.checked(&channel, "warm-quiet").await?;
    let mut malformed = primary.echo("malformed", "bad");
    malformed.target = None;
    refused(
        &primary,
        &channel,
        malformed,
        Code::InvalidArgument,
        "invalid-argument",
    )
    .await?;
    refused(
        &quiet,
        &channel,
        primary.echo("foreign", "bad"),
        Code::PermissionDenied,
        "permission-denied",
    )
    .await?;
    let mut old = primary.echo("expired", "bad");
    old.deadline_unix_millis = Some(1);
    refused(
        &primary,
        &channel,
        old,
        Code::DeadlineExceeded,
        "deadline-exceeded",
    )
    .await?;
    let complete = blocked(&channel, &primary, &quiet, false).await?;
    let dropped = blocked(&channel, &primary, &quiet, true).await?;
    let mut interrupted = Vec::new();
    for index in 0..16 {
        interrupted.push(interrupt(&channel, &primary, &quiet, index).await?);
    }
    if !interrupted
        .iter()
        .any(|row| row["activeBeforeDrop"] == true && row["futureDropped"] == true)
    {
        return Err("no in-flight interruption observed");
    }
    let mut dialed = Vec::new();
    for index in 0..16 {
        let start = Instant::now();
        let socket = endpoint.connect().await.map_err(|_| "fresh dial")?;
        let call = primary.checked(&socket, &format!("fresh-{index}")).await?;
        dialed.push(json!({"totalNs":elapsed(start)?,"callNs":call}));
    }
    let ordinary = status_traffic(&channel, &primary, &quiet, false).await?;
    let observed = status_traffic(&channel, &primary, &quiet, true).await?;
    primary.checked(&channel, "final-primary").await?;
    Ok(
        json!({"served":complete,"abandoned":dropped,"interrupted":interrupted,"fresh":dialed,"ordinary":ordinary,"observed":observed}),
    )
}

#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() {
    let mut raw = Vec::new();
    std::io::stdin()
        .take(2049)
        .read_to_end(&mut raw)
        .expect("plan");
    let plan: Plan = serde_json::from_slice(&raw).expect("local fixture");
    assert!(raw.len() <= 2048);
    let result = tokio::time::timeout(Duration::from_mins(1), run(plan))
        .await
        .expect("loopback timeout")
        .expect("transport pressure");
    println!("{result}");
}

#[test]
fn rejects_cross_stream_identity_and_incomplete_success() {
    let mut reply = proto::InvokeResponse {
        activation_id: "quiet".into(),
        revision_id: "revision".into(),
        release_digest: "release".into(),
        consumption: Some(proto::BudgetConsumption::default()),
        result: Some(proto::invoke_response::Result::Success(proto::Success {
            payload: b"ok".to_vec().into(),
            media_type: MEDIA_TYPE.into(),
            ..Default::default()
        })),
        ..Default::default()
    };
    assert!(verify(reply.clone(), "quiet", b"ok").is_ok());
    assert!(verify(reply.clone(), "primary", b"ok").is_err());
    assert!(verify(reply.clone(), "quiet", b"stale").is_err());
    reply.consumption = None;
    assert!(verify(reply, "quiet", b"ok").is_err());
}
