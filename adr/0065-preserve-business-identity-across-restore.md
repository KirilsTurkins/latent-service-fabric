# ADR-0065: Preserve business identity across an older-history restore

- Status: Accepted for the standalone protected store
- Date: 2026-12-17
- Scope: Supersedes only the older-history restore rule for namespace incarnation in [ADR-0062](0062-host-own-serializable-transactions-and-durable-outcomes.md).
- Requirements: [Restore and reconciliation](https://github.com/KirilsTurkins/latent-service-fabric/issues/399) and [fresh queries](https://github.com/KirilsTurkins/latent-service-fabric/issues/408).

## Decision

A restore to an earlier point in **the same business history** preserves the
namespace incarnation and the original command, attempt, result, inbox and
effect identities in the snapshot. The restored store gets a separate
destination identity. Require a reviewed, quiescent source and a matching
namespace roster and incarnation. Refuse an unrelated snapshot.

Advance each namespace's recovery epoch to `max(snapshot, current) + 1`.
Refuse exhaustion. Keep the snapshot's schema identity and business generation.
A normal restart preserves the recovery epoch. Schema migration has its own
epoch and authority. Neither operation creates a replacement namespace.

## Rationale

A provider may have accepted an effect after the backup was taken. Giving
that intent a new identity could defeat recipient deduplication and make it
impossible to reconcile the original send. Reusing the old live view would
also be unsafe. For example, a counter can reach the same value and generation
a second time after losing an acknowledged update.

The [history owner](../crates/latent-state/src/namespace/history.rs) keeps
these two concerns separate. Old minimum views, edit preconditions and
in-flight ownership cannot cross the recovery fence. A caller must acquire a
fresh view and review the change before submitting another command. Looking up
an old outcome never silently replaces its precondition.

## Operational consequences

Keep an incomplete destination closed in staging. Adopt only the reviewed
destination under current authority and with recovery paused. Account for
post-snapshot work and uncertain remote outcomes before explicitly resuming
affected owners. A restored pending row alone cannot authorize redelivery.
The [restore procedure](../docs/operations/transaction-recovery.md#stage-and-review-an-older-history-restore)
covers the loss window and reconciliation. The [namespace contract](../docs/architecture/namespace-history-epochs.md)
defines the token checks. The [protected restore path](../docs/architecture/reviewed-older-history-restore.md)
defines source custody and destination admission.

All other command, isolation and effect rules in ADR-0062 still apply. This
decision gives a single node no authority over a second live writer.
