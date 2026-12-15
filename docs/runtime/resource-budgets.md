# Resource budgets, deadlines, and cancellation

This page describes basic execution accounting, the default budget profile. The
[capability profile and conserved descendant budgets](descendant-budgets.md) add
child/outbound/blob counters while preserving the defaults documented here.
The same guide distinguishes explicit Phase 4 state/intent accounting from the
`phase3` profile; neither is selected by a caller-supplied amount.

## Budget representation

`ResourceBudget` contains hard ceilings. Numeric zero is always an exact grant
of zero; it is never a default or an unlimited sentinel. The only optional
member is `wall_time_limit_millis`:

| Representation | Meaning |
| --- | --- |
| `None` / omitted | This layer contributes no relative wall-time ceiling. |
| `Some(0)` / `0` | The layer grants no wall time. Admission therefore observes an already-expired effective deadline. |
| Positive value | Relative wall time measured from the admission instant. |

Reusable capsule, deployment, and node data contains no absolute deadline.
Consequently, a persisted deployment cannot become invalid merely because wall
clock time passes. A caller absolute deadline remains invocation-scoped.

Basic execution accounting enforces:

- CPU fuel;
- peak linear memory;
- wall deadline; and
- host log bytes.

Child calls, outbound requests, state/blob bytes, and effects have counter
fields, but the basic profile requires their effective grants and
terminal consumption to be zero. A caller request with non-zero capacity
for one of these dimensions is rejected as `invalid-argument`; a backend that
reports non-zero terminal consumption for one is treated as an internal
accounting failure.

## Effective grant

`EffectiveActivationBudget::admit_at` is the authoritative admission operation.
It validates the request and computes:

```text
effective dimension = min(request, deployment ceiling, node ceiling)

effective deadline = min(
    caller absolute deadline,
    admission wall time + effective relative wall-time ceiling
)
```

The absolute result is retained for API/context reporting. Admission receives a
single `ClockSample` containing the wall and monotonic anchors. The production
sample captures the monotonic anchor before reading wall time, so scheduling
delay during sampling can only shorten the installed deadline; it cannot extend
a caller's absolute deadline. The result is converted once to a
`std::time::Instant`, and runtime expiry checks thereafter use only monotonic
time. An absolute deadline that has already expired, or a duration that cannot
be represented by the process monotonic clock, is rejected before a wrapped
activation manager is invoked.

The [local activation manager](../activation-lifecycle.md) owns admission,
execution, cancellation, and finalization directly. It supplies one shared ledger
to the backend and capabilities and also finalizes on dropped or panicking work.
Do not wrap it in another budget/lifecycle owner.

`BudgetedActivationManager` supplies accounting for a custom wrapped manager. It performs admission
before delegating to the wrapped manager, replaces the envelope budget/deadline
with the effective grant, installs activation-keyed accounting and cancellation
registrations, applies cancellation-over-deadline terminal precedence, freezes
terminal consumption, and removes both registrations when invocation handling
terminates.

## Accounting

[![Selected allocations precharge the original activation. Store cleanup decides cell reuse, while retained result and host-work reservations release only after actual backing retirement.](../assets/activation-memory-ownership.svg)](../assets/activation-memory-ownership.svg)

[Open the memory-ownership diagram at full size](../assets/activation-memory-ownership.svg).

The two branches distinguish physical owners; they are not a timing scale or
a guarantee that every host operation can detach safely. Reuse still needs the
backend proof. Releasing a memory reservation does not subtract spent fuel or
rewind the activation's finalized peak-memory report.

`ActivationBudget` is cloneable, but every clone refers to one mutex-serialized
activation state. This gives the following invariants:

- checked addition prevents arithmetic overflow;
- a successful consume operation never exceeds the granted dimension;
- peak memory only moves upward and cannot exceed its ceiling;
- reservations consume capacity immediately;
- committing retains the reserved amount;
- explicit refund or drop before terminalization refunds exactly once;
- terminalization atomically refunds every unresolved reservation before
  freezing consumption;
- an explicit commit or refund that loses to terminalization reports
  `AccountingFinalized`, while a later drop cannot mutate the frozen result;
- finalization freezes a single terminal snapshot;
- repeated finalization returns the same snapshot; and
- mutation after finalization fails deterministically.

A backend terminal report is a total, not a delta. Reconciliation takes the
maximum of committed direct observations and valid backend totals for CPU fuel
and peak memory. A backend-reconciled dimension with an unresolved reservation
uses direct committed accounting until terminalization resolves that reservation.
Log bytes are host-owned: wrapped or backend reports are validated but never
raise terminal log consumption. Wall time is likewise host-owned and comes only
from the monotonic clock. This prevents provisional capacity from becoming
consumption and prevents reports from erasing already-observed host usage.

`snapshot_at` exposes committed consumption only and is safe to use as a terminal
report. `remaining_at` separately treats live reservations as occupied capacity,
so enforcement remains strict without presenting provisional work as consumed.

