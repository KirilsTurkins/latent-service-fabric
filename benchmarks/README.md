# Benchmarks

For paired release builds, see [standalone performance](performance/README.md).
Choose a workload before measuring. Use [activation latency](activation-latency/README.md)
for individual calls, [idle scaling](idle-scaling/README.md) for deployments,
[memory reclamation](memory-reclamation/README.md) for retired owners and
[state throughput](state-throughput/README.md) for transactions.

Follow the [resource measurement procedure](../docs/testing/resource-measurement.md).
Record the environment, engine, compiler, cache state, payloads, population and
uncertainty. A local sample cannot establish production capacity.
Keep temporary outputs outside the source tree. The [retention policy](../docs/testing/benchmark-retention.md)
describes the inputs used by replay and regression tests.
