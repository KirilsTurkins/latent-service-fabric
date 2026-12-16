# Transactional keyed-state throughput

Use the controls below to measure the [transactional store](../../docs/architecture/state-and-effects.md)
on the target Linux host. The scenarios in `benchmark.toml` also cover guest
execution, recovery and providers. Record those observations separately.

## Bounded backing-store control

Run the embedded file control from the checkout on the intended measurement
host.

```bash
cargo run --locked --release -p latent-state --example state_throughput
```

The control creates a temporary redb file with a 32 MiB cap. It seeds 16 rows
of 128 bytes and uses five warm-up operations followed by 30 measured
operations per case. The cases cover durable commits, stale conflicts, fresh
point reads, bounded prefix scans and clean reopen with verification of the
last committed value. The JSON reports p50, p95 and p99
latencies, completed operation rates, logical value bytes and the file size
before and after the run.

The v5 report's `backingIo` section separates backend transfer counts, bytes
and `sync_data` latency from the four serial operations. Each series excludes
warm-up. Each committed edit must complete a sync. A zero sync count has a
null latency. A failed transfer, counter overflow or overwritten timing sample
invalidates the measurement. Each file keeps only the last 32 successful sync
durations and fixed counters, shared across every namespace. These timings
include kernel and scheduling time. Cached file reads need no device access,
and a completed sync cannot establish hardware power-loss behavior.

Two fixed writers also run 30 paired rounds for one
shared key and 30 for independent keys. Each round captures both preconditions
from the same view before dispatch. The sample requires one commit and one
conflict per shared-key round and two commits per independent-key round.
The JSON separates commit and conflict latencies and counts. Paired throughput
includes snapshot, scheduling and write time, and each writer latency starts
at submission. The pinned-view case times another 30 commits while
the original snapshot remains readable. It checks that compaction refuses the
live view, then records bounded compaction I/O, file growth and scratch limits
after that view retires. Reopen checks the latest committed value after
compaction. A separate 4 MiB file exercises the physical growth cap with
256 KiB fills and an atomic ledger. The report records whether the refusal came
before commit acceptance, the actual file size and time to reopen and verify
every preceding commit. Record the source, redb build, operating system,
filesystem and machine with any retained result. The full campaign adds signed guests,
dispatcher faults, cache variants and execution-owner observations.

[Userfault-pager research](../../research/userfault-pager/evaluation-plan.md)
defines a separate comparison against these existing selective operations,
explicit chunks and kernel-managed mappings. Page-fault/dirty counts cannot
substitute for logical read/write budgets, conflict checks or commit metrics.

## Query, commit and result maintenance together

Run the following control on Linux in a release build on the intended
filesystem. The normal commit test suite runs one correctness round. This
command adds five warmups and 30 measured rounds with fresh 16 MiB files.

```bash
LSF_MEASURE_MIXED_RETENTION=1 cargo test --locked --release -p latent-commit --lib \
  retention_cases::mixed::pinned_query_overlaps_writer_and_result_retirement \
  -- --nocapture --test-threads=1
```

Each round commits two 8-byte values, an inbox identity, one pending
effect and a 512-byte result. A read-only session reads one key while a
maintenance worker selects that command. A second command changes both
keys. The stale sweep must lose its compare-and-set. A fresh sweep reclaims
the eligible result body and leaves the original command, inbox, effect and
payload intact. The original session reads the old second value while
a fresh query sees both new values. The test refuses compaction with a live
reader, then closes it, compacts and verifies the linked bytes after reopen.

Read `percentilesNs` for nearest-rank p50, p95 and p99 and `samples` for
each underlying observation. The held-query and stale-sweep intervals
include the deliberate synchronization and overlap the commit. The commit
includes admission, staging and durable publication. The release interval
includes destruction of the read view. Logical charge, encoded value bytes,
compaction scratch requirements and database file sizes use separate fields.
The clock advances explicitly to eligibility. This test measures the shared
storage components independently of a guest, network, CLI or provider.

## Dormant namespaces and entities

Run the engine control on Linux in a directory with room for a 64 MiB
temporary database. It creates 1, 8 and 64 namespaces through the real
catalog, then stores 64, 256 and 1,024 entities across the 64 namespaces.

```bash
cargo run --locked --release -p latent-state --example state_dormancy
```

