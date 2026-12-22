# Benchmarks

For paired release builds, see [standalone performance](performance/README.md).
Choose a workload before measuring. Use [activation latency](activation-latency/README.md)
for individual calls, [idle scaling](idle-scaling/README.md) for deployments,
[memory reclamation](memory-reclamation/README.md) for retired owners and
[state throughput](state-throughput/README.md) for transactions.

For competing services, use the [mixed load and recovery test](performance/README.md#mixed-pressure-and-recovery).
For a project build or edit, use the [installed developer loop](performance/README.md#installed-developer-loop).
The [installed Order Draft](performance/README.md#exercise-the-installed-order-draft)
combines application edits, fresh reads and two real recipients.

Follow the [resource measurement procedure](../docs/testing/resource-measurement.md).
Record the environment, engine, compiler, cache state, payloads, population and
uncertainty. A local sample cannot establish production capacity.
Keep temporary outputs outside the source tree. The [retention policy](../docs/testing/benchmark-retention.md)
describes the inputs used by replay and regression tests.
