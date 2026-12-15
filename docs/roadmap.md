# Engineering roadmap

## Available today

The [standalone node](reference/standalone-node.md) runs stateless capsules in
fixed execution cells, serves static releases and supports selected Angular
rendering profiles. Operators can [deliver signed packages](package-delivery.md),
shift traffic, observe a canary and roll back a deployment.
Use the [installation guide](installation.md) for the published alpha.5 binaries
and [Development changes](start/development-changes.md) for source workflows.

## SDK libraries and activation runtimes

Rust, C, TypeScript, Go, Java and C# applications can [add dependencies](how-to/add-application-libraries.md),
review their locks and rebuild offline. Select a supported [runtime](component-development/runtime-capabilities.md)
and [network profile](how-to/choose-network-access.md) before choosing a library.
The [compatibility catalogue](compatibility-catalogue/README.md) lists tested
combinations. An application can use an unlisted package under the same rules.

The [SDK milestone](https://github.com/KirilsTurkins/latent-service-fabric/milestone/10)
is complete for those profiles. The default node still rejects development
TCP installation. [Provider limits](runtime/outbound-stream-qualification.md)
describe the remaining production requirements.

## Phase 4: state and effects

**Status: implementation in progress; collective acceptance and a new public
release remain outstanding.**
[Epic #379](https://github.com/KirilsTurkins/latent-service-fabric/issues/379)
and [gate #407](https://github.com/KirilsTurkins/latent-service-fabric/issues/407)
own the complete state/effect delivery. The
[host-owned transaction decision](../adr/0062-host-own-serializable-transactions-and-durable-outcomes.md)
and [state/effect architecture](architecture/state-and-effects.md) define one
namespace transaction, conservative serializable conflict checks, atomic
state/outbox/result/inbox persistence and independent fresh queries.

| Merged implementation area | Maintained guide or contract |
| --- | --- |
| Protected embedded storage, namespace authority and bounded command/query sessions | [Shared store](development/shared-state-store-owner.md), [namespace authority](development/namespace-authority.md), [state sessions](development/optimistic-state-sessions.md) |
| Atomic command envelopes, completion and duplicate delivery | [Atomic envelope](development/atomic-command-envelope.md), [host runtime](development/phase4-runtime.md), [delivery notifications](development/command-delivery-notifications.md) |
| Durable claims, transitions and separately authorized deferred providers | [Dispatch storage](development/durable-dispatch-storage.md), [deferred HTTP installation](development/deferred-http-installation.md), [JetStream](development/deferred-jetstream.md) |
| Current caller-scoped management, installed RPCs and shared HTTP routes | [Installed RPCs](development/installed-transaction-rpc.md), [HTTP boundary](development/transaction-http-v1.md), [transaction recovery](operations/transaction-recovery.md) |
| Guest templates, six external transaction facades and reference application | [Transactional guest](component-development/transactional-authoring.md), [transaction clients](development/transaction-clients.md), [order drafts](../examples/stateful-reference/README.md) |
| Linked retention, command-floor retirement, checkpoint/restore and format custody | [Linked retention](architecture/state-and-effects.md#incoming-identity-formats-and-linked-retention), [retirement reconciliation](https://github.com/KirilsTurkins/latent-service-fabric/blob/200c17c26b24d6bf06d8d28102362ea714c1f4eb/docs/development/phase4-handoffs/2026-10-12/pr974-reconciliation.md), [checkpoints](development/transaction-checkpoint.md) |

The [installed recovery guide](testing/installed-transaction-recovery.md)
tracks the remaining terminal and pending scenarios. The [six-guest evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/phase4-guest-progress-2026-11-09.md)
covers specific signed components and brokers. Operators can configure outbound
JetStream effects today. [Transactional incoming triggers](runtime/nats-triggers.md#transactional-inbox-status)
still require protected source custody before standalone installation can open.

Strict commands stage business state and intents; the host decides commitment
only after accepted work retires and staging seals. Immediate irreversible calls
are denied. Result lookup needs current read authority and preserves the original
identity; local timeout or cancellation supplies no abort proof. Compatible
upgrades preserve pending formats and linked protection. Older-history restore
preserves the business incarnation, advances the recovery epoch and starts
dispatch paused. Code rollback cannot rewind state or external actions.
[Restore identity and the remaining decision](architecture/namespace-history-epochs.md)

Phase 4 does not add a production Windows node, Mac/ARM64 support, general SQL,
external database, cluster routing or durable workflows. Its remaining platform,
SDK, migration, restore and application matrices are acceptance work, not implied
support. The independent SDK library gates do not redefine the core transaction
model.

## Phase 5: cluster

Separate control plane, route watches, direct node invocation, mTLS identity,
artifact prefetch, state affinity and multi-zone placement remain planned.
Current service calls are isolated local calls. Carry
[RFC-0004](../rfcs/0004-route-and-authorization-freshness.md) and its
[conformance handoff](architecture/cluster-freshness-handoff.md) into implementation:
finite authorization, guarded start, clock/replay/restart/reconnect behavior and
partition availability need executed multi-node evidence.

## Phase 6: durable workflows

Explicit workflow state machines, durable timers, continuations, awaited effects,
replay and compensation remain planned. Invocation-local timers, provider retries
and consumer cursors do not supply workflow suspension or replay.
The [continuation-eviction investigation](runtime/continuation-eviction-research.md)
keeps the durable transition substrate separate from compiler capture and ordinary
same-invocation waits.

## Phase 7: research promotion candidates

[User-space paging](runtime/userfault-pager-research.md),
[continuation eviction](runtime/continuation-eviction-research.md),
[call-graph fusion](runtime/call-graph-fusion-research.md), immutable shared
blobs, adaptive materialization,
[native software fault isolation](runtime/native-sfi-research.md) and
[hardware capability backends](runtime/hardware-capabilities-research.md)
remain [research](../research/README.md) candidates. Promotion
requires a separate accepted decision and qualification.
