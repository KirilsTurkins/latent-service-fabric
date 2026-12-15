# Bounded standard outbound stream profile v1

This is the accepted bounded design contract owned by
[ADR-0061](../../adr/0061-bound-standard-outbound-streams.md) and
[#737](https://github.com/KirilsTurkins/latent-service-fabric/issues/737). The
[owner acceptance](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/runtime/outbound-stream-acceptance-2026-10-16.md) records the exact reviewed inputs.
The [six-language client profiles](../how-to/choose-network-access.md) use the
development provider. Production installation remains disabled. HTTP grants
are independent of stream permissions. The exact [WIT](../../wit/platform/network/package.wit)
is recognized by host ABI V5; actual installation is restricted to the explicit
`development-outbound` provider and `development-outbound-streams` node features.
Ordinary builds accept no stream installation. See the measured
[implementation status](outbound-stream-qualification.md) before selecting a profile.

V1 exposes bounded readable/writable readiness. Libraries that require a
nonblocking connect or finer-grained poll events can select the separate
v2 interface below. Enabling v1 alone leaves the companion unavailable.

## Optional nonblocking TCP companion

On Linux, a node built with `development-outbound-streams` can enable
`providers.outboundStreams.nonblocking` in the protected provider configuration.
The default is `false`. An opted-in node selects host ABI V8 and installs
`latent:network-nonblocking/streams@0.2.0` on a development TCP provider that
supports it. A signed consumer declares both interfaces and supplies its usual
v1 stream binding, endpoint, transport and operation grants.

A connect attempt owns the original request until `finish-connect` transfers its
socket or `cancel-connect` retires it. `try-read` and `try-write` report
`would-block` after a single physical transfer attempt. `observe` accepts one
to eight ordered watches over at most two targets. It preserves duplicate
entries and distinguishes connect completion, socket events and elapsed time.
The signed Linux control exercises both interfaces on one socket and checks
its physical closure, the cancelled attempt and denial of an undeclared port.
Host TLS and protected kernel transports currently return `unsupported` for
the companion operations. [Companion contract and limits](../../research/standard-outbound/nonblocking-v2-decision.md)

## Named IPv4 addresses

For clients that resolve a name before connecting, enable both
`providers.outboundStreams.nonblocking` and
`providers.outboundStreams.configuration.namedIpv4`. The latter selects V9
and the [address interface](../../wit/platform/network-named-ipv4/package.wit).
A named TCP lookup returns an IPv4 address with a reference to the original
authority. Use that result for `connect` or `begin-connect` at the same port.
Budget one request for resolution and one for connection. A grant for a
hostname never becomes a grant for an arbitrary numeric destination.
See [operator configuration](outbound-stream-operator.md) and the
[Rust address lifetime](../../sdk/rust-standard-runtime/README.md#named-ipv4-tcp).

## ABI, operations and states

Identity: `latent:network/streams@0.1.0`; feature/profile:
`lsf-outbound-streams-v1`; WIT canonical async operations and affine resources.
`connection` and `chunk` are Store-local resources, not native descriptors.
There is no process-wide descriptor namespace.
Components importing streams use UTF-8 canonical strings and linear memory.
Preparation rejects UTF-16, compact UTF-16 and GC canonical encodings before
creating a Store. Host input lifting retains borrowed strings/lists, bounds and
prepays their original native-memory charge before creating an owned copy.

| Operation | Contract |
| --- | --- |
| `connect(host, port, transport, timeout)` | Normalized exact configured host/port/transport; one selected validated address and one attempt. Timeout can narrow the root/parent deadline. No fallback address, proxy or retry. |
| `read(connection, max, timeout)` | 1..16,384 bytes; a bounded owned chunk, ordinary transport EOF (`none`) or a closed error. Partial frames remain the guest parser's responsibility. |
| `write(connection, bytes, timeout)` | Nonempty 1..16,384 bytes; short accepted prefix is valid. No implicit write-all retry. Error preserves an accepted-prefix lower bound and connection-wide possible-write uncertainty. |
| `ready(connection, interest, timeout)` | Await readable, writable or either; readiness is a hint and subsequent I/O may still would-block. EOF is readable. Never reads, writes, reconnects or refreshes idle time. |
| `chunk-bytes(chunk)` | Materialize once; resident data and canonical copy remain prepaid until Drop. |
| `inspect(connection)` | Local bounded state/byte/uncertainty observation; not authorization or remote outcome. |
| `shutdown(connection, direction)` | TCP send half-close sends FIN after accepted local writes; TCP receive half-close is unsupported. Host TLS send/receive half-close is unsupported. `both` aborts both transports locally. No remote rollback/acknowledgement. |
| `close(connection)` | Consume the logical resource and destroy actual local socket ownership before refund. Outstanding chunks and pending callbacks retain their own charges. |

Connect transitions `reserved -> resolving -> connecting -> tls-handshake
(host-tls only) -> open`; any error goes `cleaning -> retired` without returning
a usable resource. A connection is `open`, `read-eof`, `write-shut`,
`read-eof-write-shut`, `stopping`, `closed` or `failed`. Transport failures and
root cancellation are sticky. Ordinary EOF permits writes; send half-close
permits reads. One pending operation per direction and one readiness waiter per
connection are allowed; another same-direction operation returns `invalid-state`.
Closing invalidates the generation, prevents stale restoration and wakes waits.
Close/drop performs no peer protocol commands and never starts detached cleanup.

Unsupported operations fail before dispatch: listen/accept/bind/local port
selection, UDP, raw packets, arbitrary socket options, receive half-close,
host TLS upgrade/STARTTLS, host TLS custom pinning/client keys, descriptor export,
cross-activation reuse, ambient DNS/proxy, TLS 0-RTT/session resumption and transport
fallback. Supported guest TLS remains owned by the named language runtime; its
available crypto/trust/pinning/client-key APIs require separate measured evidence.

## Error mapping

The WIT error record carries a closed code, accepted-prefix bytes for that write
call and a sticky `may-have-applied` bit. Codes are `invalid-input`,
`invalid-state`, `unsupported`, `denied`, `revoked`, `exhausted`, `dns-failed`,
`tls-failed`, `connect-failed`, `timeout`, `cancelled`, `io-failed` and `uncertain`.
An API timeout is distinct from root cancellation. A failed operation following
an attempted write conservatively retains uncertainty even when its prefix is zero.

| Language boundary | Required mapping owned by its standard-runtime port |
| --- | --- |
| Rust `std::net`/selected reactor | `io::ErrorKind` permission, unsupported, invalid-input, would-block, timed-out, connection/reset/EOF distinctions; typed uncertainty retained in error context. |
| C POSIX/libc | `EACCES`, `ENOTSUP`, `EINVAL`, `EAGAIN`, `ETIMEDOUT`, `ECANCELED`, transport errno and actual short counts; uncertainty exposed in bounded diagnostic context. |
| Go `net.Conn` | `*net.OpError`, timeout interface, `context` cancellation and `io.EOF`; retain `n > 0` with errors rather than discarding progress. |
| Java `Socket` | Catchable socket/security/timeout/unsupported exceptions; `InputStream.read == -1` at EOF, real partial counts. |
| TypeScript selected Node API slice | Pending callback/Promise and bounded native-style error codes; zero read does not fake success/EOF, preserve stream error/close ordering. |
| .NET `Socket`/`NetworkStream` | `SocketException`, cancellation/timeout distinctions, partial counts, EOF and actual incomplete Task completion. |

Each port must publish its exact source API/error implementation. This mapping
plan cannot qualify language behavior by itself. Unknown dynamic paths remain
unknown in #679 diagnostics; no package catalogue controls runtime availability.

## TLS and protected inputs

`tcp` exposes opaque authorized bytes. Qualified guest TLS preserves standard
library chain/hostname validation, pinning, direct TLS, explicitly granted client
keys and STARTTLS, with guest-visible secrets and charged entropy/TLS/parser/native
memory. TCP permission does not grant secret reads or attest encryption.

`host-tls` is separately explicit and immutable: TLS 1.2/1.3, original configured
server name, selected DER/public trust roots, validity/hostname checking, no
insecure override, cleartext fallback, online AIA/OCSP, custom guest verification,
client key injection, resumption or 0-RTT. Root/credential input rotation changes
configuration epoch and never migrates authenticated sessions. Protected files
are resolved by existing protected owners; no raw path or secret belongs in
arguments, lockfiles, images, catalogue entries, logs or public receipts.
Opaque protocol credentials cannot be inserted by the shared provider.

## Authority, DNS and currentness

Use a distinct `stream` resource: exact canonical host, nonzero port and `tcp`
or `host-tls`. No wildcard endpoint/port/transport, URL/userinfo, ambiguous address,
implicit HTTP CONNECT or grant conversion. Normalize at the language boundary,
then require the trusted configured canonical representation. IPv4-mapped IPv6
uses `latent-network::canonical`. Source requirements suggest review; publication,
tenant and provider grants must be issued independently. Strict transactional
execution denies these immediate effects.

Before DNS and again before connect/read/write, intersect sealed session,
publication, tenant, provider digest/epoch and original budget/currentness.
Reuse `latent-network::AddressPolicy` and its resolver: <=8 answers, maximum TTL
300 seconds, <=5 CNAME traversal entries, bounded wire decoding. No platform
`getaddrinfo`, environment proxy or guest-selected recursive resolver. Reject an
entire answer containing a denied address. Permitted networks alone never enable
special/private/loopback/link-local/metadata/documentation/transition addresses;
those require an exact explicit exception and cannot include unspecified/multicast.
Connect one approved literal address; verify the actual peer address/port. No
address fallback. An established stream never follows DNS changes; bounded
resolution expiry closes future operations and retires its owner.

Audit uses the existing required dispatch barrier and a finite reserved record.
Record tenant/publication/session/provider/destination identities, operation,
byte counts, evidence/uncertainty and rejection class. Never inspect/store payload,
protocol replies, keys or invented SQL/mail/HTTP attribution. No capacity means
no new dispatch. Credential/revocation/rotation fences deny new work while
already accepted physical work retains its original charge until destruction.
During provider retirement, each captured connection and configured resolver is
visited even if a wake panics. The first panic still reaches the caller; pending
operations and unretired physical owners keep their original charges. If a
secondary panic payload itself panics during destruction, the walk can stop;
no double-panic recovery is claimed. This is not proof that a panicking
operation or native kernel has physically retired.

## Caps, suspension and physical retirement

All limits intersect the original activation/parent ledger and node IoRuntime.
One logical thread cannot mint another budget. The original shared bounded
provider admission queue is reused; no new queue/executor is created. Limits are
128 pending globally, 32 total requests per tenant and 64 per provider, including
64 running globally, 16 per tenant and 32 per provider. The queue retains the
original deadline and currentness checks. No idle authenticated stream is pooled.

| Dimension | Hard maximum; configured policy may narrow |
| --- | --- |
| Live connections | 2 activation, 16 tenant, 32 provider, 64 process |
| Cumulative connect attempts | 32 activation; dispatched attempts never refund |
| Read/write windows | 16 KiB each; 4 outstanding chunks; <=64 KiB activation live payload including lowering copies across every connection |
| Cumulative transfer | 1 MiB each direction/connection, 2 MiB combined/activation |
| Metadata | Prepay 1 KiB table row, 16 KiB owner/operation state |
| Socket buffers | Request send 16 KiB/receive 32 KiB; reserve 96 KiB logical kernel allowance, inspect actual OS sizes and reject overflow |
| DNS native state | Reserve 64 KiB original native allowance; request send 4 KiB/receive 8 KiB and reject actual combined sizes above 24 KiB before bind/connect; one owned UDP or same-server TCP fallback socket |
| Host TLS | Separate 256 KiB logical allowance plus bounded configured trust roots; physical peak qualification remains required |
| Lifetime | Idle <=2 seconds, absolute <=10 seconds, narrowed by parent/root deadline |
| Waiters | One read, one write and one readiness waiter; bounded #736 wait/timer/frame admission |
| Cleanup | Existing node/Store cleanup grace and quarantine; no refund on request/ack/handle drop alone |

Reserve handles, metadata, input/native/TLS/kernel allowances before allocation
or contact. `IoTransfer` owns resident chunks and copy reservations independently
of cumulative bytes. Backpressure rejects/parks before reading more transport
data. Guest TLS/parser storage has a separate allocator/guest-memory bound;
transport bytes are insufficient to bound a hostile protocol parser. Logical
reservations do not measure RSS/allocator/kernel peak usage.

The write future keeps its input, original chunk admission and connection
until that input is destroyed. On the pinned Rust 1.97.1 Linux x86-64 non-test
build with `development-outbound` enabled, this changes the measured
write-future payload allocation from 4,896 to 5,216 bytes;
with the existing 64-byte bookkeeping allowance its original activation
reservation changes from 4,960 to 5,280 bytes. Admission reserves the actual
compiled future before constructing the input or dispatching, so an activation
with less than the extra 320 bytes available can refuse a write earlier. These
measurements are compiler-layout specific, not a new fixed profile limit; the
16 KiB connection-owner allowance is unchanged.

On that same build, generic output-slot backing increases from 200 to 216 bytes,
and session backing increases by 8 bytes. Each retained stream read separately
prepays its actual chunk Arc: 264 bytes including bookkeeping, within the existing
512-byte node metadata window and in addition to the unchanged 16 KiB connection
allowance. These original-activation reservations precede allocation and may
cause earlier refusal under a tight budget. Broader read and lowering-copy
lifecycle qualification remains open. The production connection path now
prepays a private shared scope from its original activation before allocating
its Arc. On the pinned Linux x86-64 build this adds 232 bytes including
bookkeeping; the last private handle moves the scope and its charge out only
after the Arc backing is freed. Tight budgets can refuse earlier. The legacy
raw-Arc kernel-ownership API remains available and does not gain this private
handle's lifetime guarantee. A standalone allocator witness observes the
actual 168-byte private Arc on this build while its original 232-byte activation
charge remains held through deallocation, including concurrent final clones and
caller unwind. Its legacy Weak control confirms that the raw Arc can outlive
its scope charge. During an ordinary failed dial, the socket value is destroyed
before its original connection reservation. A second
destructor panic during an existing unwind can abort the process; these controls
do not establish recovery from that case.

#736 readiness records park only the calling logical thread with sealed Store
generation; siblings/nested calls may progress. No mutable Store borrow spans
external I/O. Only positive read/write progress renews idle time; polling, DNS,
notifications or trickle beyond the absolute deadline cannot extend activation.
Cancellation wakes owners but cannot prove remote rollback. Socket, TLS, pending
I/O, buffer, callback and execution-cell charges survive until physical retirement.
An unretired owner after grace quarantines capacity; watchdog expiry is failure.
A fresh activation/tenant inherits no authenticated connection or guest state.

An installed node owns one prepaid maintenance future on its existing bounded
control runtime. Every 10 milliseconds it scans at most 32 weak connection slots
per current or retired configuration generation, with at most eight retired
generations. The scan retains no Store or activation across an await. It closes
inactive sockets at idle, DNS and absolute expiry, and checks their original
pinned authority. Only exact authority bookkeeping contention may wait under
the same original deadline. Stop acknowledgement retains the physical future and
its metadata; node shutdown joins that owner before reporting clean retirement.

## Exact source/WASI comparison and finite qualification matrix

[`wasi:sockets/tcp@0.2.0`](https://github.com/WebAssembly/wasi-sockets/blob/v0.2.0/wit/tcp.wit)
has start/finish-connect, network/address arguments, an input/output stream pair,
pollables, listen/bind/accept/options and three shutdown directions. LSF's
canonical async connect, charged affine chunks and sealed endpoint policy require
real adaptation. Preserve one owned attempt across start/finish/poll; readiness
does not guarantee completion. Deny unsupported members before contact. The
[name-lookup contract](https://github.com/WebAssembly/wasi-sockets/blob/v0.2.0/wit/ip-name-lookup.wit)
also admits IDNA and separate resolve streams; the LSF port must map normalized
names and bounded address lifetimes, not expose ambient network authority.

The source/ABI probe emits the candidate types and a real component whose unknown
WASI socket import must be denied. Its negative result establishes current
recognition only, not provider execution or standard-library compatibility.

| Port owner | Finite standard API + unchanged non-HTTP workload | Required compiler/runtime evidence |
| --- | --- | --- |
| Rust #743 | `std::net::TcpStream`; lettre 0.11.25 default SMTP transport with explicitly captured feature selection | Rust 1.97.1 wasm sysroot/reactor; guest rustls TLS/pinning/entropy and allocator |
| C #744 | `socket/connect/read/write/poll`; libcurl ordinary SMTP factory and write callback for message data only | Pinned WASI SDK/libc port; exact libcurl and TLS closure selected by capture, no custom socket callback |
| Go #742 | `net.Dial/net.Conn`; Go 1.27.2 `smtp.Dial`, `crypto/tls` STARTTLS | Exact patched compiler/sysroot; goroutine/wait/deadline/TLS ownership, not the historical native POC |
| Java #741 | `Socket/InputStream/OutputStream`; Angus normal SMTP transport including scheduled write timeout | TeaVM 0.15.0 classlib/socket/crypto/runtime patch; service-loader/resource graph captured |
| TypeScript #745 | Finite Node `net.Socket`/`tls`/timers slice; Nodemailer normal `createTransport` | Actual selected engine/runtime/bundler with bounded callback/stream/TLS semantics, not browser fetch alone |
| .NET #746 | `Socket/NetworkStream/SslStream`; MailKit ordinary host/port `Connect` | Captured Componentize.NET/NativeAOT BCL/native/TLS/Task closure; no injected Stream |

Versioned library rows select evidence, never package authority. Each receipt
freezes every library/transitive artifact/feature, compiler, runtime port/preimage,
patch, WIT/ABI/engine, configuration digest, component hash and tested source.
Unselected third-party version cells remain pending until the controlled resolver
captures their actual closure; this profile does not invent a successful graph.
Every language also runs an outside-checkout catalogue-absent/renamed private
dependency and a hardwired standard socket client with a transitive worker/timer.

Shared deep tests cover: allowed TCP/host TLS; denial with zero DNS/connect;
HTTP-only/strict-transaction denial; forged/foreign/stale/double-close handles;
special-address/mixed-answer/rebinding and trust/hostname failures; split/short
I/O, partial frames, EOF/approved half-close, backpressure, reset, peer stall and
oversized/unterminated parser input; lost mutation reply with observed attempts
versus peer mutations and no host replay; cancel request/ack/actual retirement,
late completion/Store destruction/reuse, terminal trap and node stop; every
handle/queue/timer/frame/native/TLS/kernel/byte cap; rotation/revocation/drain,
quarantine and fresh authorized cross-tenant work. Deterministic peer/owner
barriers establish transitions; timeout alone is never cleanup evidence.

#738 supplies shared provider controls/focused tests, #739 protected operation,
#740 implementation-backed receipts and measurements, #679 diagnostics and #694
the six-language aggregate. Missing operations require exact reproducers and
owner links. No all-six claim is made while any language cell is pending.
