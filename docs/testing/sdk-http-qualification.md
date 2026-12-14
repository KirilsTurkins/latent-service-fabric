# Collect signed HTTP results across six SDKs

The [PR #2413 results](evidence/sdk-pr-2413-c510e97/README.md) include all
18 dependency, HTTP and socket entries and six signed runtime campaigns.
The report uses the PR head for socket jobs and the integration checkout
for HTTP and dependency jobs. Its candidate table covers 18 additional
outside-project builds at a separate revision. The [installed SDK comparison](evidence/sdk-installed-c5306c4/README.md)
combines these source results with a newer developer tools candidate and
its clean-host tests. The original report retains its unassessed installation status.

The [PR #2411 report](evidence/sdk-pr-2411-76aa171/README.md) includes
all six dependency, HTTP and socket programmes, the Rust worker and timer
measurements, and three shared provider and Linux reports. Five dependency
profiles report zero outstanding tenant ledgers after the first warm call.
The synchronous TypeScript dependency run has no tenant ledger observation.
Its signed Fetch programme uses the separate Promise engine.

The [results from PR #2409](evidence/sdk-pr-2409-c11b41d/README.md)
compare all six SDKs across dependency changes, HTTP requests and socket
clients. The TypeScript dependency row uses the synchronous profile. The
Fetch application and its asynchronous tasks run in a separate component.
The [Rust runtime report](evidence/sdk-pr-2409-c11b41d/rust-runtime.json)
also includes the two default executor pools and the timer capacity cases.

On SDK branches the signed Fetch job also builds two ordinary Promise
programmes using its existing engine, splicer and five native products.
The lifecycle programme covers work accepted before the root returns,
callback failures, unhandled rejections and a recurring timer stopped by
the invocation deadline. The second programme isolates task, queue,
native owner, timer and memory pressure. Each boundary call is bracketed
by successful calls with fresh guest state. The summary keeps these
observations under `fetch.scheduler` in `http.json`. Its counts describe
scheduler calls and admissions, separate from the peer's HTTP requests.
Old archives without this section provide no scheduler result.

Use the GitHub CLI with read access to the repository. Supply the pull
request head and the actual checkout from its build jobs. GitHub builds
the merge commit in these jobs, so the two hashes can differ. The report
only combines runs with the same head and the same checkout.

To see all six guests across dependency builds, typed HTTP and outbound
sockets, use a fresh directory and let the collector find the PR workflows.

```sh
python tools/sdk_pr_qualification.py --head "$head" --checkout "$checkout" --output sdk-results
```

Open `sdk-results/README.md` for the table or read `summary.json` in a
script. Exit code 2 means the table has gaps or a workflow did not pass.
Exit code 0 requires all 18 cells and their workflows to pass, plus the
selected supplemental jobs. Socket and Rust thread jobs test the PR
head directly. The other jobs test the integration checkout.
Ambiguous runs and mixed revisions stop collection. The table covers
source workflows only. Packaged installation and production provider
qualification remain separate.

Add `--require-runtime` for the six signed scheduling campaigns. The
`signedRuntime` table in `summary.json` tracks these independently of the
18 cells. Rust runs the worker and timer jobs. The C job also runs pthread
and C11 workers on its HTTP products. Go contributes its admission, queue,
timer and synchronization results. Java contributes four TeaVM programmes.
The .NET workflow must supply both ordinary Task and published-library runs.
TypeScript uses the Fetch engine for the Promise lifecycle and limit cases.
Older HTTP reports without a campaign show `not-run` and return exit code 2
when this option is set. The command reads the existing artifacts and starts
no builds.

The [PR #2412 results](evidence/sdk-pr-2412-2f87b51/README.md) include all
18 source cells. They also include the Rust workers and timers, 37 ordinary
.NET calls, four published .NET calls and 39 TypeScript scheduler calls.
The C, Go and Java campaigns were absent from the compact runtime reports
on that revision.

## Installed candidates

To compare a PR with a separate candidate in one directory, use the direct
candidate commit and its developer tools workflow ID. Add the independently
approved installation run when available.

```sh
python tools/sdk_pr_qualification.py --head "$pr_head" --checkout "$integration_commit" \
  --require-runtime --candidate "$candidate_commit" "$developer_run" \
  --installed-run "$schedule_run" --output sdk-comparison
```

`candidate.json` retains the three outside-project builds per guest and
`installed.json` records the Linux, SSH, devcontainer, WSL and Windows applications. The
comparison shows the candidate commit and conductor separately from the PR.
Omit `--installed-run` to see the candidate alone. In that case the installation
status remains `not-assessed`. A selected incomplete installation returns 2
without changing the original PR outcomes.

The comparison requires the relocated two-crate WSL project as well as both
host jobs. A historical schedule can have a successful workflow conclusion
and still lack this result. In that case the comparison records
`outsideRustProject.status` as `not-run` and `packagedInstallation` as
`incomplete`. The [installed project walkthrough](../development/packaged-developer-qualification.md)
describes the trust change and the expected greeting.

After an independently approved [packaged schedule](../../.github/workflows/developer-packaged-qualification.yml)
has run on Windows and Linux, collect its observations before the artifacts
expire. Use the same developer tools candidate run and source commit that
the schedule selected.

```sh
python tools/sdk_dependency_qualification.py --run "$developer_run" \
  --checkout "$candidate_commit" --packaged-run "$schedule_run" \
  --output installed-results.json
```

The command downloads reports only. It cannot grant approval, provision
a host or install software. The `packagedInstallation` section names both
candidate builds and the conductor commit. A missing, pending or failed
platform keeps the command from reporting success. Each result includes the
job and artifact identifiers when available.

On a partial rerun, GitHub may assign a new job ID to an earlier success.
The reader matches the original execution by workflow run, revision, job
name, runner and both timestamps. The reported job and attempt identify
the archive producer. `carriedForward` identifies the entry in the latest
attempt. A failed, missing or newly executed job cannot inherit an old pass.

On Windows the six applications run on WSL and then on the native portable
host after distribution removal. Linux exercises Rust on a disconnected
Ubuntu container and a separate SSH backend. The Rust graph transfer checks
offline relocation and rejection of a stale lock. The disconnected container
does not build the relocated graph. The original source-build flags remain
unchanged because separate jobs produced the installed observations.

The devcontainer entry records the editor task digest and the number of
Rust cases run on its remote node. The Windows recovery entry preserves the
two distinct uncertain outcomes after a lost operation or expired receipt.
It checks the original journal across shutdown and reports whether an
effect was replayed. The comparison omits the journal, workspace paths
and command arguments.

## Reading the source measurements

When available, the first-call and warm-call tables use the same seven owner
categories and native memory counters. The first interval surrounds the
selected invocation in the watch hook. A subsequent command repeats that case
on the same signed deployment. Each interval requires exactly one reusable
Store and a complete budget release. The removed build keeps the selected
runtime but changes the application. Changes in time and memory include the
work performed by the dependency itself.

The same-component table pairs the warm call with a new activation that
returns the three-byte string `CTL` before entering the dependency. The
signed component, publication, grants, fixtures, method and timeouts stay
the same. Both requests use three-byte greeting arguments. The runner
checks the exact reply and a different activation ID. The control runs
after both original samples so its work cannot affect their counters.
Runtime initialization, including any implicit workers, still counts.
The synchronous TypeScript profile reports fuel and guest memory without
claiming a worker observation. Earlier runs omit the table.

The Linux supervisor reads the live child’s `smaps_rollup` after the first,
warm and plain calls. It returns counts only and checks that the child is
still running after the read. The qualification requires all three samples
for every deployment. Private and shared pages account for the resident set.
PSS divides the cost of shared pages among processes. Anonymous pages may
also be private or shared. The counts cover the entire node, including
engine setup, mappings and caches, even for the synchronous TypeScript
fixture that has no capability broker. The three observations cannot
isolate a single allocation or show how much memory peaked during a call.

The retirement table reports how long it took to **observe** release after
the invocation result arrived. Each management query and any wait between
queries contributes to this interval. A single query means the first sample
already showed balanced ledgers. The measurement cannot identify the exact
instant of the final free. The separate tenant sample after the initial warm
call also checks for retired sessions, remaining children and held memory.

The dependency table separates cold authoring, verified cache reuse,
deployment, first invocation and warm invocation. For jobs with resolution
timings, the preceding table shows the time spent creating a native lock
where applicable, resolving inputs, reviewing the candidate and checking
the installed lock offline. Each measurement includes the original CLI
process. The six guests use local fixtures, so these numbers do not estimate
public registry latency. Each stage records its own reviewed lock size and
SHA-256. The initial digest must match the one transferred to the offline
workspace. Earlier archives omit these measurements.

When the PR runs the Rust thread workflow, `rust-runtime.json` compares the
first and second pool call with a warm greeting on the same component.
The timer report preserves two node runs for each timer application.
Client time includes dispatch, execution and return. The first call can
also include cold preparation. The greeting uses different application code,
so subtracting the two timings cannot isolate scheduler overhead.
The report keeps component sizes, sysroot and compiler observations,
guarded stack mappings, fuel, guest peaks, process memory after retirement,
parked samples, resource refusals and recovery. The polling component
retains the original native results and individual guest costs. A missing
broker counter in a single-tenant run stays unreported.

The buffered output cases use an ordinary Rust `BufWriter` over a local
short writer. After all eight bytes have reached the writer, its flush
waits for the caller to drop the join handle and leave scope. The native
control joins instead so it can observe success and the late panic directly.
On the node, both tenants must see a guest trap on the failed flush. A
successful call in the other tenant follows each trap. Each call retains
its own memory, fuel and retirement counters. These cases cover worker
draining and make no claim about delivery to a remote peer.

The Go adversarial suite builds a second component with a different
`main.go`. It reuses the standard suite's native tools and SDK bindings.
The report verifies the digest of the preceding qualification and checks
each of the nine deployed revisions against the second component.

To collect only HTTP results, specify each workflow run explicitly.

```sh
python tools/sdk_http_qualification.py --head "$head" --checkout "$checkout" \
  --run "$c" --run "$dotnet" --run "$go" --run "$java" \
  --run "$rust" --run "$typescript" --output http.json
```

| Guest | Workflow | Observations |
| --- | --- | --- |
| C | c-guest-authoring | libfetch and libucl with the same native products and standard runtime inputs |
| .NET | dotnet-guest | HttpClient.Send, SendAsync, cancellation before dispatch and uncertain mutations |
| Go | go-guest | Standard and adversarial requests with one component, then the original and renamed client graphs |
| Java | java-guest-feasibility | Two published factories and two outside private JAR graphs, including separately named handler cases |
| Rust | rust-worker-http-sdk | waki and golem-wasi-http client archives, sibling progress and a worker still outstanding at root return |
| TypeScript | typescript-guest | Signed default Fetch and one-shot bodies, with the original node report bound to the build |

Pull requests from `sdk/` branches retain the small JSON reports for seven
days alongside the language jobs' existing diagnostic archives. Rust already
has a compact archive. Collection verifies the workflow, build checkout,
job attempt, archive size and digest before reading the reports in memory.
No build or service starts during collection.

Omit a run to see its language marked `not-run`. An earlier job without the
compact upload is marked `report-not-produced`. The command exits with 2 for
partial coverage. Failed workflows keep their conclusion and job link.
Missing or mismatched evidence in a reported success stops collection.

A complete result covers the named cases. It does not grant opaque TCP
access, cover every middleware retry or prove a remote rollback. Keep the
[separate socket observations](sdk-network-qualification.md) with their
original client, provider and authority identities.

## HTTP attempts and uncertain outcomes

The peer table uses the final event logs from the six signed suites. Each
request must have one connection, one start and one close. For the mutation
cases the peer accepts a POST, records the commit and closes without sending
a reply. The report compares those events with the number of uncertain calls
and retains the peer request numbers in `withheldResponseRequests`.
The guest cannot infer whether a mutation succeeded from the missing response.

Redirect responses and target contacts are counted separately. Parallel
requests, denied calls and follows can all change the ratio of case count to
request count. Use the individual programme's controls to interpret those
counts. Totals alone cannot establish that every middleware implementation
avoids retries.

## Reading the Rust worker results

The two pools use separate published HTTP clients. The peer holds one
response before its headers and another partway through its body. The
cancel case keeps both responses pending until the operator cancels
the root. The deadline case lets the second worker finish its body and
issue two JSON requests while the first worker still awaits headers.
The original five-second guest deadline applies throughout. A queued
result at guest return cannot replace either terminal error.

The live stop case sends SIGTERM while the peer holds both responses.
The node must exit cleanly, report zero leases and live Stores, join its
epoch helper and flush telemetry. A lost RPC reply cannot establish
cancellation or retirement. The test reopens the same node directory,
prepares the existing publication again and checks its original revision.

Each cancellation and deadline is followed by a call from a second publication with
its own tenant, grants, endpoint and credential. The first publication
also completes a new call after each interruption. The node has one
execution cell. The two peers see 20 and eight requests respectively.
Earlier reports with 18 primary requests carry no live stop result.
The archive keeps full pending and retired observations in separate
`node/rust-thread-http-*.json` files. The summary binds each additional
file to its SHA-256 digest. The
[first two-tenant run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49077041209)
reached the final write but exceeded the 256 KiB summary limit.
