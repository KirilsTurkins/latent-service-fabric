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

Development includes single-node transactions on Linux. The released
alpha.5 toolkit predates this profile. Use
[approved Development candidates](start/developer-setup.md#download-development-candidates)
for a disposable workspace. Check the [host and language matrix](development/packaged-developer-qualification.md)
and [delivery review](https://github.com/KirilsTurkins/latent-service-fabric/issues/405)
for the scope of the installed tests. [#379](https://github.com/KirilsTurkins/latent-service-fabric/issues/379)
tracks [guide publication](https://github.com/KirilsTurkins/latent-service-fabric/issues/406)
and the [completion review](https://github.com/KirilsTurkins/latent-service-fabric/issues/407).

The [host-owned transaction decision](../adr/0062-host-own-serializable-transactions-and-durable-outcomes.md)
and [state/effect architecture](architecture/state-and-effects.md) define
one namespace transaction, conservative serializable conflict checks,
atomic state/outbox/result/inbox persistence and independent fresh queries.

| Merged implementation area | Maintained guide or contract |
| --- | --- |
| Protected embedded storage, namespace authority and bounded command/query sessions | [Shared store](development/shared-state-store-owner.md), [namespace authority](development/namespace-authority.md), [state sessions](development/optimistic-state-sessions.md) |
| Atomic command envelopes, completion and duplicate delivery | [Atomic envelope](development/atomic-command-envelope.md), [host runtime](development/phase4-runtime.md), [delivery notifications](development/command-delivery-notifications.md) |
| Durable claims, transitions and separately authorized deferred providers | [Dispatch storage](development/durable-dispatch-storage.md), [deferred HTTP installation](development/deferred-http-installation.md), [JetStream](development/deferred-jetstream.md) |
| Current caller-scoped management, installed RPCs and shared HTTP routes | [Installed RPCs](development/installed-transaction-rpc.md), [HTTP boundary](development/transaction-http-v1.md), [transaction recovery](operations/transaction-recovery.md) |
| Guest templates, six external transaction facades and reference application | [Transactional guest](component-development/transactional-authoring.md), [transaction clients](development/transaction-clients.md), [order drafts](../examples/stateful-reference/README.md) |
| Linked retention, command-floor retirement, checkpoint/restore and format custody | [Linked retention](architecture/state-and-effects.md#incoming-identity-formats-and-linked-retention), [retirement reconciliation](operations/transaction-recovery.md#inspect-unresolved-effects-before-retiring-a-publication), [checkpoints](development/transaction-checkpoint.md) |

[Create a stateful capsule](learn/create-a-stateful-capsule.mdx),
[install a client](learn/install-a-transaction-client.mdx) or
[recover an Order Draft](learn/recover-a-draft.mdx) in the shared browser
application. Each of the six guest languages can serve the core flow. Each
external client can submit edits and recover original results independently
of the guest choice.

For an incoming event, [enroll the protected source](testing/installed-transaction-recovery.md#enroll-a-transactional-inbox-source)
before starting a [transactional pull consumer](runtime/nats-triggers.md#transactional-inbox-status).
The outbox publisher uses separate authority. A commit can stage a JetStream
publication or an HTTPS request. Only the provider can acknowledge delivery.

Strict commands stage business state and intents. The host decides commitment
after accepted work retires and staging seals. Result lookup requires current
read authority. A local timeout or cancellation leaves the outcome unresolved.
Compatible upgrades preserve pending formats and linked protection.
[Older-history restore](architecture/namespace-history-epochs.md) preserves
the business incarnation, advances the recovery epoch and pauses dispatch
for reconciliation. Code rollback cannot rewind state or external actions.

Review [executed guest and client combinations](testing/installed-transaction-recovery.md#check-the-executed-guest-and-client-combinations),
[recovery scenarios](https://github.com/KirilsTurkins/latent-service-fabric/issues/403)
and [resource measurements](https://github.com/KirilsTurkins/latent-service-fabric/issues/404)
with their [workloads and limits](../benchmarks/state-throughput/README.md).
Results cover the selected packages, local filesystems and process failures.
They establish neither power-loss durability across arbitrary hardware nor
a production service-level objective. Windows uses a Linux backend for stateful
work. Native Windows production nodes, Mac/ARM64, general SQL, distributed
transactions and durable workflows remain outside this profile.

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
