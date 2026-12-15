# Shared state store ownership

`latent_state::protected_store::ProtectedStoreOwner` owns one node database on
the [selected redb profile](../../adr/0063-select-redb-for-transactional-host-state.md).
It runs protected opening, engine verification, bounded logical-record validation,
ordinary storage jobs, snapshot retirement, the final flush and engine destruction
on the same fixed workers. A future poll does no engine or filesystem I/O.

The supported production constructor uses an existing absolute private Linux
x86-64 root on the operator-selected local ext4 profile. Anchored `statfs` must
report the ext-family discriminator; tmpfs, overlay and network filesystems are
rejected. This discriminator alone does not qualify another ext-family version,
mount policy or storage device. Windows runs exercise the portable owner and
engine substrate; they do not enable this protected production profile.

The root retains every ancestor descriptor, an exclusive private zero-byte
`transaction-owner.lock`, its mutable fence, and the engine fence. The root lock
prevents another owner from choosing a different database filename in the same
root. The upstream file backend also holds its database lock. Opening never
creates parent directories, follows links or truncates an existing file.
Permissions, inode identity and ancestor ownership are checked before and after
each storage job. The root lock stays owned until actual engine destruction.

## Readiness and formats

`start_validated(config, validator_retained_bytes, validator)` returns an owned
startup future. Readiness follows both engine-format verification and validation
of every logical record across all ten closed families. The callback borrows a
bounded key/value row on a fixed worker, must bound decode before allocation,
and must reject unsupported nonempty families. Validation uses one coherent
snapshot and continuation pages of at most 256 rows/4 MiB. It reserves 8 MiB of
scratch space before opening, in addition to captured configuration/codec bytes.
Dropping startup detaches it; accepted initialization keeps its captures and
physical owner until it returns and its engine actually closes.

The default `start` accepts an empty logical store only. Namespace, state,
command, result, outbox, inbox, payload and maintenance codecs belong to their
contract owners and must be registered by the node. Opaque rows never establish
production readiness. Malformed rows, unsupported schemas and engine corruption
fail closed without replacing existing data. Startup supports the original
`latent.transaction-store.v1` and one explicit metadata transition to
`latent.transaction-store.v2`. Both use the same `records-v1` table, closed ten
family tags and existing bounded host codecs. Application schema, WIT, command,
effect and publication identities do not change. Existing coherent readers keep
their original rows across this metadata-only transition.

The v2 metadata retains the exact
`redb-4.3/immediate/records-v1/families-1-10/raw-key-value` decoder identifier in
[the format implementation](../../crates/latent-state/src/embedded/format.rs).
redb 5.0.1 preserves that layout and the `lsf-protected-redb-5.0.0-immediate-ext4-v1`
configuration digest domain. Installing this patch does not migrate data.
Operator-tunable cache,
row, value, queue and view ceilings retain their
existing validation and are checked against the original rows before upgrading.
No row is copied, transformed, dropped or reinterpreted. On the same fixed
initialization worker under the exclusive root/database lock, startup first
commits one finite `upgrade` intent alongside the original v1 schema with
`Durability::Immediate`. A second immediate transaction atomically publishes the
v2 schema and record-layout contract and removes that intent. Readiness follows
the completed transition, logical codec validation and protected file fences.

Reopening a valid v1 seed or the exact retained upgrade intent completes this
same transition. A published v2 database is checked without downgrading it.
Unsupported schemas, unknown decoder contracts, malformed or inconsistent
progress, and metadata outside the closed three-field/128-byte limits refuse
readiness without rewriting business rows. Decode borrows those bounded native
metadata fields before any allocation. A failed or uncertain metadata sync gates
startup and requires exact reopen/recovery; it does not claim that the attempted
write was aborted.

New creation first commits the original v1 schema and empty records together,
then uses this same transition. Interruption after that durable seed or either
upgrade phase is resumable. A real engine header interrupted before its first
trusted schema commit remains unsupported/recovery-required: reopening never
mistakes it for a fresh empty file or silently initializes over it. Unknown
formats and unseeded failed databases require an explicit operator migration or
restore plan. This is an engine-format transition, separate from application
namespace schema migration and business-data downgrade.

