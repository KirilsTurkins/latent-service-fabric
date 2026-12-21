# Go goroutines, timers and activation limits

Use an activation profile when a capsule or a dependency starts goroutines,
waits on channels or uses timers. A capsule can use ordinary Go APIs in the
selected profile. The [Go toolchain lock](../../sdk/go-guest/toolchain.lock.json)
identifies the compiler and componentizer. The default `go-component-async-v1`
template does not enable activation scheduling.

## Select a profile

From a source checkout, create an asynchronous project with the activation WIT
import and the v7 runtime.

```sh
python3 tools/go_capsule.py new /tmp/my-greeting \
  --runtime-profile go-component-activation-v7
```

For an existing project, set `runtimeProfile` in `capsule-project.json` and
recapture dependencies for that profile. A conflicting module selection fails
before resolution. The WIT world must import `latent:runtime/activation@0.1.0`
from its captured package in `wit/deps` and expose async functions. Install
and grant the [activation runtime](activation-runtime.md), clocks and entropy
for the exact publication.

Each row adds behavior to the previous selection.

| `runtimeProfile` | What it adds |
| --- | --- |
| `go-component-activation-v1` | Goroutines, channels, synchronization, `time.Sleep` and draining of accepted work |
| `go-component-activation-v2` | Compiler checkpoints for selected CPU-bound loops and function entries |
| `go-component-activation-v3` | Standard timers and tickers, callback scheduling, reset and context timeouts |
| `go-component-activation-v4` | Initialization of linked modules inside the first admitted async root |
| `go-component-activation-v5` | Eight reservations for [runtime maintenance](../development/go-managed-idle.md) |
| `go-component-activation-v6` | Separate queue capacity for work that can run or resume |
| `go-component-activation-v7` | Per-stack ceiling and configurable aggregate stack and heap budgets |

The compiler also needs an explicit [network selection](../component-development/go-authoring.md#standard-tcp-projects)
and matching grants for ordinary TCP. See [SMTP and guest TLS](../development/go-smtp-starttls.md)
and [typed HTTP](../development/go-standard-http-candidate.md) for the two paths.

## Size the invocation

The operator's activation limits apply to initializers, application goroutines
and runtime maintenance. With 16 task slots and eight maintenance reservations,
at most eight remain for other work. From v6 onward, check the queue ceiling
too. A parked goroutine can resume, so it still uses its queue slot.

For v7, the following properties in `capsule-project.json` give the managed
heap 16 MiB and aggregate stack spans 8 MiB. The invocation memory limit must
also leave space for the runtime, data and other allocations.

```json
{
  "runtimeProfile": "go-component-activation-v7",
  "managedHeapBytes": 16777216,
  "managedStackBytes": 8388608
}
```

Each optional limit defaults to `limits.memoryBytes`. Supply a positive integer
no larger than that overall limit. Neither value increases the Wasm memory
budget. The [heap guard](../../tools/go_guest/heap.py) checks new spans against
Go's heap in use. The [stack guard](../../tools/go_guest/stacks.py) checks
aggregate capacity and limits each stack to 1 MiB. Include the temporary
overlap of old and new storage when growing a stack. Reclaiming a span for
reuse within Go leaves the Store's memory charged.

## Scheduling and initialization

Before allocating a new application goroutine or its stack, `newproc1`
reserves a task on the original host ledger. A live parent supplies its exact
generation token for accepted continuations during drain. Channel and sync
parking/waking update that same task; blocked work remains charged. Only actual
`gdestroy` settlement releases its logical owner. Recycled stacks remain in the
original Store's charged linear memory until physical Store retirement.

From v2, the compiler adds private calls at function and closure entries and
loop backedges in selected application and vendored source. It uses the captured
build tags and module graph and authenticates the standard library paths it
instruments, including iterator, JSON and base64 code. Every 1,024 checkpoint
calls, the current goroutine yields through the async callback so the host and
siblings can run. Code outside these paths still needs bounds on fuel and time.
The v1 scheduler has no compiler checkpoints.

In v1 through v3, an initializer cannot start a background goroutine. From v4,
Go bootstraps the runtime and enables GC before the first admitted root runs
the linked initialization graph. Package variables and `init` functions run
once per fresh Store in dependency order. They can start ordinary workers,
wait on channels and use timers. An initializer's worker waiting on a ticker
keeps the activation alive until it exits or the activation is stopped.

## Return, cancellation and cleanup

`time.Sleep` suspends its real Go goroutine through the canonical async waitable
set and the original host `wait-for` continuation. Siblings progress while the
host owns readiness. Cancellation, a narrower policy deadline and the root
deadline do not report requested elapsed success. There is no guest busy wait,
WASI polling, host sleeping worker, detached timer or new deadline.

Use [managed timers](../development/go-managed-timers.md) for `time.NewTimer`,
`After`, `AfterFunc`, tickers and context deadlines. Select at least v3 for
these APIs. On return the dispatcher closes new root admission, drains accepted
siblings and seals the result. A sibling panic, unknown parked work or an
unconfirmed settlement prevents success. The original deadline and cancellation
apply during initialization and drain.

Application finalizers, `runtime.AddCleanup`, arbitrary native threads and CGo
remain outside the profile. The reviewed runtime cleanup paths cannot invoke
application code. The adaptation for `unique` keeps weak lookups, canonical
equality, locking and synchronous pruning so `net/netip` can initialize.
Dead trie metadata can remain charged until the Store retires.

Use the [guest runtime checks](../testing/guest-runtime-checks.md) to select a
focused control. For shutdown during active work see [node stop](../development/go-node-stop.md).
