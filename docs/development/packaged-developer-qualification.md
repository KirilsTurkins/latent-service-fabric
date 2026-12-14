# Packaged developer qualification

## Move a reviewed application to an offline build directory

In the development frontend, run `latent-dev dev dependencies` after reviewing
the application lock. The command works locally without a workspace or a
running node. It checks the native locks, captured objects, transformations,
declared resources and selected source files. It reports digests and counts
without printing repository URLs, package names, source paths or credentials.

```sh
latent-dev dev dependencies --project ./greeting
```

Save the reviewed `result.capture.lockDigest` as `REVIEWED_LOCK` and
`result.snapshot` as `REVIEWED_SNAPSHOT`. Use the same values at the
destination. For example, with an installed workspace in `WORKSPACE`, run

```sh
latent-dev dev dependencies --project ./greeting --expect-lock "$REVIEWED_LOCK" \
  --expect-snapshot "$REVIEWED_SNAPSHOT" --copy-to ./offline-greeting
latent-dev dev dependencies --project ./offline-greeting --expect-lock "$REVIEWED_LOCK" \
  --expect-snapshot "$REVIEWED_SNAPSHOT"
latent-dev dev trust --workspace "$WORKSPACE" --project ./offline-greeting \
  --expect-snapshot "$REVIEWED_SNAPSHOT"
latent-dev dev build --workspace "$WORKSPACE" --project ./offline-greeting \
  --expect-snapshot "$REVIEWED_SNAPSHOT"
```

The optional snapshot covers the project descriptor, selected source files and
captured inputs. An edit can leave the lock unchanged. If a command reports
`project-snapshot-identity-mismatch`, review the changed inputs before selecting
a new digest. Each check applies to that command only. Trust still applies to
the recipe and future source edits remain possible in watch mode.

With the installed Linux Rust tools, use `--offline-sdk` on `add`,
`update`, `remove`, `lock` and `resolve` for local libraries and crates
already shipped with the SDK. Each command copies the inventoried index
and archives into a fresh private Cargo home and sets Cargo's offline
mode. A missing crate fails resolution. Use the ordinary explicit fetch
workflow for other registry or Git sources. For example, with `TOOLS`
set to the authenticated installation directory, run

```sh
rust_capsule() { "$TOOLS/sdk/bin/python" -I -B "$TOOLS/recipe/tools/rust_capsule.py" "$@"; }
rust_capsule add ./greeting phrase --version 0.1.0 --path ./libraries/phrase --offline-sdk
rust_capsule lock ./greeting --offline-sdk
rust_capsule resolve ./greeting --candidate ./candidate.json --offline-sdk
```

Compiler bundles built with `--rust-thread-source` include the locked
`futures-executor` 0.3.31 thread pool and `futures-timer` 3.0.4.
For projects that opt into the worker runtime, the verified registry
archive for `futures-timer` selects the timer-enabled standard library.
A same-named local crate cannot switch the runtime. Projects without
that dependency keep the smaller worker image. The builder checks
the executor and timer against their runtime ports and verifies the
checksum of every archive against the platform and worker locks. The Rust
worker workflow uses `--offline-sdk` for all three reviewed revisions.
This keeps authoring offline even when adding a registry dependency.
The compiler still needs its separate Linux isolation namespace.

Inspect the candidate, then run `rust_capsule review-lock ./greeting
--candidate ./candidate.json --expect "$REVIEWED_CANDIDATE"` with its
reviewed SHA-256 digest. The disconnected Ubuntu schedule exercises this
path with two local crates and an embedded text resource. It moves the
originals aside, verifies the copied graph, and refuses a second copy
using an incorrect review digest. Its `separateOfflineAuthoring` entry
reports transfer only. Both container workspaces build the original
greeting because nested compiler mounts are outside the container profile.

The Windows schedule uses the authenticated WSL Rust tools to author a
second copy of this graph from the newcomer template. It returns only the
Cargo edits, dependency records and content-addressed objects to Windows.
The fixture allows up to 32,768 objects totaling 512 MiB and five edits
totaling 64 MiB. Both ends check the sizes independently. ZIP headers
have a separate allowance on the pipe. Windows checks each object against
its digest before writing the project.
After WSL removes the original crates, the installed frontend transfers the
project to a new directory. The old greeting's trust must be refused.
The conductor trusts the new recipe, checks the build against the transferred
snapshot and deploys that component under the trusted-local test profile.
Three node cases and a call returning `From local crates, Ada!` exercise the
new dependency. The `newcomerApplication.outsideProject` result is separate
from the Windows portable tests. Earlier receipts without it report
`not-run` for this application.

The [installed SDK comparison](../testing/evidence/sdk-installed-c5306c4/README.md)
records the relocated build, the six WSL and portable comparisons, the recovery
outcomes and the three Linux execution paths for candidate `c5306c41de57`.

The [Linux compiler run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49037287883)
built and signed the transferred two-crate example with the compiler
namespace enabled. The installed-CLI transfer covered 135 artifacts and
100,774,143 bytes. The local node and its clients exited cleanly.
This run used tools assembled from source in CI and had no publisher approval.

Use the reviewed `sha256:` digest of `latent.dependencies.lock.json` for
`REVIEWED_LOCK`. Compare `snapshot` on both machines to check the application
source as well. The destination must be new, outside the project, with an
existing parent. The controller checks the copy before publishing it. Large
captured objects use the same separate transfer path as a workspace build.

The directory contains the project descriptor, selected build inputs and
referenced dependency bytes. Treat these as private project material. Files
outside the build selection, installed tools, workspace trust and execution
approval stay behind. Provision the matching compiler and review the recipe
in the destination workspace before building. This command neither resolves
packages nor executes a build.

