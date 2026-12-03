# Standard Go timers under managed-v5 ownership

This source-specific campaign advances the ordinary timer, GC and original-owner
requirements of #742 and the timer/drain boundaries of #736. The unchanged
`timers-conformance/main.go` runs through the maintained compiler's existing
`go-component-activation-v5` profile. It uses the original 16 Task slots (eight
managed reservations), four Wait slots and two Timer slots; request CPU, memory,
deadline, peer and cell policies are unchanged. No application yield/executor,
new runtime profile, quota increase or early ownership refund is introduced.

The earlier activation-v3 timer campaign remains intact. Its full result,
elapsed-time, telemetry and physical-idle oracle is also applied to v5, where
managed GC workers and application timers must coexist. The fixture selection
is closed over the existing source/profile pairs: a v5 timer capture must use
the actual timer source, not the separate managed-idle source. Compilation now
retains its 17 fresh native Go reference modes, excluding mode 4 whose accepted
AfterFunc must drain past the component's root result rather than process exit.

The exact signed target requires 43 ordered outcomes: 18 ordinary timer modes
twice, Timer-capacity refusal and fresh success, callback panic and fresh
success, original-root cancellation, its original 100 ms deadline, and final
fresh success. Those modes preserve Stop/Reset/rearm, zero-delay and overlapping
callbacks, monotonic/context deadlines, GC and Pinner checks. The accepted
AfterFunc case must still take at least 20 ms and every invocation must reach
physical idle. Each 18-case batch consumes and reconciles its own telemetry
within the unchanged 32-entry observation bound.

```bash
python3 tools/qualify_go_activation.py --runtime-profile go-component-activation-v5 \
  --fixture timers --output /tmp/go-managed-timers
python3 tools/qualify_go_synchronization.py --campaign managed-timers \
  --source-commit "$(git rev-parse HEAD)" --fixture /tmp/go-managed-timers \
  --output /tmp/go-managed-timers-result
```

The dedicated `Actual Go synchronization reference` workflow selects this one
campaign on its feature branch or explicit `managed-timers` input. The normal
Go workflow also requires it, retaining the original v3 and every other gate.
The bounded runner authenticates unchanged Go/component/compiler/source inputs
before and after; it rejects a wrapper-only success, wrong/ignored target,
missing/reordered observations, changed outcomes and unknown/private fields.
Compiler and signed failure stdout/stderr remain bounded and retained.

Local controls verify source selection and strict evidence parsing; they do
not themselves qualify a guest. An additional host-only Go control executes
the actual collected-timer sweep and idle drain with a deliberately parked weak
conversion. It checks stop and reset of the old timer, slot reuse and growth,
and repeated scanning when a completed fence permits an earlier slot to be
reused. The drain traps after 8,193 passes if the inventory cannot settle; its
work remains charged to the original activation budget. The control simulates
the GC scheduling boundary and host retirement; it is not a signed guest, a
real GC pause, or physical-limit qualification. The actual
[37cf run 39369515637](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39369515637),
job 118453969321, passed all 43 signed outcomes and all 17 fresh native modes.
Libtest reports one passed, zero failed/ignored and 50 filtered cases (11.72 s).
Artifact 12241945138 and the [lossless receipt](../testing/evidence/go-managed-timers-signed-2026-10-20.json)
bind all 104 unchanged selected Git sources and compiler/component identities
before/after. Every native mode returned 42 with empty stderr. All 36 positive
component consumptions are retained; the two accepted AfterFunc controls took
30,412 and 31,583 microseconds, preserving the original 20 ms minimum.

The later additive queue/timer test-runner/YAML/catalogue composition retains
the exact timer and queue oracle bodies and all existing commands. The full
production native source, Go SDK/compiler and compiler material inputs remain
unchanged. Its strict catalogue has 52 cases; the historical actual run keeps
its original 50 filtered count and tested revision. No repeat guest execution
is claimed for the later test/documentation composition. Even a pass does not complete arbitrary timer
races, aggregate cost/fairness, node stop or low-level kernel/TLS qualification.
Both issues remain open and historical v3 evidence is not relabeled as v5.

## Garbage collection during an outstanding timer wait

The separate timer-overlap owner retains the original Reset/Reset and
Reset/Stop cells and adds one forced-collection version of each. In those cells,
the second worker first stops its marker timer; the host witness accepts that
marker only after the first worker has parked while the original provider wait
is pending. The worker calls `runtime.GC`, checks that `NumGC` changed, then
starts and stops a ticker with a distinctive period. After that Stop returns,
the worker signals the root and parks on a release channel. The root creates a
second distinctive ticker before it releases the worker. The host tracks park
and wake transitions and accepts the root marker only while the second worker
is already parked. It ignores earlier parks, including a possible GC-marker
fence, and accepts a later park only after that observed handshake. The host
retains the original provider wait until then and requires physical wait
retirement. A passing signed cell establishes a collection between those
observed events.
The native reference cells only compare ordinary Go return behavior; the
host witness establishes the guest ordering. A fresh activation follows the
four selected cells. Task16, Wait4, Timer2 and the activation budgets stay
unchanged. The existing 43-case timer campaign remains a separate owner.