Each entity passes through the bounded scheduler, holds an owner during a
state-session write of 128 bytes and enters cleanup. The eight-key lane
table must be empty after each physical release. The control rereads every
entity at each step and after opening the original file again. Compare
logical payload, stored value and charged bytes with row count, file size,
process RSS and thread count. Missing
Linux process observations appear as null. The program supplies a trusted
test scope and measures the in-process catalog, scheduler and session. The
installed schedule below measures the guest and node.

## Management under storage and queue pressure

Run the following control on the native Linux ext4 profile.

```bash
cargo test --locked -p latent-wire --lib phase4::state_management::tests::effects::pressure:: -- --nocapture
```

The control derives the ordinary limits from a real namespace, committed
intent, admitted termination plan and a second live command. Three fresh
installations fill those exact row and byte limits while holding the ordinary
native slot, two readers and a queued read. Each schedule requires its own
ordinary rejection for queue length, accepted jobs or retained bytes.
The sole physical writer remains available. A separate blocked-writer test
checks expiry and retention of the original permit through physical retirement.

Each output row measures a single authenticated dispatcher inspection, pause,
administrative termination and receipt lookup in nanoseconds. Compare the
ordinary charge with the charge after pause and after consuming the plan.
The schedule rejects an extra command and an unfunded plan, checks a foreign
receipt lookup and refuses a resume without sufficient margin. The original
live command still completes and all physical owners drain. These are native
RPC adapter measurements including the journal and engine. Network transport,
CLI process startup and provider acknowledgement are outside these intervals.

## Installed stateless and state-enabled comparison

Use an unprivileged Linux x86-64 account on ext4 with the matching native
candidate and fixture helper from one successful native build. Obtain the
approved publisher policy, trusted root and verifier independently. Choose
a free loopback port and a fresh private directory outside the checkout.
The test installs a separate local runtime there and creates short-lived
test identities. The directory contains credentials and must stay private.

```bash
umask 077
python3 tools/run_native_transaction_workload.py \
  --release-directory "$Candidate" --publisher-policy "$ApprovedPolicy" \
  --trusted-root "$TrustedRoot" --verifier "$Verifier" \
  --fixture-helper "$FixtureHelper" --port 53287 --output "$PrivateResults"
```

The runner authenticates the archive and helper, installs the package, then
publishes the bundled echo and counter components under synthetic admission
trust. It starts a new process for each schedule and observes readiness,
invocation and shutdown separately. The echo comparison uses the same
executable, publication, input and CLI call before and after enabling
the transaction profile. Each interval includes five warm-up operations
and 30 measured calls. Inspect the first call separately from the warm
p50, p95 and p99. Times include launching the CLI and the local RPC.

The counter schedule measures 35 commits, 35 original replays and 35 fresh
queries at the corresponding committed minimum. Exactly 70 cell grants are
required. It fills the 35-row result quota, tries one additional key, then
checks its absence, the original commit, the last counter value, dispatcher
status, audited pause and operation lookup. A restart must preserve the
acknowledged value. The check covers a namespace limit on a writable
device. Engine growth limits and protection against unavailable storage
have separate controls.

Keep the per-process observations alongside `summary.json`. The output
includes process I/O deltas (including warm-up), cell wait counters, storage
bytes, component identities and the signed candidate identity. These
measurements include CLI and runtime overhead. Guest allocator usage and the
individual storage flush time inside an RPC remain unavailable. A failed
command must be investigated in its original directory. Use a fresh
directory for an independent run.

## Mixed Rust guest control

Build the maintained transaction aggregate for the pinned compiler and run the
existing native RPC fixture. Use a private filesystem for the fixture store and
record the source, component, engine and machine alongside the JSON sample.

```bash
guest_root=$(mktemp -d)/transaction-guest
python3 tools/compile_transaction_guests.py --language rust --output "$guest_root"
LSF_TRANSACTION_GUEST_ROOT="$guest_root" cargo test --locked -p latent-wire --lib   phase4::local_transaction::tests::mixed_queries:: -- --ignored --nocapture --test-threads=1
```

The result-boundary component also calls the command constructor directly
before and during a query. Its query can only succeed if the host returns
`WrongMode` each time. Check that the repeated query over the same minimum
leaves command, result, inbox, outbox and business state counts at zero.