## Finite ownership

`ProtectedStoreConfig::bounded_linux(root)` has these explicit bounds. Bootstrap
must select `create_if_missing` when initializing a new deployment; reopening
does not implicitly enable creation.

| Resource | Initial profile |
| --- | --- |
| Fixed workers | 4: 3 ordinary and 1 reserved recovery, each with an explicit 1 MiB stack |
| Active native reads/writes | 2 reads, 1 writer |
| Queued/accepted jobs and native resource reservations | 8 queued/32 accepted ordinary; 4 queued/8 accepted recovery |
| Retained job/result/native-resource bytes | 128 MiB, at most 40 MiB per job |
| Resident engine cache and baseline metadata reservation | 8 MiB + 64 KiB, until engine destruction |
| Engine cache | 8 MiB |
| Logical store | 16,384 rows, 32 MiB |
| Internal encoded keys/values | 4,096 bytes / 2 MiB |
| Checks/mutations per batch | 1,024 each, including atomic envelope records |
| Native read views | 8, 30-second logical lifetime |
| Physical database file | 256 MiB |

The internal record ceilings include namespace/entity framing and value metadata;
they do not change the guest's 1,024-byte key and 1 MiB value limits. Constructors
reject zero, inconsistent or excessive limits. The generic owner caps workers
at 32, queue slots at 4,096, accepted slots at 8,192 and retained bytes at 1 GiB.
The engine separately validates its absolute cache/row/value/view ceilings.

Admission charges declared captured input and possible result bytes plus actual
typed job/completion metadata before queue allocation. Atomic batches also charge
owned vector capacities and intermediate encoded-row space. Trusted host callback
captures/results must declare their full retained payload. Cache residence has a
separate charge; fixed worker stacks have their declared node resource bound.
These quotas account ownership at the storage boundary, not all process RSS.

The bounded file adapter delegates locking and native I/O to redb's upstream
`FileBackend`. It checks every extension and write offset before disk mutation,
refusing lengths beyond the configured ceiling. This is a physical file ceiling;
it is not a disk-free reservation or a power-loss guarantee. Physical quota/I/O
failure gates the owner and preserves the actual commit disposition.

## Worker ports and native views

`with_store(kind, retained_payload_bytes, operation)` runs trusted namespace or
command operations with a borrowed `&EmbeddedStore` on these workers. It returns
bounded owned metadata; an engine `Arc` or borrowed reference cannot escape.
Callbacks must use the correct read/write class, run no guest code, and return
no raw native read view. Engine batches/receipts and publication authority remain
the host contract owners' responsibility.

Guest transactions use `open_view` and `with_view`. `ProtectedStoreView` is affine
and has no native accessor. It retains one actual coherent `ReadView` between
guest calls. `with_view` consumes the host view and operation envelope, borrows
the native snapshot only on a fixed worker, and returns the view together with
the bounded result. The host session keeps logical observations/staging/cursors;
view identity binds those records to the original snapshot.

A view reserves bytes and a native retirement slot before opening. Its drop
queues destruction on the existing workers even after admission closes or the
owner quarantines. A live view keeps the database and last worker alive. Logical
view expiry does not release this physical pin. Foreign owners reject a view.
An admission failure consumes the passed view and schedules its retirement;
the operation never runs.

Node checkpoint descriptors use `reserve_recovery_resource` before opening,
with their full native byte charge and the original global request keeper.
`initialize_resource` opens once on the same fixed recovery writer;
`with_resource` borrows the confined native value on a declared recovery
read/write worker and returns its affine identity with bounded metadata.
Uninitialized resources, foreign owners and ordinary queue substitutions reject
before the callback runs. The native value has no public accessor.

