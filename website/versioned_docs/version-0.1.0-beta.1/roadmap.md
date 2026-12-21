# Engineering roadmap

## Available today

The [standalone node](reference/standalone-node.md) runs stateless capsules in
fixed execution cells. Enable the [transaction profile](architecture/state-and-effects.md)
on Linux for durable commands, queries and deferred effects. The node also
serves static releases and supports selected Angular rendering profiles. Operators can [deliver signed packages](package-delivery.md),
shift traffic, observe a canary and roll back a deployment.
Use [installation](installation.md) for versioned binaries and
[What’s new in beta.1](start/development-changes.md) for the beta feature guide.

## Building applications

[Install the developer tools](start/application-development.md) to create a
project, call a handler and run its tests. A small project tracks application
code, tests, `lsf.toml`, `lsf.lock` and any language-specific build inputs.
Compatible projects share installed SDKs and platform contracts. You can
[bring your own interface](how-to/application-interfaces.md),
[connect local services](how-to/application-workspaces.md) or
[serve a site and an API](how-to/application-web.md).

Rust, C, TypeScript, Go, Java and C# applications can
[add dependencies](how-to/add-application-libraries.md), review their locks
and rebuild offline. Select a supported [runtime](component-development/runtime-capabilities.md)
and [network profile](how-to/choose-network-access.md) before choosing a library.
The [compatibility catalogue](compatibility-catalogue/README.md) lists tested
combinations. Unlisted packages must meet the same requirements. Development
TCP remains restricted to [qualified configurations](runtime/outbound-stream-qualification.md).

## State and effects

Start with a [local counter](how-to/application-state.md). For a service with
durable commands, try [Order Draft](learn/recover-a-draft.mdx) and
[call it from an external client](learn/call-a-stateful-capsule.mdx).
The [installed combinations](testing/installed-transaction-recovery.md#check-the-executed-guest-and-client-combinations)
cover the supported guest and client choices.

One [namespace transaction](architecture/state-and-effects.md) commits
business state, the command result, inbox deduplication and pending effects
together. An authenticated query reads fresh state. If a reply is lost,
[look up the original command](operations/transaction-recovery.md).
The dispatcher needs separate permission to deliver a staged HTTPS request
or JetStream message. The provider acknowledges delivery.

Code rollback cannot rewind state or external actions.
[Restoring an older history](architecture/namespace-history-epochs.md)
advances the recovery epoch and pauses dispatch for reconciliation.
The supported [persistent node](installation.md) runs on Linux.
Windows development uses a Linux backend. [Measurements](../benchmarks/state-throughput/README.md)
cover the selected local filesystems and process failures. Hardware power
loss, general SQL, distributed transactions and durable workflows are
outside this profile.

## Phase 5: cluster

The [clustering milestone](https://github.com/KirilsTurkins/latent-service-fabric/milestone/12)
covers verified placement across zones, direct invocation of a selected
revision on another node and safe transfer of state ownership. Current
service calls stay local.

The planned controller publishes routes and time-limited permissions.
Each node will decide whether a call may start. A partition must stop
new calls when authority expires. Replicated storage must fence a former
owner and preserve acknowledged commands during failover. See
[RFC-0004](../rfcs/0004-route-and-authorization-freshness.md),
[the conformance cases](architecture/cluster-freshness-handoff.md) and
[the failure matrix](https://github.com/KirilsTurkins/latent-service-fabric/issues/2506).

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
