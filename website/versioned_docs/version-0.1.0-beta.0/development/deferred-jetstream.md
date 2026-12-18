# Deferred JetStream delivery

The `nats-jetstream-effect-v1` profile reuses the installed immediate
`NatsPublisher`, its TLS/authentication implementation, protected credential
references and original `ProviderPools`. A dispatcher supplies only an affine
sealed `DispatchGrant` and its exact `PayloadRecord`. No activation session or
application cell is fabricated. The immediate publisher still performs one
publication and never inherits deferred retries.

An effect maps to the approved tenant/topic, stream and exact subject. The
message ID is `lsf-effect-` followed by its 64 lowercase hexadecimal effect ID.
The payload bytes move into the attempt without another body copy. Media and
attributes are checked against the sealed canonical digest, encoded by the
maintained event framing and preserved on retries. This version selects
unordered delivery; ordering attributes are rejected rather than silently
promising a predecessor or global order.

Each attempt retains the shared tenant/provider/running request reservation,
input capacity and finite protocol scratch until the actual socket future and
buffers retire. The original request is the last attempt field destroyed, after
the payload and attempt identity, so its retained grant owner outlives them.
Successful acknowledgement may transfer a verified socket to
the charged shared idle pool. There is no detached protocol driver. The sealed
original expiry/deadline limits the query and publish together, with at most two
network operations. Provider rotation and protected secret currentness are
checked by the existing owners. Accepted publication failures after a possible
write remain uncertain unless the maintained decoder supplies a definite
negative reply. A broker acknowledgement means broker acceptance, not consumer
processing or a database transaction inside NATS.

## Qualified duplicate horizon

A trusted `JetStreamQualification` binds format version 1, exact TLS INFO
software version, canonical UTC `stream.created`, bounded message/byte/age/size
limits and the configured duplicate window. Before every business publication,
the adapter queries the exact stream through the same authenticated connection.
Only file storage with the default persistence mode, one replica, limits retention and discard-new are supported. Asynchronous persistence is rejected because the broker can acknowledge before flushing, and publish acknowledgements must be enabled.
Delete/purge are disabled; age eviction must cover the duplicate window. A per-subject message limit must be disabled or greater than the global message limit, so it cannot evict accepted history before discard-new applies.
Rollups, transforms, republish, mirrors/sources, per-message TTL, atomic batch,
counter and scheduled-message features are rejected. Every qualified field and
all mapped subjects must match. An incompatible retained decoder/profile cannot
redirect old effects to a new stream.

The conservative retry horizon starts at the original durable commit timestamp,
not at a later reconnect. Retry keeps the exact sealed effect/payload and stream
creation identity, uses checked 100/200/400/800 ms delay, the original finite
attempt ceiling and the earlier of expiry or duplicate horizon. The dispatcher
persists each explicit retry. Unproven/backward time, expiry, profile change or a
retry outside that horizon stops publication for reconciliation.

The trusted management `qualify_redrive` port describes only the installed
profile's finite equal-ID duplicate contract. It verifies the original canonical
payload, exact profile (including stream creation/configuration), tenant/event
scope and attempt ceiling. Its horizon is the earlier of original commit plus
duplicate window, original expiry and any already narrower attempt horizon.
Discontinuous/backward time, an exhausted ceiling or an elapsed horizon rejects
qualification. It performs no clock observation or I/O and grants no send.
The management writer separately checks current operator authority, original
history/row version and actual prior physical retirement. Every later publication
still probes the actual broker incarnation/configuration before writing. Missing
broker status cannot manufacture known nonexecution or permanent deduplication.

NATS documents message-ID deduplication and expected-stream checks in its
[JetStream reference](https://docs.nats.io/reference/2.12/jetstream). The
expected-stream header identifies a stream name; it is not an atomic creation-
identity fence. Operators must serialize stream replacement and older backup
restore against active dispatchers and reconcile uncertain history before
resuming. The probe plus immutable qualification is conservative evidence under
those explicit administration assumptions, not a permanent exactly-once
consumption guarantee or tolerance of arbitrary broker rollback.

## Standalone configuration and factory

`providers.events.deferred` is optional and has at most 16 unique entries:
`{ "topic": "orders", "qualification": { ... } }`. Each topic must already
belong to the installed immediate provider's tenant/mapping. Qualification is
validated before installation. `ProviderRuntime::deferred_event_adapters`
constructs the approved adapters from that same installed owner and a single
trusted `EffectTimeSource`. `JetStreamEffectAdapter::rule` supplies the exact
profile and protected reference for a current-policy approved binding; creating
this metadata does not authorize its publication in the current rule owner.
The transaction runtime supplies the same protected store and dispatcher.

## Bind a signed application

A signed package can carry `deferred-event-requirements.json` (up to 8,192
bytes). Its digest identifies the requested provider. The operator must also
install the current namespace, credential reference, staging permission and
dispatch permission. Check the installed descriptor before signing an
application.

```bash
latentd inspect-configured-event-effects --config "$NodeConfig"
```

This command reads the configured provider and returns its bounded profile,
configuration digest and epoch. It keeps the protected credential private.
It cannot establish broker connectivity or grant permission to publish.
For Java, supply the returned `profile.idempotency_profile` to the schema
author through `--event-profile`. Pin the configuration digest on the node
operation. A changed stream or credential epoch requires a fresh review.

The installed adapter checks the current dispatch policy before provider
work and again before publication. For a command that stages both an event
and an HTTP notification, use the [Order Draft setup](../operations/run-stateful-order-draft.md).
Check both original effect IDs after delivery. Acknowledgement from one
destination says nothing about the other.

## Run the delivery checks

On a Linux x86-64 host with Docker and the repository toolchain, run the
protected store and dispatcher tests against a disposable TLS JetStream
broker.

```bash
python3 tools/run_nats_deferred_tests.py --suite deferred_events
```

The runner uses a single file-backed replica, limits the stream to 64 messages
and 1 MiB, rejects new messages at the cap and sets a 30-second duplicate
window. It owns the broker, certificates, credentials, data and cleanup.
The optional `--standalone-token` selects broker-wide test authentication.
Keep that mode confined to the disposable broker.

The checks compare the stored command, payload, broker message and
acknowledgement. They cover presend restarts, policy changes, rejection,
technical abort, lost or malformed acknowledgements, stream replacement,
ordered lock acquisition, replay horizons and shutdown with live work.
The [backlog measurement](../../benchmarks/state-throughput/README.md#hold-a-jetstream-acknowledgement)
also verifies exact stream positions across connection loss.

A `ReconcileOnly` grant may inspect the original attempt, payload and version.
The normal adapter requires `Execute` before framing or sending. A negative
status alone cannot authorize redelivery. To test an actual signed guest,
follow the [installation and recovery guide](../testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks).
