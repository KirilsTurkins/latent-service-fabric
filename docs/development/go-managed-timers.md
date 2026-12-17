# Go timers, cancellation and deadlines

Select [activation v3 or later](../runtime/go-activation.md#select-a-profile)
for `time.NewTimer`, `time.After`, `time.AfterFunc`, tickers and
`context.WithTimeout`. An ordinary `time.Sleep` works from v1.
Allow enough task slots for callback goroutines, in addition to the timer
and wait slots used to track readiness.

## Stop, reset and callback ownership

The runtime reserves timer capacity before allocating a timer. Go's timer
heap handles synchronous timer channels, recurring ticks and coalescing of
missed ticks. The dispatcher waits for the corresponding `timer-next` operation.

When a goroutine calls `Stop` or `Reset`, the runtime serializes changes to
the outstanding wait. It retains the wait and its buffer until the provider
operation returns and the exact subtask is dropped. A replacement timer
cannot consume an earlier generation's wake. A callback that has already
started remains an accepted goroutine. Arrange a separate completion signal
if the caller needs to wait for that callback to finish.

## Garbage collection during an outstanding timer wait

Installation allocates replacement inventory before publishing the entry.
After a possible GC pause it checks the live slots again. The runtime
publishes the wait record before starting `timer-next` and rechecks the
selected timer after allocation. If the timer was superseded, it abandons
the unstarted wait. If the wait started, every waiter sees the same
completion signal after the pending subtask has been dropped.

## Root stop during overlapping timer operations

Root return drains accepted callbacks and future callback timers. When no
application task remains, result sealing stops remaining channel timers.
After each scheduler idle notification the dispatcher checks for newly
runnable work before waiting or exiting. An explicit stop or cancellation
still has to retire each outstanding wait.

## Root deadline during an ordinary sleep

The monotonic request deadline covers time waiting for a cell, starting
execution, reserving runtime owners and sleeping. If a one-second sleep has
only 500 ms left, the result is `DeadlineExceeded`. The same rule applies
when the deadline and requested wake are exactly equal. A fresh invocation
after the old wake time must receive its own result.

## Reproduce the checks

Use the [synchronization workflow](../../.github/workflows/go-synchronization-reference.yml)
for the signed runner prerequisites. From a prepared checkout, choose fresh
output directories and use the same profile for the fixture and the runner.

```bash
python3 tools/qualify_go_activation.py --runtime-profile go-component-activation-v5 \
  --fixture timers --output /tmp/go-managed-timers
python3 tools/qualify_go_synchronization.py --campaign managed-timers \
  --source-commit "$(git rev-parse HEAD)" --fixture /tmp/go-managed-timers \
  --output /tmp/go-managed-timers-result
```

For v7, select `go-component-activation-v7` with `--campaign managed-v7-timers`.
The managed timer suite exercises ordinary timers twice, refusal at capacity,
callback panic, cancellation, deadline and fresh calls. Select the separate
`timer-overlap-v7`, `timer-fired-v7` and `sleep-deadline-v7` cases to examine
overlapping operations, a completed provider wait and exact clock boundaries.
For local controls see [guest runtime checks](../testing/guest-runtime-checks.md).
