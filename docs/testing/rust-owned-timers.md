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

The 72 distinct native cases run separately in debug and optimized modes. This is
144 executions, not 144 distinct tests. They cover a 50,000-step independent heap
oracle, admission/refusal rollback, resets during host admission and await,
physical wait retention, cancellation during callbacks, reentrant waker behavior,
panicking waker ownership, malformed bridge inputs and replies, repeated service
and activation generations, and bounded ready-batch fairness. The source runner
rejects missing, extra, duplicate, ignored, or filtered cases and rejects changes
to the compiler-observed source closure. It uses bounded subprocess capture,
owns descendant cleanup, disables abort-test core dumps, and publishes no success
receipt before every build and execution succeeds.

The Python controls separately exercise exact package/source selection, complete
vendor checksums, malformed metadata, safe relative paths, bounded inputs, normal
CAS capture/materialization, replay from original CAS, current recipe binding,
qualification-flag tampering, and false-green receipt/log substitutions.

## Evidence limitations

The native lifecycle controls import actual production timer, root, owner, waker,
and physical wait source, but use explicitly named native host and scheduling
ports. The API protocol controls additionally use an adversarial mock bridge.
Their test accounting records ownership order and counts, not guest/RSS bytes.
Native panic controls check retained ownership; they do not model successful
failed-Store destruction or justify refunding anything on a guest trap.

Receipt verification checks consistency with the current source, exact cases,
and retained bytes. It is not a signature and does not defend against an actor
replacing the entire trusted local run and all its evidence. Successful controls
do not authenticate private calls/pointers, rebuild and execute the selected
sysroot, qualify signed components, prove canonical scheduling or compiler
preemption, add networking/DNS/TLS authority, support shared-memory execution, or
make timers durable across activations. All corresponding qualification flags
remain false and the existing final-component gate remains closed.
