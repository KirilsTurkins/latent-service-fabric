# Current bounded host TLS accounting work

This plan concerns #738 / ADR-0061 and the distinct `latent-rustls-outbound`
0.23.46 provider dependency. Production installation stays disabled and
`ACCOUNTING_QUALIFIED=false`. A passing parser reference is one prerequisite;
it cannot be relabelled as complete TLS accounting or ordinary-client proof.
Historical 0.23.45 packets retain their original source and limits.

## Source and build identity

Reproduce all 119 files from the authenticated archive and `PROVIDER.json`.
Require exactly five bounded parser changes plus the package-name derivation;
retain every other upstream byte and all license texts. Actual Cargo artifact
metadata must name this path package for `latent-streams` and retain ordinary
registry rustls for unrelated HTTPS and peer fixtures. Bind the complete
maintained lock, compiler, provider source and reference inputs before/after
each build. No shared-registry rewrite or runtime source generation is allowed.

## Trust configuration

The existing 64 KiB provider metadata reservation precedes protected root
loading. The profile permits 1-8 roots, each at most 8 KiB and at most 32 KiB
aggregate. Account for protected reads, parsed/owned trust anchors, verifier and
client configuration, temporary work and all retained clones. Verify that the
last physical `InstalledTls` owner, not a logical provider handle, releases the
reservation. Root replacement/hash/link/mode denials must precede contact;
protected restart and generation fencing must not migrate authenticated state.

The private strong-only configuration owner now frees its outer Arc backing
before dropping the configuration and its original metadata reservation. The
allocator witness exercises that exact wrapper with a charge marker, including
concurrent final owners; it does not measure rustls allocations or establish
complete TLS accounting. Production host TLS remains unavailable.

## Connection, stack and kernel

The original 256 KiB TLS host-memory/provider reservations precede connection
construction. Inventory all parser, verification, handshake, error, encrypted
and plaintext buffers under the actual selected crypto/dependency closure.
The 16 KiB write-buffer and 32 KiB encrypted handshake-direction limits remain
unchanged. Bound every supported verification algorithm, key/path cost and
transient overlap; a benign peak or incomplete symbol attribution is not proof.

TLS retains the same physical TCP socket and original 96 KiB socket reservation.
Confirm real send/receive kernel bounds and no additional uncharged owner.
Separately establish native stack costs and the existing executor's bounded
concurrency; heap counters cannot stand in for stack/kernel evidence. Unknown
or unattributed physical costs remain a failing accounting obligation.

## Controlled physical barriers

The maximum-chain case records stack residency for TLS 1.2 and TLS 1.3 before
setup, with the established connection, and after retirement. The test locates
the mapping containing a local variable in Linux `/proc/self/smaps`. Only its
size and resident bytes appear in the report. Each endpoint now owns a
current-thread Tokio runtime. The server generates its certificates on a
separate thread and passes only the port, thread identity and public roots to
the test. The test checks the two thread identities before connecting. The
SDK collector compares both sets of samples with the original socket log.
The samples include earlier stack use and measurement overhead. They do
not measure a high-water mark or isolate the provider's frames from the
test harness. Heaptrack runs separately.

A shared stack retains resident pages after retirement. Run the peer and
provider on separate threads before attributing any increase to one owner.
Record TLS 1.2 and 1.3 independently.

Use current TLS 1.2 and 1.3 maximum-valid chains/roots/extensions as well as
hostile/truncated/oversized inputs. Retain the original amplification RED and
all eight bounded parser observations. At connect, handshake, read, write,
cancellation, timeout, epoch retirement, close, trap and Store drop, observe
original Io/budget/pool owners and actual socket/buffer retirement. Accepted
cancellation, handle drop or timeout must not refund pending physical work.
Retained chunks/configuration clones and late completion need explicit barriers.

Preserve partial I/O, EOF, backpressure, narrower operation/root deadlines,
strict currentness before dispatch and possible-write uncertainty. No reconnect,
request replay, fallback transport, credential inference or quota expansion is
part of this work.

## Test-only real-provider experiment

A private `cfg(test)` installer can select the already captured bounded provider
for real-peer unit controls. The public qualification installer and public
rotation always retain the `ACCOUNTING_QUALIFIED=false` refusal. The private
installer/rotation symbols and their selector variant are absent from normal and
`development-outbound` binaries; this is not a runtime enablement switch.

The focused hosted lane builds only the actual `latent-streams` library test
harness and dependencies, validates its exact Cargo artifact identity and all
25 registered cases, and executes them with the original 900-second suite cap.
All 19 earlier active controls remain mandatory, including the public
unqualified-installation refusal. Four existing TLS peer controls add actual
exchange, hostname denial, stalled-handshake deadline, and pending epoch
retirement observations through the private experiment; two additional controls
cover current maximum-valid input and the last physical trust owner below. Original reservations,
assertions, policy and cleanup paths remain unchanged. Both the bounded provider
and ordinary upstream peer library identities, complete selected source/lock
before and after, and test executable identity are retained. A missing case,
changed ignore state or partial success cannot produce a passing receipt.

