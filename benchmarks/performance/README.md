# Compare standalone performance

Use `python3 -m tools.performance plan` from the repository root to inspect the
[workload definition](standalone-v1.json), payload identities, reference commit
and targets. Changing any input creates a new comparison. The older
[optimization driver](../optimization/README.md) still accepts its original
plans. Only the new paced schedule uses client plan v2.

## Run a comparison

For a quick correctness check on Linux, run
`python3 tools/run_optimization_benchmarks.py --profile smoke`. Its scheduled
checks reuse the debug binaries and component in that job. They require correct
answers, exact offer counts, no outstanding activations and clean shutdown.
Wall time is informational. This job never writes a baseline or a release.

For measurements use Python 3.11 or later, the repository toolchain,
`wasm32-unknown-unknown`, wasm-tools and two clean, independent checkouts on the
same filesystem. Run the candidate's driver on both arms. Use eight physical
cores with no competing workload. The first four distinct cores serve the node,
the next four serve the client. The node has four cells, two runtime workers,
two control workers, queue capacity 64 and four prepared entries. Use a private
delegated cgroup v2 subtree with CPU, memory and PID controllers. Start the
runner in a client leaf with 4 GiB available. It must be able to create a
sibling, move itself between leaves and set limits on the new leaf. The runner
creates and removes one node leaf per arm with a 4 GiB limit, no swap and at
most 160 tasks. No process in an unrelated group is moved.

```sh
runs=$(mktemp -d)
ref=$runs/beta1
git worktree add --detach "$ref" 72f02e3405c504370c7175750ec996f8f0dee578
python3 -m tools.performance calibrate --reference "$ref" --output "$runs/cal.json"
python3 -m tools.performance repeat --reference "$ref" --calibration "$runs/cal.json" \
    --reuse --output "$runs/repeat.json"
python3 -m tools.performance controls --reference "$ref" --reuse --enforce \
    --output "$runs/controls.json"
python3 -m tools.performance full --reference "$ref" --candidate "$PWD" \
    --calibration "$runs/cal.json" --output "$runs/paired.json"
```

The first run builds clean release binaries from the locked sources and records
hashes, compiler, profile, feature choice and source tree. Use `--reuse` only
with trusted local outputs of a completed build. It rechecks source and files.
Do not use a cache or receipt supplied by an untrusted PR. A changed compiler,
boot, host, driver or reference invalidates a comparison. The source-built
fixtures are local benchmark publications. Run installed, signed products
separately before making product claims. Keep outputs private and follow the
[retention rules](../../docs/testing/benchmark-retention.md).

## Count work

Echo and Transform share the same single-tenant authenticated Invoke endpoint,
one reusable tonic channel, one service, a 1 s budget and the payloads and
expected answers from the shared Rust workload. Transform carries a record with
a label, 1,024 bytes and 64 integers. The HTTP case uses 32 persistent
HTTP/1.1 connections and the real web-contract component. It posts
`{"name":"Browser"}` to `http://web.example.test/api/greeting` on a private
loopback listener. A valid reply needs the exact JSON greeting, authenticated
principal, JSON type, no-store policy and a fresh guest activation ID. There is
no response-cache policy. No automatic retries run in these windows.

After 300 warm-ups, schedule 10,000 arrivals at integer nanosecond offsets from
a single monotonic origin. Start times never move to accommodate the server.
At most 64 RPCs and 32 HTTP exchanges can be outstanding. Count late answers,
missed sends, transport loss, explicit failures and wrong replies separately.
For the nearest-rank percentiles use the intended send through the complete
response, including generator delay. Only verified on-time successes contribute
finite observations. Failures occupy the slow end of the population. Report
the observed successful distribution separately. Divide useful completions by
the longer of planned duration and actual drain.

A stable window requires 99.9% useful offers, no wrong answer, sender p99 at
most 500 µs, a drain of at most 1 s and p99 at most 5 ms for Echo and HTTP or
10 ms for Transform. Reject a monotone increase of more than four outstanding
requests between the first and fourth quarter boundaries. The bounded search
expands by 20% from the declared hint, then bisects to 5%. Require a passing
lower neighbour and a failing upper neighbour. An upper trial limited by
the driver is inconclusive. The controls include separate native Rust handlers
with the same inputs and transport. They omit guest isolation, runtime routing
and capability checks. They indicate driver headroom, never the denominator.

Freeze floor(60% × median of at least three valid reference boundaries) per
case. Measure that fixed load first on every fresh arm. Repeat the reference
against itself to assess noise before comparing a candidate. Use at least five
independent pairs, reversing order on every odd pair. Preserve every failed
search. Exclude an entire pair only for identified measurement faults, never
a product failure. Each retained pair needs both arms and matching limits.
Investigate uncertain boundaries on a quiet host.

## Interpret results

The score command consumes compact observations as exercised by
[the deterministic examples](../../tools/tests/test_performance.py).
Use `python3 -m tools.performance score --input "$runs/results.json"`.
The scorer divides candidate by reference within each pair, takes the median
of those ratios per case and the equal-weight geometric mean across cases
for each metric and host. It reports the observed range and the effect of
omitting each pair once. Sensitivity crossing a target is inconclusive.
A 10% loss in an individual primary case, CPU per useful result or peak charged
memory is the maximum tolerated. CPU and memory are compared at matched work,
including equal warm-up windows. Check shutdown separately. A warm-only result cannot
pass the complete scorecard.

For portable starts use the first checked Rust and Java greeting after a ready
node with installed portable bytes and empty native and prepared caches.
Repeat with a fresh process. Report readiness, deployment and AOT separately.
For immediate redb durability use independent counters and count only unique
confirmed increments. The fresh-read mix contains three queries per write.
Reopen the store and resolve the original results before scoring. For developer
workflows use six installed greeting projects on each host independently.
Start at fresh process launch and stop after the correct new answer and exit.
Keep the backend running. Exclude downloads and first builds. Report unchanged
and isolated handler edits separately.

## Locate a delay

Run the following separately from the scored pair. The diagnostic build uses
the same binary for disabled, 1-in-64 and full observation. Optional
`--perf /path/to/perf` and `--heaptrack /path/to/libheaptrack_preload.so` runs
use installed local tools. Without them the unprivileged process counters,
stage spans and current resource samples remain available.

```sh
python3 -m tools.performance profile --reference "$ref" --candidate "$PWD" \
    --enforce --output "$runs/profile.json"
```

Each public attempt joins by batch and index. Other requests use process-local
opaque IDs. Match durations across clocks, never timestamps. Wire ownership
contains admission and execution. Observer intervals can occur inside any
of those stages. Backend setup, guest, post-return and reclamation come from
the Wasmtime invocation timers. Host imports are inside guest time. Concurrent
children and deferred cleanup may outlive their parent. Do not add these
overlapping intervals. Missing measurements are unknown. Zero is observed.
An `AsyncChild` record links a parent to an opaque child key. The summary
counts edges even if the child was sampled out. `PrepareHit`, `CompileLeader`
and `CompileFollower` identify the outcome of each compiler acquisition.
`WaiterDelivery` can include `JobDelay` and worker time. The worker spans
repository reads, integrity checks, Wasmtime component construction
(`TranslationAndCodegen`) and linking. Worker completion can follow the
last waiter's cancellation. `ResolveRetry` counts admission retries against
the original pinned selection.

The transport residual includes both network directions and client processing.
Inspect contention, overflow and unattributed counts before interpreting tails.
No payloads or credentials go into the stage buffer. The node writes it only
after owners stop. CPU, faults and RSS are process or cgroup totals. Live
thread scheduling counters exclude threads that have already exited.
