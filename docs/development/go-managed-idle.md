# Go maintenance worker ownership

The `go-component-activation-v5`, v6 and v7 profiles reserve capacity for
the Go runtime's internal maintenance goroutines. The following example
selects v5 from a source checkout.

```powershell
python tools/go_capsule.py new C:\work\managed-go --runtime-profile go-component-activation-v5
```

The project still needs the activation WIT import, installed runtime provider,
policy binding and deployment grants described in the
[activation profile](../runtime/go-activation.md). A standard library import
creates no host authority.

## Budget maintenance and application work

Before runtime initialization allocates workers, the compiler overlay reserves
eight `ManagedIdleWorker` slots in the activation ledger. This includes unused
slots. A task ceiling below eight refuses startup. Application goroutines need
additional capacity. With v6 and v7, also allow for the queue reservations
described in the [activation guide](../runtime/go-activation.md#size-the-invocation).

The source-pinned runtime worker list can consume only those pre-admitted
slots, before the original goroutine allocation. Exhaustion traps before
allocation. GC can start a worker during canonical allocation, so assigning a
slot, parking, waking or destroying such a worker performs no new component
import. Reserved capacity remains charged throughout the activation.

The classifier covers the reviewed GC, sweep, scavenge, finalizer, cleanup and
runtime processor-maintenance entry points and their exact compiler wrappers.
Application daemon status, an empty queue, a parked channel or a function name
supplied by an application is not admission evidence. Existing application
finalizer/cleanup and native-thread-affinity restrictions still apply.

Retirement first drains all accepted application work under the original
dispatcher. It then checks every remaining goroutine: only an admitted,
source-pinned maintenance worker in the actual waiting state may remain. A
runnable or unknown worker refuses retirement. The overlay settles the eight
original reservations only after this scan. Every scheduler resume, including
GC's direct injection path, retains a fence against post-retirement worker
execution. Token identities stay in guest memory until Store destruction so
late readiness cannot become unowned work.

This classification does not refund heap, stack or runtime metadata memory.
Those bytes remain in the original bounded Wasm linear memory until physical
Store destruction. A trap or cancellation before orderly retirement leaves
uncertain reservations to original Store cleanup. A fresh invocation gets a
fresh Store and initialization state.

## Diagnose a root that cannot return

Check for blocked application goroutines, an initializer waiting on a ticker
and callbacks that may still start. Stop the producer and let its consumers
exit. A parked application worker keeps its owner until it exits. Giving it a
runtime-like name has no effect. If a runtime update changes the classified
entry points, review the [compiler overlay](../../tools/go_guest/managed_idle.py)
against the locked runtime before accepting the new worker set.