Functional success leaves the accounting flag unchanged. Allocator
attribution, hostile-input bounds, stack and kernel ownership, and signed
component behavior require independent checks.

## Current maximum-valid and retained trust owners

For each TLS version use a real peer with eight valid certificates under
eight protected roots (32 KiB aggregate). For TLS 1.3 fill the 4,096-byte
entry-extension cap with a 4,088-byte OCSP payload. Check the chain and
trust selection, PING/PONG exchange and physical retirement using the
private bounded-provider constructor.

A second case retains the actual `Arc<InstalledTls>` after provider retirement
and fixture destruction. It observes the original 64 KiB trust reservation still
held with exactly one configuration owner, verifies zero peer contact, then
requires that reservation to retire only after the final physical owner drops.
These controls are source-only until a new exact-source hosted receipt reports
their actual outcomes. Neither ledger observations nor a maximum-valid exchange
prove complete allocator, native-stack or kernel bounds; production refusal and
`ACCOUNTING_QUALIFIED=false` remain unchanged.

## Native provider allocation profiles

The Linux provider job uses Heaptrack 1.5.0 and zstd on the same test
executable that completed the full ownership suite. It records five separate
processes for ordinary exchange, the maximum TLS 1.2 and 1.3 chains, hostname
denial, cancellation while the transport retains a write and cross-tenant
reuse after retirement. The maximum case
must still report the original socket bounds for both protocol versions.

The reuse case limits the provider to one connection. An accepted write stays
alive through local abort and handle drop. Four calls from another tenant
must fail before contact while the original allocation stays charged.
Releasing the write must return the slot and the original budget. A new
handshake on the same endpoint then carries only the second tenant's data.
This case uses the private accounting fixture for both TLS versions.

Each format-3 recording must identify the exact test command, end with complete
tables and contain both transport and trust configuration allocations. Replay
checks the peak live bytes for each group against the original reservations
and requires every tagged allocation to retire. The receipt includes the
compressed trace digest, the two groups and whole-process totals. Download the
matching compressed traces from the provider artifact to investigate a peak.
The historical 1.4.0 reader continues to reject other versions.

The groups follow function names on allocation stacks. A shared stack can
contribute to both groups. Allocations without either marker remain in the
whole-process totals, which include the peer and the test harness. These
observations cannot establish a worst-case bound or authorize installation.

Exercise maximum certificate chains, a normal transfer, hostname refusal
and abort during a pending read and held write. Report peak transport,
trust configuration and process allocations independently. Check the
retained allocations for each owner after retirement.

## Functional and coupled proof

Use a private Linux test binary with the bounded TLS provider and ordinary
deployment and broker checks. For each TLS version, run two tenants on one
node. The first exchanges four bytes and traps on a separate call immediately
after connecting. The second exchanges four bytes and rejects a new
certificate for the same name on the same listener. Check that the listener
sees no reconnect during the initial backoff.

Use two Stores per version. Let the first call receive one byte and wait.
Reject cancellation by the other tenant, cancel as the owner and verify
retirement. Have the old peer attempt a late reply while the other tenant
is connected. Compare the assembled response with `PONG` to catch a stale
reply of the same length.

For opening cancellation, hold the server flight after parsing ClientHello.
The only connection slot must be occupied, with no guest handle and zero
application bytes. Cancel as the owning tenant. After the Store and provider
release the reservation, let the other tenant connect. Require the old
handshake to fail while the new Store completes its request. Repeat on
TLS 1.2 and TLS 1.3.

Run these tests with `cargo test --locked -p latent-streams-coupled --features
signed-host-tls --test signed_host_tls signed_host_tls::` on Linux x86-64.
The private target shares the provider source. Its installer exists only
in test builds. This checks signed calls and tenant recovery, leaving the
production constructor and the kernel accounting gate unchanged.

Two reuse cases distinguish the lifetime of a socket from the lifetime of
decrypted data. An outstanding write keeps the single connection slot occupied
after local abort. A retained plaintext copy keeps the original reader's slot
and memory charged after the socket has closed. With one slot a second tenant
must be refused before dialing until the copy drops. With two slots the
second tenant must reach a fresh connection, receive a different byte and keep
its charge unchanged when the first copy drops. Both cases run on TLS 1.2
and 1.3 with separate Heaptrack traces for the write and read scenarios.

First compile the actual bounded provider and retain exact Cargo/source identity.
Then run owned real-peer positive/refusal and maximum-valid/hostile controls
under unchanged limits, including trust/hostname failure, pending cancellation,
revocation/drain, forged/stale/cross-activation handles, quota exhaustion, and
fresh cross-tenant invocation. Production constructors must retain their
unqualified refusal while any test-only accounting experiment is selected.

Finally bind current native products and actual signed/component calls to that
same closure. Existing TCP, canonical and direct-SDK tests remain mandatory.
Operator rollout and separate adversarial acceptance are independent gates.
Only complete physical bounds plus current coupled evidence and the required
review can justify changing the accounting flag; this plan supplies no such
qualification claim.