Resource drop, including a detached initialization or operation response,
queues its pre-reserved recovery destruction. Its one retirement witness and
receipt become positive only after the native destructor, original keeper and
physical reservation actually retire. Recovery resource reads and destruction
remain usable with all ordinary workers and queue slots occupied. An operation
panic preserves sticky quarantine while actual native destruction still runs.
All 134 registered state cases and strict all-target Clippy passed on pinned
Linux Rust 1.97.1, including four real protected-store/file ownership schedules.
This focused qualification does not replace complete CI or standalone startup
and recovery integration.

`apply_fenced` runs the host's short no-I/O authority/attempt/OCC acceptance fence
inside the real abortable writer. Engine conflict, validation and quota failures
remain technical failures. A successful flush followed by loss of the protected
file relationship returns `CommitUncertain`. Engine sync/commit failure likewise
gates later work; recovery must inspect the original command identity after
physical retirement/reopen. No failure grants permission to rerun a guest,
change its command key or report a business abort.

## Cancellation and shutdown

`reserve_operation` installs a bounded affine physical operation pin before
claiming durable work or starting provider I/O. It retains exclusive root
ownership through physical cleanup, without opening another native snapshot.
`ProtectedStoreOperation::retire` and `ProtectedStoreView::retire` return a
preallocated `StoreIoRetirement` receipt. The receipt becomes ready only after
the fixed worker finishes the actual destructor and releases physical ownership.
Command cleanup awaits native view/buffer retirement before retiring its own
operation pin and accepting prior-owner proof. Dropping a receipt detaches
observation without cancelling cleanup. Unexpected operation-pin drop
quarantines and preserves its bounded reservation/root until process loss.

The pin and receipt qualification passed all 73 state tests and strict Linux
all-target/all-feature Clippy. Deterministic schedules prove receipt readiness
waits through a paused destructor, detached waiters retain physical bytes, and
operation pins preserve the real root lock through deadline quarantine while
remaining able to retire after logical close.

Dropping a job waiter detaches its response. An accepted queued or active write
still runs once and keeps its buffers/reservation. Completed result memory stays
charged until delivered or actually destroyed. Native view destruction is always
deferred to the fixed workers. Worker panic gates queued operations as
`NotStarted` and retains uncertainty about the accepted physical operation.

`close` closes admission without blocking. `drain_async(deadline, wait)` permits
one bounded node waiter and uses the node's existing absolute clock/timer future.
Workers wake it on actual retirement. The finalizer runs once after jobs and
native views retire, performs an immediate flush barrier, and observes actual
backend close before publishing physical retirement. Clean drain additionally
requires all accepted result memory to retire and no failure/quarantine.

Deadline expiry reports sticky quarantine with live jobs/views/bytes intact.
It proves neither write abort nor engine closure. A later drain can observe
physical retirement while still reporting unclean. Dropping a drain waiter only
releases its waiter registration; the original shutdown deadline remains bound
and cannot be extended by another waiter. `reap_retired_threads` joins finished OS threads
without waiting for live workers. No per-tenant pool, timer, store or unbounded
blocking-task queue is created.

Standalone shutdown and recovery additionally require
`pending_thread_joins() == 0` on the original owner before reporting clean
retirement or releasing bootstrap custody. Their bounded join loop keeps the
existing absolute cutoff, reaps only finished handles and never treats an
expired waiter or an empty job count as joined threads. A timeout or join failure
keeps the unclean/quarantine disposition; it cannot authorize another database
owner. See the [node handoff](../../apps/latentd/src/standalone/state/store.rs).

## Validation and node handoff

`start_validated_view(config, validator_retained_bytes, validator)` runs the
complete registry validator against one coherent borrowed `ReadView` on the
accepted initialization worker. It can check command/result/outbox/payload and
other cross-row links with bounded pages and point reads before Ready. The
validator declares captured memory, bounds temporary decode and page buffers,
and rejects unsupported formats or inconsistent links. It returns no native
view or engine handle. The physical view retires and protected root/lock fences
are checked before readiness. The row-codec port delegates its bounded family
walk to this same coherent path.

