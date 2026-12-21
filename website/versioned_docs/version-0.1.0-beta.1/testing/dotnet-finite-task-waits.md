# Check finite and cancellable .NET waits

Use the [managed task profile](../component-development/dotnet-task-runtime.md)
with explicit CLOCK, ACTIVATION, WALL and RANDOM declarations and matching
operator grants. A narrower infinite-only join cannot supply a finite wait.
The compiler derives the managed selection from the locked WASI CoreLib.
The application keeps its ordinary Task scheduler.

## Trace a wait

1. CoreLib validates the arguments and checks the requested task. A completed
   task or immediate zero-time query does not need a timer.
2. A pending finite wait uses `Task.WhenAny` and `Task.Delay` through the
   bounded [stackful dispatcher](../development/dotnet-stackful-async-exports.md).
   It can run the sibling that supplies the result.
3. Nested cleanup cancels and disposes the private linked source. The helper
   restores the previous main task and execution context even on failure.
   The original wait token and requested task stay with the caller. The
   nested wait limit is 32.

## Check the result

| Case | Expected observation |
| --- | --- |
| `Task.Wait` on a successful task | Returns `true` |
| Finite wait expires while work is pending | Returns `false`. A later wait can still observe the original result. |
| External token cancels a pending wait | Throws with the original wait token. The caller can still observe the underlying task. |
| Task faults or is cancelled | Preserve CoreLib's aggregate error handling and exception precedence. |
| Inner and outer waits | The inner wait can time out while the outer waiter later receives its own signal. |
| Root cancellation | Inspect [accepted work](dotnet-managed-closing.md) and outstanding provider calls before treating resources as released. |

Run the [.NET task jobs](../../.github/workflows/dotnet-guest.yml) with the
selected compiler and component. For a socket dependency include a live
peer and an additional waiter so a cancelled wait cannot hide cancellation
of the underlying operation.
