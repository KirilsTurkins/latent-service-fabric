# Outbound-stream adversarial conformance

Use the [bounded stream profile](../runtime/outbound-stream-profile.md)
when checking a library that opens a TCP socket. Start with a controlled
loopback peer and a development provider. Compare what the client saw
with what the peer accepted and what the node still owns. If a reply
is lost after the peer accepts a message, the application cannot infer
that sending it again is safe.

## Execution boundaries

| Owner | What its execution establishes | What it does not establish |
| --- | --- | --- |
| [Gated SMTP peer](../../tools/outbound_stream_adversarial.py) and its [tests](../../tools/tests/test_outbound_stream_adversarial.py) | Real bounded loopback exchanges, controlled reply loss/reset/half-close, finite hostile responses, native Python client behavior and actual peer descriptor closure. | A signed component, any of the six language ports, guest parser/TLS bounds, provider retirement or kernel final free. |
| [Signed-node controls](../../crates/latent-wasmtime/tests/local_service/outbound/conformance.rs) in the existing `local_service` target | Signed/admitted canonical resource guests, real node/broker/provider/transport, terminal traps, resource misuse, oversized writes, partial-frame EOF, actual owner checks and subsequent fresh work. | Unchanged language libraries, cross-tenant isolation, a production installation, or measured allocator/kernel peaks. |
| [Installed clients](sdk-network-qualification.md) and [operator checks](../runtime/outbound-stream-operator.md) | The actual client, runtime, endpoint grants and provider used in the run. | Compatibility of a different version, profile or host. |

The signed fixture uses the existing qualification provider installation and
normal package admission, activation manager, scheduler and Wasmtime backend.
The node-load sample is synthetic. The test still exercises quota,
authority and ownership on the node. Check the component builder,
network WIT and actual endpoint configuration when reproducing a run.

## Finite protocol and language matrix

Use [Choose network access](../how-to/choose-network-access.md) to
prepare each project. Run the same application against a reference
implementation and as a signed component. Keep the selected transport,
peer barriers, application bytes and policy fixed for the comparison.