The six language watch workflows use the same command after removing the
original outside libraries. They keep the authored project aside and use
the transferred files for the first signed build, dependency update and
removal. Each public report records the lock, snapshot, recipe, captured
object identity and byte count under `offlineTransfer`. Before the first
build, the controller must reject both an incorrect review digest and a
one-byte change to a captured library file. The probe restores the original
object and compares the entire transfer result before proceeding. New
reports include both rejection codes in `offlineTransfer.refusals`.
The Linux jobs run
the packaged `latent-dev` executable for transfer, trust, builds, watch,
testing and shutdown. An observer copies the watch event stream to a
private file so the test can wait for deployment before editing sources.
It forwards arguments and the executable's output and exit status unchanged.

The `packagedFrontend` receipt identifies the build manifest, executable,
source commit and installed file count and size. Each job checks the
frontend inventory and requires the same clean source revision and helper
digest as its test node. These are source-built candidates. Publisher
authentication and clean-host installation are evaluated separately.

After review and trust, watch compares the synchronized snapshot with
the source pinned by a disposable signed test workspace. A different
source reports `signed-test-build-changed-use-new-workspace` before
starting the compiler. Start a fresh test workspace for that revision.
Manual builds remain available. Deployment still verifies the original
build attempt, component, signing inventory and expiration.

The `dev build` result and each watch deployment include a
`buildObservation`. Its `elapsedMicros` measures helper work from project
validation through final artifact checks, excluding source transfer and
deployment. `compileMicros` measures the compiler recipe and is zero on a
verified cache hit. `componentBytes` is the output component size and
`snapshotBytes` is the source snapshot size. These measurements stay
outside the signed inputs and build cache key.

For each initial, updated and removed dependency selection, `buildCosts`
pairs the first build and the subsequent watch cache hit using the build
key, source, recipe and component digests.
The nested `runtime` sample times the first deploy request and the first
and repeated signed greeting through the invocation client. Each call
includes client start, RPC and reap. The repeat uses a new activation on
the same revision with identical input and output. For projects with
multiple checks the first memory sample follows the whole initial suite.
The signed test report also records `consumption` on each scenario result
when the node supplies it. The dependency collector retains the first and warm calls' CPU fuel,
peak charged memory and execution time in microseconds. Both greetings must
complete without a child call or outbound request. These are activation
ledger values. Compare them separately from the whole process measurements.
The Linux supervisor reports current and peak RSS and thread count for its
node process at both boundaries. This includes shared pages and runtime
infrastructure. It cannot isolate guest allocations, measure compiler RSS
or establish a process-wide cold start from a single deployment.

Collect the six language jobs from one Developer tools run with GitHub CLI
access to its Actions artifacts. For a pull request, select the merge
checkout tested by Actions. Its SHA appears in the C and TypeScript watch
artifact names.

```sh
python tools/sdk_dependency_qualification.py --run "$RUN_ID" --checkout "$CHECKOUT_SHA" --output workflows.json
```

Exit code 2 leaves a partial report. Each language shows its last completed
level or its job status. A complete report requires all 18 signed deployments,
matching shutdowns, offline transfers, packaged frontends and measured
builds. It covers this developer workflow only. It does not confer trust on
a release or cover the separate networking and runtime tests.

The [combined SDK report](../testing/sdk-http-qualification.md) discovers
these jobs alongside the HTTP and socket workflows for a single PR head.

### Run a dependency with active workers

The Go watch test uses the installed `go_capsule.py new` command with
`--runtime-profile go-component-activation-v3` before it captures dependencies.
The child module starts a goroutine and waits for two ticker events. The
caller must exchange a value with that worker and observe channel closure.
The .NET test declares an async export and the activation, wall clock and
random imports alongside the template's monotonic clock. The outside NuGet
package starts a task behind a gate and reads the embedded resource after a
delay. Both tests remove the package for the final signed deployment.

To select these providers on a disposable test node, pass an explicit file
to `dev prepare-test --consent-test-fixtures --admission signed-fixture --fixtures`.
This example adds a live wall clock and bounded workers to the .NET template.

```json
{
  "runtimeClocks": ["clockWall"],
  "activationRuntime": {
    "tasks": 8, "executors": 2, "queuedWork": 8, "waits": 16,
    "timers": 8, "results": 8, "nativeOwners": 8
  },
  "random": {"maximumOperations": 16, "maximumOutputBytes": 4096}
}
```

Select `clockMonotonic`, `clockWall` or both under `runtimeClocks`. A fixed
`clock` fixture conflicts with this selection. Each scenario references a
separate file per provider group using `kind: real-provider` and the file's
digest. It must list each required capability in `execution.grants`.
Installing the providers leaves grants unchanged.

In the current C dependency watch, the outside header uses a C11 mutex and a
condition variable to pass the input to its worker. The caller holds the lock
at thread creation and waits for the worker to announce that it has started.
The worker then waits for the input. Both participants check thread-local
state after waking. The library uses no explicit yield. Removing it also
removes the rendezvous while preserving the original runtime limits.

The [C11 signed watch run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49024886873)
used an outside library whose transitive header starts and joins a C11 worker
and checks thread-local isolation. It declares an asynchronous public greeting
in WIT and retains the synchronous C entry point. The initial, updated and
removed builds all used 32 MiB, one billion fuel units and five seconds per
invocation. All three nodes shut down cleanly.

For native worker tests, select `nativeThreadProfile` alongside
`activationRuntime` in the same fixture file. Use
`c-context144-sync-cooperative-v1` for C or `rust-context40-sync-cooperative-v1`
for Rust. Assign a positive `nativeOwners` limit and grant
`latent:runtime-native/threads@0.1.0` separately. The interfaces share
the original activation budget.

