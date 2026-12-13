# Outbound stream implementation and qualification status

The shared implementation remains restricted to explicit development features.

The [PR #2413 report](../testing/evidence/sdk-pr-2413-c510e97/README.md#shared-stream-provider-tests)
links the 206 provider cases, 15 signed node cases, two signed TLS cases
and eight nonblocking and standard socket tests to their jobs. The
[Linux results](../testing/evidence/sdk-pr-2413-c510e97/linux-streams.json)
record the booted TCP and TLS sessions separately from the
[installed applications](../testing/evidence/sdk-pr-2413-c510e97/socket-clients.md).

The [PR #2412 results](../testing/evidence/sdk-pr-2412-2f87b51/README.md)
record 198 provider tests, two signed TLS cases, eight signed socket tests
and [six installed language clients](../testing/evidence/sdk-pr-2412-2f87b51/socket-clients.md).
The provider measurements include the resident pages of both TLS threads
before the handshake, while connected and after retirement. The running
thread keeps its stack mapping after the connection closes.

## Broker cancellation and slot reuse

The [booted x86 test](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49129866104/job/151130192511)
ran two sealed broker sessions over TCP and repeated the handoff over
host TLS. The first tenant read one byte and cancelled while waiting for
more. The next tenant used the same slot with a new generation and scope,
read the two halves of its own response and observed EOF. For each transport
the first tenant started with 3,277 activation bytes and the next with 3,281.

| Transport | Extra activation reservation per session | Tracked bytes at first retirement poll | Final frees per session |
| --- | ---: | ---: | ---: |
| TCP | 117,456 | 10,240 | 8 |
| Host TLS | 379,602 | 10,240 | 14 |

Maintenance returned each tenant's activation budget and the pool connection
count to their original values. The test image provides the factory and
bootstrap state. It exercises the broker's socket path under a controlled
kernel. Installed language clients still use the development provider.

The [integrated Linux run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667344/job/151145535734)
also retired the node with its maintenance driver running. The shared slot
was free at shutdown. The kernel accepted the bank handoff but could not
confirm final return of the bank itself. The test required one retained bank
and one maintenance owner. Operators must treat this state as undrained.

## Signed tenant isolation and capacity

The [signed provider run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667252/job/151145889292)
used separate tenant publications on one development node. With one connection
slot, the second tenant received three catchable refusals before any peer
contact. With two slots and a per-tenant limit of one, the original tenant
received three refusals while the other completed an exchange. Both schedules
cancelled the first call and checked fresh work after physical retirement.

The [shared queue run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49135962159/job/151149973969)
used three cells and limited the pool to one running and one queued request.
Three further requests returned exhaustion while the original peer remained
connected. Cancelling the running activation let the already queued tenant
finish. These are deliberately small test limits. No production cap changed.

## Earlier comparisons

The [PR #2411 report](../testing/evidence/sdk-pr-2411-76aa171/README.md)
retains 21 Linux guest cases, 191 provider tests, two signed TLS cases
and eight signed socket controls. The Linux guest measures DNS and service
leases separately. The [installed client jobs](../testing/evidence/sdk-pr-2411-76aa171/socket-clients.md)
use the development node.

The [booted x86 resolver and TLS run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49093322313/job/151014549972)
used separate socket leases for DNS and the selected service. The DNS arena
peaked at 5,472 bytes. The TLS arena peaked at 15,264 bytes for TLS 1.2 and
16,048 for TLS 1.3. A different loopback address was denied before TLS
allocation. A certificate valid only for the alias failed verification.
These results cover the controlled kernel test consumer.

When the Linux lifetime workflow runs, `tools/sdk_pr_qualification.py`
includes the x86 client measurements in `linux-streams.json`. Each row
records the final transport's pending bytes and tracked frees separately
from a previous DNS lease. A cancellation before connect can still retain
socket allocations. The measurements do not certify every kernel allocator.

The slot reuse test makes four connections through one factory file and
the same prepaid TCP slot. The first peer receives a request and withholds
the reply. After cancellation the test waits for the physical owner to
drain and the original ticket to return before admitting the next scope.
With a fresh reply queued, the client tries every previous socket identity
and every previous scope separately. Each read must be refused without
consuming the new reply. The report lists each generation, bytes still
held at the first retirement poll and final frees. This controlled test
changes the scope in the kernel fixture. The installed client jobs test
tenant and publication grants separately.

The two named TLS cancellation cases stop after the peer consumes 5,000
bytes and withholds the last byte of its encrypted reply. The client must
observe a pending read and expose no application bytes. Cancellation fences
further reads and writes before the peer sends EOF. The test checks retirement,
no additional client bytes and no second connection for both TLS versions.

## Installed clients and physical ownership

The SDK pull request report also collects the existing provider and signed
socket jobs when they run. `host-stream-tls-parser.json` lists the original
real-peer cases, signed TLS controls, socket buffers, stack residency and six
heap profiles. `nonblocking-streams.json` records the mixed v1 and v2 tests
and each v2 invocation's attempts and remaining owners. The summary records
missing jobs as `not-run`. These entries use the PR integration checkout
and stay separate from the six language suites.

On [PR #2409](https://github.com/KirilsTurkins/latent-service-fabric/pull/2409),
the [six signed client suites](../testing/evidence/sdk-pr-2409-c11b41d/socket-clients.md)
ran at head `c11b41d52f92`. The [Linux provider job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066615/job/150979447564)
passed 191 real-peer cases at integration checkout `50367e7b5b04` and
the signed TLS tenant recovery test. The installed client jobs use the
development provider. The TLS reference runs in a private test binary.
Neither establishes the deployed kernel's final allocation release.

The [language report](../testing/sdk-network-qualification.md) links the
ordinary signed socket clients to their component and dependency identities.
The [installed Go operator run](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49066025905)
at `037a975d1a1d` held an SMTP read while the packaged frontend inspected
tenant usage. It reported one root in the sole tenant slot and no node usage.
The operator rotated the provider, rejected the stale generation, adopted the
replacement and granted it. A new process restored epoch 2 after shutdown.
The original interrupted read kept its uncertain outcome. A new delivery
reached the peer before the operator revoked access during another read.

The [Linux provider job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968410/job/150899561977)
ran 189 tests with no failures or ignores on the PR integration checkout
`96120a6a37274805dd14b4ad3dc8c30b2912e647`. The maximum-chain test
measured a peak of 100,804 bytes attributed to transport allocations,
with zero remaining in that group. The shared test stack retained 266,240
resident bytes after both exchanges. The [allocation profile](outbound-stream-host-tls-accounting-plan.md)
explains the limits of these observations.

The [x86 and Q35 boots](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968404)
exercise socket lifetime on instrumented Linux 6.12.113. A passing boot
does not identify the kernel of a deployment. The
[kernel accounting requirements](outbound-stream-kernel-accounting.md)
and production host TLS gate remain open.

## Provider scope and historical evidence

The Linux qualification socket carries the original connection expiry. Each
read, write, flush and half-close can shorten that deadline. An authenticated
request that reaches the socket after its own expiry consumes its sequence
number and returns a timeout before transferring bytes. A later request can
still read queued data. A request to extend the original expiry is refused.
Close and retirement remain available after expiry. The booted test exercises
both elapsed reads and writes, then exchanges data on the same connection.
Once dispatch has begun, the provider still preserves uncertain write outcomes.

On Linux, the protected socket path can sample read, write or both interests
with a zero timeout. A busy factory reports exhaustion. An authenticated
pending reply means the requested direction was empty at the sample. The
booted TCP peer closes its write side and the guest samples read EOF together
with continued writability. The protected path uses the original factory
handle throughout. These are v1 readiness hints.

The v2 companion uses a separate exact poll selector on the same protected
TCP lease. It can request read, write and priority independently. Hangup and
error are unconditional even with an empty request. A peer FIN leaves the
write side usable. Before returning a protected v2 connection, the provider
checks the selector on that lease. The caller's transfer buffer and deadline
also follow immediate reads and writes into the factory. A busy factory
cannot supply a would-block result on behalf of the socket.

The kernel and native peer tests exercise all eight request masks. The
installed node still uses its development transport.

The opt-in IPv4 hostname lookup claims an opening slot before admission.
DNS uses the same pooled socket reservation and resolver as a direct dial,
including the protected exchange when a bank is present. A protected
lookup must observe retirement of that resolver lease before returning
the address. Cancellation leaves an unfinished lease in the provider's
existing quarantine. A subsequent dial obtains its own slot and uses the
original session, endpoint and unexpired address without a second lookup.
The installed node does not select a protected bank.

On Linux, the native host-TLS qualification provider accepts a zero-millisecond
readiness observation on its admitted TCP socket. It first checks the TLS
reader for buffered plaintext or an observed close. It then samples the
descriptor if necessary. A timeout leaves the connection available for a later
read. The loopback TLS regression reads two bytes from a three-byte record,
observes its third byte twice, and delivers all six application bytes exactly
once. It also checks an idle peer, writability, and graceful TLS shutdown.
[Native TLS test](../../crates/latent-streams/src/tests/tls.rs)

The [October 12 review packet](outbound-stream-review-2026-10-12.md) records
fresh bounded TCP/component/owner controls, the captured TLS parser allocation
reference and its remaining independent approval and full TLS accounting gates.
The [owner decision](outbound-stream-acceptance-2026-10-16.md) accepts
[ADR-0061](../../adr/0061-bound-standard-outbound-streams.md) and the
[profile](outbound-stream-profile.md) as the bounded design contract. It supplies
no production installation or new execution qualification. The maintained suites define canonical TCP and physical-ownership controls.
Execution remains pending wherever no authenticated source-bound receipt is
linked below. Case presence and earlier count-only narratives do not establish
current success, ordinary language networking or a released node artifact.

The [shared adversarial conformance guide](../testing/outbound-stream-conformance.md)
owns the gated SMTP peer and additional signed-node trap/resource/EOF controls.
Peer mutation/reply/descriptor observations remain distinct from guest scheduling,
Store/provider retirement and kernel final free. These additions use existing
Python and local-service test discovery; they do not promote historical receipts,
qualify the six ordinary language clients or enable production installation.

The maintained `latent-streams` implementation installs exact immutable endpoint,
address and resolver configuration into the original capability broker, provider
pools and IoRuntime. TCP payload remains opaque. Host TLS installation explicitly
returns `unsupported`; it never substitutes cleartext TCP. Guest TLS, protocol
credentials, trust roots and client keys require the selected language runtime's
implementation and independent secret grants. No stream configuration accepts
application credentials or host key paths.

| Evidence | Source and authenticated execution | Remaining boundary |
| --- | --- | --- |
| Native TCP/DNS owners | See the Linux provider and kernel jobs above. | Each run applies to its own checkout and test kernel. |
| Existing broker behavior | Maintained `latent-capabilities` library suite; current complete execution remains pending. | The focused provider controls below are distinct. |
| Canonical and signed TCP components | At `55906321f5bd7e9cf156674945d808cda91f18b2`, four signed TCP tests passed through normal node admission and physical retirement. See the [native report](outbound-stream-current-native-2026-10-07.json). | The language and operator jobs above cover later builds. |
| Protected configuration and owner lifecycle | Twelve protected reload/physical-owner controls, five activation installation controls, three stream configuration controls and the original 32-repeat stream startup test passed on that exact source; [native report](outbound-stream-current-native-2026-10-07.json). | Future source joins require fresh checks and keep this receipt's original attribution. |
| Historical local service and ABI negatives | At `55906321`, 33 local-service cases had 31 passes and two Java ignores. All 48 generic cases had nine passes and 39 ignores; four exact host ABI negatives passed, including the official full WASI TCP/network/lookup/stream/poll type graph; [native report](outbound-stream-current-native-2026-10-07.json). | Current PR reconciliation retains development's original Java case/ignore and four signed TCP additions; the extra Java proposal remains in its SDK snapshots. Negative import rejection supplies no ambient adapter or production authorization. |
| Authenticated management and schema | Twenty-one operator source controls and thirteen schema controls passed on Linux. Native reload, publication and drain use actual node owners. | The packaged operator ran against a development node. |

The earlier narrative named Rust 1.97.1 image
`rust@sha256:0e2bcaef56d041a486784e54104a81aebe0da44bd03019bd70bc0401e42e4a97`
without per-row source or execution packets. That image reference does not
authenticate current results. Fresh receipts must identify the full source,
compiler/runtime/WIT/engine, actual binary, exact cases and controlled barriers.
Observe actual peer FIN/reset, pool connections/running requests, original
host-memory charges and IoRuntime owners; a cancellation acknowledgement or
elapsed timeout never proves cleanup.

The provider prepays kernel socket allowance before allocation and rejects OS
send/receive sizes beyond its reservation. Original native-memory guards remain
with physical sockets, pending futures, resident payload and the canonical copy.
This is accounting evidence; RSS/allocator/kernel peak measurement is pending.
DNS prepays 64 KiB on the same original activation and provider ledgers, requests
4 KiB send/8 KiB receive buffers and inspects an actual 24 KiB combined ceiling
before UDP bind or TCP fallback connect. Real scratch/socket allocation confirms
the native peak reservation; cache hits create no new resolver socket. The
pending DNS case observes the controlled socket inode in `/proc/net/udp` and
`/proc/self/fd`: cancellation acknowledgement retains its original charge, and
only actual owned-future destruction removes that descriptor and refunds live
memory. The cumulative attempted-connect charge remains spent, with no TCP
peer contact.
No network operation is replayed by a currentness inspection. Accepted original
work checks its pinned authority every 10 milliseconds while suspended and again
before a socket syscall; changing the publication/policy/provider epoch closes
further work without minting a new ledger. A single prepaid node maintenance
future also closes inactive sockets at DNS or idle expiry without another guest
call. The peer observes actual FIN, a subsequent write retains the typed timeout,
and the retained facade keeps its original charges until real Drop. Stop handles
retain maintenance metadata through acknowledgement and actual future destruction.

The lost-reply case records connection attempts and business mutations separately.
The controlled peer commits one mutation and withholds its reply. The original
read returns a typed timeout with `may-have-applied`, and further writes fail
before copying payload. Actual peer retirement precedes the cleanup claim, while
the retained facade still holds its original memory charge. Finalizing the
original budget does not release that owner or permit its frozen report to change.
Only a distinct fresh activation opens the second connection, and it performs no
second mutation. Broader language middleware and protocol retry behavior remain
part of the unqualified workload matrix.

The signed node cases bind their observed component digest, frozen network WIT,
binary builders, package source and exact provider configuration before signing.
They use the existing node composition, admission quotas, cancellation registry,
provider pools, IoRuntime and Wasmtime engine. Cancellation acknowledgement still
shows one active activation and retained stream owner. Completion requires the
peer's FIN/reset, zero actual Stores/instance reservations, cancellation probes,
broker session/call/result owners and stream I/O/pool owners. Missing or stale
provider bindings return permission denied before the first Store or peer
connection. These internal node tests do not replace packaged standalone-node
operator workflow qualification or ordinary language clients.

Operator inspection distinguishes a node with no stream installation from an
installed provider whose physical observer has been destroyed. HTTP-only nodes
omit stream counters and have no missing-stream observation. A destroyed
configured observer reports unavailable without fabricating zero counters. The
CLI accepts only the ten defined stream counters and that exact unavailable
reason; unknown fields and provider error text remain rejected.

The current provider PR's 2026-10-01 Go tool-bundle run tested merge source
`6bfe58c57920b3c0da09fa42b78490b4e2a3c409`. Its three ordinary greeting
scenarios passed. The missing-grant scenario then received an unresolved
`unavailable` response while switching the deployment; recovery observed an
unknown original receipt and retained that operation without another mutation.
The node subsequently reported clean physical provider shutdown. The uploaded
report retained a response digest but omitted its typed failure detail, so this
does not establish a clock-lease or authority-contention cause.

Future controller observations retain `failureDetail` only for one exact
`admission.currentness` detail with a recognized public reason and Boolean
retryability. Arbitrary messages, payloads, extra fields and unknown reasons are
excluded. Fresh source-bound recovery, HTTP-fixture and observation control receipts are
required, including all 12 currentness reasons and both retryability values. This
diagnostic neither settles the original operation nor authorizes a mutation
retry; the original pending identity and receipt-recovery rules are unchanged.

The #737 decision defines the profile. Follow [operator installation](outbound-stream-operator.md)
for #739 and the [adversarial controls](../testing/outbound-stream-conformance.md)
for #740. The development node rejects the ABI's `host-tls` choice. The
signed encrypted clients in the language report negotiate TLS inside the guest.
