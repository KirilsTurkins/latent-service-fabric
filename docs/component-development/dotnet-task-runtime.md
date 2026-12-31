# Managed tasks, waits and timers in a C# guest

An ordinary NativeAOT guest can run a library that uses `Task.Run`,
the default thread pool and managed timers. The
[async export bridge](../development/dotnet-stackful-async-exports.md)
lets the host suspend an invocation while the managed runtime waits.

## Configure the guest

For the managed task and timer profile, declare the activation, monotonic
clock, wall clock and random interfaces. At deployment, bind the providers
and grant the operations to this publication. The thread pool needs bounded
random bytes for its seed. CoreLib's timer queue reads the wall clock during
initialization and uses the monotonic clock for waiting.

A task by itself requires no HTTP grant. For a dependency using
`NetworkStream`, select `dotnet-managed-tcp-v1` and grant the exact TCP
destination. For a library that reads its machine name, configure the
[public guest name](dotnet-authoring.md) explicitly. A name does not authorize
a connection.

## Choose a wait

| Operation | What the caller observes |
| --- | --- |
| `Task.Wait` | A completed task or zero-time query is checked before timer admission. See [finite waits](../testing/dotnet-finite-task-waits.md) for timeouts, faults and cancellation. |
| `Task.WaitAll` | The managed selection joins the tasks through CoreLib and preserves aggregate error handling. |
| `Task.WaitAny` | A completed or faulted task can win. A timeout returns `-1`. Cancelling a pending wait propagates the caller's token and detaches the losing completion actions. |
| `Task.WaitAsync` | A shorter timeout or cancellation can end one wait while the task and another waiter remain live. |
| `Monitor.Wait` | Releases recursive acquisitions while waiting. The caller reacquires the original depth before returning, including when a timeout returns `false`. A pulse sent before anyone waits expires. |
| `SemaphoreSlim.WaitAsync` | Each waiter can time out or receive its own cancellation. Release only permits the application acquired. |
| `PeriodicTimer.WaitForNextTickAsync` | One consumer can wait at a time. Missed periods coalesce into one available tick. Cancelling a wait leaves the timer available. Disposal ends the current and later waits with `false`. |

For a managed TCP library, a failed `SpinWait.SpinUntil` predicate gives
queued work a chance to progress. A loop reading an empty
`SemaphoreSlim.CurrentCount` checks for queued producers after 64 empty
reads. Use `Wait(0)` to try to acquire a permit. Reading a count cannot
reserve it. See the [ordinary polling library](../../tools/fixtures/dotnet-managed-socket/polling/WorkSignals.cs)
and [semaphore workload](../../tools/fixtures/dotnet-managed-socket/SemaphoreExchange.cs).

## Execution context and cancellation

A queued task captures its submitting `ExecutionContext`. For example, a
queued flush can retain its original `AsyncLocal` value after the submitting
method clears it. Each managed TCP worker keeps its own `ThreadLocal<T>`
values and finalization state. Inline tasks use the current worker's storage.
Restoring another execution context leaves that worker's thread-local values
in place.

`CancellationTokenSource.CancelAsync` marks the token cancelled before all
callbacks return. A second cancellation does not repeat those callbacks.
`Register` captures the registration context and `UnsafeRegister` skips that
capture. A linked token can be cancelled by one parent without cancelling
the other. Check the original token when handling a cancellation.

## Changing a timer while its callback is running

An ordinary `Timer.Change` can rearm a live timer from a queued worker.
It returns `false` once disposal starts. The task from `DisposeAsync` remains
pending until the active callback returns. Avoid waiting inside the callback
for a disposal that needs the same callback to finish.

## What happens at root return

A synchronous call starts with shared empty scheduler arrays. On first
use the runtime installs 32 owner slots, 64 queue slots, 32 continuation
slots and 32 timer slots together. The original host budgets still apply.
A failed allocation cannot publish a partially initialized table.

Root return closes independent admission. Accepted tasks and their required
continuations still have to complete. An unawaited flush can hold the root
open until the peer replies. Avoid unbounded work and await the task when
the application needs its outcome. Inspect [accepted work and cleanup](../testing/dotnet-managed-closing.md)
for the order of task join, physical I/O drain and owner release.
A scheduled task has no durable lifetime beyond the invocation. Use
[transaction intents](transactional-authoring.md) for supported effects
that must survive a restart.

## Reproduce the root-return test

On Linux, use a clean checkout, the .NET tools prepared from its runtime
sources in `dotnet_tools` and a fresh directory in `new_output`. The
local runner builds the native tools and a NativeAOT component.

```sh
python3.13 tools/qualify_dotnet_task_runtime.py --root-return-current --local \
  --source-commit "$(git rev-parse HEAD)" --tools "$dotnet_tools" --output "$new_output"
```

For normal builds, published task cases and the signed task runtime checks,
see the [.NET workflow](../../.github/workflows/dotnet-guest.yml).
