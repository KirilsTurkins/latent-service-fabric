# Ordinary managed tasks without HTTP authority

A library polling an empty `SemaphoreSlim.CurrentCount` can run a queued producer
during its CPU loop. The managed TCP profile checks for ready work after 64 empty
reads. The original volatile load supplies each result. A zero-time `Wait` uses
the original CoreLib permit acquisition with its caller's cancellation token,
including the integer and `TimeSpan.Zero` overloads. The SDK workload packs a
standalone NuGet library and runs its single and nested producers with the same
source on stock .NET and through the signed node job.
[Polling library](../../tools/fixtures/dotnet-managed-socket/polling/WorkSignals.cs)

In the managed TCP profile, each queued worker gets its own original
`ThreadLocal<T>` values and finalization state. The storage is allocated on
first use and follows the worker through CLR cleanup. Running a captured
`ExecutionContext` inside another worker preserves that worker's thread-local
values. Inline tasks keep the current worker's storage. Stock .NET and the
signed NativeAOT component exercised nested workers, collection, tracked
values, retry after a value factory threw, and disposal.
[Signed ThreadLocal results](../testing/evidence/dotnet-logical-threadlocal-2026-12-08.json)

In the managed TCP profile, a public `SpinWait.SpinUntil` can hand execution
to a queued sibling after the caller's predicate returns false. The sibling
runs with its captured execution context and can wait for work it queues
itself. The caller retains its context and live objects across collection.
Stock .NET and the signed component agreed on zero timeout, finite expiry
and propagation of the original predicate exception. The signed workloads
used an open TCP connection throughout each wait and released every stream
owner afterward. [Signed SpinUntil results](../testing/evidence/dotnet-spin-until-2026-12-08.json)

The managed TCP fixture also queues a flush with `Task.Run` and returns
without awaiting its task. The task inherits the original `AsyncLocal` value
even after the submitting code clears it. One case delays before flushing.
In both cases the peer holds the task at a read, then gives it permission to
write and acknowledges its last byte. Each signed invocation used one
connection. Both ended with zero stream owners and zero quarantined connections.
[The 38-call managed programme](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48968624207)
also runs the stock client with an explicit wait for comparison.

An ordinary `System.Threading.PeriodicTimer` can start disabled, accept a new
period, and deliver its next tick to a pending caller. Cancelling one wait
returns its original cancellation token. The next wait can still receive a
tick. Only one consumer can wait at a time. Disposing from a queued sibling
completes the pending wait with `false`, and later waits also return `false`.

These three cases ran from identical C# library source on the stock .NET
10.0.100 SDK and the signed NativeAOT component. The combined workload
executed 69 node calls, including 37 managed cases. Each released its observed
cell, queue and reserved quota. [Signed PeriodicTimer observations](../testing/evidence/dotnet-periodic-timer-2026-12-05.json)

With `dotnet-managed-tcp-v1`, a periodic waiter can share an open `NetworkStream` with its caller. A cancelled wait reports its original token and the same timer can deliver another tick after rearming. Several elapsed periods leave one tick available. Disposing the timer completes its pending wait with `false`. Each signed invocation sent its acknowledgements on the original connection and released its stream owner. [Stock and signed socket results](../testing/evidence/dotnet-periodic-socket-waits-2026-12-06.json)

An ordinary `Task.WaitAsync` can set a shorter deadline on a task or cancel an individual waiter. In the managed TCP profile, a second waiter and the original task both received the real peer reply after the first waiter timed out or reported its cancellation token. Each call used one connection, and a separately signed tenant ran on the same cell after each outcome. [Stock and signed Task.WaitAsync results](../testing/evidence/dotnet-task-wait-socket-replies-2026-12-07.json)

In the managed TCP profile, `CancellationTokenSource.CancelAsync` marks its token cancelled while a registered callback is still pending. A second cancellation completes without repeating the callbacks. The signed library observed registration-time `ExecutionContext` for `Register`, uncaptured state for `UnsafeRegister`, immediate execution of a late registration, and the original exceptions when two callbacks failed. Cancelling one parent of a linked token left the other parent usable. Stock .NET and two signed installations agreed on callback order and the three bytes exchanged in each direction on the original connection. A second tenant ran on the same cell after every case. The callbacks used `Task.WaitAsync` for their bounded rendezvous. The earlier timed `ManualResetEventSlim.Wait(TimeSpan)` run returned a platform operation error. [Stock, signed and earlier timed-event results](../testing/evidence/dotnet-async-cancellation-socket-2026-12-07.json)