The additive view-validator qualification passed all 71 state tests and strict
all-target/all-feature Clippy on the same pinned Linux image. Its schedules pause
validation to prove readiness stays pending, exclusive root ownership persists,
and a one-view native cap is available only after validation retires. A broken
cross-family link rejects readiness while preserving every existing row.

The owner tests exercise actual worker pauses and resource destruction using
shared rendezvous/clock helpers. Production tests use the real protected root
and redb engine on a session-owned Docker Linux ext4 volume. They cover exclusive
root ownership, coherent snapshots/reopen, native view capacity and retirement,
malformed/unsupported records and formats, 300-row validation continuation,
permission and path substitution, real backend sync failure, physical file quota,
atomic original-command recovery and clean-versus-live/quarantined drain.

The additive v1-to-v2 source cases retain original rows and actual read-view
counts, reject malformed/inconsistent/oversized progress and unchanged row
ceilings before promotion, and terminate owned native child processes at first
header creation, the durable v1 seed, durable upgrade intent and final v2
publication. They also exercise an actual backend sync failure during metadata
publication. Process termination proves only the observed process/reopen
behavior, not power-loss durability. These new cases and the current discovered
inventory still require exact-source Native execution; the earlier measurements
below do not qualify them.

Measured on 2026-10-01: all 66 `latent-state` tests passed on the pinned Linux
Rust 1.97.1 image, and all 18 `latent-protected-files` cases passed, including the
explicit privileged ownership case. Strict all-target/all-feature Clippy passed
for both crates. The 53 portable state tests passed on Windows; Windows Clippy
uses the existing testkit's `unnecessary_wraps` allowance. Foundation, repository
and UTF-8 CI inventory checks also passed. The state CI inventory lists the 66
discovered test names rather than compiling the former placeholder.

The Linux image was
`sha256:0e2bcaef56d041a486784e54104a81aebe0da44bd03019bd70bc0401e42e4a97`.
Source and the Cargo registry were mounted read-only. The session-owned build
and ext4 fixture volumes were `latent-p4-store-io-target-20260930` and
`latent-p4-store-io-fixtures-20260930`; `LATENT_STATE_TEST_ROOT=/store` selects
that fixture instead of an unsupported container overlay/tmpfs directory.
The validation commands were:

```text
cargo clippy -p latent-state -p latent-protected-files --all-targets --all-features --locked --offline -- -D warnings
cargo test -p latent-state -p latent-protected-files --all-targets --all-features --locked --offline
cargo test -p latent-protected-files --locked --offline tests::unexpected_file_and_directory_owners_are_rejected -- --ignored
cargo test -p latent-state --lib --all-features --locked --offline -- --list
```

The node must retain this owner through its startup/readiness/drain lifecycle,
register the current family codecs, lift native `StoreError` out of logical
session errors, and use these ports for namespace, command and guest operations.
The shared owner is implemented here; standalone activation readiness, complete
command envelopes, retention/restore and six-language runtime conformance remain
their Phase 4 integration tickets. This document makes no packaged-node or
power-loss qualification claim.

The current-development CI follow-up preserves the SDK dependency and compiler
cache gates. The real concurrent child-import acceptance case that failed in
the remote Rust job passed on pinned Linux after the reviewed session
currentness fix. All nine signed clock/session-currentness cases also passed,
with no ignored or filtered cases. That fix waits only before admission on the
original currentness fence; it preserves cancellation and the original lease
and creates the guest once. Existing child-failure diagnostics remain bounded
and are reported only if the unchanged acceptance assertion fails.

The dispatcher obtains one `ProtectedStoreDispatcher` registration from this
same physical store. Cloned readiness handles cannot advance a new dispatch
epoch while that registration remains live. Its bounded physical slot and
protected root pin retire on a fixed storage worker only after provider work
and attempt pins have actually retired. An unexpected registration drop gates
the store and preserves its pin for recovery. This protects against overlapping
dispatcher startup without introducing another engine or process registry.
The actual Linux registration lifecycle test and all 74 state cases passed,
along with strict all-target/all-feature Clippy on the pinned image above.

