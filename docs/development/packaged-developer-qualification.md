# Packaged developer qualification

## Qualify the installed command

Use the [candidate procedure](../how-to/verify-candidate.md) for a pair of
reviewed developer and native test-node runs from the same commit. In the
packaged qualification workflow select `applications` for all six languages
on both Linux and Windows. Select `applications-linux` or
`applications-windows` to diagnose one host. The separate `all` selection
exercises the expanded toolkit, including its SSH and devcontainer checks.
Release preparation consumes that full qualification as well.

The application jobs install an exact candidate wheel in an empty account
or runner directory. They exercise interactive setup, the greeting and edit,
a typed service from the guide, small project limits, negative controls,
migration, source changes and cold restores. The counter test discards the
first command's terminal output, recovers it after stopping, refuses a
changed command under the same name and checks the final value.

Each Linux guest exports a Git bundle and a reviewed offline transfer.
After removing the donor volume, two new accounts rebuild independently
with and without network access. The C application includes local library
bytes on the disconnected leg. The C job also compares a verified beta.0
SDK and the selected SDK, tests a declined update and a compiler failure,
checks a sibling project offline and restores the original lock after a
successful upgrade. The installed frontend reads the earlier verified SDK
directly because beta.0 predates the compact launcher.

The same C job sends two frozen packages to the online recipient for an
isolated signing, deployment and rollback exercise. It verifies both
responses and refuses substituted packages, stale operations and the use
of a demonstration identity on the production route. Another empty home
selects only the Linux frontend and external clients. It checks all six
two-file projects, relocates each clone, exercises add and removal in an
existing project and verifies a client-only offline transfer. This checks
installation and project ownership. Native clients still need their own
language tools and a separate authenticated service for the call and
lost-reply exercise.

The mixed-language exercise starts the C provider and TypeScript caller.
It checks a denied call, incompatible interface, short deadline and a
provider-only edit. The web exercise runs on both hosts. On Windows it
also uses Edge to click the page button and verify the API response,
missing route and rejected method. A browser result requires the real
page and capsule.

Per-language result artifacts carry timings and project measurements.
A missing host, skipped operation or portable-only test cannot establish
a working installed node.

Use [Application libraries](../how-to/application-libraries.md) for a
compact project. The explicit commands below apply to expanded projects.

## Observe a first use