The managed profile now passes a finite timeout or a cancellable infinite wait
through the original activation-owned timer and wait frame. An inner waiter can
time out on the same event that later wakes the outer caller. Cancellation
throws with the caller's original token. The stock and signed workload for this
profile checks each outcome before a second wait receives a signal from a peer
on the same connection. [Compiler and CLR reference results](../testing/evidence/dotnet-finite-event-waits-reference-2026-12-07.json)

Ordinary `Monitor.Wait` on the selected NativeAOT profile releases all recursive
acquisitions while it waits. A queued task can take the same lock and call
`Pulse` or `PulseAll`. The waiting caller reacquires its original lock depth
before returning. Each pending waiter has its own signal in CoreLib's condition
queue. A pulse with no waiting caller expires, and a finite timeout returns
`false` after reacquisition.

On December 4 the captured NuGet application passed 34 managed Task cases in
66 signed node calls. Four cases covered a single pulse, a 25 ms timeout with a
runnable sibling, two waiters receiving `PulseAll`, and lock ownership and
argument validation. Each managed case released its observed cells, queue and
reserved quota. The earlier component returned a declared error from the
single-pulse case. The [signed results and CoreLib identities](../testing/evidence/dotnet-monitor-condition-2026-12-04.json)
include both components and the measured cost of each monitor call.

The selected NativeAOT profile supports synchronous `Task.WaitAny` over
ordinary managed tasks. A pending sibling can finish or fault, a requested
timeout returns `-1`, and cancelling a pending wait propagates the caller's
original token. CoreLib detaches the existing shared completion action from
the losing tasks when the wait throws. A later collection can reclaim a losing
task while another candidate stays live and incomplete.

On December 3 the signed ordinary NuGet client passed 30 managed Task cases
across 62 node invocations. Each managed case released its observed cells,
queue and reserved quota. Before the cleanup change, the cancellation case
failed on the signed component and the stock CLR retained a weakly referenced
losing task. The [before-and-after results and method identities](../testing/evidence/dotnet-wait-any-signed-2026-12-03.json)
include the original stock and signed observations, all three new signed
outcomes and their measured costs.

The signed December 2 build completed 59 node invocations, including 27 managed
Task cases. An ordinary NuGet library observed an attached child's original
exception through its parent and returned successfully. With the same child
left unobserved, root drain produced a public guest trap. The next invocation
returned successfully. Every managed Task case ended with zero active or
quarantined cells, queued activations and reserved quota. The CoreLib port
uses the installed fault holder and retains each Task while any of its three
framework scheduling paths can still append a fault. The
[case results and CoreLib identities](../testing/evidence/dotnet-attached-task-faults-2026-12-02.json)
include both successful calls, the trap and their measured costs.

The November 23 signed Linux rerun on development `fc82effe057c99e278646010a3b7f1e0a1cfef80`
completed 54 node invocations. Its 22 managed-task cases cover the default
scheduler and ThreadPool, timers and cancellation, a pending manual-reset
event with a runnable sibling, and captured and suppressed execution contexts.
Each case retired all active cells, queued work and reserved quota. The
[case results and per-invocation costs](../testing/evidence/dotnet-ordinary-tasks-current-2026-11-23.json)
identify the original dependency, compiler profile and component.

The root-return programme passed all 15 signed outcomes across two tenants on
`dabc1b07103d87c4f513b01f55124504058915bb`. The node observed root closure and
pending waits while work remained. Handled errors and cancellation finished,
opaque work and an unhandled fault produced the expected public failures, and
fresh calls succeeded for each tenant. The original managed causes of those
two failures remain unknown. The same receipt records all 11 application
outcomes, four individually missing grants and the original owner ceilings.

To run the separate root-return programme on Linux, use a clean checkout and
the .NET tools installed from its runtime sources. The local runner builds
five default native products and a fresh NativeAOT component under the same
22-minute deadline as the hosted qualification. Its receipt identifies the
local origin.

```sh
python3.13 tools/qualify_dotnet_task_runtime.py --root-return-current --local \
  --source-commit "$(git rev-parse HEAD)" --tools "$dotnet_tools" --output "$new_output"
```

