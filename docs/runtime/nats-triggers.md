# Bounded NATS JetStream triggers

`latent_nats::triggers::NatsTriggers` implements the operator-installed
`nats-jetstream-pull-v1` profile.
It delivers external events through the existing publication catalog, admission
controller, scheduler and fresh activation stores. It uses the same confined TLS
transport and rotating opaque credentials as the [publisher](nats-events.md).
It adds no guest import and no transactional outbox.

## Transactional inbox status

The ordinary pull profile starts a fresh activation on redelivery. The
standalone transactional profile requires a protected `transactionalTriggers`
configuration and matches each configured source against retained history and
the external checkpoint before starting its pull owner. Enroll new sources
through the [offline recovery command](../testing/installed-transaction-recovery.md#enroll-a-transactional-inbox-source).
An outbound event staged by a signed command uses a separate installation.
When an inbox and publisher share a broker socket, give them distinct named
users. Give each transactional input tenant a distinct broker user on that
socket. A single input tenant can use token mode on a broker that is separate
from the node's publisher.
[Configuration gate](../../apps/latentd/src/config/derive.rs) · [Deferred publication](../development/deferred-jetstream.md)

## Authority and binding

Each `TriggerBinding` fixes an ID, tenant, trusted principal subject, service,
contract, function, optional route, stream, durable consumer, exact filter subject
and reduced root budget. The host derives a `Trigger` principal, a fresh root
activation ID and trace. Event bytes and headers cannot select authority, lineage,
route, budget or deadline. Payloads must encode the selected function's argument
array using `application/vnd.latent.wit-values.v1+json`. Put application-level
deduplication keys in that payload when required.

Bindings have unique IDs and stream/consumer pairs. Different tenants cannot use
the same physical filter subject in one configuration. Up to eight tenant clients
share a configuration; every tenant needs its own `NatsCredential` bound to that
tenant, provider ID and exact TLS destination. Broker credentials should permit
only the configured consumer-info, pull and acknowledgement subjects and private
reply inboxes. Provision consumers separately with operator credentials.
Production trigger code cannot create streams or consumers.

TLS uses one approved IPv4 socket and independently verified server name.
Non-public addresses require exact opt-in. The profile requires handshake-first
TLS and supports no DNS discovery, reconnect loop, plaintext, proxy or automatic
redirect. The pinned conformance broker is NATS 2.14.6; its image and transport
details are recorded in the [publisher profile](nats-events.md).

## Finite pull and activation ownership

Installation retains metadata only. The embedding runs one caller-owned
`run(&manager, stop_receiver)` future, or drives `step` explicitly. One loop and
timer rotate tenants and then each tenant's bindings. Each step handles at most
one message and one activation. There is no task, socket, retry timer, subscription
or long-running activation allocated per dormant service.

Before contacting the broker, `LocalActivationManager::reserve_inbound` pins the
route and reserves admission and the maximum input allocation. It creates no guest
store or execution cell. An unavailable quota causes no pull. The provider then
reserves a shared ingress request, response/framing memory and connection capacity.
The request permits exactly three protocol operations: inspect consumer, pull one
message, and acknowledge its terminal outcome. Socket/parser ownership remains
charged through cancellation and cleanup. Empty polls drop their node reservation;
they can create bounded journal history but do not prepare or invoke a guest.

Publication eligibility is checked before networking and again before pulling.
Credential currentness is checked before the pull and acknowledgement. Accepted
input keeps its original admission, route generation and deadline; future pulls
resolve current routes. The backend retains its final guarded start check, so a
cached component does not authorize a revoked publication.

| Profile setting | Supported bound |
| --- | --- |
| Trigger bindings | 1–256; each name bounded, no wildcard filter |
| Tenant clients | 1–8; lazily created and shared across their bindings |
| Payload | 1–32,768 bytes |
| Headers / protocol lines | At most 8 KiB each; finite control-frame processing |
| Delivery operation timeout | 100–10,000 ms, one original deadline |
| Root wall-time budget | Positive, at most the operation timeout |
| Poll interval | 10–1,000 ms; one timer for the owner |
| Broker delivery count | 1–16 |
| Broker acknowledgement wait | At least operation timeout + 1,000 ms, at most 60,000 ms |
| Negative-ack delay | 100–10,000 ms |
| Retained public configuration encoding | At most 512 KiB |

Shared [provider pool](provider-pools.md) limits additionally bound all providers'
requests, metadata, clients and connections, including tenant/provider ceilings,
idle age and dial backoff. Installation charges 64 KiB plus 2 KiB per binding and
six times retained root-certificate bytes. Each ingress request charges 64 KiB
plus twice the payload ceiling; physical TLS connections have a separate 256 KiB
reservation. These are accounting bounds, not whole-process RSS measurements.

## Broker profile and terminal outcomes

The consumer-info reply must identify the exact stream, named durable consumer
and filter. Required settings are explicit acknowledgement, instant replay,
deliver-all, `max_waiting = max_ack_pending = max_batch = 1`, `max_expires =
100000000` ns and `max_bytes = payload_ceiling + 9216`. `ack_wait` and `max_deliver`
must match the operator configuration. Push delivery, headers-only delivery,
flow control, multiple filters and consumer backoff arrays are rejected.

Each pull requests batch one with no-wait and a 100 ms expiry. Empty and expired
requests stop that pull. The transactional driver reports broker conflict
responses, including a message that exceeds the broker's pull byte limit.
Oversized, malformed or foreign frames close the connection. Operators must
ensure stream messages fit the configured payload ceiling.

Acknowledgement subjects are parsed using a closed grammar and checked against
the configured stream/consumer and positive sequence/count fields. Classic and
no-domain v2 subjects are supported; arbitrary reply subjects are rejected.

| Stateless activation outcome | Broker action |
| --- | --- |
| Success | `+ACK` |
| Declared application failure | `+TERM` |
| Invalid arguments, incompatible contract, authentication or permission rejection after delivery | `+TERM` |
| Timeout, cancellation or other platform failure | Delayed `-NAK` while attempts remain |
| Retryable failure at the configured last delivery | `+TERM`, reported as exhausted |
| Operator shutdown with pending work | Close/reclaim locally, leave delivery unacknowledged |

ACK, NAK and TERM all require a broker acknowledgement. A possibly written command
without its verified receipt is **uncertain**. This applies both when the broker
committed the command and when the command never reached it. There is no automatic
acknowledgement replay. A redelivered stateless message can execute the guest
again. Transactional settlement uses a retained commit or business rejection.
See the [NATS pull-consumer contract](https://docs.nats.io/learn/jetstream/pull-consumers)
and [acknowledgement protocol](https://github.com/nats-io/nats-architecture-and-design/blob/main/adr/ADR-13.md).

## Configuration, recovery and operations

Trusted Rust composition calls `NatsTriggers::install(pools, logical_id, epoch,
expected_epoch, config, credentials)` and retains its `TriggerMonitor`. Persist
only validated `TriggerConfig::to_json()` bytes and the separately protected
credential configuration. Restore with `TriggerConfig::from_json`; local offsets
or delivery receipts are not persisted. The broker owns durable consumer position.
Configuration replacement uses the provider registry's checked epoch transition.

`TriggerMonitor::snapshot` reports bounded aggregate counts. `last_step()` retains
one fixed-size terminal/error report with configuration epoch, binding index,
stream sequence, delivery count, pinned route generation and acknowledgement state.
When a scoped admission refuses an authenticated transactional delivery, or the
delivered frame fits the pull budget and exceeds the activation payload ceiling,
the report keeps the stream sequence and delivery count. It shows
`recovery-required` and `not-sent`. A broker refusal before any delivery reports
zero for the sequence and delivery count. The standalone node includes the last
observation in its local shutdown status, with sequence and generation encoded
as decimal strings. For an observed transactional pull, `deliveryAllowanceRemaining`
records the configured delivery allowance left for that consumer and sequence.
Zero means the observed count reached the configured limit. An authenticated
broker inspection also reports the qualified consumer's `maximumDeliveries`.
When the current trigger can recover the original durable technical abort with
an `invalid-argument` reason, its hold reports `poison-input-retained`. The
original input stays unsettled in JetStream and the durable command stays a
technical abort. The observation grants no retry or terminal acknowledgement.
It contains no payload, broker diagnostic string or secret. An empty poll does not
erase it. A sequence of failures requires external observation; this slot is not
a durable event log. Consumer delivery exhaustion remains observable in the broker
even when a node cannot receive the final attempt.

Signal the watch channel and await `run` to finish cleanup. Explicit `step` users
call `close_idle()` when stopping; shared pool shutdown owns final reclamation.
Dropping an activation waiter is not a substitute for driving backend cleanup.
Stateless triggers use the Rust embedding above. The native Phase 4 node runs
transactional triggers from its protected installation configuration. Follow
the [original inbox recovery workflow](../operations/transaction-recovery.md#recover-an-original-inbox-delivery)
to enroll and inspect a source.

```sh
cargo test --locked -p latent-nats --lib
cargo test --locked -p latent-node --test activation_lifecycle
python3 tools/run_nats_event_tests.py --suite nats_triggers
```

The owned runner uses one pinned TLS broker with 256 MiB memory, one CPU, finite
streams and bounded logs, and removes its files and container. CI reuses the built
test harness. Actual broker/node/Wasm tests cover 256 idle bindings, overload,
two-tenant fairness, connection reuse, route replacement, scoped revocation,
declared failure, invalid payloads, finite poison retries, both lost-ack cases,
restart redelivery, and pending/executing shutdown cleanup. No large benchmark
campaign or retained broker data is required.
