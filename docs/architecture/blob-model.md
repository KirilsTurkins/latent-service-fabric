# Blob model

The guest blob capability has configured Linux
[local](../runtime/local-blobs.md) and [S3](../runtime/s3-blobs.md) providers.
Both use the exact `latent:blob/blob@0.2.0` interface, tenant-scoped immutable
references, finite staging and owned read chunks. Their shared capability port
is separate from the package repository and raw artifact cache. The standalone
node can install the local-blob provider through its [provider configuration](../reference/standalone-providers.md);
S3 uses its documented Rust embedding. Cluster replication and cross-node
transfer are not implemented. See the [capability surface](../runtime/capabilities.md).

Large payloads should not be repeatedly serialized through the router, runtime, and component call graph. The implemented guest model represents them as immutable content-addressed blob references.

## Write lifecycle

```text
begin staged write
  → bounded sequential chunks
  → digest and size verification
  → seal immutable blob
  → return a tenant-scoped immutable reference
```

A failed or expired write cannot issue a successful reference without verified seal evidence. Local stages are reclaimable under their retained owners. An S3 operation may have an uncertain remote outcome; its durable cleanup inventory remains charged until explicit reconciliation establishes a valid receipt or safe retirement.

## Read lifecycle

The capability broker binds each reader to its original tenant and activation. Every read rechecks operation authority, cumulative byte budgets and the original deadline. A returned chunk owns its prepaid host bytes and one canonical guest copy until release. The local provider pins the verified file; S3 pins a durable version receipt and verifies aligned part hashes before disclosure. Neither exposes unrestricted host pointers. Shared-memory and cross-node transfer profiles remain future work.

## Ownership and retention

A guest reference identifies its exact SHA-256, size and media type; the current tenant and configured provider namespace determine its authority. Retention, pinning, replication, and garbage collection are platform concerns independent of capsule execution lifetime.

Guest blob references, package/cache blobs and [durable effect payloads](state-and-effects.md#incoming-identity-formats-and-linked-retention)
have separate owners. A tenant-scoped blob reference does not prove that the
transaction store retained a payload or grant a dispatcher access to it.
Development's [local custody crate](../../crates/latent-local-blobs/README.md)
supplies verified physical pins and an actual-engine inventory port. The trusted
command-envelope API can attach those owners while preserving inline provider
payloads. The protected startup check below validates those attachments after restart.
Strict commands reject unreviewed immediate writes; they stage approved intents
instead. Snapshot/GC must preserve the actual linked payload closure in the
selected engine, independently of application result expiry or raw-cache eviction.

For an existing qualified local retention root, standalone startup binds the
same opened blob owner to the initializing state engine. Before publishing the
provider or state consumers, it checks the linked ownership records, current
provider identity and epoch, and the actual immutable bytes under the original
startup deadline. Missing, corrupt, foreign, or unverified required payloads
refuse startup. An ordinary local root does not acquire durable retention mode
implicitly, and S3 references are not qualified for this durable path.

On Linux, replacing or deleting a state cell that already owns a retained local
payload removes that cell's old reference in the same fenced state commit. A
refused or conflicted commit retains the old owner. Physical readers and other
durable owners continue to pin the bytes; removal of the state link alone does
not delete the blob or grant access to it.

The Linux [transaction host](../../crates/latent-node/src/transaction_runtime/host.rs)
checks the captured local payload against the original session, activation,
tenant and publication. It tracks [staged writes, effects and results](../../crates/latent-node/src/transaction_runtime/local_payloads.rs)
separately. [Completion](../../crates/latent-node/src/transaction_runtime/completion.rs)
passes the retired capability session and its attachments to the same atomic
writer. Supplying a digest alone cannot create a reference.

After replacing a cell, expiring a result or restoring a snapshot,
[inspect the remaining owners](../testing/installed-transaction-recovery.md#preserve-payloads-during-recovery)
before reclaiming bytes. Pending effects and snapshots can still pin the
same content. On Linux, `python3 tools/qualify_local_payload_recovery.py`
checks state, result and pending-effect attachments across protected startup
and checks that corrupt bytes prevent recovery.

The local provider also exposes a tenant-scoped, bounded reference inventory for
trusted recovery owners. Each cursor and returned page retains a native work
slot; pages visit at most 64 physical entries and become stale after publication,
release or reclamation changes. The host must authorize the tenant separately.
Starting an inventory requires capacity for both its cursor and a page; a
single-slot configuration refuses the cursor without consuming that slot.
Setup and each page honor the caller's original checkpoint before returning.
Pagination observations remain host-internal because page boundaries can reflect
entries owned by other tenants.
This inventory describes references only; it does not reverify payload bytes.
An absent reference or a completed walk grants neither blob access nor
permission to reclaim an orphan. A future
reconciliation owner must still establish current durable closure and physical
retirement before any deletion.

A bounded audit can compare those local references with one retained view of
the same durable engine. It reports a missing head, a zero-owner head, or a
positive head with an observed reciprocal index; inconsistent observed heads
and indexes fail the audit. The caller retains and funds the original view,
and pages retain their work charge. Progress
is discarded on an expired or different view, local mutation, error, or panic.
The view may be historical even when valid, and the audit does not verify all
owners or payload bytes. Its observations never authorize reclamation.
