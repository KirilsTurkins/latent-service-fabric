# Invocation-owned Rust timer source controls

This is the timer-driver slice of issue #743, under the explicit
`rust-standard-owned-thread-v1` source profile. It does not qualify that profile
for general signed components and does not close #743.

## Implementation boundary

The captured `futures-timer` 3.0.4 port implements ordinary `Delay::new`, `reset`,
`Future<Output = ()>::poll`, `Drop`, and `Debug` without an application-side
executor. Selection requires the exact reviewed registry archive and upstream
selector preimage. Other targets and the upstream `wasm-bindgen` feature keep
their original implementations. The generic Cargo transformation only replaces
existing files; it gains no file-creation waiver or new host authority.

The invocation-local service has 64 retained timer slots and an indexed deadline
heap. Reset replaces the existing heap entry instead of accumulating tombstones.
A result owns its slot until cancellation cleanup and any earlier callback both
finish. A ready result still owns its handle. Generation, service, public serial,
and internal revision identities prevent stale handles or callbacks from
addressing a successor. Equal deadlines are ordered by creation serial.

One lazily started logical driver uses the existing selected thread and physical
wait machinery. Logical results, timers, stored wakers, service backing, and
physical waits use original activation ownership. A driver notification is not a
canonical resume of a host timer await. A stopped physical timer and its parent
wait remain retained until the outstanding host await actually returns.

After at most 32 ready deliveries, the driver yields if another deadline remains.
Publication, waker execution, and timer settlement precede that handoff. This
bounds the driver's ready-delivery loop even when callbacks continually rearm
immediately due timers. It does **not** preempt an arbitrary user callback or
prove CPU-loop/compiler-checkpoint fairness.

### Idle worker and root-drain shutdown

When the deadline heap empties, the driver now parks in an **untimed** wait on the
existing canonical wait queue. It retains its Task, TLS, frames and service;
it neither allocates a polling timer nor advances the clock. Ordinary sequential
`Delay::reset` and new timer construction reuse this worker until root drain
requests its retirement. This avoids accumulating detached finished workers
while the root is still executing and cannot yet reap their retained records.

An idle wait carries both a driver generation and an affine wait-turn identity.
Publication precedes Wait admission, and the predicate is rechecked after the
wait node is linked. A notification during admission therefore cannot disappear
between observing an empty heap and entering suspension. The driver acknowledges
the wait only after its real WaitLease and owner settlement return.

Root progress requests stop only when there are no reserved/armed timers,
in-flight callbacks or cancellations. Repeated scans do not create epoch churn.
New accepted reservations, rearms or cancellations revoke an older empty-work stop decision;
this includes work accepted after notification but before the old wait returns.
A cancellation still settling permits another idle wait, and its completion
requires a fresh root notification instead of deduplicating the obsolete stop.
Root continues to report Pending until the actual wait returns and the driver
exits. Ready handles remain quiescent results, not erased owners. The normal
thread reaper still owns physical TLS/frame/Task retirement; stopping the timer
loop is not permission to refund them early.

The native controls exercise 513 ordinary delay completions across empty queues
using one worker, plus admission, cancellation, late notification, restart and
root-stamp races. Their explicit scheduling ports do not prove an engine's
canonical suspension or fairness implementation.

Zero-duration construction is locally ready and creates no driver or owner.
A nonzero duration must fit the supported `u64` nanosecond range and the checked
monotonic deadline. Unsupported durations and admission failures are fail-closed,
not silently rounded or reported as elapsed. An inert failed delay stays inert;
polling it panics rather than returning successful completion. This finite-range
refusal is not the native implementation's overflow-to-far-future behavior.

The private bridge checks null/alignment of reply destinations before admission
and of pending waker pointers before reference construction. Stale and terminal
handles do not inspect a waker pointer. These checks do **not** authenticate a
pointer's allocation, provenance, vtable, or complete private call graph.

## Capture and integration

The optional `--threads --timers` sysroot path is retained from `development`.
Thread-only module selection gains no timer imports. The timer overlay verifies
the captured thread-runtime/root preimages and each bounded PAL source, rejects
module collisions and inserts the timer modules exactly once. The common root
retains the physical-release identity fix instead of applying an obsolete second
textual patch. Recipe inputs bind that source change; a source receipt is not a
replacement for a new compiled-object qualification.

Cargo's optional string `$comment` is preserved in vendor checksums without
relaxing archive/file integrity, duplicate-key checks, malformed JSON rejection,
or replacement-only capture. Replayed metadata records the exact
`untimed-wait-until-root-drain` policy and cannot replace it with a persistent or
cross-activation service policy.

## Reproduction

Use the repository-pinned Rust 1.97.1 compiler and Python 3.13 or newer on Linux.
Choose a fresh output directory. With the pinned toolchain installed by rustup:

```sh
python3 -m unittest \
  tools.tests.test_rust_standard_timer_profile \
  tools.tests.test_rust_timer_source_controls
python3 tools/rust_timer_source_controls.py run \
  --rustc "$(rustup which rustc)" --output /tmp/lsf-timer-source-control
python3 tools/rust_timer_source_controls.py verify \
  --output /tmp/lsf-timer-source-control
```

