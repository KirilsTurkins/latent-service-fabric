use super::{wire, TriggerBinding, TriggerConfig};
use crate::{
    network::{Connection, Scope},
    protocol, EventError, Result,
};
use latent_capabilities::broker::pools::IngressRequest;
use serde::{
    de::{Error, IgnoredAny, SeqAccess, Visitor},
    Deserialize, Deserializer,
};
use std::fmt;

#[derive(Deserialize)]
struct Info<'a> {
    #[serde(rename = "type")]
    kind: Option<&'a str>,
    created: Option<&'a str>,
    stream_name: &'a str,
    name: &'a str,
    #[serde(borrow)]
    config: Consumer<'a>,
    #[serde(default)]
    paused: bool,
}
#[derive(Deserialize)]
struct Consumer<'a> {
    durable_name: &'a str,
    name: &'a str,
    filter_subject: &'a str,
    ack_policy: &'a str,
    replay_policy: &'a str,
    deliver_policy: &'a str,
    ack_wait: u64,
    max_deliver: u32,
    max_waiting: u32,
    max_ack_pending: u32,
    max_batch: u32,
    max_bytes: usize,
    max_expires: u64,
    #[serde(default)]
    headers_only: bool,
    #[serde(default)]
    flow_control: bool,
    deliver_subject: Option<&'a str>,
    filter_subjects: Option<Empty>,
    backoff: Option<Empty>,
}
struct Empty;
impl<'de> Deserialize<'de> for Empty {
    fn deserialize<D: Deserializer<'de>>(d: D) -> std::result::Result<Self, D::Error> {
        struct Array;
        impl<'de> Visitor<'de> for Array {
            type Value = Empty;
            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("an empty optional configuration array")
            }
            fn visit_seq<A: SeqAccess<'de>>(
                self,
                mut a: A,
            ) -> std::result::Result<Empty, A::Error> {
                if a.next_element::<IgnoredAny>()?.is_some() {
                    return Err(A::Error::custom("unsupported consumer configuration"));
                }
                Ok(Empty)
            }
        }
        d.deserialize_seq(Array)
    }
}
pub(super) fn maximum_wire_bytes(config: &TriggerConfig) -> usize {
    config.maximum_payload_bytes + 9216
}
pub(super) fn validate<'a>(
    bytes: &'a [u8],
    binding: &TriggerBinding,
    config: &TriggerConfig,
) -> Result<Option<&'a str>> {
    protocol::guard(bytes)?;
    let info: Info<'_> = serde_json::from_slice(bytes).map_err(|_| EventError::Unavailable)?;
    let c = info.config;
    // Merely visiting these optional fields rejects nonempty arrays without
    // retaining server-selected lists. All other extension fields are ignored.
    let _ = (c.filter_subjects, c.backoff);
    if info.stream_name != binding.stream
        || info.name != binding.consumer
        || info.paused
        || c.durable_name != binding.consumer
        || c.name != binding.consumer
        || c.filter_subject != binding.filter_subject
        || c.ack_policy != "explicit"
        || c.replay_policy != "instant"
        || c.deliver_policy != "all"
        || c.headers_only
        || c.flow_control
        || c.deliver_subject.is_some_and(|s| !s.is_empty())
        || c.ack_wait != config.ack_wait_millis * 1_000_000
        || c.max_deliver != config.maximum_deliveries
        || c.max_waiting != 1
        || c.max_ack_pending != 1
        || c.max_batch != 1
        || c.max_bytes != maximum_wire_bytes(config)
        || c.max_expires != 100_000_000
    {
        return Err(EventError::PermissionDenied);
    }
    if binding.transaction.is_none() {
        return Ok(None);
    }
    if info.kind != Some("io.nats.jetstream.api.v1.consumer_info_response")
        || !info
            .created
            .is_some_and(crate::deferred::qualification::created_at)
    {
        return Err(EventError::PermissionDenied);
    }
    Ok(info.created)
}
pub(super) async fn check(
    connection: &mut Connection,
    request: &IngressRequest,
    binding: &TriggerBinding,
    config: &TriggerConfig,
    inbox: &str,
) -> Result<Option<String>> {
    let response = read_info(connection, request, binding, inbox).await?;
    validate(response.payload(), binding, config).map(|created| created.map(str::to_owned))
}

