# Test invariants

| Boundary | Maintained owner and evidence entry point |
| --- | --- |
| Admission, fixed cells, fresh stores and cleanup | [Data plane](../architecture/data-plane.md), [execution cells](../architecture/execution-cells.md), [activation lifecycle](../activation-lifecycle.md). Cancellation never refunds physically live work. |
| Publication and current authority | [Control plane](../architecture/control-plane.md), [security](../architecture/security.md), [capability bindings](../runtime/capability-bindings.md). Cached code/receipts never renew grants. |
| Descendant progress and budgets | [Descendant reservations](../runtime/descendant-budgets.md), [local calls](../runtime/local-service-invocation.md). Parents retain their cells; saturated capacity rejects rather than creating hidden workers. |
| Host-owned atomic commands and fresh queries | [Commit protocol](../protocol/commit-protocol.md), [state/effects](../architecture/state-and-effects.md). Original command, attempt, result and effect identities remain separate from activation status. |
| Retention and recovery | [Reserved recovery/retention](../architecture/transaction-retention.md), [protected recovery](../architecture/protected-offline-recovery.md), [installed native qualification](installed-transaction-recovery.md). Epoch, decoder, current permission and actual retirement fences remain required. |
| Cluster freshness and durable workflows | [Cluster conformance handoff](../architecture/cluster-freshness-handoff.md) and [roadmap](../roadmap.md). Distributed and workflow paths remain unimplemented. |

## Isolation

- one guest trap cannot corrupt another activation;
- one activation cannot access another handle table or memory;
- tenant state cannot cross namespaces;
- cell reuse cannot reveal prior input, output, or secret material;
- malformed payloads fail before unsafe host operations; and
- AOT artifacts with mismatched engine keys are rejected.

## Route pinning

An in-flight activation finishes on its pinned release after a route switch. Verify that a new call observes the updated route and that a restart preserves the committed route identity.

## Descendant budget hierarchy: implemented local profile

[Descendant admission](../runtime/descendant-budgets.md) conserves the parent's
remaining deadline, fuel, memory, fan-out, call and byte reservations. The
[local-call provider](../runtime/local-service-invocation.md) admits a separate
child activation under the exact compiled target and current authority. Unused
reservations return once; live children keep their charges through retirement.
Saturated parent-held cells cause prompt rejection, never hidden capacity or a
refund of the waiting parent's cell. Unsupported dimensions and strict-command
child compositions fail explicitly.

## Failure ambiguity: independent control, command and provider outcomes

Deployment control tests cover response loss and uncertain durability around release,
deployment and rollout commits. Retained exact receipts support explicit lookup
and replay; unknown or evicted history does not establish that a mutation never
ran. The operator CLI never automatically resubmits an ambiguous operation. See
the [recovery contract](../package-operations.md).

Immediate [provider acknowledgement/uncertainty](../runtime/capabilities.md) and
[deferred dispatch](../architecture/state-and-effects.md#immediate-calls-and-deferred-durable-intents)
have separate owners and conformance. The installed transaction runtime commits
its state/outbox/outcome envelope in the protected engine; the deployment control
journal supplies no such application transaction. A lost reply, expired result
or unknown status is no abort proof and never authorizes automatic write replay.
 has no durable state/effect path. The broader native/application recovery
campaign remains distinct from focused provider and engine tests.

## Adapter/RPC equivalence: selected pairs implemented

Cross-path equivalence is a requirement for every advertised execution mode.
Inline composition and node-to-node remote invocation remain unsupported; the
current direct-adapter/RPC comparison is not evidence for those modes. The
bounded profile compares eight outcome pairs and
three capability pairs through the direct adapter and real RPC, including live
budgets, per-call context/clock invariants and correlated telemetry.