The mixed control reads an original view while a write is paused, then uses each
commit's version as the minimum for a fresh query. It times 24 successful
commits, queries and original-result replays with two activation cells and
a paused dispatcher. The assertions check the final business value, one
durable command, result and effect per commit, and physical guest cleanup.
The p50 and p99 values cover each complete local RPC call. This trusted-local
profile has its own compiler and native runtime costs. Signed publication and
live provider costs are measured in their respective campaigns.

## Six signed Order Draft backends

Use an isolated Linux installation of the [reference application](../../examples/stateful-reference/README.md)
with six admitted backend pairs, operator and user access, the two loopback
listeners, HTTPS recipient and JetStream provider. Stop the node and keep its
state and provider identities. Start the downstream peers and leave the
application idle. Select the node profile with runtime memory accounting
(`providers.maximumSessionsPerTenant` set to 128 in the reference fixture).
This workload changes the active HTTP triggers and commits six real edits.
Use a dedicated installation without other traffic.

Supply a `six-backend-matrix` browser conductor input and its single-profile
operator configuration as owner-only files. The browser input's `node`
field names the Node.js executable. Pass the native node binary separately.
Choose a fresh output directory outside the checkout.

```sh
umask 077
python3 tools/run_stateful_reference_workload.py \
  --inputs "$PRIVATE_CONDUCTOR" --node "$LATENTD" \
  --config "$INSTALLED_NODE_CONFIG" --output "$PRIVATE_RESULTS"
```

The runner starts and stops the node. It times readiness, route selection and
preparation, HTTP exchanges and clean shutdown separately. Each HTTP timing
includes a new connection through the complete response. The first query uses
a prepared publication. It cannot measure cold compilation. The runner saves
the original client keys and preconditions before submission so an interrupted
run can be reconciled by lookup.

For an overlapping read and edit, use a fresh installation and output directory
and add `--overlap` to the same command. Both requests are sent over independent
connections before either response is read. The query must return the complete
original or committed projection, including its matching key version. The
runner also makes one explicit retry of the stale edit using the original
precondition, original key, a separate retry ID and the server's abort fence.
It requires a second aborted attempt on the same command and looks up that
attempt. There are 126 HTTP exchanges and 90 guest executions across six
publications in this mode. A lost response stops the run. Recover it with the
saved key before doing anything else.

Use `--concurrent-retry` instead of `--overlap` for two competing explicit
retry requests per stale edit. They use independent connections and distinct
retry IDs with the same original command, stale precondition and returned
fence. The client writes both IDs before either request. Exactly one response
must identify attempt two with a new abort fence. The other receives a
redacted refusal. The original-key lookup must agree with the winning receipt,
and a fresh query must confirm that the order was untouched. This adds six
exchanges (132 total) without increasing the 90 guest executions. A refusal
by itself never proves that a mutation did or did not commit.