pub(super) async fn read_info(
    connection: &mut Connection,
    request: &IngressRequest,
    binding: &TriggerBinding,
    inbox: &str,
) -> Result<wire::Frame> {
    request.begin_operation()?;
    let scope = Scope::from(request);
    protocol::subscribe(connection, scope, inbox).await?;
    let subject = format!(
        "$JS.API.CONSUMER.INFO.{}.{}",
        binding.stream, binding.consumer
    );
    wire::send(connection, scope, &subject, inbox, b"").await?;
    let response = wire::receive(connection, scope, &[inbox], 8192).await?;
    if response.reply.is_some() || response.headers != 0 {
        return Err(EventError::Unavailable);
    }
    Ok(response)
}

pub(super) async fn pull(
    connection: &mut Connection,
    request: &IngressRequest,
    binding: &TriggerBinding,
    config: &TriggerConfig,
    inbox: &str,
) -> Result<Option<(wire::Frame, wire::DeliveryIdentity)>> {
    request.begin_operation()?;
    let scope = Scope::from(request);
    protocol::subscribe(connection, scope, inbox).await?;
    let subject = format!(
        "$JS.API.CONSUMER.MSG.NEXT.{}.{}",
        binding.stream, binding.consumer
    );
    let body = format!(
        "{{\"batch\":1,\"no_wait\":true,\"expires\":100000000,\"max_bytes\":{}}}",
        maximum_wire_bytes(config)
    );
    wire::send(connection, scope, &subject, inbox, body.as_bytes()).await?;
    let transactional = binding.transaction.is_some();
    let subjects = [inbox, &binding.filter_subject];
    let response = if transactional {
        // A broker can deliver bytes larger than the activation budget but
        // within the reserved pull frame. Preserve that delivery's identity.
        let maximum = maximum_wire_bytes(config);
        wire::receive_bounded(connection, scope, &subjects, maximum, maximum).await?
    } else {
        wire::receive(connection, scope, &subjects, config.maximum_payload_bytes).await?
    };
    if empty_pull(&response, inbox, transactional)? {
        return Ok(None);
    }
    if response.subject != binding.filter_subject {
        return Err(EventError::Unavailable);
    }
    let identity = wire::identity(
        response.reply.as_deref().ok_or(EventError::Unavailable)?,
        binding,
    )?;
    Ok(Some((response, identity)))
}

pub(super) fn empty_pull(response: &wire::Frame, inbox: &str, transactional: bool) -> Result<bool> {
    let Some(status) = response.status()? else {
        return Ok(false);
    };
    if response.subject != inbox {
        return Err(EventError::Unavailable);
    }
    match status {
        404 | 408 => Ok(true),
        409 if !transactional => Ok(true),
        409 if response
            .bytes
            .starts_with(b"NATS/1.0 409 Message Size Exceeds MaxBytes\r\n") =>
        {
            Err(EventError::InvalidEvent)
        }
        _ => Err(EventError::Unavailable),
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Ack {
    Success,
    Retry,
    Terminate,
    Hold,
}
pub(super) async fn acknowledge(
    connection: &mut Connection,
    request: &IngressRequest,
    response: &wire::Frame,
    ack: Ack,
    delay_millis: u64,
    inbox: &str,
    send_started: &mut bool,
) -> Result<()> {
    request.begin_operation()?;
    let scope = Scope::from(request);
    protocol::subscribe(connection, scope, inbox).await?;
    let value = match ack {
        Ack::Success => "+ACK".into(),
        Ack::Terminate => "+TERM".into(),
        Ack::Retry => format!("-NAK {{\"delay\":{}}}", delay_millis * 1_000_000),
        Ack::Hold => return Err(EventError::PermissionDenied),
    };
    // A broker reply is used only after identity() verifies the configured
    // stream/consumer and the closed acknowledgement subject grammar.
    let reply = response.reply.as_deref().ok_or(EventError::Unavailable)?;
    // A partial publication can settle the delivery even if its reply is lost.
    *send_started = true;
    wire::send(connection, scope, reply, inbox, value.as_bytes()).await?;
    let result = wire::receive(connection, scope, &[inbox], 0).await?;
    if !result.bytes.is_empty() || result.reply.is_some() || result.headers != 0 {
        return Err(EventError::Unavailable);
    }
    Ok(())
}