The [installed Rust watch](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49047688498)
used `rust-standard-owned-thread-v1` for three signed deployments. The outside
dependency starts and joins a child, waits for a sibling using the standard
spin hint and uses a default thread pool and a resettable delay. The timer
service shares the original 32 MiB, 100 million fuel units and five seconds.
The [first attempt](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49046224397)
trapped under the pool-only limits. Set `executors` to 3 and `nativeOwners`
to 12 for this combined workload. The other five runtime limits in the example above
stay unchanged. The SDK selects the timer variant from the captured registry
artifact. Removing the outside dependency leaves the pool-only workload.

| Rust build | Component bytes | First client µs | Warm client µs | Warm guest peak bytes | Warm node RSS bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial | 627,728 | 1,417,457 | 95,688 | 7,863,212 | 123,125,760 |
| Updated | 627,702 | 1,421,388 | 86,002 | 7,863,199 | 122,380,288 |
| Removed | 521,141 | 1,125,359 | 24,265 | 3,476,029 | 119,648,256 |

Each row records a single first call and a repeat on its own test node.
Client time includes the command and RPC. Resident memory covers the node
process. Each repeated build reused the component without running the
compiler. All three nodes shut down cleanly.

The [Linux Rust toolkit check](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49051751355)
also created projects for all three WASIp2 TCP profiles. The installed recipe
verified and unpacked its target C tools and compiled a translation unit using
`stdint.h`. The shipped archiver created a 534-byte static library. This check
covers compiler availability. See the [signed socket programmes](../testing/sdk-network-qualification.md)
for runtime and authority results.

### Package the TypeScript Promise runtime

The TypeScript guest workflow builds the import engine and source splicer.
Its `typescript-runtime-inputs-<commit>` artifact contains the paired receipts,
engine, splicer and original license notices. Use the same source revision
to build the developer tools. In the developer tools workflow, supply
`typescript_runtime_run` with the successful TypeScript guest run ID to
package that runtime and exercise the Promise workload. The producer
must be a push or manual run in this repository at the same commit.
To assemble the same input directory locally
from the two original build directories, run

```sh
python tools/build_typescript_runtime_bundle.py \
  --engine "$IMPORT_ENGINE" --splicer "$SOURCE_SPLICER" --output "$RUNTIME"
python tools/build_dev_guest_tools.py --language typescript --node-tests \
  --python-prefix "$PYTHON_PREFIX" --typescript-runtime-inputs "$RUNTIME" --output "$TOOLS"
```

The installer checks the payload against the SDK sources, the runtime WIT
and the splicer digest bound into the engine receipt. A synchronous project
keeps its existing compiler selection. For the asynchronous dependency
workload, pass `--promises` to `tools/run_typescript_dependency_watch_ci.py`.
The [first signed attempt](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49028676893)
trapped with the generic eight-task, eight-native-owner fixture. The packaged
run now records the existing [TypeScript scheduling limits](../testing/typescript-runtime-semantics.md)
of 16 tasks, two executors, 16 queued entries, eight waits, eight timers,
eight results and 64 native owners. The project fuel and memory limits stay fixed.
It selects `spidermonkey-activation-promises-clocks-imports-v1`, changes
the public greeting to an async function, and requests both live clocks
and the activation runtime. A transitive package queues a microtask,
waits for two interval callbacks, and cancels its interval and timeout.
Package assembly alone makes no claim about execution or API coverage.

### Compare independent worker runs

The [six runtime samples](../testing/evidence/sdk-dependencies-runtime-samples-2026-12-12.json)
cover 18 signed deployments from six separate checkouts. Each run installed,
updated and removed a dependency. The [Rust run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49034368937)
exercised child sleep, thread-local storage and join in one invocation and two
worker pools communicating over a channel in another. The C library created
and joined a C11 thread. The Go library used a ticker and an unbuffered
channel. The .NET library awaited a delayed task before reading its resource.
These jobs used compiler bundles assembled in CI. The clean-host installation
and publisher checks below require separate release inputs.

The [Java worker](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49029852864)
and [TypeScript Promise](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49030237752)
runs also recorded fuel and memory for first and warm calls. The Java
dependency started and joined a sleeping child with its own thread-local
state. The TypeScript package used the interval and microtask path above.
Both returned the expected values and stopped cleanly on each deployment.

To compare separate uploads, repeat `--sample` with the language, workflow
run and checkout commit. Each row keeps its own component, compiler inputs,
source and run status. The command lists missing languages and returns a
nonzero status if a selected sample fails. Use `--run` with `--checkout` for
the single-source six-language result.

```sh
python tools/sdk_dependency_qualification.py \
  --sample java 49029852864 9cb3ca2fe9ffffc1eb37ce5416132db8a1c82b01 \
  --sample typescript 49030237752 c5800fcce592f7808fde5d9c44396538e2104588 \
  --output worker-samples.json
```

In the initial deployment, TypeScript used 13,480,356 fuel units on each
invocation. The client measured 28,183,496 µs on first use and 114,415 µs
on the warm call. Java used 5,162,472 units on each call and took 4,149,641
and 45,275 µs respectively. These are individual samples. Client time
includes the request and response. The report lists guest consumption,
node RSS and configured owner limits separately where available.

### Transitive timer selection on 13 December 2026

The [six-language run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968441)
used checkout `96120a6a37274805dd14b4ad3dc8c30b2912e647`. The
[signed deployment report](../testing/evidence/sdk-dependencies-timers-2026-12-13.json)
records all 18 builds and their repeat builds. The repeat builds each reported
zero compiler time. Each language rejected a mismatched review identity and
a corrupt dependency before installing the reviewed inputs.

The Rust dependency starts an ordinary thread pool, drops one delay and
resets another before waiting for it. The application still offers a separate
pool operation after removal. Its warm greeting takes the synchronous path.
The compiler selects the timer runtime from the
captured graph. All three invocations use the same configured limits.

| Rust deployment | Component bytes | First client µs | Warm client µs | Warm guest peak bytes | Warm node RSS bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial | 627,726 | 1,655,273 | 112,036 | 7,863,226 | 122,630,144 |
| Updated | 627,728 | 1,643,643 | 98,793 | 7,863,219 | 125,833,216 |
| Removed | 521,141 | 1,286,345 | 26,046 | 3,476,037 | 118,439,936 |

