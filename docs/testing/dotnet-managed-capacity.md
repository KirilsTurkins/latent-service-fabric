# Managed owner capacity qualification

The selected managed accepted-work port retains the original pinned CoreLib Task, ThreadPool and Timer algorithms. Its v2 receipt additionally binds five original timer methods: `TimerQueue.UpdateTimer`, `DeleteTimer`, `FireNextTimers`, `TimerQueueTimer.Fire` and `CallCallback`. Admission of each armed TimerQueueTimer happens before original list mutation. Changing an already-owned timer reuses its owner. One-shot deletion does not refund an accepted callback: original scheduled/running fields, accepted and queued callbacks, and required async descendants must all retire first. Original callback exceptions and captured ExecutionContext values remain authoritative.

The extra fixed 32-entry timer table and TimerOwner/Record objects are managed heap metadata under the original guest linear-memory budget. The existing one-Native-owner registry lease spans their lifetime; it is an owner-count escrow, not a claim of prepaid bytes. Every live timer also reserves its own Timer-kind token in the original native ledger, with the existing per-token charges. The coalesced platform clock registration remains separate. No owner ceiling, execution budget, WIT interface, host implementation or product default increases.

During an unobserved fault-to-result transition, each existing Record can retain the original Task token and the newly reserved Result token until Task settlement is confirmed. The additional pair of 64-bit values is 16 bytes of field payload per Record before runtime layout or alignment. It remains managed-heap metadata under the original guest linear-memory budget, not prepaid bytes or another native owner. The existing record and timer-table ceilings do not increase. Each bounded queued-work record carries one byte of state for an unfinished enqueue and uncertain settlement or insertion; its allocation, including runtime alignment, remains under the same original linear-memory budget. The selected compiler marks the point immediately before each original insertion call. A fault before any such call can settle that call's exact queue token and, for a Timer, remove its failed callback admission. Task owners remain charged because pre-insertion logging can invoke user code. A fault during or after an insertion call conservatively fences matching queue records.

Task and queue metadata are placed in their existing bounded tables before the corresponding host reservation. A typed host refusal can remove the provisional entry when its associated state is verified; a failed owner rollback remains fenced. A thrown or malformed reservation retains the provisional entry and prevents a successful drain because an owner may have been registered without a usable returned token. An in-flight admission counter fences join and finalization before either queue or Task metadata allocation; its single static integer is charged to the existing guest linear-memory budget. The original root Task admission validates the same refusal and token shape; a failed installation remains non-retryable. Result, Timer and startup Native reservations have separate unresolved ambiguous-outcome paths and are not covered by this fence. Provisional metadata introduces no new owner limit.

`python3 -B tools/dotnet_managed_work_controls.py --dotnet "$(command -v dotnet)" --timers --output "$RUNNER_TEMP/managed-timer-state-controls"` runs timer controls against the actual production registry source with explicit test ledger/producer ports. They cover admission rollback, repeated/failed Change, deletion before dispatch, multiple queued callbacks, cancellation, required Task lifetime, Closing descendants, throwing callbacks, finite metadata and uncertain settlement. They are CLR source controls, not signed guest or original-producer execution proof. The separate registry controls remain mandatory in the owning lane. A bounded actual Cecil rewrite of the pinned original CoreLib checks every original method and field after serialization; the historical v1 receipt remains unchanged.

The explicit default-false `owner_capacity` workflow selector compiles one ordinary managed component and reuses the authenticated historical `6fd19eab2c224fc31481d03de5008de4d3e4429e` five native products. Its 17 signed invocations cover Task and queue refusals, each individual timer birth/return, original periodic/dispose behavior, a real async timer descendant and finally under Closing, a separately labeled public Native-ledger refusal, production table installation with zero Native capacity, and fresh activations. Task/timer ceilings stay eight; queue/native ceilings only narrow to two. The zero-Native installation refusal is paired with two positive/fresh activations at Native capacity one. The zero-cap terminal is a generic guest trap, not a claim that the original managed exception was transported. Direct Native registration does not qualify NativeMemory allocation semantics.

