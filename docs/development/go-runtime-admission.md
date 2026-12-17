# Go shared-cell admission and retirement

The scheduler admits a root before a Go goroutine starts. Admission reserves
node concurrency, CPU and memory. A parked activation keeps its reservation,
cell, Store and instance. It cannot lend the cell to another tenant.

## Check isolation

Use two tenant publications of the same signed component on one local backend.
Give each a scoped selector and capability policy. With the concurrent admission
limit set to one, wait for the first root to park. A second root should get
`ResourceExhausted` for node concurrency without queuing or starting a Store.
Retry advice is for the caller. The node does not resubmit the request.

A cancellation from another tenant returns `NotFound` and leaves the original
work unchanged. Cancel as the owner, wait for physical retirement and invoke
from the other tenant. Repeat with a panic from the original owner. Check
that initializers run on a fresh Store in both directions. For a cell that
admits multiple requests, see [queued roots](go-runtime-queued-ownership.md).

## Original Task16 saturation reference

The [synchronization runner](../../tools/qualify_go_synchronization.py) accepts
`--campaign task-saturation` for a separate in-activation limit. The v5
fixture uses 16 task slots. Eight are [maintenance reservations](go-managed-idle.md).
The root starts seven workers and waits for each to acknowledge its parked
state. Release and join them for the successful case. At the same barrier,
an eighth worker exceeds the limit. Repeat the successful case on a fresh
Store so an accidental refund or a leaked slot cannot pass unnoticed.
