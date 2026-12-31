# Benchmark storage and replay

Keep new runs and diagnostic logs under `target/` or in a separate artifact
directory. The checkout contains the benchmark definitions, schemas and
fixtures that the current regression tests read. Repository validation
limits `benchmarks/` to 128 MiB.

A published result belongs to the revision, environment and workload in
its report. Use the fixed storage commits below to recover the original
files. Measuring the current code produces a new result.

| Input | Where to find it |
| --- | --- |
| Raw calibration, profiling and soak runs | [Original inputs and matching tools](https://github.com/KirilsTurkins/latent-service-fabric/tree/2741abaf1b3b6538b4c4c1e5b72cca111724e89c/benchmarks/phase0) |
| Comparison reports, paired results and analysis scripts | [Experiment index](https://github.com/KirilsTurkins/latent-service-fabric/blob/dbf87d65216ff4a3718fef11d8f2034b8cfec86c/benchmarks/optimization/README.md) |
| Conformance checks, namespace isolation, baseline and paired measurements | [Original packages and manifests](https://github.com/KirilsTurkins/latent-service-fabric/tree/dbf87d65216ff4a3718fef11d8f2034b8cfec86c/benchmarks/phase1) |
| Kubernetes comparison and its three archive parts | [Kubernetes package](https://github.com/KirilsTurkins/latent-service-fabric/tree/dbf87d65216ff4a3718fef11d8f2034b8cfec86c/benchmarks/optimization/kubernetes-comparison/2026-09-11-container-linux-8b0441f) |
| Docker dependency and other compacted optimization inputs | [Original packages](https://github.com/KirilsTurkins/latent-service-fabric/tree/a432c51f9ed0a4eaf55473d80122bbb8e5a419cf/benchmarks/optimization) and [file inventory](https://github.com/KirilsTurkins/latent-service-fabric/blob/dbf87d65216ff4a3718fef11d8f2034b8cfec86c/benchmarks/optimization/retention.json) |

## Restore a package

Run these commands from the repository root in Bash with Git, tar and
the documented Python dependencies. Use a fresh directory with room for
the archive and its extracted files. Fetch a storage commit only if missing.
The validator reads the supplied files and checks their contents against
the package manifest, source identities and original outcomes.

```sh
set -euo pipefail
reports=dbf87d65216ff4a3718fef11d8f2034b8cfec86c
archives=a432c51f9ed0a4eaf55473d80122bbb8e5a419cf
destination=$(mktemp -d)
restore_benchmark() {
  local revision=$1 package=$2
  git cat-file -e "$revision^{commit}" 2>/dev/null || \
    git fetch --filter=blob:none --depth=1 origin "$revision"
  test ! -e "$destination/$package"
  git archive --format=tar "$revision" "$package" | tar -xf - -C "$destination"
}
paired=benchmarks/phase1/paired/2026-09-08-container-linux-e7e06f7
restore_benchmark "$reports" "$paired"
python3 tools/validate_phase1_archive.py "$destination/$paired"
```

## Replay the deployment comparison

Continue in the same shell. The Kubernetes measurement used a particular
Docker run. Restore both complete packages before replay.

```sh
docker=benchmarks/optimization/docker-comparison/2026-09-11-container-linux-a56a6dc
kube=benchmarks/optimization/kubernetes-comparison/2026-09-11-container-linux-8b0441f
restore_benchmark "$archives" "$docker"
restore_benchmark "$reports" "$kube"
python3 tools/validate_phase1_archive.py "$destination/$kube" \
  --docker-package "$destination/$docker"
```

For other experiments, use the package path and validator from the linked
report. Preserve the outcome of each attempt, including failures. A checksum
or an aggregate alone cannot establish that a replay passed. If an input
is missing, stop and identify it before interpreting results.

## Compare measurement inputs

Use the [measurement validator](../../tools/validate_phase1_evidence.py) on a
raw file, suite, aggregate or comparison when you already have the extracted
files. The [comparison tool](../../tools/compare_phase1_evidence.py) writes a
new comparison beside the candidate aggregate and retains the calibration
reference. The [calibration fixture](../../tools/tests/fixtures/calibration-reference.json)
keeps the original aggregate byte for byte. It supports comparisons that
only require the aggregate. For matched warm populations, restore the raw
files and the matching verifier from the linked calibration revision.
Supply its original run directory. An incompatible measurement has no delta.

## Frozen resource workload

The [dormant deployment workload](../../benchmarks/phase2/resource-profile.txt)
is a hash-bound input to the resource collector. Measure a new run with
the matching collector revision.