| Language | Standard socket check | Mail and TLS boundary |
| --- | --- | --- |
| C | Check concurrent libcurl multi handles, callback refusal and early EOF. A refused transfer must leave its sibling usable. | [libcurl SMTP](#released-c-smtp-client) checks the envelope, bytes and lost final reply. Guest TLS and named IPv4 need the corresponding build inputs. |
| Go | Exercise `net.Conn` from outside modules with a worker and backoff timer. Keep the original error after a reply is lost. | Compare plaintext and [guest STARTTLS](../development/go-smtp-starttls.md) separately. Check recipient refusal, a single peer commit after reply loss and recovery on a fresh call. |
| Java | Check the hostname grant across `InetSocketAddress` and `Socket`. Keep a read pending during a second thread's write. | Exercise Angus `WriteTimeoutSocket` and the public `SMTPTransport` constructor. Use separate JSSE tests for certificate validation. |
| Rust | Check that `TcpStream` clones share nonblocking mode and distinguish a pending read, bytes and EOF. | Check lettre over plaintext and [required STARTTLS](../component-development/rust-authoring.md#required-starttls-with-lettre-and-rustls). Reuse the cell after reply loss, certificate refusal and revocation. |
| TypeScript | Test `net.Socket` iteration, split replies and early iterator return with the [import runtime](../component-development/typescript-node-net.md). | Compare the Nodemailer `createTransport` and `sendMail` plaintext message with Node. Test MIME encoding, DKIM body hashes, direct TLS and STARTTLS independently. |
| .NET | Exercise IPv4 strings and address lists, send half-close, split replies and recovery after a timed-out read. | Configure a [public guest name](../component-development/dotnet-authoring.md#configure-the-public-name-seen-by-a-socket-guest) before constructing MailKit. Check the stream and host/port overloads, recipient and DATA rejections and a lost final reply. |

Use loopback without credentials for cleartext. Compare connection
attempts, accepted mutations and acknowledged replies separately.
For a denied name, check DNS queries as well as connections. For TLS,
verify that a wrong peer name fails and a fresh authorized exchange
succeeds. The language tests do not enable host-managed TLS.
## Controlled peer barriers

`GatedSmtpPeer` extends the existing `SmtpPeer`; the caller retains its selector
and drives `event()` and `check()`. It binds only loopback, starts no worker,
forwards nothing and never reconnects. The response window bounds queued data,
not allocator peak usage; generation scratch and the output copy can overlap.
The inherited connection, attempt,
command, input-line, message, output and lifetime bounds remain in force.

| Scenario | Deterministic observation | Permitted completion |
| --- | --- | --- |
| `greeting` | A connection is accepted, but no greeting bytes are queued. Only read interest remains registered until client EOF. | Release the ordinary greeting, reset, close or send half-close. |
| `mutation` | The bounded DATA parser sees the complete terminator and records the mutation hash. Its final `250` reply is withheld. | Release the reply, or lose it by close/reset/half-close without erasing the mutation. |
| `oversized-greeting` | Exactly 32 KiB is sent as one greeting line, ending in CRLF. At most 1 KiB of response output is queued at once. | The selected client must enforce its own response/parser bound; transport delivery alone is not a parser test. |
| `unterminated-greeting` | Exactly 32 KiB is sent without CRLF, then the peer stops producing output and exposes a barrier. | Explicitly terminate the line, reset, close or send half-close. |

Read `observation()["barriers"]` and release the original
`(attempt, sequence)` with `release(attempt, sequence, action)`. Release rejects
stale, mismatched, Boolean and malformed identities, inappropriate actions,
undrained earlier SMTP replies and expired original deadlines. Calling release
before the next selector check cannot resurrect an expired connection.
Releasing a gate does not renew idle or absolute deadlines. `event()` checks
expiry before accepting, receiving, parsing DATA or sending queued replies. A
ready key from an earlier selector batch cannot refresh an expired idle deadline,
commit a late mutation or send a reply after that check has retired its owner.
Stale keys after teardown are ignored without reopening or recounting descriptors.

The [deadline controls](../../tools/tests/test_outbound_stream_peer_deadlines.py)
inject clock values at dispatch boundaries while retaining real TCP descriptors.
They are not measurements of provider scheduling or hard kernel deadlines.
A queued TCP connection at listener expiry may already have completed its
handshake; refusing to accept it is not a claim of denial before network contact.

The peer's send half-close retains its read descriptor until client EOF or
explicit teardown. Reset uses Linux `SO_LINGER`; a failed control syscall is a
failure, not a recorded successful release. Watchdog expiry remains a failure
after actual descriptor closure and repeated cleanup. The bounded event journal
records numeric attempt/sequence/time and closed event categories, not protocol
payloads, addresses supplied by clients, credentials or arbitrary error text.

`acceptedConnections`, `acceptedMutations` and `sentMutationReplies` have
different meanings. A sent reply does not prove client confirmation. A new
explicit library call can create a second mutation; it does not roll back or
resolve the first. The native reference uses unmodified `smtplib.SMTP` with a
finite timeout and no application retry wrapper. This tests the peer; it does
not authorize or charge a component retry.

A peer gate is **not** a guest scheduling witness. The public observation keeps
`guestReadPendingObserved`, `providerRetirementObserved` and
`kernelFinalFreeObserved` false. A component controller must independently
observe its original operation, Store and provider owners before making those
claims. Do not convert the journal's timestamps into guest suspension or
no-concurrency overhead measurements.

## Client send half-close and retained replies

The gated peer distinguishes `recv() == b""` from destruction of the whole
connection. A client may finish sending a complete request and still receive
the reply. The `client-send-eof` event records that transport boundary; it does
not prove that the client's process, Store or provider has retired.

After client EOF, previously queued replies still drain in order. A committed
mutation remains accepted while its final reply is held. An otherwise idle
held descriptor is temporarily unregistered from the selector: EOF must not
create a permanent readable event, and an empty output queue must not create
a writable spin. The descriptor stays in the original connection table and
counts against its two-connection ceiling. Explicit release rearms only write
interest; the final drained reply, an explicit close/reset, or the original
deadline closes the actual descriptor. Neither EOF nor release extends idle
or absolute lifetime. If both send halves are closed, no read owner remains.

The finite hostile greeting likewise continues after client EOF, with its
original bounded output window. An unterminated greeting still needs the
controller's explicit release. Incomplete DATA or a partial terminator at EOF
never commits. A failed reset or watchdog expiry retains its failure even
after a parked descriptor is closed. Stale selector keys cannot reread EOF,
rearm an idle descriptor or count closure twice.

The [half-close controls](../../tools/tests/test_outbound_stream_peer_half_close.py)
exercise these transitions with real loopback sockets, including capacity
refusal while two descriptors are parked and fresh independent work after one
is actually closed. The ungated `SmtpPeer` retains its original EOF policy via
a small override hook; its existing SMTP tests remain unchanged. These are
peer-fixture controls, not component cross-tenant, parser-memory or kernel
final-free qualification. A sent reply still does not prove client confirmation.

Release success is recorded only after the original descriptor's required
readiness registration succeeds. If registering a parked write owner or updating
read interest fails, the descriptor is closed and `peer-control-failed` is retained;
no successful release or completed reply is invented. A successful send-shutdown
syscall remains counted in `peerSendHalfCloses` even if the following readiness
update fails: an already applied half-close cannot be rolled back by that failure.

The same half-close suite injects zero progress, would-block and short writes
before returning to ordinary TCP delivery. It verifies that only the unaccepted
reply suffix remains queued, that reply completion is counted once, and that a
write error after an accepted prefix preserves the mutation without crediting a
complete reply. Positive injected-prefix transfers still use the actual socket;
the selected short/would-block/error outcomes and selector failures are explicit
test controls, not measurements of naturally exhausted kernel buffers or proof
of production-provider cleanup.

## Signed-node regressions and reuse

The added cases exercise the existing encoded guest's terminal trap immediately
after connect, wrong-kind chunk use, repeated consumed-handle close, a write
one byte over the 16 KiB window, and zero/one/two/three-byte replies followed by
EOF. The reply cases exercise the approved TCP send half-close. They assert
actual returned byte counts rather than inventing a completed protocol frame.

The [canonical guest](../../crates/latent-wasmtime/tests/outbound_streams/component.rs)
does not execute an unconditional `unreachable` after a wrong-kind borrow or
consumed-handle close. An unexpected return, including a catchable error, returns
`4005` or `4006`, which fails the required trap assertion. Setup operation errors
return `2000 + error-code`; an unexpected write count or repeat chunk
materialization returns `3000` or `3001`. These diagnostics prevent earlier
catchable failures from masquerading as a resource rejection. The deliberate
terminal-trap scenario and the suspended cancellation/revocation scenario retain
their explicit traps. They are separate from the resource rejection checks.

Each failure/EOF case drops returned payload ownership, checks the original
node/Store/cancellation/broker/provider owners, then executes a separate fresh
same-tenant invocation on the existing one-cell fixture. That is a reuse
regression, not the required cross-tenant isolation campaign. Peer reads are
bounded to five bytes: any byte beyond the expected four-byte request fails.
The invocation and peer futures are joined in one scope; a ten-second watchdog
fails rather than detaching a peer or treating time elapsed as cleanup.

## Run the peer and signed checks

From a checkout, run the ordinary Python fixture controls:

```sh
python3 -m unittest tools.tests.test_outbound_stream_fixture \
  tools.tests.test_outbound_stream_adversarial \
  tools.tests.test_outbound_stream_peer_deadlines \
  tools.tests.test_outbound_stream_peer_half_close -v
```

Use the [local runner](../development/local-tests.md) and its existing
`latent-wasmtime.test.local_service` suite for the signed controls. Prepare one
fresh source-matched inventory, then select a fully qualified case under
`outbound::conformance::` with `--case`. Use the same case for prepare,
check and run. Inspect the selected executable and test result to
confirm that the signed case ran. The Python peer controls exercise
only the other end of the connection.
## Released C SMTP client

The named IPv4 C profile builds the published libcurl 8.23.0 SMTP client. The application supplies the
URL, envelope sender, recipients and a seven-byte upload callback through libcurl's public easy API.
The same application source runs against a stock Linux build of that release. A local SMTP peer checks
the entire envelope, dot-stuffing, message terminator and committed bytes. The signed client observed
250 on acceptance, 550 and zero uploaded bytes after recipient rejection, and a receive error after the
peer committed all 42 bytes and closed before the final reply. Each transfer opened one connection.
One cold hostname resolution issued two DNS queries. A denied hostname and the unsupported SMTPS
scheme each produced zero queries and zero contacts.

Use `--named-ipv4` with [the libcurl runner](../../tools/qualify_c_libcurl.py)
for the stock and signed builds and the wire comparison. Use the
separate numeric poll checks for readable and writable flags. Add
`--guest-tls` with the reviewed Mbed TLS archive for the authenticated
client. The latter uses ten seconds for the transfer, fifteen seconds
for the invocation and a two-second idle limit within the ten-second
stream lifetime. Check curl error 60 for a wrong hostname and 90 for
a wrong pin. After losing a final reply, start a new transaction with
a separate message.
## Reading the approved profile results

1. Find the language, library and transport in the
   [installed client catalogue](../compatibility-catalogue/socket-clients-2026-12-13.md).
   Match the component, compiler and grants to the run under review.
2. Check the [network measurements](sdk-network-qualification.md) for
   client and node resources. Use the [provider checks](../runtime/outbound-stream-qualification.md)
   to distinguish logical retirement, released descriptors and observed
   physical frees.
3. For an operator change, check [rotation and recovery](../runtime/outbound-stream-operator.md)
   against a fresh tenant and the retired identity. An interrupted write
   keeps its original outcome even after a successful reconnect.
The Java client uses the public transport constructor. It connects over
cleartext TCP without credentials. JSSE certificate tests use a separate
component. Reflective transport selection by protocol name remains outside
the [managed service profile](../component-development/java-dependencies.md#managed-service-initialization).

## Production boundaries

[Machine-readable observations](evidence/sdk-network-installed-2026-12-13.json)
cover guest TLS, operator recovery, provider replacement and fresh tenant
calls where those cases ran. Results apply to the recorded builds,
limits and failure cases.
The [host TLS accounting plan](../runtime/outbound-stream-host-tls-accounting-plan.md)
and [kernel accounting requirements](../runtime/outbound-stream-kernel-accounting.md)
remain open. Bounded wire responses alone cannot bound a guest parser.
Logical charges and resident memory have different units and scopes. Local
EOF and descriptor closure cannot establish kernel final free. Production
installation remains disabled.