Each accepted main case is followed by a fresh same-budget activation, all 18 physical counters must return to zero, and all three owned nodes and peers must stop cleanly. Original 120-second invocation and 300-second node/peer windows remain. The one finally marker is the sole permitted HTTP contact. Existing HTTP/private-client and 30-case lifecycle evidence is retained under its original source; this programme does not rerun those baselines. All seventeen signed cases now pass at source75e. This test does not exercise callbacks after Store retirement.

The first capacity attempt, source `64102bcc65af07a0a4458c83807e86598f0346a9`, run `39577888602` / job `119147870666`, remains failed. Its first six signed outcomes pass Task and queue refusal/fresh controls and eight individual timer births/returns/refusal/reuse/fresh. The periodic case then returns an unreachable guest trap; this does not identify the original managed cause. The bounded artifact `12335198002` retains the successful component and raw results. A fixture-only diagnostic now converts only callback failures into the existing Task's exception and projects a finite closed code/stage. The original successful periodic body and exact oracle remain required; every diagnostic result is rejected. Failures outside that observable callback/task boundary may remain opaque. No production or native change is inferred from this diagnostic.

The diagnostic attempt `03669e56d0927fb60384e8647c9b2c0a3513990e`, run `39580872537`, also remains failed without an observable callback/await cause. A bounded source control subsequently reproduces a separate precise deferred-parent defect using the actual Rust Timer/Owner sources: the lazy `wait_for` future captures its creator Task token, then validates it only on first poll after that Task can retire. The retained Wait owner now supplies the continuation token through actual future/drop lifetime. Initial admission still validates the original parent; invalid generation/currentness and Closing gates remain enforced. Six actual-source controls cover creator return, Closing, a later ambient Task, early drop and invalid parents with explicit test ledger/clock/pump/quota ports. Their old source has three failures at the original readiness assertion; corrected source passes all six. This is causal source evidence, not a substitute for signed guest evidence; the later75e result separately passes the original periodic/17-case oracle. The correction changes the guest adapter only; historical native products remain unchanged.

The periodic failure retained at source `1b19f21db44e137b69a9ccf5aca4d58a7653c51a`
reports the original queued-work resource-exhausted result (closed diagnostic
code 61). It remains an unqualified diagnostic and preserves the original trap.

The selected private timer driver now uses the authenticated CoreLib
`NotOnCanceled` continuation option. Original `FireNextTimers` rearms before its
inline callback. If that callback disables the periodic timer, cancellation
previously queued a driver callback whose original body only returned. Together
with the already queued poll check, that consumed both queue slots before the
required disposal continuation could enter. Cancelled driver continuations now
settle without being queued; successful and faulted waits retain their original
callback, scheduler, identity and epoch checks.

Six actual CLR controls copy the five generated driver methods. Their old
test-only projection must reproduce the two-slot refusal; the current form must
run the required continuation, still refuse a genuine third queued item, and
accept fresh work at the same ceiling. Both success and fault paths are tested
on both forms. Queue and native imports are explicit test ports; these controls
give no signed guest qualification. The original seventeen signed outcomes,
100 ms period and all owner and execution limits remain unchanged.

The actual17-case run is
[39601996612 / job119228554780](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39601996612/job/119228554780)
at guest/fixture source `75e78789ab3db89979553498a7854ba962ddfb70`.
[Durable raw public proof](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-managed-owner-capacity-signed-2026-10-21.json)
retains all17 exact case objects and three final physical/node/peer records.
Artifact12346159958 is10,865,026 bytes, SHA-256
`203d67d510b3611bd74c95c956ebee2d25d789c68e9213fbb5ff35811a1c9b22`;
all608 ZIP members pass CRC/SHA. Strict validation binds236 Git preimages,
138 SDK inputs and134 historical native/protocol materials. Component
`408cb2409edf336f658ebb36fbe612d854b70db8fe5376d9422c1aad979d8797`
is4,940,067 bytes. There are17 physical retirements, all18 active provider
counters zero after every call, exactly one authorized closing-finally contact,
and three clean/reaped nodes. Each individual timer is counted independently:
births1..8 and disposal returns7..0. Periodic2 passes with its original100 ms
period and all original limits. One fresh normal AOT guest was compiled; no
native host or previous HTTP/client programme was rebuilt.

