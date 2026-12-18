# Java standard timer qualification

Select `teavm-activation-fibers-v1` for standard `java.util.Timer` and
`java.util.TimerTask` callbacks. The compiler verifies the pinned TeaVM
class layout and installs the timer implementations on the standard
classes for all callers. Keep application imports and callbacks unchanged.

Each timer starts one managed logical Java worker. Its accepted queue entries
hold `queued-work` owners, and the timer holds an executor owner. Timed waits use
the existing activation timer bridge. Fixed-rate scheduling retains intended
scheduled times and catch-up callbacks. Fixed-delay scheduling uses actual start
times. Tasks execute sequentially on their timer's worker. Ordinary cancellation
discards queued work without interrupting an already running callback. A task's
logical cancellation retains its queue owner until the worker or `purge`
physically removes the entry.

An empty timer is an idle managed worker. At root closure the existing activation
coordinator may retire it only after all ordinary accepted work and every
managed pool's pending work have drained. The worker wakes and executes its real
`finally` before its original task ownership settles. Accepted one-shot callbacks
continue after root return. An uncancelled recurring task remains accepted work
and is subject to the original activation deadline and resource limits.

## Maintained checks

`tools/qualify_java_fibers.py --fixture timers` executes the unchanged standard
application on the reference JDK three times. Its four modes cover independent
workers and thread locals, fixed-rate and fixed-delay recurrence, accepted work
after root return, and cancellation of running and queued work. Reference-process
cleanup belongs to `Main`; the component's application does not call an LSF
shutdown API.

Check the SDK separately with a private copy of the imports and an
owner ledger. Verify queue-admission rollback, cancelled-task removal
and worker retirement. The model check also verifies standard API and
private helper identities, rejects unsupported members and refuses to
install the same port twice.
The selected signed test
`signed_java_standard_timers_recur_cancel_and_drain_owned_workers` checks exact
application bytes and the compiler receipt, then runs all four modes three times
on the ordinary signed Java runtime fixture. It retains the existing five-task,
three-executor, eight-queued-work, eight-wait, two-timer, eight-result and
two-native-owner ceilings, fuel, memory and 120-second execution deadline. Every
invocation must return 42 and satisfy the existing physical-idle assertions.
Timed recurrence controls run serially within the original two-timer limit.

Find the preparation and signed execution commands together in
[Java guest feasibility](../../.github/workflows/java-guest-feasibility.yml).
When a recurring task prevents the invocation from draining, check that
the application cancels it, then check whether the worker still owns
the queue entry. A cancelled task can occupy a slot until removal.
The API behavior is checked against the reference JDK and the
[Java Timer documentation](https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/util/Timer.html)
and [TimerTask documentation](https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/util/TimerTask.html).
