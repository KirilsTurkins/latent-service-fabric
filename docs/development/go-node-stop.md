# Stop and restart a node with live Go work

Use the [standalone stop fixture](../../tools/qualify_go_node_stop.py) on an
isolated Linux node. It starts ordinary Go timers in the initializer and the
handler. The blocked case waits for two long-lived timer goroutines. The
draining case returns the root result while an accepted child still owns a
timer. Neither case should let the node report a successful invocation while
the timer is pending.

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
   same published route and revision. The fresh fixture must return 42.
   Stop the restarted node and confirm retirement again.

## Positive timer consumer with distinct V7 products

The [positive timer workflow](../../.github/workflows/go-node-stop-positive.yml)
uses a separate native build with a diagnostic hook. The
[observer](../../tools/go_node_stop_positive.py) requires timer admission,
live task, wait and timer owners, an active provider operation and a pending
caller before it initiates the stop. In the draining case it also requires
the root-close event and a live accepted child.

The dispatcher waits on the earliest timer. An initializer timer can expire
before the dispatcher requests a new wait. Do not equate timer starts with
waits. When the hook produces only a partial record the observer waits for
the trailing newline. A missing positive event leaves the stop condition
unproven. Keep the diagnostic build separate from ordinary guest checks.
