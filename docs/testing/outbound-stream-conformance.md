# Outbound-stream adversarial conformance

This is the shared fixture and signed-node test owner for the
[accepted outbound profile](../runtime/outbound-stream-profile.md) and
[#740](https://github.com/KirilsTurkins/latent-service-fabric/issues/740).
It does not replace the individual language ports, the protected operator
workflow, or #694's cross-language aggregate. The
[qualification status](../runtime/outbound-stream-qualification.md) and
[kernel accounting contract](../runtime/outbound-stream-kernel-accounting.md)
retain their original evidence and outstanding gates.

The [six-language socket report](sdk-network-qualification.md) collects the original signed client jobs for a single source revision.

## Execution boundaries

| Owner | What its execution establishes | What it does not establish |
| --- | --- | --- |
| [Gated SMTP peer](../../tools/outbound_stream_adversarial.py) and its [tests](../../tools/tests/test_outbound_stream_adversarial.py) | Real bounded loopback exchanges, controlled reply loss/reset/half-close, finite hostile responses, native Python client behavior and actual peer descriptor closure. | A signed component, any of the six language ports, guest parser/TLS bounds, provider retirement or kernel final free. |
| [Signed-node controls](../../crates/latent-wasmtime/tests/local_service/outbound/conformance.rs) in the existing `local_service` target | Signed/admitted canonical resource guests, real node/broker/provider/transport, terminal traps, resource misuse, oversized writes, partial-frame EOF, actual owner checks and subsequent fresh work. | Unchanged language libraries, cross-tenant isolation, a production installation, or measured allocator/kernel peaks. |
| Individual language and operator owners | Their exact source-bound execution receipts, interpreted within their declared scope. | A pass inherited from another language, a peer-only observation, or a historical receipt relabelled as current. |

The signed fixture uses the existing qualification provider installation and
normal package admission, activation manager, scheduler and Wasmtime backend.
Its node-load sample is the existing synthetic healthy fixture; actual quota,
authority and owner checks are not replaced. The signed source observation
includes the component builders, parent/child outbound test sources, owner
composition, network WIT and actual endpoint configuration. This is not a
whole-checkout build provenance or an independent approval.

## Finite protocol and language matrix

The accepted profile owns compiler/runtime pins and the finite default-path
workloads: Rust `TcpStream`/lettre, C POSIX sockets/libcurl SMTP, Go
`net.Conn`/`smtp.Dial`, Java `Socket`/Angus, TypeScript `net.Socket`/Nodemailer,
and .NET `NetworkStream`/MailKit. This owner adds no package allow-list and
selects no substitute runtime or version.

The following observations exercised standard socket APIs inside admitted
components. Each link identifies its own compiler, runtime and node inputs.

| Language | Standard I/O observed on the signed node | Approved SMTP workload |
| --- | --- | --- |
| C | A numeric libcurl multi handle drove two pending transfers. The sibling completed after a callback refused data, and removing a waiting handle closed its socket. [Simultaneous transfers](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/c-libcurl-simultaneous-http-2026-12-06.json) Two pthreads each completed a blocking easy transfer while the other held an open socket. Callback refusal and premature EOF affected the original handle. [Pthread transfers](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/c-libcurl-blocking-pthreads-2026-12-06.json) The named IPv4 libcurl client passed 45 signed cases across four independently granted nodes. Two same-origin requests reused one TLS connection. A forced reconnect opened a second connection. An HTTPS redirect kept authorization on the original origin and removed it on a granted second origin. A denied redirect made no contact with its target. [Redirect and callback results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/c-libcurl-https-redirects-and-responses-2026-12-06.json) [HTTPS connection reuse](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/c-libcurl-persistent-https-2026-12-06.json) A separately admitted C resource service ran its own pthread after a cancelled POST. Libcurl completed a fresh HTTP request after the foreign worker trapped. [Single-cell tenant recovery](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/c-libcurl-foreign-pthread-recovery-2026-12-06.json) | libcurl 8.23.0 delivered over guest TLS 1.2 and 1.3. On loss of the final reply the peer accepted the message once and the original stream journal recorded one uncertain final write. [Stock, signed and peer results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/c-libcurl-smtp-starttls-2026-12-06.json) |
| Go | Two outside modules use the published go-smtp client with an RxGo worker and backoff timer. Both signed nodes exercised the normal TCP grant, HTTP-only denial and revocation. [Installed TCP](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/go-published-smtp-outside-module-2026-12-04.json) | Stock and signed clients delivered over TLS 1.3, handled recipient refusal and lost the final reply after a single 56-byte peer commit. A fresh call delivered again. [Installed delivery](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/go-installed-smtp-delivery-2026-12-06.json) |
| Java | Ordinary Socket and InetSocketAddress preserved the hostname grant. A second thread wrote while the first waited for a reply on the same connection. All five default socket factory overloads matched stock JDK 25. An address made from caller-supplied bytes required a numeric grant. [Default factories](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/java-default-socket-factory-2026-12-06.json) [Hostnames](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/java-socket-hostnames-2026-12-05.json) Â· [Duplex](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/java-socket-monitor-rendezvous-2026-12-05.json) | The published Angus WriteTimeoutSocket closed a blocked write on its own scheduled deadline. A subsequent call succeeded. [Angus SMTPTransport](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49176289055/job/151278471745) then sent a fixed MIME message with the ordinary socket and timeout settings. The ungranted port saw zero contacts. [Angus reader](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/java-published-angus-reader-2026-12-03.json) Â· [Successful writes](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/java-angus-owned-socket-deadline-2026-12-06.json) Â· [Pending read and write deadlines](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/java-angus-pending-socket-close-2026-12-06.json) |
| Rust | Stock and signed TcpStream clones shared nonblocking mode and distinguished a pending read from data and EOF. Two independently named packages using lettre 0.11.25 and socket2 0.6.5 matched stock plaintext SMTP for delivery, recipient refusal and a lost final reply. [TCP controls](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-tcp-nonblocking-2026-12-06.json) Â· [SMTP results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-lettre-standard-smtp-2026-12-06.json) Â· [Required guest STARTTLS](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-lettre-rustls-required-starttls-2026-12-06.json) | Two independently published Rust services reused one cell after plaintext and STARTTLS reply loss, a foreign trap, certificate refusal and stream revocation. [Single-cell Rust recovery](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/rust-smtp-foreign-resource-recovery-2026-12-06.json) Hostname resolution, pooling and kernel final-free measurements remain open. |
| TypeScript | The published is-port-reachable client connected on the installed node. Ordinary Node socket iteration delivered both chunks and released the stream on early return. [Installed client](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/stream-operator-standard-client-2026-12-03.json) Â· [Socket iteration](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-socket-async-iteration-2026-12-05.json) The signed guest also ran the released Nodemailer MIME encoders, SMTP DATA framing and attachment type lookup. The POSIX path operations and stream pipelines use guest-local memory. [MIME byte streams](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-byte-streams-2026-12-06.json) Â· [Promise pipelines, abort and closure on three nodes](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-promise-streams-2026-12-06.json) | Nodemailer 10.6.3 parsed the SMTP endpoint that the signed client connected to. Stock Node and the capsule exchanged data over direct TLS 1.3 and upgraded TLS 1.2, and both rejected the wrong peer name. The published DKIM stream also matched stock Node on split and joined bodies and on an empty body. Hashing used the existing pinned `@noble/hashes` library. [Body hashes and capability-scoped randomness](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-body-hash-2026-12-08.json) Stock Node and the signed component delivered the same plaintext message using `createTransport` and `sendMail`. [Loopback SMTP delivery](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-delivery-2026-12-12.json) [Mail address and TLS results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-addressing-2026-12-08.json) |
| .NET | Two outside NuGet packages connected using IPv4 strings and address lists, read a split reply and observed EOF after a send half-close. Both ran 17 signed cases. [NativeAOT socket results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-numeric-name-connect-2026-12-06.json) MailKit 5.0.0 completed SMTP over buffered and unbuffered TCP streams with the configured guest host name. A timed-out read recovered on the same connection. A stalled write delivered a verified 32,768-byte prefix before retirement. [Signed SMTP and deadlines](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-mailkit-networkstream-deadlines-2026-12-06.json) | MailKit sent a MimeKit message over the public stream overload, reported recipient and DATA rejections, and raised a protocol exception after the peer accepted a message and lost the final reply. The fresh invocation delivered once. [MailKit delivery](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-mailkit-message-delivery-2026-12-06.json) The managed TCP profile also runs the ordinary host-and-port overload for all four delivery outcomes. Numeric APM connect preserved its callback state and execution context. [Direct MailKit connections](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-mailkit-default-host-delivery-2026-12-07.json) MailKit delivered a complete message through guest SslStream over direct TLS 1.3 and STARTTLS 1.2. Both runtimes rejected the wrong peer name. [Verified TLS delivery](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/dotnet-mailkit-tls-2026-12-08.json) |

Each language uses its own emitted component. Provider rotation, quarantine and
kernel retirement remain shared qualifications under the provider and operator
owners.

The configured standalone TCP provider has run the published Go SMTP client.
The ordinary outside module owns the unchanged mail source and the application
calls its exported function. The resolver captured `go-smtp` v0.26.0,
RxGo v2.5.0 and backoff v4.3.0 through that module. The build used the
reviewed input store after the module's original directory was removed. A
second application used a different module coordinate. In each signed
component, the RxGo stage exercised its worker and timer before dialing.
Six calls produced two permitted connections and zero contacts on the
alternate endpoint. The missing-grant, HTTP-only, alternate-port and revoked
cases each consumed zero outbound requests. All observed stream owners
retired and both nodes shut down cleanly.

The standalone TypeScript port ran the published `is-port-reachable` client.

The [signed Nodemailer run](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-delivery-2026-12-12.json)
used one numeric loopback destination and one outbound request. The peer checked
the envelope, subject and complete body before acknowledging delivery. Stock
Node and the signed client received the same response. Both the connect grant
and provider must cover the whole connection. The original five-second grant
expired during DATA even with a ten-second provider lifetime. This test declares
ten seconds for both and retains the two-second idle limit. It uses no relay,
credentials or external delivery. Direct TLS and STARTTLS are separate tests.

Two Go programmes have exercised the unchanged `go-smtp` v0.25.0 client on the
reference provider. The Go 1.27.4 component completed seven calls using the
ordinary factories, with a separate RxGo/backoff worker before connection. Its
TLS 1.3 delivery returned successfully from `Client.SendMail` after the
loopback peer accepted one message and sent its `250` reply. All seven calls
retired their user-space owners.

In the earlier lost-reply programme the client reported an unknown delivery outcome
after the peer accepted one message and disconnected before acknowledging it.
The peer observed no second attempt during the 250 ms observation window.
A fresh activation made a separate connection and completed NOOP and QUIT.
The two calls retired their user-space Store, instance, stream and I/O owners.
The logged receipt records the component and dependency digests, compiler
inputs, runtime limits and the outstanding kernel and TLS qualification.
[Retained Go receipt](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/go-published-smtp-lost-reply-2026-11-10.json)
and [original job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/42785338745/job/129725019256).

The Go 1.27.4 component also ran unchanged `go-smtp` v0.26.0 after the peer
accepted a message and lost its reply. The ordinary client reported an unknown
outcome. The application could then explicitly submit the same message again.
With a one-request allowance the peer saw one connection and one delivery.
With two requests it saw two connections and two deliveries, and acknowledged
the second. The activation ledger charged one and two requests respectively.
Revoking the grant before another invocation produced a permission denial before
Store creation, with zero connections and zero charges. A fresh ordinary client
completed NOOP and QUIT. Each case observed a further 250 ms for unexpected
connections and ended with zero user-space owners.

The TypeScript reference-provider programme ran `is-port-reachable` 4.0.0 on
the maintained `net.Socket` path. A separate signed call paused the reader,
received one payload byte and EOF after resuming, and released its original
user-space owners.
[TypeScript socket results](https://github.com/KirilsTurkins/latent-service-fabric/blob/d063d716d40eb566069229050bcf244c78252f2d/docs/testing/evidence/typescript-socket-paused-end-2026-11-23.json)

For the full matrix, each language owner must supply its actual signed
component, exact library/transitive/compiler/port/patch/engine/ABI identities,
standard-I/O smoke, default factory execution and outside-checkout
catalogue-absent/renamed private dependency controls. Optional injected
transport tests remain separate. Host TLS production installation is still
gated; guest TLS and STARTTLS need their selected language owner and secret
permissions. The plaintext fixture does not advertise or implement STARTTLS.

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

## Run and retain evidence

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
`outbound::conformance::` with `--case`; use the same case selection for
prepare/check/run. The existing suite's normal CI discovery also includes the
new cases. No new workflow, exact ordinary-case inventory or build per fixture
is required. Preserve the actual executed revision, inventory/executable
identity, selected cases, failures and cleanup result; a runner diagnostic is
not by itself the complete #740 qualification report.

Source presence and a passing peer test do not assert that the Rust controls
compiled or executed. Retain hosted signed-node results before crediting those
rows. Report missing runs as pending, not successful skips. Original historical
receipts stay attributed to their original source.

## Released C SMTP client

The named IPv4 C profile builds the published libcurl 8.23.0 SMTP client. The application supplies the
URL, envelope sender, recipients and a seven-byte upload callback through libcurl's public easy API.
The same application source runs against a stock Linux build of that release. A local SMTP peer checks
the entire envelope, dot-stuffing, message terminator and committed bytes. The signed client observed
250 on acceptance, 550 and zero uploaded bytes after recipient rejection, and a receive error after the
peer committed all 42 bytes and closed before the final reply. Each transfer opened one connection.
One cold hostname resolution issued two DNS queries. A denied hostname and the unsupported SMTPS
scheme each produced zero queries and zero contacts.

Run the named mode of `tools/qualify_c_libcurl.py` for both builds and their wire comparison. The
separate numeric C poll qualification checks normal readable/writable flags for each requested watch,
their target aliases and the absence of unsupported STREAMS band events.

The authenticated libcurl fixture allows ten seconds for the complete transfer and fifteen seconds
for the signed invocation. Its installed stream has a two-second idle limit and a ten-second absolute
limit. Three independent nodes each passed all 31 cases. A wrong hostname returned curl error 60,
a wrong pin returned error 90, and a fresh SMTP transaction still delivered after the preceding
transaction lost its final reply.

## Reading the approved profile results

Choose the row that matches the actual library and transport. A socket connection by itself does not test mail delivery. For SMTP, observe the envelope, recipient, message body and final acknowledgement.

| Question | Results to inspect |
| --- | --- |
| Did the library reach only the approved destination? | [Installed clients and grants](sdk-network-qualification.md) and [certificate replacement](sdk-network-qualification.md#certificate-replacement-controls) |
| Could a malformed response or a lost reply cause another delivery? | [Bounded SMTP parser](sdk-network-qualification.md#smtp-response-limits) and [explicit Go resubmission](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/go-published-smtp-explicit-resubmission-2026-12-02.json) |
| Did failures leave the next caller blocked? | [Signed tenant isolation and queue exhaustion](../runtime/outbound-stream-qualification.md#signed-tenant-isolation-and-capacity) and [libcurl recovery](sdk-network-qualification.md#libcurl-recovery-on-the-same-cell) |
| When could a cancelled connection slot be reused? | [Broker cancellation and slot reuse](../runtime/outbound-stream-qualification.md#broker-cancellation-and-slot-reuse) and [booted Linux observations](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/sdk-pr-2413-c510e97/linux-streams.json) |
| What did a request cost? | [Guest, node and session memory](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/sdk-pr-2413-c510e97/socket-clients.md#build-and-memory-observations), [same-component controls](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/sdk-pr-2413-c510e97/README.md#same-component-controls) and [shared provider tests](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/sdk-pr-2413-c510e97/README.md#shared-stream-provider-tests) |

The Java client uses the public transport constructor. It connects over
cleartext TCP without credentials. JSSE certificate tests use a separate
component. Reflective transport selection by protocol name remains outside
the [managed service profile](../component-development/java-dependencies.md#managed-service-initialization).

## Production boundaries

The [signed client catalogue](../compatibility-catalogue/socket-clients-2026-12-13.md)
covers all six languages. Its [source observations](evidence/sdk-network-installed-2026-12-13.json)
include guest TLS, operator recovery, provider replacement and fresh tenant
calls where those cases ran. Read the [provider measurements](../runtime/outbound-stream-qualification.md)
separately. Each result applies to its recorded build, limits and failure cases.

The [host TLS accounting plan](../runtime/outbound-stream-host-tls-accounting-plan.md)
and [kernel accounting requirements](../runtime/outbound-stream-kernel-accounting.md)
remain open. Bounded wire responses alone cannot bound a guest parser.
Logical charges and resident memory have different units and scopes. Local
EOF and descriptor closure cannot establish kernel final free. Production
installation remains disabled.
