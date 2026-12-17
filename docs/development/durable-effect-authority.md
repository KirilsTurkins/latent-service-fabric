# Durable effect authority implementation

`latent-effects::authority` supplies the bounded current-authority owner for
Phase 4 deferred effects. Node policy and provider-binding code installs rules;
guest host imports cannot publish rules. The immutable captured envelope retains
tenant, namespace incarnation, publication, command/caller/attempt/commit/effect
identities, exact operation and decoder/destination profile, payload digest,
policy revision, finite ceilings and durable expiry. It contains no credentials,
guest handle, activation deadline, Store or execution cell.

Each attempt intersects captured and current ceilings under the same short
acceptance fence as rule update/revocation. A broader replacement rule cannot
enlarge committed authority. Compatible protected-credential epoch changes are
accepted, while destination, provider, payload/intent format or idempotency
profile changes block old work. The original application state schema does not
select a new decoder for an old intent.

Guest staging captures this ceiling and exact profile immediately. Final command
preparation calls `EffectAuthorityOwner::refresh_for_commit` with the staged
envelope. It preserves the payload and all command/effect provenance, intersects
the captured ceiling with the current compatible rule, and records that narrower
intersection. The lifetime origin becomes the final preparation time; its age
and timeout are capped by the original remaining lifetime, so this step cannot
extend staged expiry. Compatible policy revision and protected-credential
rotation do not change the destination or decoder.

The final `commit_fence` then checks the complete finite intent set. Any further
ceiling narrowing rejects this prepared commit instead of persisting broader
authority. The caller retains the original command claim for physical retirement
and a durable technical-abort disposition; it must not re-run the guest to hide
this conflict. The metadata-only fence remains held through namespace and
cancellation acceptance and is released before engine I/O. Neither refresh nor
this final fence allocates a dispatch permit.

Final adapter delegation also seals the exact payload digest, byte count and
durable lifetime. `PayloadRecord::verify_grant` checks the retained payload
against that delegation before transport admission, including media and sorted
metadata. `into_value` transfers the verified request buffer into the transport
owner without allocating a second body. The focused ownership schedule rejects
changed effect identity, media, metadata and bytes and verifies the transferred
buffer keeps its allocation.

Durable expiry, bounded per-attempt timeout and originating activation lifetime
are separate. A persisted clock floor and an affirmative continuity witness are
required after restart. Regression or unknown continuity blocks dispatch for
reconciliation; reboot never renews an effect's lifetime. This clock rule alone
does not authorize retention sweeping or deletion of protected command history.

Dispatch contexts belong to physical provider workers. They reserve bounded
shared capacity until actual transport cleanup calls `retire`. Dropping an
unretired context quarantines its capacity. Neither revocation nor a lost RPC
waiter turns accepted network work into proof of nonexecution. The dispatcher
must still claim committed records once, fence stale completions, persist their
disposition, and follow each adapter's qualified reconciliation/retry semantics.

The [namespace lifecycle](namespace-authority.md) and [atomic outbox](atomic-command-envelope.md)
supply the durable identity. The [dispatcher](durable-dispatch-storage.md)
checks current authority again before it hands a request to a provider.
Installing rules through this trusted host API still requires authenticated
policy admission.

Run the focused checks from a prepared contributor checkout:

```sh
cargo test -p latent-effects --lib --locked
cargo clippy -p latent-effects --all-targets --locked -- -D warnings
```

Effect sequence numbers allocate identity. They give no guarantee of
provider completion order. Tests cover provenance after a policy narrows
or widens, incompatible profiles, clock failures and revocation between
refresh and final acceptance.

## Rechecking a retained transport grant

Accepted policy and publication changes also close each affected grant's
original irreversible installation token. Reapproval cannot revive a held
grant; its original physical and request owners survive until cleanup. See
[the scoped rejection observer contract](effect-rejection-observers.md) for the
required pre-exposure owner attachment and qualification boundary.


