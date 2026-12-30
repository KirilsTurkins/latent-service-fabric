# Ordinary host codec original-memory ownership

When a component invocation is admitted, its original activation budget
pays for the backing capacity of the input, decoded values, dynamic results
and encoded output. The host charges an existing input when ownership
transfers. It reserves new storage before allocation and pays for both
old and replacement storage during growth.

Combine the backend's guest-memory report with the activation ledger once.
The ledger peak already includes native owners and result encoding.
Dropping an allocation can release a reservation. It cannot rewind the
peak or an already finalized consumption report.

## Values and calls

The [Wasmtime extension](../runtime/wasmtime.md) reserves strings,
containers, names, flags and boxed values before allocation. Parameter
copies have a separate refundable scope. UTF-8, UTF-16 and Latin-1 keep
their existing fuel charges. A small dynamic return pays for the actual
value within its limits.

Immutable reply bytes retain capacity and reservation across clones and
RPC handoff. Destroy a value before refunding its scope. At a legal Core
post-return fuel yield, cancellation unwinds the native result while any
remaining shared owners keep their claim. The controller admits its own
bounded journal copy so a finished child can settle once its final result
owner disappears.

## What to check when changing an owner

| Owner | Invariant to exercise |
| --- | --- |
| Table and Store | Account for actual dynamic backing, replacement overlap, pooled reset and destruction. Refuse growth before publishing a partial table. |
| Module registry | Charge sparse secondary maps and spare capacity as well as live entries. Preserve the old directory if any reservation fails. |
| Function references | Reserve boxes, arena backing and root directories before publication. Test retained references beyond their creating scope. |
| Resource substitutions | Admit imported and defined maps at finite capacity. Keep escaped type and InstancePre metadata charged after the Store and factory drop. |
| Pending calls and completion | Preserve the same owner across suspension and resumption. Check cancellation, completion callbacks and error paths, including a failed callback after the callee finishes. |
| Scheduler queue | Reserve before effects. Transfer the existing node through promotion, waits and execution. Check return and cancellation on fiber and worker paths. |
| Futures, tasks and wakers | Admit outer boxes before polling. Retained wakers can keep the task and header alive. Release a header's charge only after the last weak reference and physical deallocation. |
| Stream producer and consumer | Admit the queue entry, task, outer future, pinned consumer and shared cell separately. Test ready, pending, original error and teardown with a retained peer. |

## Run a focused check

Run the [native ownership checks](../../tools/qualify_host_codec_native.py)
for the current source. To focus on one owner, select the
[table](../../crates/latent-wasmtime/src/host/native_table_tests.rs),
[Store](../../crates/latent-wasmtime/src/host/native_store_tests.rs) or
[function reference](../../crates/latent-wasmtime/src/host/native_func_refs_tests.rs)
tests. For example, from the repository root run

```sh
cargo --config .cargo/managed-guest.toml test --locked -p latent-wasmtime --lib host::native_table_tests::
```

Keep the executable, inputs and selected tests
from the same build. Check the original budget and its parent before
allocation, at peak, after logical completion and after final release.

On a refusal, leave the producer and consumer unpolled and verify that
the next operation with the same budget can return its expected value.
Exercise a pending cancellation with an escaped handle. A failed
conversion must neither consume the next attempt's reservation nor
refund storage still reachable through a clone.

A focused result covers the selected allocations. Measure inner futures,
transport buffers, native stacks and allocator caches separately. The
[budget reference](../runtime/resource-budgets.md) describes the runtime
limits and the [audit owner guide](audit-connected-memory.md) covers the
journal handoff.