Dispatcher startup inherits the protected store's original bound
`NativeCapacityOwner` before reserving that physical role or starting workers.
The first dispatcher wakeup and command capture therefore use the same global
capacity owner as storage. Reinstalling that owner is idempotent; binding a
foreign owner fails before admission. The physical store independently checks
the original identity even if the dispatcher projection is corrupted.

An unbound store remains explicitly unbound. Starting native work seals its
missing binding, so a late capacity counter cannot be substituted. Recovery
reopens the same retained records and installs the trusted owner before any new
native epoch or job. A poisoned binding fails startup rather than becoming an
unbound observation. The existing
[dispatcher capacity schedules](../../crates/latent-effects/src/runtime/tests/capacity.rs)
cover both foreign-owner refusal and unbound restart without another provider
attempt, enlarged quota or refunded live owner.

Before a host moves a view through a cancellable read call, it may capture
`view.retirement_witness()`. One non-clone status witness is issued for the
entire affine view lifetime. `has_retired()` becomes true only after the native
destructor and physical reservation release, including a detached `with_view`
response. It uses the pre-reserved retirement signal and no waiter, so the
existing `retire()` receipt remains the single bounded future observer. The
generic paused-destructor test verifies this distinction; the real Linux test
drops an accepted paused read's response, closes admission, and proves the view
and root remain owned until actual fixed-worker retirement. All 75 state cases
and strict combined state/effects Clippy passed on the pinned Linux image.


## Physically reserved recovery admission

`StoreIoKind::RecoveryRead` and `RecoveryWrite` use a separate preallocated queue,
accepted-owner cap and retained-byte partition on this same engine. The protected
production profile has four fixed workers: the original three ordinary workers
and one reserved recovery worker. Ordinary retirement callbacks also stay on
ordinary workers, so a paused native destructor cannot occupy that reserve.
Ordinary reads, writes, retained native views
and completed response owners cannot consume the recovery partition. The
provider-dispatch job owner explicitly disables this extra lane; it is not a
second storage engine or an additional unbounded blocking pool.

Recovery reads can progress while every ordinary worker and ordinary queue,
accepted-owner quota or native-byte partition is full. Recovery writes share the
same physical single-writer limit. They cannot steal a live write or declare it
retired; a stalled device/physical writer may still prevent a recovery mutation.
The original finite management deadline and explicit failure remain required.
Unknown store readiness, logical close and quarantine reject fresh recovery
admission. Already accepted buffers and workers remain accounted until actual
physical destruction, including after waiter cancellation.

Recovery capacity is finite: one worker, four queued jobs, eight accepted owners,
16 MiB retained bytes and 8 MiB plus 8 KiB metadata per job in the protected profile. These bytes are
a disjoint partition of the existing 128 MiB owner ceiling; engine cache/fixed
metadata still remain resident until engine destruction. Snapshot fields report
recovery queue, accepted owners, bytes, reads and writes separately. Queue and
retirement metadata account both finite classes. No recovery job changes engine
durability settings or evicts guaranteed records.

Windows Rust 1.97.1: all 93 state library cases and strict all-target/all-feature
state/effects Clippy passed, including four deterministic physical recovery
schedules. A fifth focused portable schedule passed after adding isolation from
an ordinary paused native destructor. They demonstrate ordinary saturation, retained detached buffers,
finite recovery caps and unavailable/invalid configuration, and read progress
past an actual live writer without a second write. The sixth registered case
uses the real protected Linux engine and verifies the committed row while all
three ordinary workers and their queue are paused. Its Linux execution is pending
the shared Docker filesystem recovery. This admission port does not by itself

three ordinary workers and their queue are paused. All 113 state cases, together
with 102 core and 70 effect cases, passed on the pinned Linux image with no
ignored or filtered cases. Combined strict all-target/all-feature Clippy passed
for all three crates. This admission port does not by itself
complete #397's durable quota, linked retention or compaction requirements.