The existing `rust-thread-registry-source.yml` workflow runs these commands in
addition to its unchanged thread-registry, executor, and synchronization controls.
It retains the native binaries, compiler-emitted source dependencies, exact case
listings, execution logs, and a source-bound receipt. The temporary source-recovery
workflow is not part of the maintained lane.

The 99 distinct native cases run separately in debug and optimized modes. This is
198 executions, not 198 distinct tests. They cover a 50,000-step independent heap
oracle, admission/refusal rollback, resets during host admission and await,
physical wait retention, cancellation during callbacks, reentrant waker behavior,
panicking waker ownership, malformed bridge inputs and replies, repeated service
and activation generations, bounded ready-batch fairness, and idle-worker shutdown. The source runner
rejects missing, extra, duplicate, ignored, or filtered cases and rejects changes
to the compiler-observed source closure. It uses bounded subprocess capture,
owns descendant cleanup, disables abort-test core dumps, and publishes no success
receipt before every build and execution succeeds.

The Python controls separately exercise optional sysroot selection, exact package/source selection, complete
vendor checksums, malformed metadata, safe relative paths, bounded inputs, normal
CAS capture/materialization, replay from original CAS, current recipe binding,
qualification-flag tampering, and false-green receipt/log substitutions.

## Original objects from the idle-worker sysroot

The normal SDK compiler built two independently captured applications against
Rust 1.97.1, the selected standard library, futures-executor 0.3.31 and
futures-timer 3.0.4. One application reused a timer worker across sequential
deadlines. The other reset one of two simultaneous deadlines, dropped a third
delay, and awaited both retained deadlines. Their linked cores differ. The unchanged libraries produced the same
19 roots, 517 functions, 942 data definitions and 6,579 relocation records. All
11 incoming references to the private runtime matched in each application.

The optimizer inlined the public timer constructor and the PAL registration
into one function. It takes the addresses of the original progress and release
callbacks at byte offsets 1,228 and 1,234 and passes them to the original
executor root registration. The native source inspector checks all original
objects, both private table entries and that call. The normal host also checks
that the constructor is the only caller of the registrar. At the two root
progress sites, it routes each pointer to its original pool or timer method.
The shared release site accepts only those two original owners. The pinned encoder
produced the same 4,425-byte outer component layout for both applications. Its
adapter orders the existing imports differently from the thread-only layout.
The host matches that layout to the verified timer source, the public WIT and
every byte of the independently derived main core. The earlier timer layout
remains independently verifiable. The origin record identifies the compiler,
sysroot, crate archives, application captures and both reconstructed linked
cores. [Idle-worker catalogue provenance](../../crates/latent-component-threading/src/rust_catalogue/timer-idle-v1/origin.json)

## Signed ordinary timer applications

Two outside libraries use published `futures-timer` 3.0.4 beneath ordinary
`futures-executor` 0.3.31 thread pools. One drops, resets and awaits delays
twelve times. The other overlaps two live delays and cancels a third. Stock
Rust and the signed components returned 53 and 48 respectively. Each signed
application ran cold, warm and again after a declared error. The runner
checks the original activation counters and physical retirement after each call.

These workloads explicitly grant three executors and twelve native owners.
The two pools and timer service have separate registrations. The service,
worker and waker use the activation's original storage. Restoring either
dimension to the two-pool control's allowance (two executors or eight native
owners) produced a guest trap when the client polled its delay. In each case
the failed activation retired and a fresh invocation of the same publication
returned its greeting. All cases retain the 32 MiB memory and 100 million
fuel budgets.

To run both outside captures, signed publications and capacity controls on the
workflow toolchain, choose a fresh output directory and run:

```sh
python3 -B tools/qualify_rust_normal_thread_build.py --project timers \
  --rust-bin "$(dirname "$(rustup which rustc)")" \
  --cargo-target "$PWD/target" --output /tmp/lsf-signed-idle-timers
```

The workflow builds one host and one timer-enabled sysroot for both packages.
It checks both captured function graphs before signing. The [signed call and retirement measurements](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-signed-idle-timer-libraries-2026-12-07.json)
record all 28 invocations, including original-budget refusals and recovery.
See the [original
timer catalogue](../../crates/latent-component-threading/src/rust_catalogue/timer-idle-v1/origin.json)
for the source of the callback registrations.

## Scope of the results

The native lifecycle controls measure ownership order and counts using their
test scheduler. The signed workloads measure named applications under the
selected cooperative runtime. The [signed resource trials](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/sdk-pr-2409-c11b41d/rust-runtime.json)
include both timer applications, refusals across seven resource dimensions
and fresh invocations after each refusal. The [thread profile](rust-owned-thread-source.md)
describes the compiler checkpoints available in this runtime. General
preemption and other executor integrations are outside these measurements.
The [earlier signed timer receipt](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-futures-timer-standard-library-2026-12-06.json)
records its own compiler, component and callback identities.