In the default schedule each language has twelve fresh reads, one commit with two effects, commit
recovery, refusal of a second subject, a stale edit, a declared rejection and
its recovery. The initial, post-commit and final samples check idle workers,
runtime roots, memory and stack accounting as well as the process tree and
listeners. The execution counters must advance by eleven and then three.
The two recoveries, access denial and stale precondition cannot start another
guest. Keep the per-language samples and `summary.json` private. Compare
them on the same host and filesystem. This schedule measures 108 HTTP
exchanges and 84 guest executions. Use the [paired delivery check](../../examples/stateful-reference/README.md#check-the-paired-deliveries)
on a separate browser run for actual recipient and stream observations.

## Test guest limits and cancellation

Run the same command with `--failure-limits` against a fresh disposable
installation. Use the same namespace quotas as the saturation run below.
Grant Alice `cancel-command` on her original edit identities through the state
policy. The operator requires namespace inspection and dispatcher controls.
Leave both peers available to observe that no work is sent during this test.

Each installed backend receives three authenticated read-only queries with
smaller budgets. One unit of CPU fuel must reach the signed guest and exhaust
that unit. A 64 KiB memory allowance and a one-millisecond queue deadline
must each return their own typed pre-execution refusal. After every failure
the workload checks physical retirement, then reads the same draft from
a fresh invocation. These reads cannot add a command or an intent.

The workload then commits an edit, requests cancellation of its original
attempt and requires the already-committed disposition. It recovers the
same result and reads the new state. The private `summary.json` includes the
six component and compiler identities, limits, outcomes, host accounting
and pending effect pairs. Delivery stays paused. This schedule covers
postcommit cancellation. Use the commit barrier and staged-cancellation
tests for earlier boundaries.

## Hold a JetStream acknowledgement

Use the [deferred event runner](../../docs/development/deferred-jetstream.md#run-the-delivery-checks)
on Linux. Read the `latent.jetstream-backlog.v1` line from the native test.
The proxy forwards one real publish to JetStream and holds its acknowledgement.
While that call owns the connection, the protected store accepts 31 more
commands with distinct keys and seven-byte intents. Compare the samples at
1, 8 and 32 commands. Only the pending rows and durable payload bytes should
grow. A claim, buffer charge, publisher and connection belong to the active
attempt, never to each waiting row.

The proxy closes a connection after 128 frames in either direction.
The test records durable uncertainty for the interrupted publications. It
advances the fixture clock only to the scheduled retry time and checks
the original IDs, duplicate acknowledgements and stream positions 1 through
32. `heldMicros` measures the time behind the acknowledgement barrier.
`drainMicros` includes the first pass, the intervening broker and store
inspections and the scheduled retries. The fixture clock does not measure
real retry backoff. The final check requires all physical owners to retire.

For the independent tenant control, run the dispatcher with its bounded
test adapter.

```bash
cargo test --locked --release -p latent-effects --lib \
  indexed_hot_tenant_backlog_does_not_starve -- --nocapture
```

Read `latent.dispatch-tenant-progress.v1`. The first tenant has 40 durable
records with one active send held. The other tenant must receive an
acknowledgement before that send is released. The timer starts at dispatcher
startup and includes scanning and scheduling. Use the signed workload below
to measure guest cell retirement separately.

## Saturate the effect byte budget

Use the same inputs with `--hold-backlog` on a **fresh disposable installation**.
The operator needs dispatcher control, status and namespace inspection for both
users. Give each namespace 96 effect rows, 4 MiB of effect bytes, 64 command
rows and 1 MiB for recovery. Use the reference three-attempt effect profile.
Reserve enough tenant-wide capacity for both namespaces. Keep the two peers
available for independent observation. The workload takes ownership of the
node and deliberately leaves delivery paused across shutdown and restart.

Each of the six signed backends commits four edits for Alice. Two additional
edits on the last backend fill the byte budget to 4,085,276 bytes. Each effect
reserves 78,563 bytes including history. Only 109,028 bytes remain, less than
the 157,126 needed for a pair. The next edit must produce a recoverable
technical abort with the same fence on lookup, no effects and no state change.
Bob then commits independently. The operator reasserts the pause at capacity
and retrieves its audited receipt. No failed request is resubmitted.

The driver stops the node, checks that the application credential cannot read
operator capacity and verifies both ledgers with the installed operator.
A new process must recover the same two views and 54 pending effects, with
no active dispatch jobs, claims or guest owners. Inspect the private
`*-pressure.json`, `overflow.json`, `filled.json`, `capacity-*.json`,
`reopened.json` and `summary.json` files. Timings for operator calls include
CLI startup. This schedule measures a held dispatcher. Provider outage,
redelivery and recipient acknowledgement require separate observations.
Keep this installation isolated from production destinations.

## Switch publications with outstanding work

Use `--rollout` on a fresh six-backend installation. Set
`state.resultRetentionMillis` to 150000 for this exercise. Give Alice's
six bindings one explicitly reviewed result policy, for example
`draft-alice-recovery`. Set the same identifier on their state operations,
HTTP routes and scoped grants. Keep the six publication-specific access
policies, staging and dispatch authorities separate. Bob needs his own
result policy. Supply a second credential for the same Alice subject as
`rotatedToken`. The control rejects a different or missing recovery scope.

The operator pauses and drains dispatch before any edit. Each backend
rejects one request and commits another. The test rejects GET and HEAD
on the command route and a changed request under the committed key.
After shutdown, a new process selects a different publication for each
pair, checks both original replies through the rotated identity and
confirms Bob cannot obtain them. Each lookup checks the original pending
effect IDs without dispatching them. A third process starts after all
recorded body deadlines. It selects a third publication, repeats the
checks with receipt-only results and verifies the latest draft.

The schedule checks 126 requests, 36 retired guest executions, 12 command
records and 12 pending effects. On a slow machine a body can expire before
the first handover. Preserve the incomplete run and start a fresh disposable
installation with a window of up to 180000 milliseconds. Never rerun edits
against that history. Keep the test dispatcher paused while inspecting or
retiring the installation. Use the separate paired-delivery workload for
provider acknowledgements.

## Measure stopped-node recovery

Run the [three signed recovery schedules](../../docs/testing/java-transaction-qualification.md)
in separate fresh directories. Keep the provider, engine, compiler inputs
and native tools fixed. Pass `--require-recovery-costs` to the
[combined comparison](../../docs/testing/installed-transaction-recovery.md#check-the-executed-guest-and-client-combinations).
Read the ordered `recoveryCosts.actions` for `terminal`, `pending` and
`migration` under `campaigns`.

| Field | Observation |
| --- | --- |
| `wallNs` | Monotonic time from launching the stopped-node control process through output drain and reaping. Excludes conductor waits between operations. |
| `waitedChildren` | Linux user and system CPU microseconds, page faults and filesystem block I/O counters for children reaped in the interval. Keep other child workloads out of that conductor. |
| `storeBytes` | Backing file size when inspecting a namespace. This can include reusable space. |
| `logicalBytes`, `rows`, `archiveBytes` | Row data and encoded snapshot size. Compare creation with the independent inspection of the same snapshot. |
| `importedRows` | Rows imported into a fresh, paused root. Review and resume are separate operations. |

Keep both refused migration stages in the sequence. A successful process
exit can carry an operation refusal. The reader checks the disposition
and retirement of the workers for each call. Block I/O counters do not
measure bytes or device flush time. These short schedules measure distinct
operations, so pooling them into one latency percentile would hide the
cost of restoring, resuming or rejecting a request.

## Interpret compiler, activation and client measurements

Each transaction template's Linux `buildHost` entry separates the first
source-to-package attempt, unchanged cache verification and disposable
signing. Wall time includes process startup and snapshot checks. Controller
CPU and waited-for child CPU use distinct clocks. Fault counters cover
those children. For Windows packaged runs each finished local command has
a `windowsProcess` observation. CPU time is in 100 ns units. The optional
peak working set and page faults belong to that process only. Neither
WSL2 nor a remote compiler contributes to these Windows counters. Keep an
unavailable observation separate from zero.

The [combined application comparison](../../docs/testing/installed-transaction-recovery.md#check-the-executed-guest-and-client-combinations)
attaches `costs` to each guest's actual component and compiler selection. It
measures preparation with selection, the first prepared HTTP request and
the median of nine serial warm queries. The overlapping read, committed
write, conflicting edit, retries, rejection and lookups retain their own
durations. These short schedules show observed costs for specific inputs.

Each interval reconciles the number of cell grants against retired memory
ledgers. The three observations include cumulative cell wait, process RSS,
threads, handles, connections and the shared prepared image cache. Later
languages run with earlier images in that cache. Its growth and the node's
RSS cannot identify a guest's live heap. Per-guest allocator bytes, managed
GC time and individual store flush latency remain unobserved here.

## External client process costs

Run [the six-client recovery scenario](../../docs/testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks)
on Linux with the exact prepared SDK products. Keep the node, CLI, recipient
and test harness measurements separate. Each language starts 18 client
processes sequentially. In order they exercise caller cancellation and
transport shutdown on separate requests held before admission, lost rejection and commit
replies, delegated commit and rejection reads, both revoked permissions,
original commit and rejection recovery, two
unauthorized principals, conflicting input, a fresh query, a stale edit
and explicit retry, pending history, administrative control and settled
history. The stale edit and its retry share one process.

Read `campaign.clientUsage` for totals and the
`external-process-usage` case for the 108 individual samples. Each Linux
subreaper measures its own waited-for children with `RUSAGE_CHILDREN`.
User and system CPU time include language startup. Wall time includes
the supervisor and retirement. `peakChildRssKiB` is the maximum reported
child RSS across those processes. It can include the inherited launch
footprint. Do not sum those peaks or treat page faults as allocated bytes.
The sample records major and minor faults and voluntary and involuntary
context switches. Allocator churn, language heap attribution and steady-state
throughput require separate profiling. This serialized schedule does not
estimate parallel client capacity or Windows build cost.

## Required metrics

- `transactions_per_second`
- `conflict_rate`
- `commit_p99_micros`
- `bytes_read`
- `bytes_written`

## Required variants

- cold artifact cache
- warm raw artifact cache
- warm AOT cache
- mapped/prepared cache where applicable
- success and bounded failure paths