Give a new reader the rendered [first application page](../start/application-development.md)
and an ordinary supported account with the stated prerequisites. For a
Development trial, the operator supplies the independently verified
[installer input](../start/developer-setup.md#install-the-candidate-launcher)
instead of the release URL. Keep the maintainer checkout out of the session.

Ask the reader to choose a language, get a reply, find the handler,
change the greeting, explain a failed assertion, fix it, stop and reopen
the application. Let them choose the next action. Record the host, selection,
commands, prompts, first unexpected result and where a hint was needed.
Repeat any affected step after correcting the guide or the product.
Keep private paths and credentials out of the issue. Report the observed
session separately from the automated command and browser runs.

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

Check the relocated build independently of the portable tests. See [Windows developer support](windows-qualification-handoff.md) for what each installation path covers.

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
A worker pool with a timer service needs capacity for both. Set `executors`
to 3 and `nativeOwners` to 12 for this combined workload. The other five
runtime limits stay unchanged. The SDK selects the timer variant from the captured registry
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
Use the [TypeScript scheduling limits](../testing/typescript-runtime-semantics.md)
of 16 tasks, two executors, 16 queued entries, eight waits, eight timers,
eight results and 64 native owners. The project fuel and memory limits stay fixed.
It selects `spidermonkey-activation-promises-clocks-imports-v1`, changes
the public greeting to an async function, and requests both live clocks
and the activation runtime. A transitive package queues a microtask,
waits for two interval callbacks, and cancels its interval and timeout.
Package assembly alone makes no claim about execution or API coverage.

## Qualify an installed transaction project

Use the [stateful capsule walkthrough](../learn/create-a-stateful-capsule.mdx)
for a disposable signed application. For an independently approved candidate,
follow the [packaged workflow](installed-transaction-rpc.md#check-the-packaged-workflow).
Keep the frontend, compiler, native runtime and external SDK identities
separate. A command in one of the following rows exercises only its listed
host and guest combination.

| Host and selection | Required observation |
| --- | --- |
| Direct Linux with each of C, .NET, Go, Java, Rust and TypeScript | Each compiler builds and signs its own aggregate. The installed node admits it, rejects one update, commits another and recovers its lost reply after restart. The stream retains exactly one event with the committed effect ID. Look up both original command keys after restart and refuse a committed effect ID on the rejected key. |
| All six direct Linux guests, plus C over SSH, in a terminal devcontainer and on Windows with WSL2 (`windows-recovery`) | Edit while watching the project, deliberately fail the next compilation, then fix it. Check the corrected component digest. Restart with the edit cached and verify the last deployment still returns the committed value and the stream still has one event. Purge only the disposable workspace, keeping the edited source. |
| Direct Linux, six external SDKs | Check each independent client selection against the verified native manifest and client index. Use the [client walkthrough](../learn/install-a-transaction-client.mdx) to run callers. |
| Native Windows portable runner | Export the exact public C build from the stopped WSL workspace. Reject it with `portable-transaction-profile-not-qualified` before creating a backend or a test report. |

At first activation, the namespace may be absent. The node exposes management
so the operator can create it. Confirm the audited operation, stop the node
cleanly and restart the same installation before the first read. This
restart and the later restart for original-key recovery serve different
purposes. Missing either observation leaves the run incomplete.

Use the [compiler and host comparison](../testing/installed-transaction-recovery.md#compare-the-six-installed-compilers-and-hosts)
to check source identities and the packaged results. Keep a failed or
interrupted workspace intact until the operator recovers the original
intent and confirms that the node and build owners have retired.

## Test an installed application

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
monotonic and wall clock grants and .NET's monotonic clock grant. Verify
those grants before invoking a fixture. A missing grant prevents the guest
from starting.

Windows bundle acquisition publishes the cache entry only after the last
file has been written and verified. Keep the original application outside
the cache so that a failed transfer leaves it available for inspection.

The WSL image and packaged Linux qualification image install Ubuntu packages
from checked-in SHA-256 locks. If Ubuntu's live archive, security mirror and
dated snapshot cannot return a package, the installer requests the original
filename from Ubuntu's Launchpad primary archive. Every source must match the
same digest before offline installation.

The `Packaged developer qualification` workflow stages a small test conductor on
a fresh Windows x86-64 runner and a disconnected Linux OS container. The Windows application runs the authenticated native
frontend, WSL image, native Linux runtime and six language tool bundles. The
Windows job does not check out LSF or compile its runtime. The runner image has
preinstalled development tools; the frontend receives a restricted environment
whose PATH contains only Windows System32. Python runs the separate conductor.

### Check qualification inputs before scheduling hosts

From a maintainer checkout with Python 3.13 and GitHub CLI read access,
compare the proposed [policy file](../how-to/verify-candidate.md#candidate-selection)
with the two workflow runs. Set `Policies`, `ToolsRun` and `RuntimeRun` as in
[developer setup](../start/developer-setup.md#download-development-candidates).
The runtime run must contain the development test node.

```bash
python3.13 -B -m tools.check_dev_candidates --policies "$Policies" \
  --developer-run "$ToolsRun" --runtime-run "$RuntimeRun" --platform all
```

This command reads Actions metadata only. It checks each run's repository,
workflow, branch and commit, then requires one available archive per role.
Inspect `archives` for artifact IDs and expiry times. `uniqueArchiveBytes`
counts each candidate once. `totalTransferBytes` includes repeated downloads
by isolated runners. Both exclude test fixtures, verifiers and extracted files.

| Platform | Selected work |
| --- | --- |
| `all` | Both Windows schedules and all six Linux jobs |
| `linux` | Six transaction compilers, plus the C job's Rust, client, SSH and devcontainer checks |
| `windows` | Native frontend, portable checks and six standard compilers on WSL |
| `windows-recovery` | Windows and WSL recovery with the C transaction compiler and standard Rust compiler |
| `java-composition` | Separate composition checks with the standard Java compiler on Linux |

A missing, ambiguous or expired archive stops the check before host work.
Obtain a matching pair of builds and review their identities independently.
Only a maintainer who approves both exact policies and disposable provisioning
may select `policy_approved` in [the manual workflow](../../.github/workflows/developer-packaged-qualification.yml).
Its support job repeats the check. Each host authenticates the original
candidate signatures and inventories before use. A metadata preview,
a pull request contract check or a skipped schedule cannot qualify a host.
The workflow grants no publication authority.

The support artifact contains only the qualification scripts and independent
verification inputs. GitHub CLI 2.96.0 archives are pinned to the digests recorded
by the official [GitHub CLI release](https://github.com/cli/cli/releases/tag/v2.96.0).
The separately provisioned Sigstore trusted root is retained in
`packaging/dev/qualification-trusted-root.jsonl`, SHA-256
`65ca537f6ed8a47fd0e560c421baa1f6c1efb8b25fc200d8c5c02c0e92eb2b9c`.
Review changes to the root independently. A candidate archive cannot
supply its own trust root.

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

Docker creates a fresh local volume for `/home` in each Linux test host and
the devcontainer's SSH peer. It copies the two private account homes from
the image with their original owners. The direct host checks that the kernel
reports ext4 before installing the node. The server independently checks
its actual state directories. The writable image layer is unsuitable for
transactional state. Provision a local ext4 volume before retrying.

That lane exercises one maintained Rust project through direct Linux and SSH,
including real build/deploy/test, lost-response recovery, retained restart,
repeated stop/purge and source preservation. Both execute watch A/B and compiler failure.
The two initial nodes overlap under distinct Unix users with the same service
name. Each user must be denied access to the other home, and the direct node's
original deployment must remain callable after the SSH workspace is purged.
Each Linux frontend, including the devcontainer, rejects wrong-target and
tampered archives and a mismatched publisher identity before admitting a bundle.
SSH rejects a wrong host key and helper digest, then checks that a concurrent
start cannot replace or stop the existing node. Both Linux backends also
exercise the C transaction project. Five more disconnected Linux jobs each
run one of the other transaction compilers directly. The ordinary Windows/WSL
job runs the six-language greeting matrix.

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
deployment after the companion stops and is purged. The sixth workspace runs
the C transaction project over the same SSH transport. The Linux job's
255-minute ceiling includes the separate direct and SSH campaigns and OS
image builds. Individual application and build deadlines still apply. The
terminal container exercise does not cover the graphical editor walkthrough.

The `windows-recovery` selection runs a separate installed-package campaign in
a fresh owned WSL distribution. First, the C workspace recovers a committed
transaction, checks the original outcomes and tests the native portable
refusal. It then runs the watch and failure checks and purges the workspace.
The two subsequent Rust workspaces have distinct Linux users and node
identities. One configures the node's supported three-second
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

The newcomer workflow runs public commands. Editor tasks and host-native business tests have separate prerequisites. See [editor integration](editor-task-integration.md).

Each command has bounded output and a deadline. The schedule admits at most
360 completed commands per frontend, reserving the last 24 for status, recovery
and cleanup. The ordinary Windows run and the recovery run each use a fresh
frontend. Each command allows 4 MiB of JSON output, 256 KiB of stderr and up
to 1,800 seconds. Each schedule has a 7,200-second upper bound. A public receipt is at most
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
In the C job, the ten independently installed node workspaces across direct
Linux and SSH share a 7,200-second internal schedule after a 1,200-second
OS image build allowance. The host allows another
60 seconds for shutdown and waits 20 seconds between polls so setup and
cleanup also fit within the 384-command budget. Each inspection verifies the
exact container identity and has a 15-second deadline. Application
command and build deadlines are unchanged. On failure,
the conductor verifies the original container identity, attempts its bounded
stop, and inspects the result. Private state remains until runner teardown;
an unconfirmed container stop is reported as unconfirmed.

Individual receipts carry `qualificationComplete: false`. Use the
[installed host comparison](../testing/installed-transaction-recovery.md#compare-the-six-installed-compilers-and-hosts)
to check that the Linux, Windows and WSL observations all belong to the
same selected candidates. A successful WSL preflight alone cannot tell
you whether installation, recovery and cleanup completed.