This source specifies the new qualification; it is not a signed result by
itself. It does not prove every possible GC/timer interleaving, actual process
RSS, trap quarantine, or the entire #742 timer and physical-cost requirements.

Timer installation allocates replacement inventory separately from its
non-suspending publication step, which rechecks the current slots after any GC
pause. A host-only control forces allocation to pause while other admitted
timers install, grow the inventory or release a slot. It checks that all live
tokens retain distinct slots and callback counts. A separate million-attempt
host GC stress did not reproduce the original lost-slot interleaving. Neither
control is a signed-guest or actual-GC-park result for the revised source.

Timer readiness publishes its wait record before starting `timer-next` and
rechecks the selected timer after allocation. A stopped or superseded timer
therefore cannot create an untracked host subtask. All fence callers observe
one durable completion channel, which is closed only after an actual pending
subtask is dropped or the unstarted wait is abandoned. Host-only controls
exercise the allocation and completion interleavings using simulated host
readiness; they do not themselves establish signed guest execution.

Public Stop/Reset now serialize while the original provider wait retires. The
[normal Go workflow](../../.github/workflows/go-guest.yml) has a separate
instrumented overlap owner: it requires the original provider to have polled
pending, two distinct parked worker tasks, complete generation-tagged witnesses,
physical next-wait destruction and a fresh activation. It retains Task16, Wait4,
Timer2 and the original activation limits; the historical 43-case campaign is
still a separate required result.

The [original overlap review](https://github.com/KirilsTurkins/latent-service-fabric/pull/1791)
records a local signed Linux run at former head `c702a17297befd8abe1ae79555253b7ef627b368`:
Reset/Reset, Reset/Stop and a fresh activation completed with Store/instance,
provider-wait and quota retirement. It also retains the failing old-emitter
negative. That result predates the PR's CI fixes and merge; it is not an
exact-head qualification of current Development, a full race matrix or an RSS
bound. Instrumented observer backing and the actual future storage remain
separately charged to the original activation.

## Root stop during overlapping timer operations

The signed overlap owner also exercises a root cancellation while two Reset
calls overlap, and the original root deadline while Reset and Stop overlap. The
development witness retains the original timer-next owner until the real root
stop and requires both callers to be parked before that stop is observed. A
separate fixed record is emitted only after the original TimerWait physically
drops. Each case requires the expected cancellation or deadline outcome and idle
Store, provider and quota observations; a fresh activation follows. The
original Task16, Wait4 and Timer2 limits remain.

On November 24 the v7 overlap programme completed seven signed Go 1.27.4
invocations on Linux. Reset/Reset and Reset/Stop completed both directly and
after a garbage collection. Two more invocations stopped the root while both
goroutines were parked. They reported cancellation and deadline expiry
respectively. The original provider wait dropped in all six overlap cases.
A fresh activation then succeeded. Each invocation finished with zero live
Stores and instances, provider waits, fuel, memory and admission reservations.
The instrumented programme measures these interleavings and their activation
counters. Kernel retirement and aggregate Go resource costs remain open.
[Component, per-case results and provider witnesses](../testing/evidence/go-v7-timer-overlap-2026-11-24.json)

The v5 and v7 profiles also ran both cases where `Stop` reached the pending
timer first. In Stop/Reset, `Stop` returned true, `Reset` returned false and
the timer was active again. In Stop/Stop, the calls returned true and false
and the timer stayed stopped. Both goroutines parked on the original wait.
The signed programme verified its physical release in all eight overlap cases
per profile. Each profile completed nine invocations including a fresh final
call. The observed Stores, instances, provider waits and reservations returned
to zero after each call.
[v5 and v7 components, earlier failed checks and per-call observations](../testing/evidence/go-stop-first-timer-races-2026-11-24.json)

## Go 1.27.4 and the v7 profile

The managed v7 programme completed 43 signed invocations with its original
limit of two timers and four waits. Five further invocations exercised
a five-nanosecond timer at monotonic zero, coalesced ticker periods, wall-clock
jumps and root cancellation before a sleep elapsed. Those clock cases used a
controlled provider. A separate six-call programme used the instrumented guest
to observe stop and reset after the original host wait returned. All three
components were compiled from the same source revision.
[Components, limits and signed outcomes](../testing/evidence/go-v7-managed-timers-current-2026-11-24.json)

## Root deadline during an ordinary sleep

The scheduler and activation runtime use the same monotonic clock that
admitted the original request. That includes waiting for a cell, starting
execution and reserving a runtime owner. The signed Go 1.27.4 component called
`time.Sleep(time.Second)` on its ordinary v7 runtime. With a 500 ms root
deadline and with a deadline exactly at 1,000 ms, the host observed the
original provider wait pending before advancing the clock. Both invocations
ended with `DeadlineExceeded`. Each released its Store, instance, wait, fuel
and memory reservations. After the clock passed the requested wake time,
a fresh invocation on the same backend returned 42.

The development test controls the clock and observes the original timer wait.
Its four signed invocations cover these two deadline boundaries and their
fresh calls. The earlier timer and overlap programmes retain their own scopes.
[Component, provider observations and regression results](../testing/evidence/go-root-deadline-sleep-2026-12-02.json)
