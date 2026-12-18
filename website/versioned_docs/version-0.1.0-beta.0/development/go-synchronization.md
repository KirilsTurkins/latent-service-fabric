# Check synchronization in a Go guest

Use the [Go activation profile](../runtime/go-activation.md) for ordinary
`sync`, `sync/atomic`, channels and `time`. Keep the predicate in a loop around
`Cond.Wait`, which releases and reacquires its lock. Check the
[Go memory model](https://go.dev/ref/mem) for publication and ordering.
The scheduler does not promise a fixed order between racing lock requests.

## Exercise the dispatcher

The synchronization fixture covers the following cases.

| Mode | Actual ordinary source obligation |
| --- | --- |
| 0 | Two parked condition waiters observe protected state after Broadcast. |
| 1 | A writer excludes two original readers and later readers see its value. |
| 2 | Once waiters progress while its initializer is parked; one initializer publishes to all. |
| 3 | The original Once panic is recoverable and marks the initializer done. |
| 4 | Buffered channel values survive close; closed/nil select cases and publication are preserved. |
| 5 | Signal releases one predicate waiter; Broadcast releases the remaining waiter. |
| 6 | An exported result waits for accepted condition work and a real later timer/Broadcast. |
| 7 | An unknown permanently blocked condition waiter cannot become managed idle. |
| 8 | The original cancellation/deadline wins while condition work and a timer remain accepted. |
| 9 | Atomic spin-loop work permits an eligible sibling to publish without application Gosched. |

## Run the signed checks

Use a prepared Linux checkout with the dependencies from the
[synchronization workflow](../../.github/workflows/go-synchronization-reference.yml).
Choose fresh output directories for each run.

```bash
python3 tools/qualify_go_activation.py --runtime-profile go-component-activation-v5 \
  --fixture synchronization --output /tmp/go-sync
python3 tools/qualify_go_activation.py --runtime-profile go-component-activation-v1 \
  --fixture synchronization --output /tmp/go-sync-negative
python3 tools/qualify_go_synchronization.py --source-commit "$(git rev-parse HEAD)" \
  --fixture /tmp/go-sync --no-checkpoints /tmp/go-sync-negative \
  --output /tmp/go-sync-result
```

The v5 fixture has 16 tasks, including eight maintenance reservations, and
four waits. The reduced ten-task case checks admission refusal. The v1
component runs the same source without compiler checkpoints. Its channel
case should succeed, its atomic spin case should exhaust fuel and a fresh
call should still work.

To check other owners, use the [shared cell](go-runtime-admission.md),
[queued invocation](go-runtime-queued-ownership.md), [timer](go-managed-timers.md)
and [live shutdown](go-node-stop.md) cases. A native Go process cannot exercise
the node's result sealing or Store retirement.
