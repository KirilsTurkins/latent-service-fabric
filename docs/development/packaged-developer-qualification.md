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
After removing the donor home, fresh accounts rebuild independently
with and without network access. The C application includes two private
headers and a resource on the disconnected leg. Its compiler starts a
separate Bubblewrap sandbox for captured dependencies. The donor and
disconnected recipient run the pinned Ubuntu userspace in rootless
namespaces so the compiler can start that sandbox. The recipient has only
loopback and receives no GitHub token. The check stops before installation
if the runner cannot start the nested sandbox.

On GitHub's hosted Ubuntu VM, a restricted kernel needs an
[AppArmor rule for user namespaces](https://documentation.ubuntu.com/security/security-features/privilege-restriction/apparmor/).
Only the manually selected development workflow may load a temporary rule
for its private, digest-checked Bubblewrap executable. The runner invokes
the policy loader without credentials from the job. The compiler, helper
and application run as ordinary users. The job removes its rule when each
host exits, including on failure. Existing profiles, kernel settings and
Docker filters stay in place. Local setup never invokes this loader.

The C job also compares a verified beta.0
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

On both hosts the C shipping project runs `shipping-0` first in the local
Wasmtime test host. The schedule checks the actual typed reply, then verifies
that packaging is still blocked until the full suite passes on a real node.

A missing host, skipped operation or portable-only test cannot establish
a working installed node.

## Read the measurements

Download the `application-` artifact for the host, language and run
attempt. Check `completed`, both selected run IDs and `source` in
`application.json` before comparing results. Keep the report out of the
application repository.

- Compare `samples.creation` for each starter against its own beta.0
  baseline. The limits use the number and uncompressed bytes of files,
  including dotfiles, native manifests, locks and tests. The full walk
  must agree with the staged Git blobs. `history` reports the packed
  first commit and growth after each change separately.
- `installation` separates environment creation from wheel installation.
  The first two `commands` cover project creation with downloads and the
  first node response. Check `prompts` for these interactive commands and
  `decisions` for later scripted calls. The times in `stagesMillis` can
  overlap. Use `elapsedMillis` for the total.
- Use the selected release files to measure package downloads. On Windows,
  `downloadBytes` includes the extracted Linux verifier. Subtract the size
  of `gh-linux` to compare that total with the package estimate from
  `--plan`. To measure the additional network transfer, use the size of the
  pinned verifier archive.
- For the [timing check](../../tools/experience/measure.py), compare three
  warm invocations with another three on the same host
  configuration, guest and workload. Flag a median above the baseline
  median plus the largest of six median absolute deviations, half the
  baseline median or 250 ms. This allows for runner variability and timer
  noise on fast calls. Investigate the changed stage before updating a
  baseline. This threshold does not predict first-run time on a new host.
- Compare `firstApplication` and `secondApplication` for shared files and
  downloads. The Linux C and Java jobs also report `tenApplications`,
  `secondLanguage` and reclaimable bytes. Check `toolkitUpgrade` in the
  Linux C job for the cost of keeping a second version. Distinguish logical
  file sizes, allocated Linux blocks and temporary snapshots.

## Check a starter locally

For a quick check, run this command from the LSF repository against a
fresh starter with its own Git root. Use a disposable checkout. The
[counter](../../tools/compact_budget.py) reads files and the index without
staging or changing them.

```sh
python -B -m tools.compact_budget PATH_TO_STARTER
```

Count all regular files outside `.git`, including dotfiles, native manifests
and locks. Compare the sum of their uncompressed lengths with the same
beta.0 template. The walk must agree with Git’s list of tracked and visible
untracked files. A hidden SDK tree or ignored output fails the check. In
the full schedule the staged blobs must also match after each commit.
Git pack size and growth are separate measurements.

Each standard starter, including Task.Delay, must fit in eight files and
64 KiB. Each stateful starter must fit in twelve files and 96 KiB. Where
there is a matching beta.0 starter, require at least 70% fewer bytes and,
for standard starters, at least 90% fewer files. Blank projects and
broker-free counters have only the absolute limits.

## Check the rendered guide

Open the [first application page](../start/application-development.md)
on a clean supported account with the stated prerequisites. For a Development
trial, use the independently verified [candidate installer input](../start/developer-setup.md#install-the-candidate-launcher)
in place of the release URL. Keep the maintainer checkout out of the session.

Follow the selected host and language instructions. Get a reply, find the
handler, change the greeting and check that the failed assertion identifies
the old expectation and its location. Fix the test, stop the application and
reopen it from a new terminal. Check the clone and troubleshooting steps.
Fix and repeat any step that needs an undocumented command.

Report the host, selection, commands, prompts and results. Check language
services separately from command and browser runs. Omit private paths and
credentials.

## Choose a host schedule

The [manual workflow](../../.github/workflows/developer-packaged-qualification.yml)
runs outside the source checkout. The support job stages a pinned verifier,
the independent trust root, the conductor and its fixtures. For application
jobs it also rebuilds the exact signed starter, authenticates the selected
pair and prepares the hash-locked installer. The runner receives no local
compiler or developer credentials from a contributor's workstation.

You can rerun the application checks against the same approved builds after
a correction confined to the test harness. The support job compares the
candidate and workflow commits. Only edits to existing application probes,
their tests or this guide qualify. The rebuilt starter must still match the
signed archive byte for byte. The probe checks the complete selection before
installation and records both commits. A change to the product or workflow
requires a new pair of builds.

In the installed Order Draft check, `pendingEffects` reflects the last
dispatcher poll. A successful edit can be newer than that count. The
[backlog check](../../tools/performance/draft_backlog.py) waits for an
observed count of eight while paused, both before and after restart.
It repeats only the read-only inspection, up to 24 samples within a
three-second polling budget. An unexpected pause state, a control change
or extra paused work fails the check. The foreground run also waits for
a sampled zero before measuring idle CPU. Each delivery still needs its
own committed identity and an independent recipient observation.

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

The three `applications` choices use the full `all` inventory for preflight
and select the application jobs separately. A language job downloads only
the products needed for its work. The preview is an inventory estimate.
Use the command measurements for actual transfers and the storage report
for installed, expanded and temporary files.

A missing, ambiguous or expired archive stops the check before host work.
Obtain a matching pair of builds and review their identities independently.
Only a maintainer who approves both exact policies and disposable provisioning
may select `policy_approved` in [the manual workflow](../../.github/workflows/developer-packaged-qualification.yml).
Its support job repeats the check. Each host authenticates the original
candidate signatures and inventories before use. A metadata preview,
a pull request contract check or a skipped schedule cannot qualify a host.
The workflow grants no publication authority.

### Read the host results

- [Windows and WSL2](windows-qualification-handoff.md) separate Windows
  portable calls from node execution in the owned Linux distribution.
  Check the [Windows schedule](../../tools/dev_packaged_windows.py) and the
  [recovery schedule](../../tools/dev_packaged_recovery_windows.py). Keep
  unconfirmed shutdown, missing installation and uncertain operations visible.
- [Linux](../../tools/dev_packaged_linux.py) uses a fresh Ubuntu account with
  private storage and a host-specific compiler. The expanded schedule also
  checks direct Linux and SSH with separate identities. The
  [container client](../../tools/dev_packaged_container_client.py) tests the
  supported devcontainer path with an explicit peer.
- The [installed application check](../../tools/dev_packaged_application.py)
  runs the same compact Rust project twice over the selected transport.
  Check that both directories require independent consent, receive an
  actual activation and pass their tests without changing a source file.
- For the [watch and recovery walkthrough](../learn/deliver-and-recover-a-capsule.md),
  require a live response after each promotion. A bad edit must keep the
  prior service available or explain why it stopped. Inspect the original
  deployment after an uncertain response. Never send a replacement command
  to find out what happened.

Individual receipts carry `qualificationComplete: false`. Use the
[installed host comparison](../testing/installed-transaction-recovery.md#compare-the-six-installed-compilers-and-hosts)
to check that the Linux, Windows and WSL observations all belong to the
same selected candidates. A successful WSL preflight alone cannot tell
you whether installation, recovery and cleanup completed.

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

A stopped node can still have an active clock lease. Inspecting transaction
hosts offline can extend that lease after shutdown. The Linux helper waits
for the later of the previous owner's remaining lease and the recorded
restart time, up to five seconds. Include this wait in end-to-end startup
timing. The node still verifies its clock and durable ledger on every start.
If the clock has moved backwards, correct the clock and preserve the ledger.

## Test an installed application

Use [Application libraries](../how-to/application-libraries.md) for a compact
project. The following commands exercise the expanded frontend and SDKs.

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

The directory contains the project descriptor, selected build inputs and
referenced dependency bytes. Treat these as private project material. Files
outside the build selection, installed tools, workspace trust and execution
approval stay behind. Provision the matching compiler and review the recipe
in the destination workspace before building. This command neither resolves
packages nor executes a build.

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

Inspect the candidate, then run `rust_capsule review-lock ./greeting
--candidate ./candidate.json --expect "$REVIEWED_CANDIDATE"` with its
reviewed SHA-256 digest. The disconnected Ubuntu schedule exercises this
path with two local crates and an embedded text resource. It moves the
originals aside, verifies the copied graph, and refuses a second copy
using an incorrect review digest. Its `separateOfflineAuthoring` entry
reports transfer only. Both container workspaces build the original
greeting because nested compiler mounts are outside the container profile.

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

For C and Rust, check worker creation, wakeup, joining and isolation between
activations. Include the timer service in the executor budget. Use the
[network qualification procedure](../testing/sdk-network-qualification.md)
for programs that require socket access.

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

Use the [TypeScript scheduling limits](../testing/typescript-runtime-semantics.md).
Check both runtime clocks, the activation runtime and explicit timer cancellation
under the selected application budget.