These are individual samples from CI-built candidates. Client timings
include the local request and response. The run did not install a
publisher-authenticated toolkit on a clean host.

### Offline transfer and signed deployments on 13 December 2026

The [developer tools run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49040852422)
used checkout `757e95b0b8ed0cd9a6693492120096dfaeba0190` for all six languages.
Every client rejected an incorrect review identity and a corrupted artifact,
then built and deployed the initial, updated and removed states. The
[report](../testing/evidence/sdk-dependencies-six-guests-2026-12-13.json)
retains the lock, transferred objects, compiler recipe, build and hosted
job identities. The first and warm peaks below are guest memory in bytes
for the initial deployment. The report lists node RSS separately.

| Guest | Transferred bytes | Artifacts | First peak | Warm peak |
| --- | ---: | ---: | ---: | ---: |
| C | 1,259 | 2 | 6,887,988 | 6,887,988 |
| .NET | 123,599 | 1 | 62,147,092 | 62,147,092 |
| Go | 79,674 | 5 | 8,958,500 | 9,378,356 |
| Java | 4,404 | 3 | 15,249,964 | 15,249,964 |
| Rust | 100,971,040 | 138 | 7,674,420 | 7,254,564 |
| TypeScript | 7,697 | 3 | 9,782,904 | 9,782,904 |

TypeScript used the synchronous compiler. The Promise run above used a
different checkout. All six jobs used source candidates assembled in CI.
Publisher verification and installation on a clean host remain separate steps.

### Six languages with the TypeScript Promise profile

The [Promise campaign](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49090115518)
used checkout `1fc0e7af94b212449f6a9f064046642ed663d05c` across all six
languages. The [18 signed deployments](../testing/evidence/sdk-promises-six-guests-2026-12-13.json)
include both dependency revisions and removal. TypeScript selected
`spidermonkey-activation-promises-clocks-imports-v1` for all three builds.

| TypeScript state | First client µs | Warm client µs | Warm guest peak bytes | Warm node RSS bytes |
| --- | ---: | ---: | ---: | ---: |
| Initial | 31,743,329 | 125,788 | 14,121,460 | 465,485,824 |
| Updated | 31,815,960 | 125,974 | 14,961,172 | 479,019,008 |
| Removed | 31,969,311 | 96,364 | 14,961,142 | 478,150,656 |

These are individual client observations on newly prepared nodes and
repeat calls on the same deployment. Different checkouts and different
application work prevent attributing the difference from the synchronous
run to the Promise runtime alone. This run used CI-built candidates.

### Six-language run on 12 December 2026

The [packaged workflow](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/48995739065)
completed all 18 signed deployments across the initial, updated and removed
dependency states. The [full report](../testing/evidence/sdk-dependencies-six-guests-2026-12-12.json)
records the tested merge commit and individual jobs. These are single observations
from the initial state on hosted runners. The cached column measures the whole
repeated build command, including checks before reuse.

