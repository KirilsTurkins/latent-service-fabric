# Resource leak tests

Follow the [resource measurement procedure](../../docs/testing/resource-measurement.md). Sample owners during churn, cancellation and quiescence. Check [physical memory ownership](../../docs/runtime/resource-budgets.md) separately from logical release.

After repeated activation cycles, verify bounded resident memory, virtual memory, file descriptors, sockets, handles, timers, worker threads, cells, provider leases, temporary blobs, state transactions, and telemetry buffers.
