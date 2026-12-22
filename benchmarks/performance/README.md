# Compare standalone performance

Use `python3 -m tools.performance plan` from the repository root to inspect the
[workload definition](standalone-v1.json), payload identities, reference commit
and targets. Changing any input creates a new comparison. The
[optimization driver](../optimization/README.md) accepts its fixed client plans.
The paced schedule uses client plan v2. To investigate a slow call, start
with the [symptom table](../../docs/testing/resource-measurement.md#find-the-slow-step).

## Run a comparison

For a quick correctness check on Linux, use `make benchmark-smoke` or run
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

Build once in the normal build environment. Set `runs` to an absolute,
private directory on the benchmark filesystem. On machines with a small
temporary filesystem, pass a suitable directory to `mktemp`.

```sh
runs=$(mktemp -d)
ref=$runs/beta1
git worktree add --detach "$ref" 72f02e3405c504370c7175750ec996f8f0dee578
python3 -m tools.performance prepare --reference "$ref"
```

Start the measurement shell in the delegated client leaf with the same
working directory, `runs` and `ref`. The client and node task limits apply
during the comparison. Compiling a whole workspace inside the client leaf
can starve the linker of threads. The smaller counter fixture limits its
build cores and restores the original affinity before measuring.

```sh
python3 -m tools.performance calibrate --reuse --reference "$ref" --output "$runs/cal.json"
python3 -m tools.performance repeat --reference "$ref" --calibration "$runs/cal.json" \
    --reuse --output "$runs/repeat.json"
python3 -m tools.performance controls --reference "$ref" --reuse --enforce \
    --output "$runs/controls.json"
python3 -m tools.performance full --reference "$ref" --reuse --candidate "$PWD" \
    --calibration "$runs/cal.json" --output "$runs/paired.json"
```

The preparation step builds clean release binaries from the locked sources and records
hashes, compiler, profile, feature choice and source tree. Use `--reuse` only
with trusted local outputs of a completed build. It rechecks source and files.
Do not use a cache or receipt supplied by an untrusted PR. A changed compiler,
boot, host, driver or reference invalidates a comparison. The source-built
fixtures are local benchmark publications. Run installed, signed products
separately before making product claims. After all comparisons finish,
check that `git -C "$ref" status --short` is empty, then remove the reference
checkout with `git worktree remove "$ref"`. Keep outputs private and follow the
[retention rules](../../docs/testing/benchmark-retention.md).

For an installed comparison, add `--runtime-package "$runtime"` to
`prepare`, `full`, `state` and `portable`. Supply the root of a **verified** native
candidate extracted from the same commit, with `bin/latentd` beneath it.
The harness checks provenance and all three binary digests against the
installation and source. These checks complement the publisher verification.
Development test packages and differing toolchains are refused. The control
continues to use the locked beta.1 source build.

Choose one engine configuration before starting. Omit `--engine` for
unchanged settings. To test the startup-oriented configuration, add
`--engine latency` to **all three** comparisons. This selects
`engine.optimization = "fast-compile"` and the bounded pooling allocator
for multi-cell workloads. Single-cell nodes use on-demand allocation to avoid
pool setup on the first call. Java always requires the on-demand allocator.
The candidate identity records the choice. Mixing choices invalidates
the combined score. The CPU, memory, worker, cell and cache ceilings stay
fixed. Check compute-heavy workloads with both compiler choices before
adopting the setting for other applications.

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
a product failure. Repeat the same pair order after a saturated generator
or a contradictory boundary (a failed lower neighbour or confirmation).
Keep both arms in `invalid_pairs` and stop after three replacement pairs
per campaign. An incorrect result or a fixed-load product failure stops
the run. Each retained pair needs both arms and matching limits.
Investigate uncertain boundaries on a quiet host.

For separate warm campaigns, decide before collecting any candidate
results to run one campaign per workload. Pass `--cases echo`,
`--cases transform` and `--cases http` to three otherwise identical
`full` commands, with a different output path for each. Use the same
boot, placement, calibration, signed node and comparison driver. Join
the complete campaigns for the warm summary and the final comparison.

```sh
python3 -m tools.performance.join --echo "$runs/echo.json" \
  --transform "$runs/transform.json" --http "$runs/http.json" \
  --output "$runs/paired.json"
```

The same limit of three replacement pairs applies to each campaign.
Keep the first complete result for every case, including all excluded pairs.
Do not extract successful pairs from an interrupted campaign, mix subsets
from different runs or discard a completed comparison that misses a target.
A fixed-load product failure still requires investigation. A single case
is a partial measurement. The join checks provenance, arm order, sample
counts, exclusions and service limits before scoring the warm family.

## Interpret results

The score command consumes compact observations as exercised by
[the deterministic examples](../../tools/tests/test_performance.py).
Use `python3 -m tools.performance score --input "$runs/results.json"`.
Append `--markdown` to `score` or `combine` for one table of per-case results,
including the absolute CPU and memory figures at matched work. The table
shows medians of the per-window percentiles. Counts add useful completions
and offers across retained pairs. The first run of the developer command
includes the build on a fresh project with the kit already installed.
A dash means no distribution was measured or retained for that field.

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

For a generic component, follow `InstancePermit`, `DecodeInput`,
`HostState`, `StoreCreate`, `StoreLimits`, `Instantiate` and `ExportLookup`
to separate setup costs. `CallAndPostReturn` includes the guest, any
host calls and Wasmtime's completion work. `EncodeResult`, `StoreDrop`
and `ReuseProof` distinguish output conversion from physical retirement.
Pooling can reuse a slot only after retirement. Each call gets fresh
guest state. A failed operation may end before later spans start.

### Probe a shared HTTP/2 channel

Use the same baseline checkout and isolated CPU and memory groups as the
scheduled run. Both trees need built node binaries. This control uses the
reference capsules and the same release-mode client in both directions.

```bash
cargo build --locked --release -p latent-optimization-bench --bin optimization-transport
python3 -m tools.performance.transport --reference "$ref" --candidate "$PWD" \
  --client target/release/optimization-transport --engine latency --enforce \
  --output "$runs/transport.json"
```

The client opens a 16 KiB stream window for a 96 KiB Echo. It checks 64 replies
to another principal on that connection before reading the large body, then
repeats and drops the unread stream. It also checks malformed, cross-tenant
and expired requests, times new connections, and interrupts compute calls.
Each interruption records the next tenant's successful reply separately from
the observation of terminal resource use. This includes polling time. A
completion racing cancellation stays in the inventory and contributes no
cancellation sample. Inspect the final cell counts before using these timings.

The status comparison runs 128 alternating, authenticated Echo calls per
arm. In the second arm each call overlaps three readers of the preceding
terminal result and a lookup from the other tenant that must return no
record. The three authorized results must agree on identity, disposition,
timestamps and final consumption. `readerBatchMs` ends at the slowest of
the four status RPCs. The ordinary and observed columns time Echo alone.

## Installed developer loop

Use the [packaged qualification workflow](../../.github/workflows/developer-packaged-qualification.yml)
at the approved development revision. Supply the same two independent
candidate policies and successful publisher run IDs as for the
[installation schedule](../../docs/development/packaged-developer-qualification.md).
Choose `applications-performance` and leave `performance_guest` at `all`.
A single language can be selected for troubleshooting. This optional schedule
runs only on an explicit dispatch.

Each of the twelve jobs installs the pinned beta.1 release wheel and the
candidate wheel into separate environments on one runner. Linux uses clean
Ubuntu accounts. Windows uses a short store path and the installed WSL2
backend. Both arms use the product's own authenticated toolkit selection.
The release wheel refers to the published developer tools at
`a698aa1e92ce23fed6dbc3adcf15567f5a2408e7`. The reference node source remains
the beta.1 release tag. Each language keeps its own runner through all five
pairs. Never pair data from different jobs.

Each arm creates a fresh greeting, compiles it, receives its first answer
and verifies the installed toolkit before timing. Use the existing backend
with offline, fresh foreground processes. Time unchanged `lsf run` and
`lsf invoke` separately. For the edit, substitute `Howdy` for `Hello`, flush
the file, restore its timestamp and run again. Check the exact response,
build key and component digest. Include all pre-dispatch decisions and stop
the timer after process exit. Report setup, first build and cleanup separately.
A changed command must rebuild. An unchanged command must reuse its build.

For a new revision on Linux or WSL2, an updated helper can check the
expected parent installation while holding its controller lock. The
request binds the original owner, loopback address, compiler selection
and both manifests. The helper inspects the installed files once and
rejects a mismatch before reserving a child. On resume or with an older
helper the launcher still requests parent status separately. The child
gets its own status check before the build in both cases.

With `LSF_TIMINGS=1`, the installed controller also reports successful
`lsf.work` counters to standard error. The application benchmark groups
them under `controllerWork`. The two request counters measure encoded RPC
bodies separately for the foreground pipe and one-shot helpers. Session
starts count accepted handshakes. Snapshot file counts and bytes cover
the unencoded file contents sent by the build controller. Verified files
count completed controller-side inventory passes, including rechecks. These
are overlapping measures of logical work. They exclude transport framing
and any hashing done in a separate guest process. The `stop` timing measures
the shutdown request. Compare total command time separately. An absent
counter in an older installation is unknown.

For a closed, single-threaded C project with the default headers and no
dependency graph, the installed compiler links the WASI reactor startup
object, libc, Zig C support and compiler runtime from the signed kit. The kit
builder compiles those four inputs with the pinned Zig distribution. Each
build records and rechecks their digests and recompiles the application and
its bindings. The original source toolchain remains available for captured
dependencies, other profiles and standalone builds. No application object or
Zig cache is shared between projects.

For offline Java builds without additional application inputs, a short
`javac` invocation can collect the classes for method analysis. Only the
three pinned TeaVM API jars are on its classpath. Gradle and TeaVM still
compile the actual guest. The tooling compares the names and digests of
every class before reporting the method analysis. Activation checkpoints
continue to use the original Gradle classes task.

For a Rust project that only exports the generated service, the installed
compiler can use its pinned `wit-bindgen` CLI to emit the export bindings.
It compiles the locked runtime crate without the host procedural macro
graph. This keeps edits independent of paths left by an earlier build.
The source snapshot retains the original manifest and handler. The build
observation separately identifies the projected manifest, generated bindings
and compiler input module. A changed input fails the final check. Custom
bindings, SDK imports, additional source files, captured dependencies and
special runtime profiles keep their original compiler path.

On Linux the observer samples the isolated account's total live resident
bytes and CPU ticks every 20 ms, including detached helper processes. CPU
uses the larger of cumulative observed ticks and waited child time. Windows
adds job-object CPU and peak committed bytes to the WSL observation. The
resident sample is an estimate. It can miss short peaks and count shared
pages more than once. Windows and guest peaks can occur at different
instants. These figures describe a single installed command. The standalone
node comparison uses kernel cgroup accounting.

Download the twelve `application-*` artifacts into separate directories
under one folder. Score the developer cases or supply all three raw
standalone campaigns from the same source to build the complete comparison.
Use one driver build for warm, state and portable workloads. Keep the
installed command conductor identical across both developer hosts. The
scorer rejects a change within either group even if both arms of each
individual pair used matching tools.

```sh
python3 -m tools.performance combine --applications "$runs/apps" --output "$runs/loops.json"
python3 -m tools.performance combine --applications "$runs/apps" \
  --campaigns "$runs/paired.json" "$runs/state.json" "$runs/first.json" --output "$runs/results.json"
python3 -m tools.performance score --input "$runs/results.json"
```

## Installed cold starts

Use the verified beta.1 developer installation to build and run the stock
`hello-rust` and `hello-java` greeting projects once with test trust. Use
`lsf stop` for each and pass the two private workspace directories from
`~/.lsf-dev/r` while the test signatures remain valid. Keep the two
installations and service names unchanged throughout the run.

```sh
python3 -m tools.performance portable --reference "$ref" --reuse --candidate "$PWD" \
  --rust "$rust_workspace" --java "$java_workspace" --pairs 5 --output "$runs/first.json"
```

Every arm takes a lock on the stopped test runtime, copies its data into
a private temporary directory and starts a fresh process with its original
limits. The local greeting uses one standard cell per installation. The
prepared cache must be empty and isolated AOT disabled. The host page cache
can be warm. The client establishes its channel before timing one invocation.
The interval covers dispatch through receipt, including compilation. The
driver verifies the activation, digest, exact greeting value and deadline.
The second invocation checks prepared reuse. Startup, connection and prepared
latency are separate observations. Compare paired medians for the first
invocation across independent resets.

### Compete for one cold compiler

Run this diagnostic with the ordinary four-entry cache, one preparation
slot and eight authenticated first requests. The two arms use the same
driver and capsules. Each runs in a fresh process in both orders.

```sh
cargo build --locked --release -p latent-optimization-bench --bin optimization-transport --bin optimization-client
python3 -m tools.performance.cold_burst --reference "$ref/target/release" \
  --candidate "$PWD/target/release" --driver "$PWD/target/release/optimization-client" \
  --capsules "$ref/target/capsules" --engine latency --output "$runs/cold-burst.json"
```

A separate tenant offers 120 prepared Echo requests/s for two seconds.
After 350 ms the transport driver issues eight calls on one established
channel for one key or eight distinct keys. Each tenant has its own caller and component
identity. Cache growth plus evictions counts completed insertions.
Misses alone include unsuccessful lookups. Keep each refusal in the
burst results. The separate sequential pass compares eight useful
answers, including any eviction work, followed by 50 quiet-tenant
requests and an empty admission and preparation check.

### Check isolated native reuse separately

On Linux x86-64 the following diagnostic creates a private key and cache
inside a temporary copy. It checks the original publication on every
restart. Only a host audit hit for that exact component qualifies as a
persistent hit. After the second process stops it withholds the private
blob, checks bounded recompilation and requires a hit on the fourth launch.
The source workspace is never modified. The second call in each process
uses the prepared entry.

```sh
python3 -m tools.performance.aot --source "$rust_workspace" --language rust \
  --node "$runtime/bin/latentd" --compiler "$runtime/bin/latent-aot-compiler" \
  --control "$ref/target/release/latent" --client "$PWD/target/release/optimization-client" \
  --output "$runs/native.json"
```

## Durable commands and fresh reads

Use a verified beta.1 developer runtime with the native compiler and example
files. Set `installation` to the absolute path of its `runtime/current` directory.
Use the beta.1 developer installation even when `runtime` names a newer
standalone package. In the candidate checkout build the test fixture helper and
the contract generator. The same Linux storage and CPU placement requirements
apply. Use a protected local filesystem supported by the installed node.
The benchmark needs no system installation or privileged service.

```sh
cargo build --release --locked --manifest-path tools/native-fixture/Cargo.toml
cargo build --release --locked -p latent-packaging --example capsule_contracts
python3 -m tools.performance state --reference "$ref" --reuse --candidate "$PWD" \
  --installation "$installation" --pairs 5 --output "$runs/state.json"
```

For a local breakdown, keep the same helper and contract generator.
Build the instrumented node in a separate target directory. The control
CLI and the persistent application client remain ordinary release builds.

```sh
cargo build --locked --release -p latent --bin latent -p latent-optimization-bench --bin optimization-state
cargo build --locked --release -p latentd --bin latentd --features measurement-stages --target-dir target/trace
python3 -m tools.performance.state_trace --installation "$installation" \
  --node target/trace/release/latentd --control target/release/latent \
  --rate 65 --offers 256 --output "$runs/transaction-stages.json"
```

This runs command, read-only and mixed windows. Only the command-only
rate changes with `--rate`. Set `--offers` to a multiple of four from
64 to 2,048. The command-only window stops at 1,024 offers to stay within
the same retained-history budget as the scored comparison. Through 512
offers the node traces every activation. Longer windows sample by a
process-local hash of the activation ID. The reported stride grows to
four at 2,048 offers. This avoids always sampling the write in the
four-request cycle. Inspect the event counts and any contention losses.
The tool rejects an overflowing trace. The client still counts every
offer and excludes the 16 warmup commands. Stage summaries can include
warmup commits even in the read-only window. Per-event and per-activation
distributions answer different questions. Overlapping spans are not additive.

- Compare `TxTurn` and `StoreQueue` before attributing a delay to storage.
  The former waits briefly for a preceding unkeyed publication. The latter
  measures queue residence until a worker starts or rejects that job.
- A fresh query checks the namespace inside the opening job. Its
  `TxHostOpen` includes `TxNamespace`. A command checks its namespace
  separately before publication. Compare `TxRetire` for the cleanup cost.
  `TxPrepareClaim` and `TxPrepareResult` include envelope construction.
- Each successful ordinary write publishes its claim and its completion
  separately. `StoreBatchBytes` counts logical key and value bytes checked
  or mutated. `StoreApply` includes the optimistic comparisons.
  `StoreCommit` measures the entire immediate redb commit, including sync.
  Checkpoint callbacks and the live acceptance fence have separate timers.

These timings help diagnose a slow window. Use the uninstrumented,
restart-checked comparison for a capacity or latency claim.

The runner builds [the counter](counter/component.rs) with the maintained
Rust SDK. Before each pair it signs those same bytes under fresh one-hour
test trust and provisions an empty namespace shared by the two arms as a
read-only starting point.
Use enough disk for the toolchain, two store copies and the audit journal.
Each arm starts from a fresh private copy. Provisioning, preparation,
retirement, restart and durable lookup are reported separately from the
arrival window. Expiry or a missing recovery result invalidates the run.
The benchmark retains immediate redb durability, a 256 MiB physical ceiling
and one writer. It allows 64 MiB logical data, 8,192 retained result rows,
48 MiB for result bytes and 32 MiB for recovery. The shipped starter and
35-command installation check keep their own budgets.

The client uses application credentials, one persistent channel, two client
workers, up to 16 outstanding calls and a 20 s deadline. It increments each of
16 independent eight-byte little-endian counters once before measurement.
Seed keys are `perf-seed-00000` through `perf-seed-00015`. Subsequent keys use
`perf-command-` with the five-digit arrival index. Entities here are logical
application keys within one namespace. They do not select runtime entity lanes.

* Capacity uses 1,024 new command offers. The key is
  `(1771 + 7 * index) % 16`. Start at 55/s, search within 10–350/s and check
  the two neighbouring rates. Repeat the selected window from an empty
  namespace for the restart audit. Count only unique timely commits.
  Use an additional matched 40/s command window for CPU and memory.
* The mixed trace has 2,048 offers at 40/s. Each group starts with a write
  and follows with three reads. Replace the index in the key formula with
  `group + 5 * slot` using zero-based groups and slots. Each read carries
  the newest view token the client has observed. The query p99 includes
  unsuccessful reads in the slow end of the population.
* Separate diagnostics cover one contended key, read-only traffic and a
  reply discarded at the client boundary after a confirmed commit. After
  reopening, the client looks up the original, replays its key, changes the
  input on that key and submits the same stale absent-key edit twice. The
  original remains the only mutation. An aborted command can retain metadata.
* The contention control releases three or seven identical commands and
  an unrelated query together. Count the original, returned replays and
  bounded refusals separately. An absent-key edit then fails against the
  committed key. The client submits an explicit retry with the proven abort
  and repeats the same retry identity. The two aborts must belong to the same
  command with distinct fences. The repeated retry must select attempt two.
  Final reads must still return one and zero. These calls earn no capacity credit.

The independent model checks every value against the returned generation,
including reads overlapping writes. A successful command must have its own
digest and version. A conflict can count only as a miss with no retained
command. Recovery reads must reproduce every successful identity, one replay
and the final 16 counts without changing command or effect counts. The
operator token and raw replies remain inside the disposable workspace.

### Check fresh reads and scans

```sh
LSF_MEASURE_STATE_SCANS=1 cargo test --release --locked -p latent-state --lib \
  fresh_reads_cover_point_size -- --nocapture
```

This storage diagnostic keeps an old view open across commits, checks it
remains empty and times fresh views over the new data. Each `fresh-read`
line gives the case, count, logical read charge per session, elapsed
nanoseconds, p50 and p99 in nanoseconds. Compare like-sized views. The
96-key scans cover one wide page and twelve eight-entry pages. Logical
charges must match even when fewer buffers are allocated. Use the installed
trace above for queuing, minimum versions and concurrent command latency.

### Recover a transactional JetStream delivery

Use the same Linux installation, counter build prerequisites and test signer
as the signed state trials. Supply the reviewed NATS Server 2.14.6 Linux
x86-64 archive. Only run this on a disposable test host.

```sh
python3 -m tools.performance.inbox --installation "$installation" \
  --node "$PWD/target/release/latentd" --control "$ref/target/release/latent" \
  --archive "$archive" --signer "$kit/sdk/bin/capsule-test-signer" \
  --output "$runs/inbox.json"
```

The test enrolls a fresh source, publishes a single increment of seven
and withholds the broker permission to acknowledge it. It reads the new
value through the application credential and checks the retained commit
after stopping. It restores that permission on the same durable consumer
and restarts both owners. Expect two deliveries, one backend start, one
recovered result and a final value of seven. A stopped-node inspection
checks both acknowledgement positions and the original attempt.

The local intervals end at an observed reply. They include client work and
polling. Restart time excludes the required stopped-node lease wait. The
delivery-error count includes an outstanding pull cancelled during shutdown.
The last delivery must independently report the expected disposition.

### Exercise the installed Order Draft

On Linux x86-64, use a private, disposable LSF state root with a verified
transaction kit for the requested language. Run from the repository root
with the matching Python toolchain and the installed `lsf` on PATH. Supply
the pinned Linux amd64 NATS Server 2.14.6 archive. The driver checks the
archive and executable against the packaged transaction example.

```sh
umask 077
lsf restore --lang c --template order-draft --state-root "$STORE" --from "$INPUTS" --offline --json
python3 -m tools.performance.draft --store "$STORE" --language c \
  --archive "$NATS_ARCHIVE" --disconnect --backlog --output "$runs/draft.json"
```

This creates a temporary signed test workspace, local credentials, two
loopback TLS recipients and an empty namespace. The driver compiles the
maintained counter for configuration inspection and then builds the Order
Draft against those exact destinations. Both builds, deployment, CLI startup,
reopen and removal are part of the application time. Keep these separate
from the storage-only comparison.

Two application clients edit the same absent draft with different unit
counts. Exactly one commits. A confirmed abort, a declared rejection and a
same-key replay must leave no extra revision or delivery. `--disconnect`
loses the HTTPS reply after acceptance. `--backlog` holds eight effects
across a paused restart, resumes delivery and issues another edit and
fresh query. The check links each stored payload and idempotency key to
the original command. The first edit and the additional backlog have
separate counts.

`commitToRecordMillis` is the difference between persisted timestamps.
It includes paused time. `resumeThroughObservationNs` uses a monotonic
clock and includes the foreground edit, query and receipt lookups.
Neither is a wire-only round trip. Compare the same kit, provider
settings and flags in each run, and use a separate output file each time.

For foreground latency, use `--foreground --disconnect` on a Linux host
with access to its own child processes under `/proc`. This includes the
paused restart. In eight fresh installations of the example, the HTTPS
peer waits 120 ms before replying to a POST. The JetStream peer does not
wait. Each session resumes with eight effects pending, then serially
edits and queries the draft 14 times while the dispatcher drains. Each
successful edit creates two more effects. Use the same input archive,
credentials policy and kit throughout.

The p50, p95 and p99 use all 112 live edits and all 112 fresh queries,
excluding the four paused updates per session. Timings include CLI launch.
Every session must reconcile the full history with both recipients.
`idleBefore` and `idleAfter` measure the entire node over two otherwise
quiet seconds before pausing and after drain. Divide `nodeTicks` by
`ticksPerSecond` to get CPU seconds. Tick resolution limits the precision
of small values.

To separate dispatcher work from recipient latency, use the two-tenant,
32-row protected-store control on its own.

```sh
LSF_EFFECT_TIMINGS=1 cargo test --locked --release -p latent-effects --lib --features measurement-stages backlogged_receipts_progress -- --nocapture --test-threads=1
```

`EffectDueLag` is the difference between persisted eligibility and the
worker's observed wall time, at millisecond resolution. The unit fixture
holds this age at 25 ms. Use installed backlog ages for actual elapsed
delay. Other stages use a monotonic clock. `EffectClaim` includes payload
pinning and the claim write. `EffectAdmit` includes the send marker.
`EffectDelivery` covers the adapter future. `EffectReceipt` includes
queueing and persistence, with each persistence attempt timed separately.
Retries share one process-local effect key. Counters in the stage header
show missing observations. Only the installed test contacts both real peers.

## Catalog, web and provider workloads

Use release-mode test executables from the selected checkout. Obtain their
paths from the Cargo JSON build records with `cargo test --locked --release
--no-run --message-format=json`. Select the target named below. Use the same
test driver on both trees when the control predates the test. Record that
test-only patch with the source revision. Keep output outside the checkout.

| Target | Workload |
| --- | --- |
| `latentd` library | `python3 -m tools.performance.catalog --binary "$NODE_TEST" --revision "$REV" --variant candidate --echo "$ECHO" --shape distinct --profile full --output "$runs/catalog"` |
| `latent_http` library | `"$HTTP_TEST" --ignored --nocapture --test-threads=1 performance::` |
| `latent_local_blobs` library | `"$BLOB_TEST" --ignored --nocapture --test-threads=1 performance::` |
| `latent-oci`, test `registry` | `python3 -m tools.performance.registry --binary "$REGISTRY_TEST" --peer "$ZOT" --package "$JAVA_PACKAGE"` |
| `latent-wasmtime`, test `nats_triggers` | `python3 -m tools.performance.jetstream --archive "$NATS_ARCHIVE" --binary "$NATS_TEST" --suite timing` |

For the catalog use the same beta.1 echo component with both `control`
and `candidate`. Run `smoke` first, then both `distinct` and `shared` with
fresh output paths. Full scale means 100,000 deployment routes referencing
10,000 real publications, either distinct services or a single shared
service. Aliases let this exercise the large routing table within the
existing publication lifecycle budget. Inspect the initial and fresh-process
reopen summaries, collector samples and retained file counts separately.
A process total includes the workload after readiness.

The `lookup_us` entries split successful and missing targets by catalog size
and call type. For a lookup-only comparison on a 64-bit machine, run
`cargo test --locked --release -p latent-control-store --lib compare_route_searches -- --ignored --nocapture --test-threads=1`.
This compares the same compiled keys and sorted lookup in one process. It
allows 512 MiB of serialized state for the large synthetic table on both
paths. No production limit changes. Each optional shortcut occupies padding
in an existing route row. Lookup always checks the full key and falls back
to sorted search. Admission, policy and the final permission checks apply
to the selected revision as usual.

Add `--runtime "$BIN" --client "$CLIENT" --enforce` to launch a real node
and exercise the reopened catalog. Set `BIN` to the corresponding directory
containing `latentd` and `latent`, and use the same release-built
`optimization-client` for both runs. In `served.json`, `readyNs` and
`firstResponseNs` both start at process launch. The latter ends when the
parent observes the first RPC reply, including the client process start and
connection. Subsequent windows check the response, release digest and
generation/revision pair across one weight-only deployment change.
During the change, inspect `refusals` and `outcomes` on every window.
A refused attempt is counted against goodput and never retried. Node
inventory checks run before and after the edit so the control worker stays
available to the writer. Private credentials and data are discarded on exit.

The registry requires the pinned minimal Zot binary and a local test-only
SDK package. The event driver verifies the pinned Linux NATS archive,
runs an owned TLS peer and also accepts `--suite recovery`. Keep peer
latency, bytes and cache outcomes separate from handler throughput. The
streaming cases count bytes moved or copied at the host lowering boundary,
excluding the separate copy into guest memory. See the [Angular workflow](../../docs/testing/angular-reference-workflow.md)
for browser, uncached rendering and provider measurements.

For outbound calls, run this test in its own process. The optional
instrumentation adds clocks and stage summaries for attribution.

```sh
cargo test --locked --release -p latent-http --lib --features measurement-stages outbound_fixed_peer -- --ignored --nocapture --test-threads=1
```

Batches 1–5 use HTTP and 6–10 repeat the schedule with TLS. Each scheme
starts with fresh connections for 32-byte and 32 KiB bodies, repeats both
with reuse, then delays the peer by 5 ms for a 1 KiB response. Batch 11
alternates two authorized callers with required audit and a DNS record
that expires immediately. It checks the next resolution, later cache hits,
one TLS connection and the complete audit sequence. Use `total_ns` with
`useful` for throughput and `accepts` for connections. Dispatch includes
authorization and initial audit, connect includes TLS, and the wait for
headers includes the peer's delay. These times overlap.

To check simultaneous renders with distinct principals, run
`python3 -m tools.performance.render_tenants --bin "$runtime/bin" --fixture "$angular_fixture" --output "$runs/tenants.json"`.
Use a current signed fixture exported by `export_actual_angular_t1_fixtures`
and the matching runtime, CLI and compiler. A disposable node uses a
private policy copy for two tenants. Each operator publishes the same
component, prepares it, selects an independent route and checks that
the other publication stays hidden. Each origin serves one first page,
12 sequential and 12 concurrent requests. The driver checks every
rendered identity and script URL before reporting HTML bytes and times.
Use the normal single-tenant workflow for the foreign-origin refusal.

### Time a signed deployment through rollback

Use two directories containing matching release builds of `latent` and
`latentd`. Set `ZOT` to the minimal Linux peer above. Use absolute paths
and put the fresh test keys in a private temporary directory.

```bash
umask 077
trial=$(mktemp -d)
LSF_OPERATOR_FIXTURE_ROOT="$trial/signed" cargo test --locked --release \
  -p latent-policy --lib export_operator_workflow_fixture -- --ignored --test-threads=1
python3 -m tools.performance.delivery --fixture "$trial/signed" --peer "$ZOT" \
  --reference "$BEFORE" --candidate "$AFTER" --output "$trial/transfer.json"
```

Run promptly while the test signatures are fresh. Each pair uses a new
node and a local directory, authenticated loopback TLS or the same TLS
session path through a relay. The relay waits 3 ms per read of up to
16 KiB plus a 2 MiB/s byte charge. Its counters include TLS framing.
The driver checks all package and evidence bytes, both release pins and
route generations, then verifies the rollback receipt and first result
after restart. Times include CLI startup. It reports CLI child CPU and
block counts separately from the live node's Linux I/O counters. A
page-cache hit can have zero physical reads. The fixed clock lease wait
is outside reopen and first-call timings. Keep only the numeric output
and discard the temporary test credentials after the run.

Each local arm also issues three requests across each signed catalog
change and a fourth after acknowledgement. The sequence moves all traffic
to green and rolls back, adds a second deployment, changes its release
and weight, restores its original version and deletes it. A zero-weight
deployment is invalid. The 100% rollout exercises withdrawal instead.
Check `traffic` for the generations, releases and mutation time including
CLI startup. Before-and-after samples can span either generation while
the update is in progress. The post-acknowledgement sample must use the
new one. A lost delete response is reconciled by operation ID, and all
eight change receipts are checked again after restart.

## Mixed pressure and recovery

Use the same verified developer runtime and fixture binaries as the durable
campaign above. The driver installs one signed counter in a private temporary
directory, then starts each arm with an independent copy of the empty store.
The stateless node shares four physical cores, the 4 GiB cgroup and the
task limit with the separately authenticated counter node. The two
processes keep independent catalogs and credentials. This measures
competition on one host. It cannot attribute a scheduling delay in one
node to the other's internal queue.

```sh
python3 -m tools.performance.mixed --installation "$installation" \
  --reference "$ref/target/release" --node "$runtime/bin" --engine latency \
  --driver "$PWD/target/release" --capsules "$ref/target/capsules" \
  --peers 24 --schedule held-out --output "$runs/mixed.json"
```

Add `--candidate-first` and choose a new output file on the second run.
Use `--source` instead of `--installation` only for an existing stopped
test counter with the same empty namespace. Omit `--reference` for one arm.
Run with 5 and 24 RPC peers
in addition to the web tenant. The steady schedule uses Echo and the
held-out schedule uses Transform and a different order of cold tenants.
Three 20-second cycles ramp, hold traffic, churn four cache entries,
burst and recover. The counter competes at 24 requests/s and reopens for
an audit of all original results. `--smoke` runs two shorter cycles.
Resource deltas from overlapping callers include competing work. Do not
sum them or treat the process RSS high water as live guest memory.

Use `--dense --soak` on both arms for the sustained comparison. Before
the first request, `--dense` adds 1,000 distinct dormant services under
the last RPC tenant. Each gets the same executable code and a different
custom section. This profile sizes the release and deployment catalogs
for the full population and uses durable audit with 8,192 records on both
arms. Publishing and applying 1,000 services needs at least 4,000 audit
records. The development node’s in-memory journal fills after 128 services.
The driver checks the same inventory digest across arms, samples three
deployments before and after the traffic and never invokes them. Keep
the separate 100,000-service catalog test for measuring idle cost at scale.

`--soak` keeps the service node live for four rounds of three cycles,
at least four minutes of scheduled traffic per arm. Each round starts
a fresh counter from the original installation, audits it after restart
and checks the live service node for remaining work. Read the first round
and the three entries in `additional_rounds`. Compare their
`through_round_ns` (elapsed since the start of the first round), interval
results and after-cycle counts against `start` and `finish`. The same
cgroup limits, request deadlines, ownership checks and required follow-up
calls apply throughout. With `--smoke`, the dense population is eight
and the sustained run lasts two short rounds.

Each service snapshot records the cgroup total in `charged` and the
available `memory.stat` byte counters in `memory_bytes`. Compare `anon`,
`file` and `kernel` across recovery points to distinguish heap growth
from file caching or kernel allocations. The detailed fields overlap.
For example, dirty pages already appear in the file charge, and the
slab fields describe part of kernel memory. Use the total for guardrails.
On kernels without an optional counter its key is absent.

Read `quiet_worst` before comparing totals. An interval missing enough
on-time replies to estimate p99 ranks below every interval with a finite
p99. Each `recoveries` entry distinguishes a complete response count from
a stable window. `through_end_of_recovery_ns` spans the scheduled end of
the burst through the end of the recovery window, including drain and client
startup. It is an upper bound on observed recovery only when both tenants
are stable. `past_deadline` counts late completions of any kind.
`deadline_overshoot_us` covers only those late completions.
Check the after-cycle process counts and charged bytes alongside `owners`,
cache inventory, cell queues and pending effects. A larger address space
alone cannot identify a leaked instance. A nonempty service queue, active
or quarantined cell, pending preparation or failed follow-up fails the run.

To add a competing slow provider, build the release integration test
with `cargo test --locked --release -p latent-wasmtime --test streaming_http --no-run`.
Pass the printed test binary as `--stream-driver` on both runs. The runner
records its digest and starts a third process in the same constrained
group. A guest receives two body chunks and a trailer from a loopback
peer that pauses for 60 ms between chunks. The driver checks all 680
responses (128 with `--smoke`) and reports the scheduled start delay,
peer time and end-to-end time separately. Keep the driver fixed to
measure competition for host resources. Its calls do not pass through
either node's queue.

### Dynamic HTTP, static reads and response caching

```sh
cargo build --locked --release --manifest-path tools/native-fixture/Cargo.toml
cargo build --locked --release -p latent-packaging --example capsule_contracts
python3 -m tools.performance.http_controls --node "$ref/target/release" \
    --capsules "$ref/target/capsules" --output "$runs/http-reference.json"
python3 -m tools.performance.http_controls --node "$runtime/bin" --engine latency \
    --capsules "$ref/target/capsules" --output "$runs/http-installed.json"
export LSF_WEB_COMPONENT="$ref/target/capsules/web-contract/component.wasm"
cargo test --locked --release -p latentd --lib -- \
    http::assets::integration::performance:: http::tests::cache::performance:: \
    --include-ignored --test-threads=1 --nocapture
```

The control signs the web fixture under a disposable test-only policy and
requires package admission in both arms. The separate paced comparison keeps
the original development publication from the frozen calibration. The HTTP
control uses OpenSSL to create a disposable certificate with the
test origin as its subject alternative name. The client verifies this name
and certificate on the TLS listener. Each row starts new connections. The
first request on each connection includes setup. The timer stops after the
last HTTP response byte. Request and response counts refer to HTTP bytes
before TLS framing. Each reply needs a fresh activation, the expected
principal, both header values in order and the full body. A separate pair of
readers pauses for 15 ms after the first byte of a 256 KiB reply. The final
GET checks recovery. The control never contributes to the paced HTTP score.

The Rust cases report socket times, transferred bytes, guest starts and
cache occupancy. The static publication contains HTML, JavaScript, CSS and
an image. Conditional requests must return 304 with no payload. Parallel
reads use the same two exchange slots. The public route has a one-second
approval and a longer origin lifetime. Only the two hits may avoid a new
store. The personal cookie and expired request must execute again. Use the
maintained static site browser workflow for navigation across replacement,
rollback and revocation.

### Compare guest builds and node changes

In **Developer packaged qualification**, use `applications-guests` with
the same two approved development runs as the installed comparison. This
Linux schedule runs independently of the five developer timing pairs.
Select one language for diagnosis or all six for comparison. Each row in
`comparison.guests` identifies the compiled component and hashes of the
tested inputs and expected results, never a project path or credential.

For both greeting and shipping, the beta.1 component runs on both node
builds. The rebuilt component then runs on the same candidate node build.
Each process starts with an empty prepared cache. A stopped signed
installation retains its exact release and grants in a private copy.
Provider-free local projects use the verified kit signer and an isolated
test policy. The probe checks a cold success, two credential refusals,
a declared error and a successful retry, then alternates inputs for 100
calls. One cold miss and 102 hits are required. The build column includes
the first `lsf run` with its reported stage costs.

Report the nearest-rank p99 of `wallTimeMicros` per language alongside
fuel, guest peak bytes, prepared bytes and node CPU ticks converted to
nanoseconds. The separate `callerNs` and `windowNs` include one fresh
client process per call. Their throughput describes that serial client.
Portable components do not expose an equivalent first-instruction or
handler-entry clock in every language. Use the stage probe for engine
preparation, instance and teardown attribution. Child calls and outbound
requests are subsets of host calls.

In the same job, `comparison.orderDraft` records a separate end-to-end
trial for each installed toolkit. A new transaction project selects the
signed kit. Its verified helper builds the draft and counter inspector,
starts the private runtime and runs the same two-editor race against
private HTTPS and JetStream recipients. Each side must resolve an accepted
request whose reply was lost, verify fresh reads and replays, and drain
eight held effects across restart. The result includes the component,
helper and kit identities, build, deployment, observation and recovery
times. These two builds can differ. Use this row for the full installed
journey and the fixed greeting and shipping rows for node attribution.
After each restart the operator checks and prepares the original publication
before the next application request. Both the main result and the paused
backlog include this work in `restartNs`, with `restartPreparationNs` as an
overlapping breakdown. The application still uses its original caller and
request deadline. The backlog stays paused through preparation.

The C job also stores `foreground` on each side. Eight extra sessions
alternate which build goes first. They report the 112 live edits and
fresh reads per build separately from the four paused edits per session.
Compare node CPU ticks divided by clock frequency and elapsed seconds
before creating the backlog and after every acknowledgement. The
recipient delays and restarts are part of this test. They do not enter
the independent storage or warm request scores.
