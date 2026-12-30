# Check TypeScript scheduling

Build and sign a capsule with the [clock and timer profile](../component-development/typescript-standard-clocks.md).
Use ordinary guest APIs. Return a short event trace from each successful call
so the test can check order without depending on wall-clock delays.

| Scenario | What the trace should show |
| --- | --- |
| Pending thenable | The current synchronous turn finishes before the continuation. Only the first settlement takes effect. |
| Nested microtasks | Queued work runs in order, including jobs enqueued by another microtask, before the next timer turn. |
| Rejection and `finally` | Compare the caught reason by identity inside the guest. A successful `finally` preserves the value or reason. |
| Interval | Observe three callbacks without overlap, clear the interval and check that no fourth callback runs. |
| Timeout | Pass arguments through the timer, queue a microtask inside it and check the order against a nested timeout. Clear a separate timeout twice before it fires. |

## Check failure and reuse

In separate calls, throw from a timer callback and leave a Promise rejection
unhandled. Record the terminal failure and run a fresh successful invocation
after each. A generic guest trap leaves its exact cause unknown.

Run a synchronous loop under a reduced caller fuel limit. Expect resource
exhaustion at that limit. Check that the ordinary success case works both
before and after the loop under the same limit.

For each case, wait for the caller to exit and all [runtime owners](guest-runtime-checks.md)
to retire. Check that no outbound requests, child calls or effects occurred.
Stop the node and verify clean shutdown.