The selected NativeAOT/WASI profile joins ordinary incomplete managed tasks
through the original CoreLib ThreadPoolWorkQueue dispatcher and WASI event loop.
It requires an authenticated canonical async export, declared monotonic CLOCK
and ACTIVATION interfaces, and separately installed operator grants. The
fixture also explicitly declares RANDOM for the original CoreLib thread-pool
selector seed and installs the existing bounded bytes-only entropy policy. No
production grant is automatic. The timer fixture also declares WALL because the
pinned BCL TimerQueue static initializer records DateTime.UtcNow alongside the
monotonic tick count. Its separate wall policy reads only now-unix-millis; actual
timer waiting still uses the activation/monotonic clock. An HTTP
declaration is unnecessary for task and timer progress. The compiler selects the
existing activation adapter; it adds no network import, provider or grant.

The current compiler source also selects the aggregate Task.WaitAll derivation
inside that same managed finite path, with the authenticated async export and
all four declarations still required. Its strict receipt binds 95 helpers, the
nine original WaitAll preimages/remainders plus the guarded timer Pump and sixteen
derived bodies (the fifteen existing identities remain exact); the final
closed-filesystem/ILC reference chain retains that exact intermediate. There is
no new application flag or automatic grant. All fourteen outcomes passed the fresh
normal NativeAOT and signed-node
[run40188795279](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40188795279/job/121155140690)
at source18576f471ef817943b385d3ad5ab12d4dd6f89bb. The
[source-bound receipt](../testing/evidence/dotnet-waitall-signed-2026-10-25.json)
binds the actual component, intermediate/final CoreLib chain, 108 Git inputs and
all fourteen ordered results. Outside this selected finite path, the original unsupported
WaitAll contexts remain unsupported. The October run covered the described
WaitAll paths. The December results above cover WaitAny on this managed profile.

The first normal NativeAOT programme at sourcee36c6708f9d5f54bbaa688494b1cf764e420da0b
compiled, packaged and admitted the component and passed its first eight strict
cases. [Run40184556525](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40184556525)
then failed the nested single-wait timer case with public GuestTrap/unreachable;
five later outcomes were not completed. Its private exception was unavailable,
and that programme remains failed. Source inspection found the pinned timer pump
reuses one static list across a live callback enumeration and nested pumping.
The selected v2 derivation now detaches only a positive batch to a fresh original
typed list before its original enumerator. Original callbacks, Clear/finally and
FailFast remain intact. This adds managed allocation under the unchanged guest
heap budget; it is not allocation-free or a cost qualification. The v2 fixture
used by host controls is explicitly controlled data, not an observed v2 DLL or
signed result. The later source18576 programme uses the actual v2 assembly and
passes two-task ordering, original Polly8.6.3/Polly.Core8.6.3 errors, task/token
cancellation, one finite deadline, zero query and nested single/aggregate waits.
Its two root-stop negatives have original native pending witnesses, physical
retirement and fresh recovery. Audit observation loss remains explicit; audit
alone is not the pending barrier. The node and peer are reaped clean and all 23
named final shutdown counts are zero. This covers the frozen ordinary calls,
not every public WaitAll overload or arbitrary published-library behavior.

The private `dotnet-stackful-task-wait-v1` derivation preserves the exact original
CoreLib preimage, dispatch, ExecutionContext entry/restore and TaskAwaiter error
paths. It limits nested joins to 32. With all four explicit task/timer declarations,
[finite and cancellable Task.Wait](../testing/dotnet-finite-task-waits.md) now uses
the original Task.WhenAny/Task.Delay through that pump, preserving exact token,
validation, fault and timeout behavior. Its separate eighteen-outcome signed
programme includes pending root cancellation/deadline and fresh recovery; it
does not relabel the historical twelve/sixteen-case receipts below. Unselected
infinite-only output is unchanged. The derived assembly must be the sole
CoreLib reference in both the compiler list and the actual NativeAOT response
file. Application assemblies and the shared package cache are unchanged.

`tools/qualify_dotnet_task_runtime.py` captures an outside local NuGet library
through normal add, resolve and exact candidate review. Its library calls
ordinary Task.Run, WhenAll, QueueUserWorkItem, TaskScheduler.Default,
ExecutionContext/AsyncLocal, Task.Delay, CancelAfter, nested joins and reentrant
monitor entry. Pending cases use a real incomplete TaskCompletionSource gate;
the programme rejects a task represented as already completed. It installs no
SynchronizationContext, scheduler, executor, HTTP handler or task implementation.
The original source and local feed are removed before offline NativeAOT build.

