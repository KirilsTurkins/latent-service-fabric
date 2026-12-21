# Direct host TLS source proposal and accounting gate

The private implementation adds only the direct host TLS option already
described by [ADR-0061](../../adr/0061-bound-standard-outbound-streams.md).
Production installation remains disabled. The candidate direct TLS installation
also returns `unsupported` until its exact parser allocation and native/component
controls establish the original 256 KiB connection and 64 KiB trust reservations.
Schema acceptance is neither provider readiness nor permission.

The security review must confirm protected trust ownership and failure
redaction, exact hostname/address/transport binding, finite pre-parser object
counts and allocation proof, handshake/application progress meanings, and
credential exposure/rotation boundaries. The implementation gate then requires
real positive and denial peers under the unchanged budgets, physical retirement
and authenticated current-generation grants. No source merge, schema check,
native reference parser or reviewer observation alone enables production.

Each TLS destination names the exact canonical endpoint hostname, a separate
`host-tls` transport, and 1–8 protected SHA-pinned DER root files. There are no
ambient roots, client keys, key logging, session resumption, early data,
certificate decompression, STARTTLS, verification override or cleartext fallback.
The existing protected-file loader checks owners, modes, ancestors, links and
size before root parsing. Missing/replaced/malformed inputs fail with a closed
error. Provider descriptors disclose a configuration digest and epoch, never
raw paths or certificate/protocol bytes.

The same `PoolCall`, original activation memory ledger, `IoCall`, transfer,
pending operation and physical socket own TCP and TLS. Trust configuration
retains its metadata reservation through every TLS connection clone. Locks never
span an external readiness await. The handshake retains one connection and its
original deadline/currentness; no failure restarts it. The candidate bounds
encrypted handshake input/output to 32 KiB in each direction and application
write buffering to 16 KiB. Positive writes count accepted plaintext, including
an accepted prefix before failure, without asserting remote protocol completion.
TLS send/receive half-close remains unsupported; close aborts without a protocol
command, and retained chunks/pending owners keep their original charges.

The wire limits alone are insufficient proof. The exact locked rustls 0.23.45
deframer grows from actual buffered input, in 4 KiB steps up to its 64 KiB
handshake cap. It does not allocate a 16 MiB buffer from a tiny declared length.
However, its generic `Vec<T>` decoder pushes every decoded certificate entry
before chain verification. TLS 1.3 entries include certificate and owned
extension state; many small entries can amplify wire bytes. Its public write
buffer limit does not cover these parser allocations. The source audit retains
the exact checksum-verified rustls/webpki archives and per-file identities.

Required next controls include an authenticated bounded parser slice or
equivalent pre-allocation enforcement for certificate/extension entry counts,
declared oversized/truncated messages, malformed DER, large root sets, retained
plaintext/ciphertext/errors and actual allocator/native peaks. These controls
must reject before excess allocation under the same reservations; raising
logical allowances or measuring only a benign handshake is insufficient.

The October 12 [review packet](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/runtime/outbound-stream-review-2026-10-12.md) now records
actual execution of the captured bounded parser, the unchanged hostile original
failure and repaired private compilation closure. Every parser allocation
retires after Drop. Full encrypted connection/native/component accounting and
independent approval remain open, so direct TLS installation stays refused.

Guest TLS, application credentials and client authentication remain owned by
their selected language profile. Stream authority never grants secret reads.
Use the existing protected secrets provider with independently scoped tenant,
service, publication and secret-reference grants; opaque stream providers do
not inject protocol credentials. Trust or secret rotation fences old generations
and retains physical charges through cleanup. A protected reload can replace an
existing root digest in a strictly newer provider epoch. The root file, endpoint,
TLS server name and address constraints stay bound to the startup configuration.
The certificate rollover test establishes a new TLS connection on the original
endpoint, transfers data with the new certificate and rejects the previous one.
See the [operator procedure](outbound-stream-operator.md) for staging the protected
DER file and preparing a rotation record.

The source prepares real positive transfer, wrong-hostname, protected root
hash/link/mode failure, stalled handshake and live generation retirement tests.
They are not passing evidence until actually compiled and executed against the
qualified parser. Check socket and guest TLS support for each [language profile](../how-to/choose-network-access.md).

## Current source closure and remaining accounting work

The separately authenticated [0.23.46 capture](../../sdk/host-stream-tls/rustls-0.23.46-bounds/README.md)
now matches the selected provider pin. Its minimal reference workflow preserves
the original amplification failure and eight bounded vectors under a fixed
24-dependency registry closure matching the maintained lock. Native parser
execution is reported by that lane's receipt; preparing the lane is not passing
evidence. No host, node or engine build is part of that reference.

`ACCOUNTING_QUALIFIED` remains false. Before changing it, current-source evidence
must cover the entire connection and trust ownership graph: parser and
verification work, root representations and clones, plaintext/ciphertext/error
buffers, native stack and kernel owners, maximum-valid TLS 1.2/1.3 plus hostile
inputs, and controlled cancellation/currentness/drain/Store-drop barriers.
Accepted cancellation or logical handle release must not refund still-live
physical owners. Existing TCP ownership and historical parser measurements do
not prove these TLS bounds. Protected trust replacement, forged/stale handles,
wrong hostname, quota/late-completion and fresh cross-tenant signed controls
remain separate requirements. Production installation stays refused until that
proof and the independent operator/conformance gates are complete.
