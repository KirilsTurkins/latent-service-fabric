# Measure standalone resource ownership

Run a real node with a bounded workload and record how usage changes from admission to cleanup. Measure providers, rendering and registry traffic separately.

## Find the slow step

Start with one correct response and its request ID. Keep the payload, grants,
deadline, cell count and queue limits fixed. Choose a control from the
[standalone performance guide](../../benchmarks/performance/README.md).

| Observation | Check first | Follow up |
| --- | --- | --- |
| The first call is slow | Time readiness and the first portable request separately. Check preparation misses. | Compare another fresh process, a prepared hit and an isolated AOT load. |
| The median looks good but p99 rises | Compare planned arrival, actual send and completion. Inspect sender lag, in-flight work and drain time. | Compare the busiest interval with a lower load. Keep refusals, timeouts and missed offers in the original result. |
| A slow provider holds up an edit | Compare [foreground edits during dispatch](../../benchmarks/performance/README.md#exercise-the-installed-order-draft) with the oldest pending age, claim delay, provider acknowledgement and durable receipt. | Inspect pause and retry state. Reconcile uncertain delivery before considering a retry. |
| Idle CPU increases after a backlog drains | Compare idle ticks before and after the same delivery count. The dispatcher polls the due index and recomputes pending age. It reuses aggregate counts only across unchanged outbox observations on the same open store. | Check for repeated outbox changes or a busy writer. An explicit management refresh walks retained effects even when nothing changed. |
| Writes interfere with reads | Compare fresh reads alone and during independent writes. Inspect the store queue and immediate commit time. | Repeat on one hot key. Reopen the store and check the original results before counting commits. |
| One tenant slows during a burst | Check the quiet tenant's worst interval and each recovery window. | Inspect live cells, queued work, provider time and post-burst follow-ups. |
| Memory stays high | Compare live owners after drain with charged pages, file cache and address space. | Repeat the same cycle and check for growth in live owners or descriptors. |
| A second `lsf run` or an edit is slow | Separate launcher time, `stagesMillis`, builds and first reply. | Compare invocation on the running project. Check compiler starts, changed inputs and transfers. |

Use the diagnostic build to locate the cost and an ordinary release build
to measure the change. Keep request identifiers, tokens and raw traces local.
Do not raise a deadline or memory limit to make a comparison pass.

Save a copy of the active configuration before changing a limit. A larger
queue can absorb a short burst only when the measured wait still fits the
request deadline. It cannot fix a sustained arrival rate above capacity.
Use the [mixed recovery test](../../benchmarks/performance/README.md#mixed-pressure-and-recovery)
to check the quiet tenant and the next burst. Retest the original workload
after one change. If it gets worse, drain the test node, restore the saved
configuration and restart it. For compiler or allocator changes, follow the
[engine comparison procedure](../reference/standalone-node.md#choose-an-engine-setting).

## Ownership and populations

- Fixed: one explicitly owned node, configured runtime/control/compiler pools,
  installed provider registrations and shared listeners. The external HTTP
  fixture and ephemeral CLI processes are different owners, not node workers.
- Dormant: increasing actual admitted capability-enabled deployment records,
  without invocation. The profile uses two shared service/contract bindings;
  that fixed binding configuration is included in the baseline. Metadata and
  configuration growth are not presented as zero-cost service density.
- Active: actual guest Stores/cells, broker handles/calls/results, provider
  queues/connections/workers and I/O buffers. An explicitly held real TCP
  request must be observed before cancellation. Acceptance of cancellation is
  not cleanup: peer EOF, terminal result, reclaimed counters and process reap
  are separate observations.
- Recovered/unrouted: repeated quiescent snapshots after bounded churn and after
  deletion of deployments. Unrouting does not delete retained publication
  evidence, package files, terminal records or prepared-cache contents.

Compare dormant and active deployments under the same limits. Measure unique inodes and allocated storage separately for shared renderer inputs. Include DNS answers, pool waiters, token acquisition and redirects for OCI traffic.

## Collection and load

`tools/phase3_resource_campaign.py` has explicit finite `smoke` and `campaign`
profiles. Both are manual; the larger profile is not added to CI. The shared
`Process`/`OwnedProcess` harness reserves the unreaped process group, bounds
stdout/stderr, cancels descendants and reaps before refunding ownership. No
unrelated container, system PID or target volume is adopted.

The sampler walks only the owned process tree, with byte, task, descriptor,
network-row, process-count and wall-time limits. TCP/UDP namespace rows count
only when their inode belongs to a sampled process descriptor. PID/start-tick
and actual executable hashes bind observations. Every scan is non-atomic;
descriptor disappearances and inventory/inspection/proc time brackets are
retained. The sampler's own process is outside the node population.

Open-loop arrivals have an immutable monotonic origin and fixed planned times.
Completions do not pace new arrivals. A full finite outstanding-client set
produces a recorded `client-shed` arrival, never an invisible queue, retry or
success. Retain offered, attempted, shed and completed populations separately,
including launch lateness and scheduled-to-completion delay. The explicit
overload episode is separate from successful-call latency distributions.

Provider failure is not the same as RPC failure. The maintained HTTP guest
returns `11` for typed uncertain delivery after the controlled peer actually
disconnects. The blob guest returns `10` for an invalid-state handle, not `11`
(permission denied). The collector retains unclassified call results before
checking expectations, records the peer observation, and does not count these
guest-returned error values as successful provider work.

Likewise, `grpcCode: resource-exhausted` on a transport failure is not the same
as a platform `code: resource-exhausted` with known nonacceptance. The overload
episode records both populations and unknown outcomes separately; it never
retries an ambiguous mutation or attributes a transport limit to the node's
activation queue without observation.

Report refused populations separately. A successful smaller workload cannot establish capacity for a larger one.

CLI latency includes process creation, connection setup, RPC, possible queueing
and preparation, provider work, and actual process reap. It is **not** isolated
provider network latency or a single-hot-service throughput comparison. Cold
means the first invocation of that target in a fresh node; cache/preparation
counters must accompany interpretation. Cache eviction can make later requests
cold again. No universal Docker/Kubernetes or hardware-independent timing claim
is supported by this protocol.

## Unknowns are not zero

`/proc` RSS is actual resident process memory, not an allocator-retained-byte
counter or a JavaScript allocator live-byte measure. The latter remain explicitly
unavailable. Actual renderer Wasm linear-memory high-water marks, including the
JavaScript engine heap, are measured separately from RSS. Provider/cache accounting bytes are conservative ownership charges,
not interchangeable with RSS or unique physical disk blocks. Inventory entries
with an unavailable live count remain unavailable even if their configured
ceiling is known. Quiescence fails when a required provider counter is missing.

The checkpoint asserts only observed process/thread/listener/provider-object
plateaus across dormant populations and return of measured active owners after
failure/cancellation/churn. It reports RSS distributions without inventing an
exact memory-return invariant. The linked current campaigns add multiple
configured ceilings, bounded churn, retained-byte/cache/storage analysis and
actual mixed SSR success/failure/cancellation measurements.

## Exact inputs and immutable reports

Use a new container/target volume, at most three CPUs and 6 GiB. The recorded
build runs `cargo build --locked -p latentd -p latent -j 3`; it hashes the actual
binaries, lockfile and explicit workspace source population before and after
building. The supplied Git revision is operator-asserted, not an attestation.
Compiler implicit inputs and dependency hermeticity are not fully attested.
Generated guest build observations, package/evidence files and collector source
hashes are retained independently. A later build or source change requires a
new identity, never relabeling an old binary.

The maintained guest fixture's signature/provenance lifetime is 1,200 seconds.
Export fresh signed evidence to a new directory for each campaign; do not alter
timestamps, clocks or trust policy to reuse expired evidence. Record the native
build **after** fixture export because Cargo integration-test compilation can
replace a native executable. The preflight retains declared validity windows
and requires enough remaining time for the entire bounded profile plus cleanup;
this is not signature verification, which remains the real node's responsibility.

```sh
python3 tools/install_guest_bindgen.py /workspace/target/phase3-resource-bin
PATH=/workspace/target/phase3-resource-bin:$PATH python3 tools/build_guest_capsules.py --output /workspace/target/phase3-resource-guests
LSF_GUEST_CAPSULES=/workspace/target/phase3-resource-guests LSF_PHASE3_WORKFLOW_FIXTURE_ROOT=/workspace/target/phase3-resource-fixtures cargo test --locked -p latentd --test phase3_workflow_fixture export_signed_provider_workflow_fixtures -- --exact --ignored --nocapture --test-threads=1
python3 tools/phase3_resource_campaign.py --record-build /workspace/target/resource-build.json --revision FULL_TESTED_COMMIT
python3 tools/phase3_resource_campaign.py --profile smoke --node /workspace/target/debug/latentd --cli /workspace/target/debug/latent --fixture-root /workspace/target/phase3-resource-fixtures --build-identity /workspace/target/resource-build.json --output /workspace/target/resource-smoke.json --host-condition shared-docker-desktop-host
python3 tools/phase3_resource_campaign.py --validate /workspace/target/resource-smoke.json
python3 -m unittest tools.tests.test_phase3_resource
```

Write results under the owned target directory. Keep the source identity, actual workload, limits and failure reason with each sample. A runner outage leaves cleanup unconfirmed.

## Small regression boundary

`tools/tests/test_phase3_resource.py` exercises finite open-loop load shedding,
immutable arrival identities, deadline/error cleanup, false-empty rejection,
missing-counter rejection, inode-scoped socket accounting, bounded input
inventory and immutable output refusal. Linux also measures and reaps a real
owned process. These synthetic regression fixtures are not benchmark evidence.
A resource checkpoint does not implicitly qualify those workflows.

`tools/phase3_resource_rust.py` builds the dedicated `phase3_resource` integration
test, selects only the executable named by successful Cargo JSON metadata,
checks its exact nonempty libtest listing, and runs it through the maintained
owned-process harness. The receipt records commands, compiler/profile/input
identity, bounded output, process reap and the separately hashed observation
file. Failed execution or incomplete active/recovered populations cannot pass.

```sh
python3 tools/phase3_resource_rust.py --revision FULL_TESTED_COMMIT --output /workspace/target/resource-rust-run.json --report /workspace/target/resource-rust-observations.json --host-condition shared-docker-desktop-host
cargo test --locked -p latent-wasmtime --test phase3_resource -- --test-threads=1
```
