# Activation-owned runtime support

The opt-in `activation-owned-v1` host support profile supplies
`latent:runtime/activation@0.1.0` beneath maintained language runtimes. It is
recognized by the V5 host ABI profile. Recognition does not install the bridge,
grant its operations, or qualify any language runtime. Existing direct guest
bindings and frozen V1–V4 sources remain available.

`WasmtimeConfig.activation_runtime` selects explicit finite limits for tasks,
executors, queued work, waits, timers, results and native owners. `None` preserves
the lazy legacy path. There is no product-wide task limit: language and deployment
qualification must select and measure the profile. Installation also needs the
original provider budget and cancellation tree, an exact capability broker binding
and grant, and an executor-neutral `PreparationReadWait` for timer suspension.
Permission to read either clock does not authorize runtime waits or timers.

The installed scalar profile requires 100 fuel for each of its eleven host
operations. The bridge reserves that charge through `CapabilityCallCost` on the
original activation ledger before dispatch. Logical registration and timer work
keep their separate existing charges. The signed component fixture uses these
same minimum requirements, so a policy grant without the required host-call
charge fails before runtime execution.

## Concurrent admission

The eleven runtime operations use the same bounded admission path as local
clocks when the node supplies its currentness timer. A second invocation can
then register tasks while another invocation is waiting on a socket. Only
temporary contention on the original session table or the exact
`admission-authority-busy` response can suspend admission. The broker retains
one pending call and rechecks the original grant and cancellation state.
Binding and dispatch share a five-second window capped by the activation
deadline and any earlier call deadline. A denial, exhausted budget or
withdrawn grant ends the attempt.

The runtime changes the task or timer only after admission. The wait never
repeats an accepted callback, network operation or guest invocation.
Relative timers keep their original start time across contention. Concurrent
timer imports release the Store view while waiting for authority or time.

## Ownership and closing

After Store destruction, the backend checks whether the capability session
has closed and released all calls, handles, results and buffers. If the
registry mutex alone prevents verification, the invocation can yield up to
eight times to let a concurrent inspection or admission finish. Each poll
checks the same session again. Cancellation and expiry stop further yields.
Missing proof, a poisoned registry or a retained owner still quarantines the
cell. No operation is dispatched again and the original guest outcome stays
unchanged.

Every Store has a host-derived generation and every logical owner has an
unreused ID within that generation. Tokens describe owners and convey no external
authority. Registration checks the original cancellation/deadline, reserves
bounded records before allocation and charges admission work to original fuel.
The runtime's Arc/Mutex, fixed record arena, host owner slots and timer state use
affine native memory reservations on the same activation ledger as guest linear
memory and delegated children. Failed preparation rolls back. Completed work
settles its owner once; an abandoned waiter cannot release a physical provider
owner's reservation.

The first configured Wasmtime Store on a provider budget tree binds the host's
seven owner limits when it opens, even if a nested call precedes its first
runtime operation. This requires no owner table. Standalone runtimes bind the
same limits at construction. Stores opened by nested services
and additional runtimes on the same ledger share those slots. Each Store also
enforces its own local limits. A narrower local profile cannot raise a tree
limit or reduce capacity for an unrelated activation. Managed idle workers and
ordinary tasks compete for the same task slots.

Preflight checks both limits. Admission reserves a shared slot before allocating
the Store's record arena and rolls it back if allocation or publication fails.
Only settlement of the original owner returns an admitted slot. Cancellation,
closing and the end of a child call do not free live owners. A refusal reports
the binding limit and required count for the affected bucket. Observing a Store
still returns only that Store's live owners. The shared counters are fixed
fields of the existing budget tree and require no extra allocation or worker.

Host integrations can call `ActivationRuntime::slot_usage(kind)` to compare
the Store's owner count and effective limit with the current and peak
reservations across the original activation tree. For each kind, one atomic
word records both current and peak reservations. A tentative reservation
that rolls back still contributes to the peak. The available count is the
smaller remaining quota. It falls to zero for new independent work when
the runtime closes, cancellation is observed or the deadline expires.
Sampling grants no slot or authority. The guest observation stays local to
its own Store.

