# Stop and restart a node with live Go work

On an isolated Linux node, start ordinary Go timers in the initializer and
handler of a signed component. In the blocked case, wait for two long-lived
timer goroutines. In the draining case, return the root result while an
accepted child still owns a timer. Neither case should let the node report a successful invocation while
the timer is pending.

Use the [signed stop check](../../tools/qualify_go_node_stop.py) as an
unprivileged user on Linux. Pass the [current Go template bundle](../testing/guest-runtime-checks.md#reuse-the-matching-build)
with `--native-qualification` and a fresh directory outside the checkout
with `--output`. The check builds the timer component and uses the same
verified binaries for shutdown and restart.

## Confirm shutdown

1. Invoke the signed component. Check that the caller is still waiting and
   the node has an active invocation, cell, Store, host state and instance.
   Confirm that the provider has received the timer wait. Sleeping for a
   fixed delay cannot establish this condition.
2. Send SIGTERM to the test node using the runner. Bound the wait and reap the
   process. Check the stopped record for zero pending activation, quota,
   queue, native, Store and cleanup owners, flushed telemetry and a joined
   epoch helper.
3. Preserve the observed terminal result. A broken transport can leave the
   caller uncertain. Check a stateful command through
   [result recovery](../operations/transaction-recovery.md) before resubmitting.
4. Restart from the same signed products and persistent directory. Use the
   same published route and revision. Verify the expected handler result.
   Stop the restarted node and confirm retirement again.

## Observe an accepted timer

For a build with the diagnostic hook, the
[timer observer](../../tools/go_node_stop_positive.py) requires timer admission,
live task, wait and timer owners, an active provider operation and a pending
caller before it initiates the stop. In the draining case it also requires
the root-close event and a live accepted child.

The dispatcher waits on the earliest timer. An initializer timer can expire
before the dispatcher requests a new wait. Do not equate timer starts with
waits. When the hook produces only a partial record the observer waits for
the trailing newline. A missing positive event leaves the stop condition
unproven. Keep the diagnostic build separate from ordinary guest checks.
