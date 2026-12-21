# Canonical protected state startup

The standalone node checks the `state` configuration before it admits
[transaction RPCs](installed-transaction-rpc.md) or
[shared HTTP routes](transaction-http-v1.md). Outbound effects need
[separate authorization](deferred-http-installation.md).

## Configuration boundary

The [state schema](../../schemas/node-state.schema.json) defines the closed
format-version-2 declaration. Select the store identity, configuration epoch,
absolute `checkpointRoot`, one-to-sixty-second startup timeout and finite store,
native and dispatcher partitions. `createIfMissing` defaults to false; it permits
an engine leaf, not automatic parent creation or replacement of checkpoint data.
Provision both private roots before startup.

The business root is `dataDirectory/state`. Its external checkpoint must remain
outside the actual retained ancestry of that business root. A different path
string, symlink or renamed directory cannot establish separate custody. The
[checkpoint contract](transaction-checkpoint.md) specifies the fixed record,
initialization witness, covered clock, owner epochs and physical file retirement.
A matching store label cannot recreate a lost fresh-initialization witness.

The `phase4` budget profile and `state` settings must appear together. Enforced
supply-chain admission, durable audit and capability-policy ownership are also
required. Optional provider ceilings fund separately installed stateless services;
they do not authorize immediate HTTP, blob or child calls inside strict commands.
Configuration cannot grant namespace access, clock continuity or restore approval.

The qualification declaration budgets 128 ordinary native slots, a 256 MiB
ordinary aggregate and a 64 MiB per-reservation ceiling. Recovery has eight
slots, a 96 MiB aggregate and a 32 MiB per-reservation ceiling. Derivation must
also leave room for a complete 32 MiB management request after accounting for
the real engine, initializer, validator, namespace and effect-rule residents.
Larger caches require explicit additional capacity. Installation and readiness
share the original bootstrap deadline; physical retention after expiry cannot
renew admission.

## Installed operations and readiness

Each operation pins its actual admitted publication, deployment/revision,
contract/function, signed transaction companion, namespace incarnation and
current state/result policies. The configured provider binding must identify
the real protected engine profile, configuration and epoch. Static declarations
and matching digest strings remain descriptive until the original owners seal
their actual current authority.

The runtime captures signed source, namespace/lifecycle, policy and original
native reservations before exposing execution. Recovery input, retained metadata
and response capacity come from the configured finite partitions. Insufficient
headroom rejects configuration; an omitted partition cannot fall back to an
unlimited or unrelated owner. See [native admission](native-admission-capacity.md)
and [installed RPCs](installed-transaction-rpc.md) for current limits.

A missing namespace exposes authenticated management for its installed binding.
Create it explicitly, stop cleanly and restart with the same configuration before
executing transactions. A changed installed deployment needs another startup
selection. Neither configuration nor a template creator creates the namespace
or installs replacement execution authority.

The protected startup diagnostic and transaction-host inspection report
`configured-bindings-differ-from-durable-definitions` when the configured host
binding list disagrees with the durable deployment catalog. Restore the exact
binding definitions selected for that catalog before restarting it. For a fresh
reference node, configure all intended bindings before its first start.

Dispatch remains under bootstrap suppression while installed source, namespace,
policy, credential and checkpoint checks complete. Readiness releases only that
bootstrap suppression. An operator's durable pause and older-history restore
review remain independent and cannot be cleared by startup. The
[host runtime](phase4-runtime.md) and [effect management contract](effect-management-plans.md)
retain currentness and physical ownership through final acceptance and delivery.
Empty or non-HTTP startup retains its safety pause unless a current-epoch control
has actually selected otherwise. A restored historical Resume cannot release it.

## Stop, preserve custody and recover

Shutdown and cancellation retain native jobs, accepted provider attempts and
response reservations until physical retirement. A detached waiter, idle view
counter or logical pause cannot prove exclusive store custody. Protected snapshot
work additionally needs quiesced namespaces and the original owners' positive
retirement, as defined by [snapshot custody](protected-snapshots.md).

Preserve the external checkpoint, protected clock floors, authoritative catalog,
store and original command/effect history together under the selected recovery
protocol. The [container backup helper](../operations/local-storage-recovery.md)
only copies its fixed roots; it neither follows an external checkpoint path nor
establishes transactional restore approval. Older-history restore preserves the
business incarnation and advances the recovery epoch. Dispatch stays paused for
explicit reconciliation. A code rollback cannot undo business state or external
actions. [Namespace history](../architecture/namespace-history-epochs.md)

Use [transaction recovery](../operations/transaction-recovery.md) for original
command, commit and effect inspection. Those read/control commands do not provide
a general qualified checkpoint/restore CLI.

Native `inspect-restore` and `restore` action data accept
`request.destinationStoreIdentity`: one through 128 ASCII letters, digits,
dots, underscores or hyphens. Use the same explicit identity for inspection and
restore. Source validation retains the original source identity; target
validation uses the immutable action's selected destination. Omitting the field
retains the legacy inspection/refusal behavior. This action data introduces no
CLI flag, grant or restore approval.

Protected staging still requires a fresh distinct target, the original current
authority, reviewed window acknowledgement, and clock, checkpoint, quota and
native fences. Require the actual restore receipt's `destinationIdentity` to
match the requested value, then use that actual identity as the restored node's
`state.storeIdentity`. An inspection result alone does not approve restoration.

## Check a restart

Follow [restart with retained state](../operations/transaction-recovery.md#restart-with-retained-state)
to confirm the installation, protected roots, namespace incarnation and
original results. After an [older-history restore](../operations/transaction-recovery.md#stage-and-review-an-older-history-restore),
verify the new recovery epoch and reconcile pending work before resuming.
For repeatable failure cases see [installed recovery tests](../testing/installed-transaction-recovery.md#find-the-focused-native-cases).