## Optional earlier-rearm diagnostic

`tools/qualify_dotnet_managed_capacity.py --timer-rearm-diagnostic` runs the
unchanged seventeen mandatory cases and adds an explicitly separate diagnostic
pair on the same captured component and native products. The selected diagnostic
derives its extra mode from the exact authenticated original fixture and an
identity-bound snippet; the default and historical fixture bytes stay unchanged.
One activation creates
one ordinary `Timer`, changes it twice to strictly earlier deadlines, and reports
the original activation Wait and Timer counts after creation, each change, and
disposal. It requires the guest `Environment.TickCount64` elapsed time through
the changes to remain below the 10-second separation between requested delays,
and reports that value. It verifies that no callback has fired at each sample,
and the existing node owner
checks the exact signed result, budget and post-call counters before a separate
fresh activation. The original Task, Wait, Timer, queue and other ceilings are
unchanged. A refusal, trap, unexpected callback, failed cleanup or missing fresh
activation remains a failed run; the raw result is retained where available.

The observation is diagnostic: growth does not by itself prove permanent
retention, and no growth does not qualify the timer implementation or its
physical custody. The original 17-case selection and success checks remain unchanged when the
option is not selected. The hosted workflow's existing manual selector currently also
depends on the workflow being available on the repository default branch; a
task-owned selector-only child can run the same job on a reviewed branch without
changing the production workflow. No signed execution is claimed by this code.

## Empty managed root drain

The compiler-owned drain checks whether the activation used its WASI adapter.
When the adapter has no pump, a root can finish without allocating a canonical
waitable set or its operation tables. Once the first owner creates the pump,
the same root entry drains retained callbacks and timers.

## Ready-poll retirement of an unpolled timer

An async WASI poll or pollable block can return an already-ready input before
entering the Pump's normal poll loop. If an earlier, never-polled Timer was
dropped, the ready path now invokes the existing guarded unpolled-timer reap
before sampling readiness. Live input readiness owners are cloned before local
input wrappers are dropped; the component-model borrow remains in force for the
call. A Timer still referenced by an input pollable cannot be the Timer whose
final `Rc` drop queued that retirement. Started timers and other retirement
classes still use the original final drain.

A per-activation monotone marker is set only after an unpolled retirement is
queued. Without such a timer, a ready closed pollable still does not create a
Pump or canonical waitable set. After the marker has been set, each ready
poll/block can scan at most the existing 32 retirement entries, even when none
are eligible; it does not create another waitable set or expand any owner limit.
The existing seven Pump controls and their historical receipt remain separate;
the added nine-case source-port receipt is retained under the existing logs
artifact path. The controls use fake ABI, ledger, resource and clock ports and
do not prove a canonical guest call, physical retirement or signed execution.
This does not replace an earlier live driver on `Timer.Change`.

## Optional ready-pollable retirement witness

`tools/qualify_dotnet_managed_capacity.py --ready-retirement-witness` preserves
the original seventeen cases and adds a separate source-bound low-level WASI
case followed by a fresh activation. The derived NativeAOT fixture retains a
zero-duration timer pollable after its first block completes. It then creates
and drops a different, never-polled long timer and observes the original Wait
remaining held. Blocking the same already-ready pollable must settle that Wait;
a repeated block must leave the count unchanged, and dropping the ready
pollable must return the remaining Wait. A trap or any unexpected count fails
the campaign. All existing limits and normal signing, verification, capture,
and cleanup checks remain in force.

The witness calls the adapter's already-selected WASI interfaces directly; it
does not qualify an ordinary `System.Threading.Timer` producer, the separate
still-live `Timer.Change` rearm path, or physical retirement after Store
teardown. The default and historical fixture bytes and the opt-in rearm case
remain unchanged. The existing manual owner or a temporary selector child can
run the new option; a source or model pass is not a signed guest result.