## Original capacity retained by a native view

`open_view_retaining(Arc<dyn Any + Send + Sync>)` binds one original request or
global capacity keeper into the already reserved affine native slot before
worker submission and snapshot opening. `open_view` remains available for
callers that have no additional keeper. The generic slot also exposes
`retain_owner`; it rejects a second keeper or installation after native attach,
returning the refused owner unchanged. The keeper must already own its finite
metadata and capacity reservation; this port adds no task, queue or worker.

Actual fixed-worker retirement destroys the native value first, drops its
keeper next, releases the physical storage reservation, and only then completes
the existing retirement witness and receipt. Dropping an opening/read response
or a retirement receipt cannot release that keeper early. The original
reservation lifetime is independent of a terminal ledger or waiter deadline.

The portable schedule
`original_capacity_keeper_survives_detached_native_retirement_until_actual_destruction`
passed on Windows with Rust 1.97.1. It binds a real `NativeReservation` before
allocation, drops the returned owner, pauses the actual native destructor on
the existing storage worker, and proves the global slot, storage bytes, engine
and witness remain owned until explicit physical release. The keeper observes
native destruction while the physical storage slot is still charged, and only
then can a new ordinary global reservation be admitted. The exact Linux state
inventory includes this new case; its Linux execution still requires the
qualified native environment.

The same exact source also passed all 95 portable Windows state library cases
with zero ignored or filtered cases, plus strict all-target/all-feature state
Clippy. UTF8 CI coverage and all seven suite inventory cases passed.

## Original capacity retained by accepted storage work

`with_store_retaining` binds an original request or global reservation keeper
before the same fixed worker accepts storage work. Its keeper survives callback
completion, the protected-root checks, and destruction of an unclaimed response.
Callback errors and detached waiters therefore cannot refund the original global
reservation while physical storage work or its buffers remain live. The generic
storage owner and its initialized handle expose the same `submit_retaining`
contract. Keeper metadata is included in the existing native job accounting;
the caller must pre-reserve the actual keeper and payload bytes.

The completion destroys its result before dropping the keeper, then releases
the existing storage bytes and accepted slot. Keeper destruction runs outside
the storage bookkeeping lock. A caller that claims a response must retain the
same original owner independently in that typed response and its physical
transport frames; this submission port does not replace response ownership.

The deterministic schedule
`original_job_capacity_survives_callback_completion_and_detached_buffer_destruction`
uses a real recovery `NativeReservation`, detaches the accepted job, and pauses
both its callback and actual response destructor. The original global slot
remains charged at both boundaries. The keeper observes buffer destruction
before storage-slot refund, and fresh global admission becomes possible only
after actual retirement.

On the pinned Linux Rust 1.97.1 image, all 117 state library cases passed with
zero ignored or filtered cases, including this schedule and the original native
view keeper schedule. Strict all-target/all-feature state Clippy also passed.

## Physical recovery operation retirement

`reserve_recovery_operation_retaining` reserves an affine operation pin in the
same protected engine's recovery partition and binds the original request
keeper before provider work starts. Its destruction is queued to the existing
reserved worker. Ordinary native destructors and accepted slots cannot occupy
that worker or the recovery retirement slots. An unexpected operation drop still
quarantines the protected root and retains the original owner; no timeout
provides physical completion evidence.

The underlying `reserve_recovery_retained` uses separate preallocated retirement
slots within the existing recovery limits. The deterministic schedule
`recovery_native_owner_retires_on_reserved_worker_when_ordinary_capacity_is_full`
fills both ordinary workers and their accepted quota, then proves actual recovery
native destruction and pin retirement on the reserved worker. All 118 state
library cases and strict all-target/all-feature state Clippy passed on the pinned
Linux Rust 1.97.1 image. This establishes finite native recovery ownership, not
progress through a stalled device or proof for an unretired provider operation.
