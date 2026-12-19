# ADR-0025: Separate immediate capability operations from transactional effect intents

- Status: accepted
- Date: 2026-09-13
- Issue: #271
- Supersedes: the blanket external-effect requirement in ADR-0013

## Context

ADR-0013 describes external effects as journaled intents when an application
needs to commit an effect atomically with state. LSF also provides bounded
operations for outbound HTTP, immutable blob storage and event publication.
The result of an immediate call and a receipt for later dispatch answer
different questions. Applying the transaction protocol to every provider
operation would obscure that distinction.

ADR-0014 already records the harder distributed-systems boundary: a remote
provider can perform an operation while its acknowledgement is lost, so LSF
cannot promise universal exactly-once external effects. Cancellation or local
deadline expiry cannot make that uncertainty disappear.

The provider contracts therefore need an explicit semantic mode before their ABI
and failure behavior are frozen.

## Decision

LSF has two distinct external-effect modes.

### Immediate capability operation

A direct provider call is an activation-scoped operation performed directly
through the capability broker after current authority, policy, budget and
resource ownership have been established. It is not an application transaction,
outbox entry or durable workflow step.

An immediate operation reports one of four semantic outcome classes where the
provider contract can distinguish them:

1. **Rejected before dispatch.** Authority, validation, admission or local
   resource checks reject the operation before it can reach the external system.
   LSF may state that this attempt was not dispatched.
2. **Provider acknowledgement.** The selected provider boundary acknowledges the
   operation according to that provider's documented protocol. The acknowledgement
   does not by itself prove downstream consumer processing, application state
   commit or end-to-end exactly-once execution.
3. **Known failure.** The provider protocol supplies enough evidence to classify
   the attempted operation as failed under its documented contract. LSF must not
   manufacture this classification from a local timeout or lost connection.
4. **Uncertain after possible dispatch.** Dispatch may have occurred but LSF
   cannot establish whether the external side effect completed. Cancellation,
   deadline expiry, disconnect, process interruption or a lost acknowledgement
   after possible dispatch belong here unless the provider has stronger evidence.

Provider implementations must preserve the distinction through their typed
results. Error strings or transport failures must not collapse an uncertain
mutation into a definite non-effect.

A local cancellation or deadline stops further work LSF still controls. It does
not roll back an operation already visible to the remote system. In particular,
LSF must not automatically replay an uncertain mutating operation merely because
an idempotency key exists. Any retry policy must be explicit, bounded, supported
by the provider contract and safe for the classified outcome.

Provider acceptance is separate from consumer processing, invocation status,
audit observation and transactional effect receipts. For example, a
JetStream publish acknowledgement is a broker acknowledgement, not proof that a
consumer processed the event. A bounded multipart-upload cleanup/recovery journal
is provider-owned operational recovery state; it is not an application
transaction or durable outbox.

### Transactional durable effect intent

A command may stage a durable effect intent as part of an explicit application
state transaction. State mutations and their effect intents commit together.
Only after that commit may a dispatcher own delivery/retry work under a defined
idempotency and retry policy. A commit receipt establishes durable local intent,
not remote completion.

ADR-0013 remains accepted for explicit transactional state and deferred effects.
ADR-0025 narrows only its blanket statement that all external effects are
journaled intents. ADR-0014 continues to apply to both modes: even a durable
intent plus stable idempotency identity does not create a universal exactly-once
external-effect guarantee.

## Contract and validation consequences

Keep immediate provider results separate from transaction and effect receipts.
Retain permits, buffers and cleanup ownership until provider work retires,
including after cancellation or a timeout following possible dispatch.

- Outbound HTTP distinguishes remote status, transport failure and an uncertain
  mutation. Do not retry a mutation implicitly.
- A blob provider may retain bounded upload cleanup records for recovery.
  Those records cannot establish an application commit.
- Broker publication acknowledgement is separate from consumer processing.
  A send without an acknowledgement can leave the outcome unknown.

Exercise cancellation, failure, uncertainty and exact resource retirement at
the provider boundary and in integrated tests.

## Transactional dispatch

The [transaction profile](../docs/architecture/state-and-effects.md) owns
atomic state and intent commits, dispatch, stable idempotency identities,
retry scheduling, reconciliation and receipts. A committed intent or local
retry cannot prove that the recipient executed a request exactly once.

## Consequences

Applications using immediate capabilities handle the documented acknowledgement
and uncertainty of each operation independently of guest state.

Applications that require atomic state and intent creation must select the
[transaction profile](../docs/component-development/transactional-authoring.md).
An immediate provider receipt, audit event or cleanup record cannot establish
that commit.