| Guest | Component bytes | Fresh compile (s) | Cached build (s) | First call (ms) | Warm call (ms) | Warm peak RSS (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C | 865359 | 54.51 | 1.50 | 86.23 | 25.86 | 98.5 |
| .NET | 1903798 | 79.23 | 2.72 | 4286.26 | 54.23 | 188.7 |
| Go | 2540459 | 19.73 | 2.13 | 6499.44 | 47.58 | 161.6 |
| Java | 543862 | 45.34 | 2.64 | 772.17 | 24.92 | 114.6 |
| Rust | 23958 | 98.33 | 56.27 | 94.84 | 14.13 | 98.1 |
| TypeScript | 11328540 | 22.64 | 2.81 | 31550.85 | 24.14 | 458.2 |

## Adding an outside library to the packaged greeting

The Windows x64 controller from `v0.1.0-alpha.5` initialized, built and ran
four outside applications in managed Ubuntu 24.04 WSL2 workspaces. Each started
from its released greeting template. The application entry point used the
upstream library directly. The signed workloads exercised the following cases.

| Language | Upstream source | Runtime observation |
| --- | --- | --- |
| C | zserge/jsmn, header at `25647e6` | Parsed a one-string JSON array, returned UTF-8 and rejected malformed input. Three additional calls used no grants. |
| TypeScript | uuid 11.1.0, four original TypeScript files | Parsed UUID bytes and formatted their canonical string. Uppercase, nil, maximum and invalid values exercised the ordinary parser. |
| Java | minimal-json 0.9.5, 15 original Java sources | Parsed a JSON array with `Json.parse`. Eight signed scenarios included Unicode, malformed input, runtime denial and recovery on the next call. |
| .NET | Crc32.NET 2.0.0, original `Crc32Algorithm` and `SafeProxy` | Computed CRC32 of UTF-8 bytes, including `123456789`. Eight signed scenarios exercised domain errors, clock refusal and a fresh invocation. |

To reproduce a project, initialize the language's greeting with the packaged
controller. Obtain the upstream revision in the corresponding `fixture.json`.
The following command creates a new project from those two inputs. The helper
checks each upstream file against its recorded SHA-256 before copying it.

```sh
python tools/prepare_packaged_library_fixture.py --language java --template clean-greeting --upstream minimal-json --output outside-greeting
```

Use the controller's usual `trust`, `build`, `prepare-test`, `up`, `deploy`,
`test --environment node` and `down` commands for the new project. Use a fresh
signed-test workspace when changing fixture inputs. The template supplies Java's
monotonic and wall clock grants and .NET's monotonic clock grant. A direct
invocation without those grants was denied before guest execution in both
languages. Recreating the four projects from fresh release templates reproduced
all 277 source and test inputs byte for byte.

The same release returned `guest-build-failed-last-deployment-retained` for a
Go greeting with a new `rsc.io/quote` requirement. The newer authenticated Go
compiler, run in a separate unprivileged WSL2 workspace, added
`github.com/mattn/go-runewidth@v0.0.16` and a developer-owned `widthlabel`
module through `add`, `lock`, `resolve` and `review-lock`. The latter embedded its
own `label.txt`. The reviewed graph included `github.com/rivo/uniseg@v0.2.0`.
With the original local module directory absent, the packaged recipe built the
3,180,579-byte component offline in 14.299 seconds. The matching development
node ran five signed calls. The old Windows controller reported
`developer-bundle-abi` when asked to install the newer v5 compiler.

The receipt identifies the released compiler inventories, source revisions,
scenario payload digests, exact component outputs and the separate Go candidate.
[Outside-library qualification record](../testing/evidence/packaged-language-library-workflows-2026-12-03.json)

On December 4, the Windows x64 controller and all three matching development
packages at `2186165dc710` built the reviewed Go application in a fresh WSL2
workspace. The original local `widthlabel` directory was absent. Five signed
calls checked ASCII, German text, a wide character, a combining mark and the
declared blank-input error. Each resolved to the deployed component, and the
node shut down with its provider counters at zero.

Windows bundle acquisition now publishes a verified cache entry after the last
file has been written. On a host with traditional Windows path limits enabled,
the source controller acquired and reopened all 1,605 files in the signed Go
bundle. The longest absolute path was 341 characters. Initializing a greeting
from that cache reproduced all 136 files in the template snapshot.
[Windows Go package and application results](../testing/evidence/packaged-windows-go-library-2026-12-04.json)

The WSL image and packaged Linux qualification image install Ubuntu packages
from checked-in SHA-256 locks. If Ubuntu's live archive, security mirror and
dated snapshot cannot return a package, the installer requests the original
filename from Ubuntu's Launchpad primary archive. Every source must match the
same digest before offline installation. A superseded Python package exercised
this path, including refusal of a changed digest.
[Archive retrieval results](../testing/evidence/packaged-sdk-ubuntu-archive-recovery-2026-12-03.json)

The [alpha.5 toolkit checks](../evidence/developer-toolkit-36440862340/README.md)
record fresh passing packaged schedules for the current release selection,
including all six guest languages, Windows recovery and the five supported
platform entries. Their original observations retain their individual scope.

The earlier [Windows developer handoff](windows-qualification-handoff.md) records
all five passing packaged entries, dedicated Windows recovery and the reviewed
clean-machine newcomer walkthrough at approved source `8b6dc33f`. Its combined
report passes the existing qualification schema validator.

The earlier [five-platform handoff](packaged-platform-handoff.md) retains the
passing schedule at `0cb5cf08` and its original editor/newcomer acceptance boundary.

The [native Windows qualification](native-windows-qualification.md) records the
completed Windows/WSL and native schedule at approved source `0cb5cf08`, including
all six languages and the closed failure/clock differential. It supplies #566's
earlier evidence; the final handoff records the replacement candidate's native run.

The `Packaged developer qualification` workflow stages a small test conductor on
a fresh Windows x86-64 runner and a disconnected Linux OS container. The Windows application runs the authenticated native
frontend, WSL image, native Linux runtime and six language tool bundles. The
Windows job does not check out LSF or compile its runtime. The runner image has
preinstalled development tools; the frontend receives a restricted environment
whose PATH contains only Windows System32. Python runs the separate conductor.

This lane is manual. Its inputs are the complete, independently approved
developer/runtime publisher policies and their successful exact-source candidate
workflow run IDs. A platform selector permits a fresh Windows or Linux attempt
without repeating the other platform; skipped entries never count as qualified.
The maintainer must approve those policies before selecting
`policy_approved`. The conductor does not grant publishing authority. Its support
job rejects unsuccessful, unfinished, wrong-workflow or wrong-source candidate
runs. Candidate signatures and inventories are still verified before use.

The support artifact contains only the qualification scripts and independent
verification inputs. GitHub CLI 2.96.0 archives are pinned to the digests recorded
by the official [GitHub CLI release](https://github.com/cli/cli/releases/tag/v2.96.0).
The separately provisioned Sigstore trusted root is retained in
`packaging/dev/qualification-trusted-root.jsonl`, SHA-256
`65ca537f6ed8a47fd0e560c421baa1f6c1efb8b25fc200d8c5c02c0e92eb2b9c`.
It is the independent root used for the earlier approved candidate verification;
it is not selected from a candidate archive. Changing this input requires review.

The current schedule verifies the frontend before executing it, rejects a wrong
target and a tampered archive, imports only its owned WSL image, and creates
separate Linux users for the six language-owned greeting projects. It installs
the selected runtime and compiler tools, rejects an untrusted build recipe,
builds real components, starts signed/enforced test nodes, deploys and executes
the common success and declared-error cases. A retained Rust workspace remains
callable while subsequent workspaces stop and purge. Actual guest observations
check private credential permissions, rejection of the other workspace's home,
and exclusion of an authored `.env` file from synchronized snapshots. Restart
uses the retained deployment without a new publication. Purge preserves every
recorded authored file by digest.

Before each backend's initial Rust build, the installed frontend rejects an
unknown descriptor field, incompatible ABI and a traversal input root. After
explicit recipe trust it rejects two distinct Unicode-equivalent source names
and an actual hard-linked source file; Unix clients also exercise an actual
symbolic link. The conductor restores the exact descriptor bytes and removes
only its individually created path fixtures before the valid build proceeds.
The initial Rust source uses CRLF line endings. After the actual build, a bounded
read-only guest observation must match its host digest and retain those line
endings exactly; normalized or stale source cannot satisfy the transfer check.

For each backend's first Rust deployment, a separately staged and digest-checked conductor
discards one actual successful release response, then one deployment response.
It imports the authenticated installed helper and calls the actual operator CLI.
The packaged `recover` command must resolve each original journal identity
exactly once. The same schedule discards one successful invocation response and
requires its original terminal receipt. It never repeats the accepted effect.
The observer reads only journal identities and kinds, not credential contents.

After the other five workspaces are stopped and purged, the conductor verifies
the retained distribution's Windows registry identity, terminates only that
owned distribution, and joins its original foreground controller. Resuming it
must observe a changed guest namespace, confirmed process reaping and an
unclean shutdown. Restart must retain the existing deployment and execute it.
The schedule never shuts down WSL globally.

An additional provider-free Rust workspace runs the packaged watch command.
It explicitly selects the documented `trusted-local` admission mode before its
first deployment. The greeting and provider-fixture workspaces retain their
separately selected signed admission for their entire lifetimes. The short-lived
signing fixture is bound to one build and cannot authorize an edited component;
watch never changes that policy or silently signs new source. The conductor
uses the same authored numeric revisions as the source qualification. It warms
B's exact build before starting A, observes a real A invocation running, edits
to B and requires the watch controller to revalidate the cached B build. The
original invocation must remain running across the committed switch and retain
A's publication when explicitly cancelled once. New focused tests and invocations
must select B.

Compiler errors and malformed output must leave B callable. A slow recipe
exposes its owned child identity; rapid edits must cancel and reap that child,
then deploy only the latest revision. A deliberately wrong test expectation
must produce a visible focused failure while that latest revision remains live.
The conductor then revokes A and attempts one preconditioned restore, requiring
known rejection and unchanged current deployment. Retained restart must invoke
the latest revision again. It leaves the deliberate author edits intact and
purges only its own workspace. Build retention and deployment order are checked.

The small guest observers verify the installed helper's digest and protected
path before importing it. Reviewed invocation and revocation probes have
separate source hashes bound to the conductor selection; their imports resolve
to that installed helper. The host controller drives the public packaged watch
command, and original invocation/revocation intents prevent automatic replay.
These extended cases require a fresh installed-package result before they count
as completed qualification.

On Windows the conductor installs the six toolchains and builds all six
greetings before it requests the first short-lived test signature. Each
workspace signs its own build once when its tests start. The original Rust
node must still serve its original deployment after each companion stops
and after the distribution restarts. Expiry remains a failure.

The conductor exports only the three public build files from their exact
owned build attempt. One observer per file checks the recorded digest before
sending any bytes. The controller checks both the stream and the saved file
against the build receipt. After all nodes and the owned WSL distribution are purged, it executes
the same six greeting applications with the native Windows portable host. It
compares case identities, outcomes and payload digests with the Linux-node
results. This export is an explicitly labeled read-only qualification observer;
it does not compile, deploy or invoke an application in place of the frontend.

Two further Rust workspaces on each node backend use the same authored failure and clock cases as
the maintained source probes. Their stimulus writers use only the standard
library and produce byte-identical source, WIT, fixture and scenario files.
The packaged frontend builds and signs each project in its own node and, on WSL,
its own Linux user. The failure schedule covers cold/warm fresh state, declared error, trap,
fuel and memory exhaustion, deadline, actual running cancellation, recovery
after each failure, and retained restart. The explicit zero-clock fixture
covers cold/warm readings, denied capability and fresh recovery.

After WSL purge, the native Windows host executes the same exported component
bytes and shared scenarios, including the documented node/native resource-code
differences. A required live-node cancellation scenario must reject the portable
selection before any native invocation. A separate native cancellation-before-
start case exercises the portable host's declared support; it is never counted
as running-node cancellation. These additional workspaces are purged separately
and their original authored sources remain intact.

A separate manual Linux lane uses a fresh Ubuntu 24.04 OS container with the
same pinned OS/Python inputs as the managed image, plus pinned OpenSSH packages.
It checks that host compilers and SDKs are absent before installing any guest
tools. Independently authenticated frontend/helper files are copied into the
image without executing them during image construction. The running schedule
has Docker network mode `none`; all runtime/tool inputs are preprovisioned and
the explicit SSH connection uses loopback, a dedicated second Linux account,
and a newly generated host key provisioned through the conductor. Neither its
management RPC listener nor SSH is published on the Docker host.

That lane exercises one maintained Rust project through direct Linux and SSH,
including real build/deploy/test, lost-response recovery, retained restart,
repeated stop/purge and source preservation. Both execute watch A/B and compiler failure.
The two initial nodes overlap under distinct Unix users with the same service
name. Each user must be denied access to the other home, and the direct node's
original deployment must remain callable after the SSH workspace is purged.
Each Linux frontend, including the devcontainer, rejects wrong-target and
tampered archives and a mismatched publisher identity before admitting a bundle.
SSH rejects a wrong host key and helper digest, then checks that a concurrent
start cannot replace or stop the existing node. The Windows/WSL lane owns the
six-language matrix. This Linux OS-container observation is distinct from the
Windows WSL2 host and the opt-in editor devcontainer path.

The Linux job then generates the opt-in devcontainer through the authenticated
frontend and starts it with the independently pinned Dev Container CLI 0.89.0
and host Node.js 24.22.3. It retains the generated configuration and separately
records two explicit qualification additions: the disconnected SSH peer's
network namespace and a read-only pinned Python mount for the conductor. The
application continues to use its own embedded Python; guest compilers and the
node run only on the separate SSH peer. No host directory containing credentials,
Docker socket, root mount, port publication or agent forwarding is supplied.

The container must run as the declared UID 10001 with all capabilities dropped,
no new privileges, 2 GiB memory and two CPUs. The peer provisions fresh SSH keys
only in the generated private home volume and checks the helper's digest before
serving requests. The schedule creates a real Rust project in the source mount,
builds/deploys/tests and recovers original lost-response identities over SSH, generates the same editor process tasks, runs
watch and compiler failure, restarts retained state and explicitly purges the
node workspace. Both exact containers are stopped and inspected; authored
source and the private home volume remain until runner teardown. The extra
client schedule is bounded to 4,800 seconds and its peer to 6,600 seconds.
The peer exposes two explicitly selected SSH users. The client runs a second
installed Rust node while the first remains ready, verifies mutual home-directory
denial and distinct node identities, and invokes the first node's original
deployment after the companion stops and is purged. The five-workspace client
schedule preserves the individual application/build deadlines. The Linux job's
160-minute ceiling also includes its separate direct/SSH campaign and OS image
builds; it is an emergency bound, not a performance claim.
The [two-user OS setup observation](devcontainer-isolation-os-observation.json)
confirms both actual SSH logins and mutual home denial using an unexecuted
helper placeholder. It records setup only; the installed-node assertions still
require the independently approved candidate campaign.
This tests the terminal container path on Linux; it is separate from a rendered
editor walkthrough and from the earlier Windows Docker Desktop source receipt.

The `windows-recovery` selection runs a separate installed-package campaign in
a fresh owned WSL distribution. Its two Rust workspaces have distinct Linux
users and node identities. One configures the node's supported three-second
terminal retention before its first start, discards one real successful Invoke
response, observes its original terminal receipt, and waits for actual expiry.
The other rejects wrong-token and wrong-tenant requests and observes a separate
actor's committed deployment. The public frontend must preserve that actor's
generation and retain the original UNKNOWN operation intent. Both unresolved
workspaces must reject new mutations without replay. While the first workspace
is unresolved, the second must still invoke its original deployment.

The expiry observer verifies the installed helper's digest before importing it
and uses the separately hashed response-loss conductor. It does not change the
host clock or edit receipt storage. Recovery still exits with an uncertain
result; a successful qualification receipt means the expected uncertainty and
no-replay assertions passed. The public shutdown reaps both owned nodes, then
only the recorded owned distribution is stopped and its registration checked.
Private original intents remain until runner teardown. The `all` selection
includes this campaign after the ordinary Windows/WSL and native schedule.
Ordinary lost-response recovery additionally checks blocked new mutations and
a second public recovery with no journal change. These assertions require a
completed installed-package run before being counted as qualification evidence.

The Windows schedule first exercises the published
[greeting edit walkthrough](../learn/deliver-and-recover-a-capsule.md) in a new
workspace, before the six-language and failure campaigns. Staging pins the guide
bytes to the conductor commit. The installed frontend creates the maintained
template, builds it, runs all three real-node cases and invokes `Hello, Ada!`.
The guide's `Hello,` to `Welcome,` edit updates source and exact expected bytes;
watch must confirm the new revision and focused test. An intentional compiler
error must report the Windows source location while watch remains running and
the confirmed greeting remains callable. Restoring valid source must complete
an error-free diagnostic batch. Status/recover, retained restart, final down and
exact workspace purge must preserve the authored project and generated tasks.

This is an automated public-command walkthrough, with an exact guide identity
and real package receipts. It does not record an interactive editor UI review.
The optional native business test is explicitly not run because no native host
toolchain is selected; its separate existing-host observation remains in the
[guide validation record](application-guide-validation.md). The actual installed
VS Code integration has its own evidence. Adding this sequence to the existing
manual Windows lane creates no additional always-on runtime or browser pipeline.

Each command has bounded output and a deadline. The schedule admits at most
360 completed commands per backend, reserving the last 24 for status, recovery
and cleanup, 4 MiB of JSON output and 256 KiB stderr per command, 1,800 seconds
per command, and 7,200 seconds for the schedule. A public receipt is at most
16 MiB. Optional stdin is bounded to 2 MiB and never copied into command
arguments or receipts. Public component exports are at most 16 MiB, with
capsule and contract documents at most 1 MiB each. Only the public observation
and selected input identities are uploaded;
private workspace credentials and uncertain intent are not artifact inputs.
Failures stop the schedule without replaying a mutation or invocation. Cleanup
uses the recorded public workspace API, and an unconfirmed remote termination
remains explicitly unconfirmed. Private failed state remains until the ephemeral
runner is discarded.
When an installation loses its backend response, a separate read-only observer
may retain input-file sizes and completion markers from that owned guest user.
It reads no credential contents and never changes the original uncertain result
or repeats the installation. Failed startup events and controller exit status
are retained separately from a subsequent confirmed node-reaping result.

The Linux container has an 8 GiB memory limit, two CPUs and 512 processes.
Its eight independently installed node workspaces share a 7,200-second internal
schedule after a 1,200-second OS image build allowance. The host allows another
60 seconds for shutdown and waits 20 seconds between polls so setup and
cleanup also fit within the 384-command budget. Each inspection verifies the
exact container identity and has a 15-second deadline. Application
command and build deadlines are unchanged. On failure,
the conductor verifies the original container identity, attempts its bounded
stop, and inspects the result. Private state remains until runner teardown;
an unconfirmed container stop is reported as unconfirmed.

Each individual receipt deliberately keeps `qualificationComplete: false` even
when its schedule passes. The [final combined report](windows-qualification-report.json)
validates every required entry and scenario, and the accompanying handoff reviews
the separate editor, newcomer, security/failure and portable support boundaries.
Completed stages and failed attempts are recorded separately below. The successful
[hosted WSL preflight](hosted-wsl-preflight-observation.json) proves that the
Windows runner can execute WSL2; it does not supply those missing receipts.
The [final source campaign](final-source-campaign-observation.json) records the
separate successful isolation, watch and recovery source probes and their failed
predecessors. Those observations likewise do not replace installed-candidate runs.
The [candidate source campaign](candidate-source-campaign-observation.json)
retains 34 passing probe, comparison and tutorial receipt identities from the
complete candidate build at `f5d556d3`. It includes the corrected actual watch
campaign, all provider cases, and native Windows/Linux comparisons, with their
cleanup dispositions and original artifact references.

The [first installed-candidate attempt](packaged-candidate-attempt-observation.json)
retains the actual failed run of the independently approved f5 candidates.
Windows authenticated and installed the frontend, owned WSL image, runtime and
Rust tools; built and executed success/declared-error cases; and recovered the
original release, deployment and invocation identities. The original conductor
then tried to edit that signed fixture, which correctly rejected the new build.
Its owned node was reaped and private failed state retained. The corrected
schedule selects a distinct provider-free watch workspace from the outset.
The same attempt's disconnected Linux lane authenticated and installed its
inputs, exercised path/trust rejections, and reached the unchanged 900-second
build deadline. Its exact container stopped. This failure is retained for
diagnosis and is not counted as a passing Linux build or complete qualification.

The [second Windows attempt](packaged-candidate-c-install-attempt-observation.json)
again passed the signed Rust build, tests and original operation recovery. With
that node still running, it created a distinct C user and installed its runtime,
then lost the backend connection during C tool installation after 36.49 seconds.
The frontend preserved an uncertain outcome; the operation was not replayed.
The original Rust node stopped cleanly. The C installation's private state
remained on the disposable runner until teardown. The cause is under
investigation, and this receipt does not count as a successful C installation.

A [local Windows diagnostic](packaged-c-install-local-observation.json) subsequently
installed the unchanged approved C tools while its signed Rust node remained
ready, then reaped the Rust node with a clean shutdown. This attempt did not
reproduce the hosted transport loss; it is not a clean-host or complete language
qualification. Its first local setup hit the Windows path-length limit in a
deeply nested custom controller directory. A fresh, shorter state path succeeded
without changing the host's global path setting or reusing the partial cache.

The [monitor-fix candidate attempt](packaged-monitor-candidate-attempt-observation.json)
used all ten independently approved `0cb5cf08` bundles. Every language passed
its signed WSL node cases and its Windows portable cases, with the owned WSL
distribution removed before native execution. The direct Linux and explicit
SSH schedules both passed, including simultaneous workspace isolation, retained
restart, basic watch, closed-profile failures and exact-owner cleanup.

That run remained incomplete in two later conductor stages. The Windows
closed-profile comparison incorrectly compared node-only deployment, evidence
and package-source metadata with the portable record. All three exported
artifact hashes and every completed typed result matched. The comparison now
requires exactly the shared component, capsule and contracts, while rejecting
any missing or changed artifact. Clock parity and the remaining native
cancellation checks were not reached in that attempt.

The devcontainer CLI rejected the conductor's `qualification.json` filename
before creating its client container; the owned SSH peer stopped. The reviewed
CLI reproduced that rejection locally. The conductor now uses the accepted
`.devcontainer.json` name beside the generated configuration, preserving relative
Dockerfile paths, and retains bounded structured CLI failures. Configuration
parsing succeeded locally; the later installed campaigns in the final handoff
passed. Neither correction replaces the original failed receipt.

The seventeen fast conductor regressions exercise archive traversal/alias/device/link
rejection, modified member bytes, output flooding, finite process deadlines and
bounded stdin with receipt redaction, plus the actual Windows DACL of the newly
created conductor directory. A required unsupported-case report must retain its
non-success exit and cannot be accepted by an ordinary passing-test call. They also
require the correct native entrypoint and private executable modes on Linux.
The exact staged conductor inventory must import in an isolated interpreter
outside the checkout, without loading an LSF source package.
They run on Windows and Linux and do not count as installed-product evidence.
The [OS setup observation](qualification-os-smoke-observation.json) additionally
records an actual disconnected-container SSH handshake between UIDs 23001 and
23002 with host compilers absent. It uses a harmless helper placeholder and runs
no LSF candidate, so it validates provisioning only.
The [terminal devcontainer OS observation](terminal-devcontainer-os-observation.json)
also records the actual pinned CLI starting the generated unprivileged image,
the read-only conductor interpreter running there, and a separate SSH handshake
from UID 10001 to UID 23002. Its application/helper placeholders were never
executed. The first server-only smoke lacked the client account; that failed
attempt and both successful cleanup results are retained.

## Newcomer candidate shutdown correction

The independently approved `d8bf53383fea87d9f43c9e9a8921d8ec045e22ea`
candidates ran with conductor `c20bb931b77c616dd3e120cf0b69924b977d3262`
in [run 36227800146](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36227800146).
The [Linux receipts](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36227800146/artifacts/10902454514)
passed the direct Linux, explicit SSH and opt-in devcontainer schedules, including
owned cleanup. The conductor is merged in #602 after 24 passing CI checks and
seven conditional skips.

The [Windows receipt](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36227800146/artifacts/10901174597)
retains a failed newcomer attempt after 348.648 seconds. The greeting's three
node cases, Hello-to-Welcome edit, focused watch tests, compiler error with the
last-good deployment still callable, mapped Unicode diagnostics and restored
build all passed. The requested down confirmed clean node shutdown and reaping,
but watch returned `helper-operation-failed` after its concurrent status request
lost the closing supervisor connection. Retained restart, newcomer purge and
the subsequent Windows matrix were not reached and are not counted as passed.

A deterministic Linux regression reproduces the unread socket reset after the
supervisor commits its stopped record. The helper now reconciles connection
reset and broken pipe through the existing durable ownership checks. It sends
no replacement request and reports uncertainty when the owner is not confirmed
stopped. Coverage includes status, logs and down; neither a reset nor a generic
helper error is accepted as proof of cleanup. Replacement authenticated packages
passed [run 36236145313](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/36236145313),
including the complete newcomer sequence and its zero-exit watch shutdown.
The [final handoff](windows-qualification-handoff.md) records that proof without
changing the original failed candidate receipt into a pass.
