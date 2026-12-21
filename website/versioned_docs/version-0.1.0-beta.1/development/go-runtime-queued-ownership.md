# Queued Go invocations on a shared cell

A request waiting in the node's scheduler queue holds its admission, CPU
and memory reservations. It has no guest Store yet. Inside a running guest,
[Go's queue slots](../runtime/go-activation.md#size-the-invocation) account for
individual goroutines. The two limits apply at different times.

Use the `queued` campaign of the [synchronization runner](../../tools/qualify_go_synchronization.py)
to check cancellation and expiry with two tenant publications on one cell.

1. Park one invocation at a pending runtime wait and admit seven requests
   behind it. Expect eight reservations and one Store. A ninth request receives
   `ResourceExhausted`. Cancelling from another tenant returns `NotFound`.
2. Cancel one queued request as its owner. Only its reservation should return.
   An explicit replacement should restore saturation without creating a Store.
3. Give another queued request a shorter ingress deadline. It must expire
   while waiting. The scheduler cannot restart its deadline at execution.
4. Retire the original owner through cancellation or a Go panic. The surviving
   requests keep their reservations and each starts with fresh Go state.
   Confirm that both tenants can still invoke after the queue drains.

For the single-admission case see [shared-cell admission](go-runtime-admission.md).