The first admitted owner prepays the record capacity for the smaller of the
local and shared limits in each bucket. A child with a larger configuration
therefore pays only for reachable slots. The
arena initializes one record per live owner. Settlement removes that record
under the state lock. A surviving task keeps its generation, owner ID and
pending wake even if its record moves. The backing stays charged until retirement.

A signed guest parked its second task and settled the first. After it reused the
free slot and closed admission, it observed two live tasks and one parked task.
Waking the original token reduced the parked count to zero. Both surviving
tasks settled and the node reclaimed the Store, cell and broker reservations.

The four closed, resource-free runtime result shapes retain the accepted broker
call inside the actual Wasmtime return value until canonical lowering completes.
Completed scalar, token and observation results then release their original call,
result and output-window reservations before the next import. Callback return
alone cannot release that owner. The private lowering wrapper delegates the exact
pinned generated ABI, including both memory and flat lowering, and rejects an
upstream binding that requires guest allocation. Pending host futures and owned
stream/list/string resources retain their existing physical owners.

Park, wake and timer completion arbitrate against the original cancellation
state; a closed ledger cannot publish new readiness or revive a retired owner.
Plain elapsed waits commit their existing Timer owner against closure of the
original ledger and its ancestors, without creating another owner. A readiness
committed before closure may be delivered afterward; independent external
probes and deadline passage are not serialized by that commit. Runtime arenas,
timer-state backing and selected timer/poll
futures are preadmitted before allocation; callbacks keep their original
reservation while physically active. See [host-I/O backing](async-host-io.md#future-and-callback-backing).

Parking records readiness without running guest code. The returned weak wake
identifies the Store, owner and current wait. Multiple registrations while
already parked share one wait. Repeated notifications for that wait are
idempotent. Once the same owner parks again, delayed notifications from the
previous wait increment the stale-wake count and leave the new wait intact.
An exhausted wait counter refuses a new park before changing readiness.
The synchronous guest `wake` operation still targets the current owner by its
original token. A weak wake does not keep the
Store or budget alive. The maintained language scheduler must choose a runnable
sibling and supply compiler/runtime checkpoints; this bridge alone does not
establish standard-language sibling progress.

Closing rejects independent new work. A bounded continuation can register only
while its original accepted owner remains live, with the same authority and
deadline. Draining never infers harmlessness from daemon status, sleeping, an
empty queue or managed-idle-worker classification. Ordinary export completion
with any accepted owner still outstanding produces `runtime-lifecycle-unproven`.
An operator inspecting a failed logical retirement sees cleanup reason 27,
`runtime-owners-outstanding`. The bound is zero and the calculated requirement
is the number of original owners that still need to settle. Managed idle
workers occupy one Task slot each. In the native-stack profile the count
excludes physical stacks retained for later cleanup. An earlier guest trap
keeps its own terminal diagnostic.

For a retained activation, run `latent activation tree <activation-id>` with
the original tenant's credentials. In the JSON response, `diagnostic.outstandingOwners`
contains the counts for `tasks`, `executors`, `queuedWork`, `waits`, `timers`,
`results` and `native` at the instant retirement was refused. Their sum equals
`calculatedRequirement`. A history entry written by an older node can have only
the total. The SDK compatibility report displays each nonzero count from the
same activation and service. These counts describe the logical refusal before
physical cleanup, which has its own lifecycle.

Native memory remains charged until its actual owner drops, including after a
frozen terminal report. Trap cleanup follows the existing Store destruction and
quarantine ownership boundary.

### Native memory after a session closes

On nodes with tenant session limits, authenticated node inspection reports
four cumulative counters. `broker_memory_registered` counts unique budget
ledgers observed as the last closed session reference drops.
`broker_memory_released` advances when the last budget reference drops,
including reservations still held by a provider. The difference can include
other references such as a retained diagnostic owner. A zero difference does
not cover active sessions or resources outside the budget.

At release, `broker_native_reserved_peak_sum` and
`broker_native_confirmed_peak_sum` add the highest local reservation and
confirmation in bytes. A child contributes its own allocations once. The
parent's delegated envelope adds nothing. Phase 4 counts its prepaid
working set at reservation. These totals overlap other ledger measurements.
They cannot establish process RSS or a simultaneous peak across calls.

Use the difference between two quiescent observations on the same isolated
node. The SDK collector checks the number of releases against the calls
and rejects outstanding, reset or saturated counts. Older results omit
the group. Tenant status never requests these node totals.

### Identifying a full activation

On a running development workspace, use
`latent-dev dev status --workspace test-app --runtime` to sample tenant
usage while another terminal runs a test. It reads the most recent confirmed
deployment and checks its publication, component and route generation against
the node. A changed deployment, a stopped node or missing tenant accounting
returns an error. Ordinary `status` still shows the workspace lifecycle.

After a test, add `--wait-idle` to wait for one observation with no tenant
sessions, occupied slots, live children, delegated bytes, runtime owners,
outstanding ledgers or retained session memory. It samples at most 16 times, 250 ms apart,
with a 12-second management deadline. A busy tenant, missing idle memory
counters or changed deployment fails the check. The result includes the
observation count. It covers the whole tenant at that instant. It neither
blocks new admissions nor measures provider sockets after session retirement.

The tenant counter `outstanding_ledgers` appears as `outstandingLedgers` in
workspace status. It counts original activation budgets from session admission
through final release, including ordinary budget references and native owners
left after Store destruction. A retained budget may have zero native bytes.
The node preallocates one marker slot per configured session, shared by
ledgers with the same tenant digest. If late owners span more distinct tenants
than available slots, the count is unavailable until all untracked ledgers
drop. Admission continues under the existing limits. Older nodes can also
omit this count. In both cases `--wait-idle` refuses to certify idle.

The runtime view shows session occupancy, delegated memory and all seven
resource groups. `memory` is null when the ledger cannot be sampled. Counts
are decimal strings and optional fields on older nodes can be null. The
counts cover the tenant, including its other active deployments. The command
requests no node-wide counters and gives no authority to run a component.

Tenant inspection reports `_limit_sum` and `_full_roots` for all seven
runtime counters. For example, two roots with two task slots each can hold
three tasks between them. The tenant sees three tasks, a limit sum of four
and one full root. Only the other root has room to register another task.
A zero ceiling counts as full even before any refusal. A past refusal stays
visible after the last task settles, while the full count falls immediately.

Each root includes its descendants exactly once. A child may have a smaller
local ceiling. Session closure, cancellation and cell availability can also
prevent admission. Older nodes omit these fields and the operator shows
unknown values. The shared node view omits tenant ceilings.

## Timers

Relative waits use monotonic nanoseconds. Absolute wall waits sample wall and
monotonic time once at admission and convert the wall value into one monotonic
deadline. Later wall changes do not restart the wait. The effective wait is
bounded by the original root deadline and the broker's narrower call deadline.
Cancellation/revocation or root-deadline expiry wins over requested elapsed
success at the same boundary.

Timers are invocation-local single-shot or fixed-rate recurring registrations.
Zero periods fail. At most one `timer-next` waiter is admitted per timer; that
wait owns a separate bounded wait registration. A pending host wait keeps
one replaceable wake handle in the charged timer record. Stopping the timer
wakes that waiter after releasing the schedule lock. The waiter checks
cancellation and authority again before returning. A stop cannot produce
an elapsed tick or refund an outstanding wait. A recurring timer coalesces
missed periods into one readiness result in constant time and returns the number
coalesced. It creates no catch-up queue, host callback, sleeping worker or detached
task. Language ports serialize or otherwise bound callback execution using their
declared task/queue limits. `timer-stop` cancels readiness, while a physically
retained waiter keeps the timer and native memory charged until its actual drop.

Host Store access ends before the executor-neutral await. The host periodically
observes the original stop and provider-currentness state within a bounded 10 ms
wait interval; this interval neither extends a deadline nor retries an operation.

## Evidence and remaining qualification

Core conformance covers original-budget memory competition, failure rollback,
frozen report retention, bounded registration, close/continuation rules,
generation fencing, opaque-worker retirement rejection and recurring-timer storm
coalescing. The component/linker checks use authoritative WIT, reject missing
installation and wrong versions, and require canonical async types for waits.
Independent policy/schema/source/matrix checks preserve the frozen earlier
profiles and ensure runtime clock resources cannot grant network stream access.

The `local_service` signed component matrix also exercises the actual directory
catalog admission, policy and binding compiler, deployment controller, activation
manager, scheduler, broker and Wasmtime Store. Test signing keys bind the actual
component bytes and the checked-in component builder/runtime WIT source digest.
The other builder materials are fixture assertions; this is not an observed
production compiler build or a qualified language artifact.

Its runtime cases cover each owner ceiling, managed workers sharing the task
ceiling, closing and necessary continuations, stale owner tokens and fresh Store
generations, root-result retirement failure, trap cleanup, canonical timer
suspension with same-Store sibling work, timer stop, recurrence coalescing and
registration storms. Cancellation and policy revocation use a barrier that
observes a real pending timer, Store and broker call. A narrower policy wait
deadline remains a structured deadline result and allows the original root task
to settle. Root deadline and a tight CPU loop remain contained. Each case checks
physical Store/host/instance, broker and activation capacity reclamation before
fresh admission. Revoking a declared import also rejects a fresh activation even
when that path would not actually call the import.

The nested admission cases configure one slot for each of the seven runtime
limits and use two execution cells. While a parent holds the last slot, the
child must see resource exhaustion for that kind. Settling the parent owner
before calling the child must restore admission on the same node. A managed
idle worker competes with a task in both directions. A queued item, wait or
native owner must still allow the child to use a different resource.

Tenant inspection also reads the delegated budget without waiting for a
settlement lock. If the child accounting is busy, the operator receives an
unavailable result. A ledger with delegation disabled is counted separately.

The fixture compares the lazy path with a real registered owner, verifies that
native accounting raises the same original peak, and verifies failed native
reservation rollback. On the pinned Linux debug fixture the four-page lazy guest
reported 262144 bytes and runtime registration reported 263128 bytes. This 984
byte difference is fixture evidence, not a language memory or latency claim.
Growing linear memory to the entire original ceiling while native owners are
live produces resource exhaustion; cleanup preserves the original trap or
interruption instead of replacing it with cleanup cancellation.

Three additional normal-suite regressions exercise 40 completed cycles under
the original 16-call session ceiling, exact import counts, live pending-call
reservations, cancellation/drop, and malformed sync/async result destinations.
The [normal native required-cost controls](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/activation-runtime-required-cost-native-2026-10-02.json)
passed all ten runtime cases with the fixture enforcing the installed profile's
100-fuel minimum for every operation. This receipt identifies the integrated
`acb79889` source, all 7,402 input bodies, normal binaries and unchanged limits.
The prior signed Java executor failure and its closed `resource-exhausted`
receipt are retained; these host cases do not qualify the expanded Java profile.

The complete 27-case `local_service` matrix passed on pinned Linux Rust 1.97.1
and Wasmtime 48.0.3 at source `b5c376422d23a5fe9b0825ffc5449e3675a21a7c`.
Completed loops execute 123, 203 and 83 original imports. A pending wait keeps
exactly one call, one result and 128 output bytes charged. Explicit cancellation
permits fresh admission after cleanup; dropping the outer manager future still
quarantines its cell because it cannot publish a reusable cleanup proof. The
first native attempt and its incorrect fresh-cell expectation remain retained.
The corrected run log has SHA-256
`9e5c4c8cbdee7e15b8f3df22a9e5b1f67a9d64227012cf609971582a8113c93a`.
The prior signed Java executor failure and its closed `resource-exhausted`
receipt are also retained. This host matrix does not qualify the expanded Java
profile.

### Measuring short-lived work and physical retirement

The [native stack tests](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49036242786)
passed 12 ordinary and 16 combined cases. They cover reservation failure before
mapping, rollback, the retained stack cache and release after unmapping.
The signed root-result test also exercised an idle worker and a guest trap.

In the [single-cell Rust trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49040082597),
one parked call held the cell and two calls queued. Two further callers
received resource exhaustion. The parked call and both queued calls produced
three post-Store reuse decisions. The rejected calls produced none. The
surrounding isolated calls each produced one. No Store was quarantined.
Use [broker counters](../reference/standalone-providers.md) to compare
reservation peaks across a quiet interval. Only a single-root interval
identifies an individual peak. A queued group reports the sum across roots.

The [late timer test](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49101297774/job/151039816349)
retained a prepaid Tokio sleep while cancelling its signed caller. The node
destroyed the original Store and admitted a different tenant on the same cell.
Two budgets had registered and only one had released. Polling the old sleep
to completion left those counts unchanged. Dropping it released the second
budget. The other tenant remained parked until independently cancelled, and
a fresh call returned 42. The test deliberately holds the native sleep to
control the order of these observations.

The [standalone Go shutdown trial](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49049552649)
stopped a node during a pending SMTP read. The guest trapped. The node
reported zero live Stores, activations and connections at shutdown. A new
process restored provider epoch 2 and served a fresh call. The original read
remained uncertain in the audit journal. A clean process exit cannot settle a
remote operation or establish final kernel release.

These are focused observations for #736. The [six-language reports](../development/packaged-developer-qualification.md)
identify the profiles and inputs covered by each run. ADR-0060 remains proposed.

The [retained default HttpClient diagnostic](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/activation-runtime-call-cost-diagnostic-2026-10-02.json)
places an original-component trap in timer subscription after activation
registration authority was allowed. Source inspection found that the bridge
omitted the installed profile's required fuel charge. The matching minimum is
now enforced by the ten passing normal host cases. The original failed normal
and private attempts remain available alongside the historical trace.

The [signed .NET replay](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066612/job/150979223005)
passed 14 asynchronous, 15 synchronous and 15 pre-cancellation cases on the
normal node. The [HTTP report](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/sdk-pr-2409-c11b41d/http.json)
identifies each component and its observed outcomes. These results cover the
default HttpClient paths on that build. The [Java fiber integration](java-activation-fibers.md)
describes the Java thread and scheduling profile separately.

[Continuation eviction](continuation-eviction-research.md) is separate research.
These Store-local tokens, timers and language continuations do not provide a
durable representation for recreating an activation after Store destruction.
A durable workflow needs an
explicit checkpoint/wait transition, fresh host owners and an exclusive-resume
protocol; this bridge does not supply them.

## Runtime token settlement during stream I/O

The synchronous guest operations `park`, `wake` and `settle` retain their
original token across a temporary admission wait. The host applies the
operation once after authorization. A rejected or cancelled wait leaves the
token in its previous state. Binding and dispatch share the original deadline,
128-byte result reservation and 100-fuel charge.

The host prepares one bounded broker waiter before releasing its borrow of
guest state. It borrows that state again to apply the authorized transition.
Dropping the original session closes admission even if its waiter is still
pending. The synchronous WIT import blocks its calling Wasmtime fiber until
it returns. The canonical async timer imports release the Store while waiting
and allow a runnable sibling to progress.

A signed Java Socket programme previously trapped on `settle` during a fresh
connection. With bounded settlement admission, 12 new nodes completed 72
invocations of the same Java component. The peers accepted 36 connections.
Each node rejected the ungranted, alternate-port and revoked calls, retained
one audited timeout after the peer received its request, and shut down cleanly.

### Reading lifecycle counters after a call

With tenant session limits enabled, node usage samples the activation tree
when the last reference to the closed root session drops. The ledger keeps
a reference to the five node counters so later events, including the final
post-Store retirement check, still count once. It retains no session. The five
`closed_runtime_*_roots` counters for `draining`, `cancelling`, `stale_wake`,
`retire_blocked` and `retired` count roots that observed each event. Repeated
events and delegated work count once per root. A blocked retirement followed
by successful settlement increments both counters. The stale wake counter
covers rejected tokens on a live runtime. A weak wake after destruction has
no ledger to update. An unused runtime can leave all five counters unchanged.

These process-local counts retain no tenant or task identifiers. Compare
before and after values on an isolated node to attribute a change to one
call. Use the separate Store cleanup reports for actual reuse decisions.

The disposable developer test profile sets the per-tenant session ceiling
to the existing 128 node slots when a project explicitly requests the
activation runtime fixture. This enables root observations without changing
the number of cells, the tenant's available slots or its grants.

The dependency watcher takes two authenticated broker samples around a
single repeat of the first successful scenario on each signed deployment.
The first post-deployment run can include multiple scenarios. Its process
and guest measurements remain separate from this one-call interval.
`tools/sdk_dependency_qualification.py` projects the interval as
`warmOwnership` with peak reservations, observed lifecycle events, guarded
stack mappings and Store reuse. Missing historical counters stay absent.