Deadline exhaustion and accounting finalization are separate terminal
concerns. Crossing the deadline selects a `DeadlineExceeded` outcome with the
actual effective and admission deadlines in its structured detail, while
finalization still freezes one repeatable terminal snapshot. The snapshot keeps
actual elapsed monotonic wall time, which may exceed the granted limit and is
therefore evidence of the overrun rather than a second accounting failure.

The activation budget registry exposes the same `ActivationBudget` by
`ActivationId` to Wasmtime and host-capability composition. This avoids ambient
or service-owned accounting objects and preserves the invariant that accounting
is selected from the live activation rather than a service-global substitute.

Terminal consumption and physical backing ownership are separate. Selected
Wasmtime allocations, capability buffers/results, timers, native workers and
Audit storage retain original memory owners until their actual backing retires;
a terminal snapshot, dropped waiter or destroyed Store cannot refund them early.
The selected paths also preadmit scheduler/ready-queue storage, outer poll
futures, callback/factory captures, resource-table entries, parameter/result
backing and descendant cancellation drivers. These allocations exist even when
the application payload is empty. Growth charges both allocations during their
overlap; dropping a response cannot release a shared or weak backing allocation
still held elsewhere. [Future admission](async-host-io.md#future-and-callback-backing)
describes the ordering before allocation and dispatch.
See [host codec allocation](../testing/host-codec-original-memory.md),
[capability handles and buffers](../testing/capability-handle-buffer-memory.md),
[connected Audit memory](../testing/audit-connected-memory.md) and the
[selected engine cohort](wasmtime.md#selected-continuation-and-memory-profiles).
These controls qualify the named allocation paths, not all process RSS or kernel
memory. Native and descendant-work retirement also remain separate observations.

## Exhaustion and terminal mapping

| Condition | `PlatformErrorCode` | Terminal state | Guest interruption |
| --- | --- | --- | --- |
| CPU fuel exhausted | `resource-exhausted` | `ResourceExhausted` | `FuelExhausted` |
| Peak memory exceeded | `resource-exhausted` | `ResourceExhausted` | `MemoryExhausted` |
| Wall deadline reached | `deadline-exceeded` | `DeadlineExceeded` | `DeadlineExceeded` |
| Log bytes exhausted | `resource-exhausted` or typed host-call budget error | `ResourceExhausted` if terminal | none; cooperative host-call failure |
| Explicit cancellation | `cancelled` | `Cancelled` | `Cancelled` |

Every budget error includes one bounded structured detail. Exhaustion details
identify the dimension, limit, already-consumed value, and attempted amount.
They contain no tenant or cross-activation data.

## Cancellation

`ActivationCancellationRegistry` owns node-local registrations keyed by
`ActivationId`. A registration yields:

- a read-only `CancellationToken`, which implements the executor cancellation
  interfaces and supports asynchronous notification;
- a cloneable `CancellationHandle` for trusted activation orchestration; and
- a non-cloneable registration guard that removes the registry entry on drop.

Cancellation is first-writer-wins. The first bounded reason is retained, later
requests are idempotently accepted, and the token observes the original reason.
Cancellation acceptance and terminal publication share one lifecycle lock:

```text
Live -> CancellationAccepted
or
Live -> Terminal(state)
```

If cancellation wins, terminal publication must produce `Cancelled`. If
terminal publication wins, a racing cancellation returns
`AlreadyTerminal(state)` rather than `Accepted`. The live cancellation
registration is intentionally not durable and is removed after terminal
publication and accounting finalization.

## Unsupported features

This basic accounting layer does not provide tenant billing, a distributed
quota ledger, cluster-wide budgets or durable cancellation. Development's
explicitly installed [state/effect profile](../architecture/state-and-effects.md)
has separate storage, authority and qualification owners; selecting the basic
budget does not install it.
Parent-to-child delegation is available through the explicit capability accounting
profile; the default basic profile rejects capability counter grants.

## Validation

Fast deterministic coverage is part of the normal Rust workspace tests:

```bash
cargo test -p latent-core --all-targets --locked
cargo test -p latent-executor --all-targets --locked
cargo test -p latent-node --all-targets --locked
```

Required CI also checks canonical formatting, the complete workspace at the
current toolchain and MSRV, Clippy, generated bindings, repository contracts,
SDK surfaces and retained historical evidence. Maintained runtime checks run in the
[CI lanes](../testing/ci-lanes.md).

The tests cover deadline boundaries, conservative clock sampling, reusable
relative ceilings, deterministic intersection and effective-deadline
properties, every enforced budget dimension, concurrent consume races,
reservation/finalization races, reservation-inclusive terminal reports,
manager-level report reconciliation with unresolved reservations, peak memory,
deadline-overrun finalization, exactly-once terminal snapshots,
cancellation-versus-terminal-publication races, reason propagation, registry
cleanup, and pre-delegation rejection.
