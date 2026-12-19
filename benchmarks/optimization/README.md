# Optimization workloads

Choose a benchmark for the claim you want to test. Record the machine,
source revisions, CPU and memory limits, build settings and failed attempts.
Use the [measurement procedure](../../docs/testing/resource-measurement.md)
for new observations. To reproduce a historical result, follow the
[archive replay guide](../../docs/testing/benchmark-retention.md).

## Compare a component with a native service

The [runner](../../tools/run_optimization_benchmarks.py) builds a Wasm component
and a separate native Rust service with tonic. Both use the same Echo,
bounded compute and structured transform logic in `tools/optimization-workloads`.
Run the bounded smoke profile on Linux to check the protocol and cleanup.

```sh
python3 tools/run_optimization_benchmarks.py --profile smoke
```

Smoke uses Cargo's debug profile with debug information disabled for the native
executables. It checks publication, process ownership, timing and shutdown.
Use a clean checkout and the full release profile for performance comparisons.
Choose a fresh output directory and keep it outside version control.

```sh
results=target/optimization-benchmarks/my-comparison
python3 tools/run_optimization_benchmarks.py --profile full --output "$results"
python3 tools/validate_optimization_evidence.py "$results/suite.json" \
  --check-aggregate "$results/aggregate.json"
```

Compare like workloads within each pair. The release build, scheduling,
transport, memory layout, caches and payload sizes all affect the result.
Check each run's raw samples, resource measurements, process identities
and shutdown records before interpreting the aggregate.

## Compare artifact recovery

Use a reference and a candidate revision with one matching generated
component, capsule descriptor and contract set. Supply their paths in
`COMPONENT`, `CAPSULE` and `CONTRACTS`. The collector builds the larger
fixtures separately from the measured work.

```sh
python3 tools/run_artifact_identity_benchmarks.py --profile full \
  --control-ref "$CONTROL_REF" --candidate-ref "$CANDIDATE_REF" \
  --component "$COMPONENT" --capsule "$CAPSULE" --contracts "$CONTRACTS" \
  --output target/artifact-identity/full-reference
python3 tools/validate_artifact_identity_evidence.py \
  target/artifact-identity/full-reference/suite.json \
  --check-aggregate target/artifact-identity/full-reference/aggregate.json
```

## Compare two revisions

Use the [paired runner](../../tools/run_optimization_revision_benchmarks.py)
with explicit control, candidate and harness commits. Select the same
workload on both sides. The [revision validator](../../tools/validate_optimization_revision_evidence.py)
recomputes the result from a suite file. Pass `--aggregate` to compare an
existing result or `--output` to write a new file.

## Other comparisons

The schemas here describe measured inputs and result files. Their validators
also check source and process identity, attempt order, bounds and recovery.
For the deployment workloads, start with the
[Docker procedure](../../docs/testing/docker-comparison.md) and reuse its exact
images and workload in the [Kubernetes comparison](../../docs/testing/kubernetes-comparison.md).

The [experiment index](https://github.com/KirilsTurkins/latent-service-fabric/blob/dbf87d65216ff4a3718fef11d8f2034b8cfec86c/benchmarks/optimization/README.md)
keeps the original protocols, tables and interpretation for catalog persistence,
cache behavior, engine profiles, budgets, cancellation, ownership, transport
and codecs. Those results describe the source revisions and environments named
in each report.