The normal programme also selects the existing `cancel-pending` witness: a
`Task.Run` delegate first enters and awaits an incomplete token-bound delay,
then cancellation must retain the original token and canceled Task state. Its
case bytes are the same as the separately observed signed case in
[run 41938149935](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/41938149935),
whose overall two-case monitor/cancellation job failed on `Monitor.Wait`. That
historical observation used the separately authenticated 678b native products;
normal qualification of the current source must run independently. The
separate monitor witness and its failing assertion remain unchanged.

The normal programme keeps all 27 original node cases and adds distinct
activation/entropy setup refusals, four isolated single-missing-grant refusals
and 17 managed task cases. Every successful case
requires the actual expected return value, known and reaped invocation, original
fuel/memory limits, zero outbound/log/effect consumption, provider-idle counters
and physical retirement observations. Original shutdown and cleanup assertions
remain mandatory. Provider limits are eight tasks, two executors, eight queued
records, sixteen waits, eight timers, eight results and eight native owners.
These are existing bounded provider settings, not measured CLR heap costs.

All 12 managed cases passed the actual fresh NativeAOT and signed-node
[run39348130572](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39348130572/job/118385603833).
The [source-bound receipt](../testing/evidence/dotnet-ordinary-tasks-signed-2026-10-20.json)
records the captured package, sole derived CoreLib binding, component identity,
44 known/reaped invocations, four isolated grant refusals, 18 provider-idle
observations, 36 physical samples and clean node/peer shutdown. The original
historical helper binaries and companion builds remain explicitly identified;
this fresh application execution does not claim a rebuilt current native host.
The integration preserves all exercised compiler/runtime inputs. Its shared
runner differs only by the separately qualified, default-off TypeScript clock
programme; whole-module AST projection confirms unchanged task execution.

All 12 cases also passed a separate reference CLR control using SDK 10.0.303.
The focused selection, authority and observation controls remain distinct from
actual guest execution. Two actual failures are retained: the first Task.Run
exposed the original ThreadPoolWorkQueue selector's RANDOM dependency; after
that explicit grant, six initial cases passed before the first timer exposed
TimerQueue's WALL dependency. The final passing run includes both declarations
and independently refuses each of the four missing grants before guest entry.

Four additional ordinary timer lifecycle cases now cover periodic callback
ExecutionContext with stable post-disposal counts, disabled/change/reset behavior,
disposal before a due time with rejected reset, and a callback that observes its
own DisposeAsync as genuinely incomplete until the callback returns. Their four
reference CLR controls pass with SDK10.0.303. The pinned BCL Timer.Change returns
false after cancellation; the fixture preserves that behavior. No callback,
scheduler or Timer implementation is replaced.

All sixteen cases passed the fresh signed NativeAOT
[run39352737634](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39352737634/job/118400465348).
The [expanded source-bound receipt](../testing/evidence/dotnet-timer-lifecycle-signed-2026-10-20.json)
records exactly48 known/reaped invocations within the original48-call ceiling,
22 provider-idle observations,40 complete physical process-tree samples, all
four isolated missing-grant denials and clean node/peer shutdown. All eight
exercised helper/compiler source files and the full runtime-input digest match
the integrated source. The identified historical native binaries are reused;
this does not claim a rebuilt current host. Complete simultaneous reset/dispose
races, shutdown/tenant fencing and managed CPU scheduling remain separate.

A synchronous managed activation keeps the root registration and uses the CLR's
shared empty arrays for scheduler storage. The first task, queued item, required
continuation or timer allocates 32 owner slots, 64 queue slots, 32 continuation
slots and 32 timer slots under the existing native reservation. The runtime
publishes the four arrays together. If allocation fails, the activation can
retry without exposing an incomplete table. The managed socket profile passed
29 signed calls, including timer rearming, cancellation, semaphore handoff,
MailKit delivery and fresh invocation after refusal.
[Managed storage and signed workloads](../testing/evidence/dotnet-managed-lazy-work-tables-2026-12-08.json)