`DispatchGrant::check_current(EffectTime)` checks the exact original sealed
effect owner after any awaited connection or qualification work and before
protocol writes. It reads bounded current metadata under the same short rule
fence. Revocation, changed adapter/profile, a narrower ceiling, credential
epoch/reference replacement, expired original age/deadline, or clock rollback
fails closed. Compatible policy widening cannot change the captured ceiling,
expiry or original attempt deadline. The provider request separately checks its
original installed provider epoch and protected credential material.

A bounded shared liveness flag belongs to the original affine
`DispatchContext`. Actual retirement or unexpected context drop closes only
that attempt's grants; another live attempt cannot revive them. This check
allocates no physical permit, queue, retry or worker and never refreshes a
lease. It must run outside the already held `accept_with` fence. The maintained
NATS adapter invokes it before setup and immediately before publication.

## Accepted namespace closure and retained provider grants

Namespace management uses `prepare_namespace_close` inside its actual final
Policy -> Namespace -> Effects acceptance fence. The affine metadata fence
checks finite sticky-closure capacity before invoking the original native
request gate. Rejected native acceptance changes no rule. Successful acceptance
disables every rule for the exact tenant, namespace and incarnation before
engine I/O. It preserves all original physical provider owners and deadlines.

The same rules owner backs `DispatchGrant::check_current`, so a provider waiting
for connection/TLS cannot use a retained grant to write after accepted closure.
Rule publication cannot re-enable that closed incarnation, including under a
newer publication. A recreated namespace has a distinct incarnation. An
uncertain durable close remains conservatively closed; no management response,
timeout or policy replacement supplies physical retirement or an abort proof.
The closure registry is bounded by the existing configured maximum rule count.

The actual state-management adapter attaches this fence to quiesce, retire,
destroy and recreate, using the installed dispatcher's same rules/store owner.
It also binds the original global request keeper before native submission, so
callback errors and protected-root checks cannot release it early. This bridge
is separate from publication policy mutation, whose trusted installation owner
must publish the corresponding current effect rule revocation.

The namespace test keeps an accepted provider grant while an authorized
operator quiesces its namespace. Quiescence denies the old grant. The
physical permit stays charged until the provider retires.

`DispatchContext::retain_owner` binds one already reserved original request or
global owner before any grant is issued. Refused replacement or late retention
returns the exact owner unchanged. Every issued grant retains the same opaque
keeper as its last field, so the existing provider request carries it through
actual payload, socket and response cleanup. Returned management confirmations
and transport responses retain it independently. This adds no reservation,
worker, retry authority or renewed deadline.

Explicit context retirement releases its own keeper after positive physical
cleanup. Unexpected context drop instead preserves the exact keeper with the
already quarantined physical permit, bounded by the existing physical/global
capacity limits. Dropping all grants or response waiters cannot refund that
unresolved capacity; process loss remains the conservative recovery boundary.

Shared native reservations protect against replacement, premature release
while a grant survives and reuse after an unexpected drop.

## Fresh provider receipt lookup

`accept_lookup` retains current management operator/publication/result-read
authorization and the original finite request deadline separately from the old
execution decision. It creates the immutable `ReconcileOnly` purpose. A regular
provider send must call `require_execution` before allocating or admitting work;
lookup permission never supplies redrive, absence or nonexecution proof.

The retained provider rule must still describe the exact original profile,
destination, payload and attempt. Original credential rotation, decoder changes,
current byte limits, clock continuity and management permission are rechecked
before acceptance and protocol I/O. Execution expiry remains descriptive original
history and is never extended. A positive lookup depends on the provider's own
finite original receipt-retention contract; absent/expired/ambiguous status
remains uncertain. The current gate uses Policy -> Namespace -> Effects -> Native
order, without disk/network I/O, audit flush or await inside the fence.

See [operator reconciliation](../operations/transaction-recovery.md#choose-operator-actions-deliberately)
and the provider rules for [HTTP](deferred-http.md) and
[JetStream](deferred-jetstream.md).
