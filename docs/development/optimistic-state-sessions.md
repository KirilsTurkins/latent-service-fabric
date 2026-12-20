# Optimistic state sessions

`latent_state::session::StateSession` implements host-internal point reads,
puts, deletes, original stale-edit preconditions and paged bytewise prefix
scans. It borrows one actual `ReadView` on fixed storage workers. The runtime
retains the affine protected physical-view owner across guest calls and queues
its retirement on those workers. A session checks the original view identity,
namespace incarnation/schema, current operation authorization, lifetime and
limits; it never silently acquires a newer snapshot.

One host-derived tenant/namespace and optional entity key space is selected at
acquisition. Namespace generation covers every entity conservatively. Every
eligible command plan compares the exact original namespace row inside the
actual atomic writer and advances its generation once. This detects lost
updates, write skew, absence creation, blind writes, delete/recreate and prefix
phantoms, including empty scans and changes beyond returned pages. It may also
conflict with unrelated changes in the namespace. Generation exhaustion rejects
instead of wrapping; conflict never repeats guest execution.

Staged values and deletes overlay the captured snapshot. Pages merge the
overlay and native bytewise order. Cursors bind session, physical view, query
prefix and overlay generation; they are finite, consumed once, and invalidated
by staging or close. They do not survive invocation, restart or view retirement.
A byte ceiling can return fewer entries than requested with continuation; an
oversized first entry rejects. Version tokens bind namespace/incarnation/entity
and key. Original stale-edit preconditions remain distinct from activation OCC.

## Finite profile

| Resource | Default and hard bound |
| --- | --- |
| Guest key/value | 1024 bytes / 1 MiB; canonical metadata profile also applies |
| Aggregate attempted reads/copies | 4 MiB default; 16 MiB maximum |
| Distinct observed keys | 1024 |
| Staged keys/attempted bytes | 128 / 8 MiB |
| Host calls | 256 default; 4096 maximum |
| Page entries/encoded bytes | 128 / 1 MiB |
| Open cursors/pages | 16 / 32 |
| Logical age | 30 seconds |
| Internal engine key/record | Explicit production profile: 4096 bytes / 2 MiB |

Attempted copies and overwritten staging remain charged monotonically. Native
snapshots remain physically charged after logical expiry/close until actual
view retirement. Namespace state quota accounting shares one atomic usage row
across entity key spaces. State cells, retained tombstones and usage records
have closed versioned binary formats; their decoders check lengths/counts
before allocating application buffers. A malformed row is a storage failure,
and storage failures are exposed separately for the physical owner's gate.

Sealing consumes the session and returns a private validated `StatePlan`.
Only the complete host command/result/intent/inbox coordinator appends it to an
atomic envelope and applies the final authority/cancellation fence. There is
no guest or session commit method. The original prototype independent
`StateBackend::commit` has been removed from the unused legacy host port because
it cannot establish this boundary. Read/staging and rollback remain available;
A transaction commit always uses the complete host envelope.
Query mode rejects staging and sealing and creates no durable command, result,
inbox or outbox records, or state generation changes.

## Check isolation

Engine tests cover isolation, page and cursor consistency, quotas, malformed
records, maximum sizes, overflow and physical view accounting.
The concurrent history uses an explicit barrier: both writers read the same
version before competing, exactly one commits and the other conflicts.

The [store owner](shared-state-store-owner.md) retains the physical view.
[Namespace authority](namespace-authority.md) and the [commit envelope](atomic-command-envelope.md)
apply the final checks. For the application-level conflict and recovery
steps see [the two-tab exercise](../learn/recover-a-draft.mdx).