An ordinary `Task.Run` can retain a managed array while a TCP peer holds its
reply. On two signed NativeAOT installations, the 256 KiB array survived a
collection while the task was waiting. After the same task finished, its
checksum was 2080 and a weak reference confirmed collection. The test records
managed live bytes, cumulative allocations and collection counts before,
during and after the wait, alongside the node's whole-invocation memory peak.
With the call budget set to 2 MiB under the 128 MiB deployment limit, the
node returned `resource-exhausted` before peer contact. A separately signed
tenant then completed on the same one-cell node.
[Stock and signed managed-heap observations](../testing/evidence/dotnet-managed-task-heap-2026-12-07.json)

The managed socket qualification exercises two pending `SemaphoreSlim.WaitAsync` callers on one instance. A sibling releases two permits when the peer signals, or releases one after the other caller times out or receives cancellation. The workloads check the original cancellation token, the suspended caller’s execution context, immediate acquisition and the maximum count after a rejected release. Each uses one TCP connection. The stock and signed workload entry points use the same C# file. [Semaphore workload](../../tools/fixtures/dotnet-managed-socket/SemaphoreExchange.cs)

## Changing a timer while its callback is running

An outside NuGet library scheduled a worker from a live timer callback. The
worker used the default task scheduler and called `Change` before or after
starting `DisposeAsync`. Before disposal, `Change` returned true. After
disposal started, it returned false. In both orders the disposal task remained
pending while the callback was active, then completed after exactly one callback.
The standard .NET 10.0.100 reference and the signed NativeAOT component returned
the same results.

The Linux node completed 56 invocations, including all 24 task cases and four
individual missing-grant refusals. Each task finished with zero active, queued
or quarantined execution cells and zero reserved CPU or memory. The node shut
down cleanly. The guest came from `6e32468c7167`. The node and four companion
components came from the verified five-template build at `fc82effe057c`.
[Component identities, reference output and measured costs](../testing/evidence/dotnet-pending-timer-disposal-2026-11-24.json)

## Qualification-private WaitAll reference

At the reference's qualified source732c, the ordinary driver still selected its
existing finite single-task implementation. That reference milestone did not
promote `Task.WaitAll` into the normal path. The
private `--aggregate-task-wait` tool variant retains the original nine public/core
method remainders, countdown, completion actions and detach-finally, with one
bounded aggregate-ready target and the existing depth32/context restoration.
It adds no application scheduler, replacement completion task, authority or grant.

All23 CLR reference controls passed the actual
[run40180463429](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40180463429/job/121130229483)
at source732c53e98570ad59428af546fb095f81d518e2fb. The
[bounded receipt](../testing/evidence/dotnet-waitall-reference-2026-10-25.json)
binds the authenticated128-member artifact,46 Git inputs,60 zero-exit commands,
120 raw channels, three byte-identical old-mode DLL/receipt comparisons, the
95-helper derivation and all23 exact outcomes. Actual SDK is10.0.100 and CLR is
10.0.13; controller execution took69.298450009s within600s. Both target and context
restoration, original exception/token identity, two-task completion ordering,
one finite interval, no added infinite-wait clock reads and cleanup refusals are
checked. The earlier four failed runs retain their original failed status.

This is an explicit host reference: real CLR tasks/MRES/token/ExecutionContext and
the host's private countdown counterpart run with controlled dispatch/clock ports.
Three exact real ThrowHelpers translate four source enum constants by name to the
actual CLR enum, rethrowing the original exception object. One pinned nonvirtual
instance-call opcode is projected to a static DynamicMethod call only after
proving its fresh nonnull countdown receiver; source/projected hashes and unchanged
branch/local/EH scope are recorded. The production candidate IL stays unchanged.
This does not execute pinned WASI polling/accounting or qualify native exception,
physical-retirement, default NativeAOT, signed-component or whole-cost behavior.
The later normal NativeAOT programme above is separate evidence; it does not
relabel this historical CLR reference or its v1 candidate.

[#746](https://github.com/KirilsTurkins/latent-service-fabric/issues/746) remains
open. This finite queue/join programme does not establish compiler-safe CPU
preemption without yields, general Thread behavior, complete periodic/reset/disposal races, accepted background
work after root return, cross-tenant late-wake fences, or complete queue/GC/stack
admission and exhaustion costs. Standard sockets/DNS/TLS retain their separate
authority and qualification gates. No full CLR, multicore or transactional
runtime claim is made.
