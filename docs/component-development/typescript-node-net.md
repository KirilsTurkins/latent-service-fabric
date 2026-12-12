# Finite ordinary TCP Socket profile

`lsf-node-net-tcp-v1` supplies `net` and `node:net` through a compiler-owned
module over the original `latent:network/streams@0.1.0` operations. It requires
the explicit TypeScript import-runtime candidate, the exact maintained stream
interface and an independently granted TCP endpoint. Importing this module
grants no authority and enables no production provider.

Create an editable TCP project with the installed TypeScript toolkit. Run the
following command from the toolkit directory, using a fresh project path.

```sh
sdk/bin/python -B recipe/tools/typescript_capsule.py new ../tcp-client --template tcp-client
```

The generated `echo-byte` export opens a `node:net` socket, sends one byte and
checks the reply when the peer closes. The project requests one outbound
operation. Grant the TCP endpoint when publishing the application. To start
with a working npm client, use `--template stream-reachability`.

Sockets support `for await (const chunk of socket)`. Each pull returns an
owned Buffer after the host acknowledges the copy. A peer half-close completes
the iterator. Breaking a loop destroys the socket with `ABORT_ERR`. An
underlying read error rejects the pending pull with the original error.
All socket iterators in an activation share a limit of 16 pending consumer calls.
The signed two-chunk exchange used 934,668,425 fuel and the early return used
407,993,017 in a separate activation. Each used one connection.
[Stock Node and signed measurements](../testing/evidence/typescript-socket-async-iteration-2026-12-05.json)

The standard `net.isIP`, `net.isIPv4` and `net.isIPv6` functions classify
numeric address text locally. Both import forms accept strict dotted IPv4,
compressed and embedded IPv6, and the zone identifiers supported by the
pinned Node version. The 12 signed address examples used 21,078,677 fuel and
9,795,273 peak bytes. Neither a DNS query nor a TCP connection is needed.
[Signed address, stream and cleanup measurements](../testing/evidence/typescript-net-address-literals-2026-12-03.json)

Nested synchronous events on one socket share the current listener array.
Adding or removing a registration during delivery copies that version once,
so the current event keeps its callback order while the next event sees
the change. An eight-listener Node control delivered 128 callbacks across
16 nested events with zero listener-array copies, down from 16. Two overlapping
mutations took two copies. A signed loopback echo exercised both paths on
the connected socket, and all nine signed Socket cases reclaimed their
original host resources.
[Signed outcomes, Node controls and per-case resource use](../testing/evidence/typescript-nested-socket-listeners-2026-12-02.json)

The signed Linux rerun at `704231a7db2007daab2228219d140aee5be91fbe`
compiled unmodified `is-port-reachable@4.0.0` with the inlined export frame
and the 16,384-byte paused read window. Under the existing budget, the
published client sent FIN and one original read stayed pending until peer EOF.
The denied endpoint received zero connections. All eight cases released the
observed stream, broker, pool, Store and activation owners after root exit.
The test used the development provider on loopback. The case results, costs
and compiler identities are in the [signed socket receipt](../testing/evidence/typescript-socket-paused-end-2026-11-23.json).

The follow-up reran the eight cases and exercised a ninth on the same signed
component. A peer sent one byte and EOF while the primary socket was paused.
A second connection signalled the guest to resume only after the host observed
one delivered byte and a single pending read across both connections. The
guest received the buffered byte once, followed by end and close. Its original
budget covered 955,950,071 fuel and 12,189,239 peak guest bytes.

When both socket slots are occupied or root return has started, `connect`
leaves the existing idle timer and listeners untouched. An admitted socket holds its
slot through timer and listener setup. If setup fails, another socket can use
that slot. The 32 pinned Node controls exercise these cases, including a
second socket opened during listener setup. Nine signed loopback invocations
on the rebuilt component covered the published client, paused delivery,
cancellation and post-root cleanup.
[Socket results and per-invocation resource use](../testing/evidence/typescript-socket-connect-admission-2026-11-24.json)

A socket can pipe incoming bytes into a writable stream. `socket.pipe(target)`
returns the target and ends it at socket EOF. With `{end: false}` the caller
ends the target. A write that returns false pauses the socket until every
backpressured target drains. `socket.unpipe(target)` detaches one registration,
and `socket.unpipe()` detaches all current targets. Each activation can accept
16 pipe registrations, including registrations that a user-supplied writable
has already removed.

The signed pipe fixture sent two bytes through a Transform with a one-byte
high-water mark. The peer received one acknowledgement after the socket paused.
A second case detached a PassThrough after its first byte and kept the primary
target open after EOF. The two cases used about 1.44 and 1.45 billion fuel
under a two-billion request. The same signed component exhausted a one-billion
request and released its owners before both successful calls. The original
sixteen socket cases retain their one-billion limit.
[Stock and signed pipe results](../testing/evidence/typescript-socket-pipes-2026-12-06.json)

The module factories `net.connect(options)` and `net.createConnection(options)`
accept the constructor's `allowHalfOpen` and `highWaterMark` options alongside
`host` and `port`. A positive `timeout` starts the socket's idle notification
timer during connection. The event leaves teardown to the caller. It cannot
extend a provider or activation deadline. A disabled
`allowInternalNetworkInterfaces: false` flag is accepted without inspecting
the host. Enabling interface discovery, supplying a lookup function or
binding a local address fails before the connection starts.

The source implementation supports `Socket`, `connect`/`createConnection`,
connection and data events, copied Buffer chunks, pause/resume, serialized
writes, backpressure, writable readiness after zero progress, timeout events,
send shutdown and explicit destroy. It preserves typed stream errors, known
accepted write prefixes and possible effects; it never retries an uncertain
write. Only an explicitly unaccepted suffix can enter another charged write.
A positive accepted prefix conservatively sets the public possible-effect flag;
the original native prefix and flag remain available separately. `bytesWritten`
counts WIT-confirmed accepted bytes rather than promising Node's intermediate
queued/dispatched counter implementation.
A new socket reports `readableFlowing === null` and `isPaused() === false`.
Explicit `pause()` keeps the socket paused when another data listener is
registered. `readableLength` exposes the bytes held for the consumer.
The signed paused-read case observed one buffered byte until `resume()` and
zero bytes as the listener received that byte. `writableNeedDrain` reports
pressure on the socket whose outgoing queue reached its high-water mark.
The signed pair sent 65,535 bytes and one byte on separate sockets and
observed the pressure clear before the first socket's write callback.
[Component identity and observed socket states](../testing/evidence/typescript-socket-flow-state-2026-12-05.json)

Use `cork()` to hold outgoing writes and `uncork()` to release them.
`writableCorked` counts outstanding cork calls. The final `uncork()` releases
queued writes in order. `end()` releases every outstanding cork and sends the
queued bytes before the send half-close. Corked bytes and callbacks consume
the same activation limits as other pending writes. A write already in
progress can finish its original suffix while later writes remain corked.
[Node writable stream API](https://nodejs.org/api/stream.html#writablecork)

On Node 24.22.3 a loopback peer received zero bytes with four queued under a
nested cork. Calling `end()` released all four. The signed client also
flushed corked writes under the shared write limit. Its two peers received
65,535 and one byte respectively.
[Stock and signed socket results](../testing/evidence/typescript-socket-cork-2026-12-05.json)

When backpressure clears, `drain` precedes the callback for the final write that
emptied the buffer. Calling `end()` while that write is pending suppresses the
late `drain`; neither event order releases the original operation or borrow early.
On successful send shutdown, accepted `end` callbacks receive `null` before
`finish`, after the original shutdown result and borrow acknowledgement. Normal
destroy reports its error (or `ERR_STREAM_DESTROYED`) to pending callbacks before
the close event. An `end(data, callback)` after end admits no further write;
its write-after-end error event precedes that call's callback. A no-data end
callback added after finish receives `ERR_STREAM_ALREADY_FINISHED` asynchronously.
`end(null, callback)` is a no-data end and consumes no write record.
The original socket retains those callback tails through notification; unknown
cleanup or scheduler refusal remains quarantined rather than proving retirement.
If stop itself throws synchronously, its acceptance is unknown: the socket is
fenced with its original write and callback records, no close event is emitted,
and the root observes the original fault unless an earlier fault already won.
If the built-in write refuses invalid data or the byte limit before publishing a
record, `end(data, callback)` removes only that attempted callback reservation.
An uncertain write-list mutation or an overridden writer that throws retains
the reservation and fences that socket instead of assuming non-admission.

This finite port permits at most two reserved Socket states, three pending
operations per Socket, 16 shared queued write and pending end-callback records
(including empty writes), 65,536 queued write bytes and 16,384 bytes per
transfer. End callbacks hold their original record through callback return;
throws or uncertain scheduling retain it with the quarantined socket. Queued
empty-write callback records remain reserved until their actual callback job
returns. If scheduling an empty or failed write callback throws after retaining
its job, later delivery of that job releases its socket tail. The user callback
stays inactive and the original write record stays charged. Original runtime budgets can refuse earlier than these port ceilings.
If the built-in resume job is refused and that same refusal escapes listener
registration without a later successful resume, the new data listener is
removed. Overridden resume methods that replace the exception retain the
listener. The failed resume itself does not change flowing state. A job retained
by its scheduler is not cancelled or refunded here and is inert if scheduling
threw.
These bounds describe this module, not a universal activation ledger or a
whole-cost accounting qualification. Original native, request, memory, fuel,
task, deadline and endpoint limits continue to apply independently. A normal
unconnected constructor allocates guest state without reserving a port slot.
The slot is reserved before the original connect starts.

A write reserves its exact decoded byte count and one record across both
sockets before encoding a string or copying a byte view. Truncated hex and
base64 inputs use their actual decoded length. When a copy fails before the
record enters the queue, the next caller can use the reservation. A failure
with an uncertain queue insertion keeps the charge through close.

A write attempted on a closed socket or after end reserves one of the same
16 records before scheduling its error notification. A full queue reports
`ERR_LSF_RESOURCE_EXHAUSTED` immediately. An admitted notification holds the
record while the callback runs, including reentrant writes. If the scheduler
throws after retaining a job, its callback stays inactive and the original
slot stays charged for the activation.

A signed guest filled the shared queue with 65,535 bytes on one stream and
one decoded byte on its sibling. With one byte free, the sibling refused a
four-byte UTF-8 write. The two peers received the original bytes after the
caller mutated its input. Closing each socket in its completed write callback
used 851,012,047 fuel. A separate run asking both sockets to half-close
gracefully reached the original one-billion-fuel ceiling.
[Signed outcomes and resource measurements](../testing/evidence/typescript-socket-write-admission-2026-12-03.json)

Native operations retain their original logical result and separate borrow
release acknowledgement. Destroy first requests cancellation of admitted
operations, waits for those original acknowledgements and chunk
cleanup, then consumes the original connection through close. A failed or
unknown acknowledgement/destruction retains the private registry entry.
Borrow release never certifies physical IoCall/IoTransfer retirement.

The selected generated export checks the same private registry after the
application resolves, inside its original error handler and before result
lowering. If every remaining Socket has accepted `end()` or `destroy()`, it
waits for the existing registry to retire those slots through their actual
acknowledgements and callback tails. An open Socket still fails immediately.
At most one original Promise joins accepted close; an empty registry allocates
no join Promise. A second check precedes canonical publication. Throughout
the close wait and original synchronous lowering, resolve and exit tail, a private admission fence rejects
new Socket reservations/connects before any CAP call, including reentrant
result getters and resolve callbacks. Only its exact private owner can release
the fence, including on the original error path;
it does not certify later jobs or whole-root quiescence. The snapshot footer
remains assertion-only and checks the registry before snapshot mode ends.
The initializer installs the registry before application ESM evaluation;
application imports cannot select or replace its transport. An actual linked
module in the bundler output selects this profile; an unused, erased import
does not. Unselected application bundles and generated JavaScript bindings
retain their default bytes. Normal project capture and compiler declaration
staging also include `net.d.ts`; this does not select a runtime module, grant
a capability or require that new declaration in an old unselected capture.

Application completion requires **completed close**. Calling `end()` or
`destroy()` supplies terminal intent, while the export waits for actual close;
the call itself never retires an owner. Ordinary code can also await a Promise
resolved by the normal Socket `close` event, while rejecting on `error`.
The public `closed`
property describes logical stream destruction, as in Node; it is not proof of
borrow acknowledgement, consuming native close or physical retirement. Idle sockets,
persistent pools and drainage without accepted terminal intent remain unsupported.

After successful send shutdown, a paused Socket can make one ordinary read to
observe real EOF without a data listener or forced resume. This finite path
supports an empty peer response only. Actual unread data throws the explicit
`paused-end-unread-data` unsupported error after the original borrow ACK;
its chunk and connection remain retained for failure cleanup, rather than
being discarded or relabelled EOF. Prior writes retain their possible-effect
flag. Buffered paused data also refuses. General paused-readable or Duplex
drainage is not supported. The selected generated error path forwards the
original rejection value, including `undefined`, without reading a diagnostic
`message` getter that could replace it with another error.

There is no TLS Socket API, DNS API, listener/server, descriptor namespace,
address export, proxy, arbitrary socket option, custom lookup or family
fallback. Unsupported operations fail closed. This is a finite Socket API;
it does not claim the complete Node stream/Duplex surface or compatibility
with arbitrary npm networking packages.

The current finite host suite contains 31 controls, including the pinned parser/bundler/typechecker,
an authenticated previous raw generated initializer, and bounded real Node24
loopback references for the promised callback/close ordering. The raw fixture
contains the old diagnostic Gate; it remains mechanism evidence, not a new
signed Socket qualification. Native handle/ACK holds, distinct cancellation
acknowledgements, callback throws and caught synchronous emit errors are
controlled separately. The signed receipt below records its historical 30-control
suite and does not qualify the later added control. No host model count proves
physical Task retirement.

The finite accepted-close mechanism and unchanged published
`is-port-reachable@4.0.0` client passed signed qualification in
[run 40157957656](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40157957656/job/121063276920)
at source `d94290f662172df734029874d0c1d8188f56b7d7`. The normal
npm capture pins its original 2,025-byte archive and all five published files,
uses its declared ESM entrypoint and declarations, and executes no package
hooks. One fresh normal component passed all eight signed oracles: the original
six and granted/denied ordinary-client cases. All 30 pinned host controls passed
with zero skips; the qualified engine and library were reused, with zero
engine/library builds. Runtime funding remains the same explicit
Task32/Queued32/Native128 reference profile, without a budget increase.

The granted client's peer received real FIN, then withheld EOF while the
original read was admitted and the actual invocation remained pending. The
retained sample has one stream owner, connection, pending operation, retained
chunk, Store and activation, with 32,768 staged I/O bytes and two buffers. Only
after that sample did the peer release EOF. The ordinary client returned true;
the independently denied endpoint returned false with zero outbound contacts.
All eight post-root stream/I/O/pool/Store/activation samples were zero.

| Actual published-client case | Outbound connects | Fuel consumed | Peak memory bytes |
| --- | ---: | ---: | ---: |
| Granted, real FIN and held EOF | 1 | 212,967,920 | 9,935,494 |
| Denied alternate endpoint | 0 | 62,712,082 | 9,801,905 |

The [published-client evidence receipt](../testing/typescript-node-net-client-evidence.json)
retains all eight raw case rows, the actual reference profile, original five
package-source hashes and SRI, 170 recipe identities and 176 successful command
channels. Artifact `12585313760` is 5,619,715 bytes,
`sha256:07f6613494bd1bfc7f3d38c4721bc26d5e36d3614a242860f56585cfd990641a`;
the component is 12,486,226 bytes,
`sha256:3f84558cecff5c1133aae4c982e7bc8f89c78629d08b557fdd22d5ba52c72c3c`.
Original capture/build `runtimeQualification:pending` labels remain unchanged;
these actual finite outcomes are recorded separately. The earlier six-case
receipt and failed programmes below retain their original identities. This is
EOF-only paused-end qualification for this client, not general paused-readable
drainage, arbitrary package compatibility, kernel retirement, a minimum resource
profile, whole #745 AC7, complete cost accounting or production enablement.

The private Socket coordinator uses synchronous completion transitions driven
by its existing original result/ACK observer jobs, without private async worker
Promise chains. It retains an operation through its callback tail; consuming
close waits actual native/cancel ACKs, chunk disposal and synchronous callback
tails. The ordinary queued close notification retains the registry until its
listeners return. User callback throws escape unchanged; a synchronous emit
throw caught by its caller does not poison the Socket. Listener-returned
Promises retain normal Node/global runtime obligations and are not implicitly
awaited. This is not whole-root/persistent-pool drainage qualification.

Actual normal no-Gate components have compiled and packaged. Fixture namespace
and tenant-signing failures were corrected without weakening normal admission.
The first signed echo then failed Task16 in runs
[40131804673](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40131804673),
[40134104074](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40134104074)
and [40138401959](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40138401959).
The latter passed all 21 then-current pinned controls and host compilation but
completed zero signed cells: Task16/QueuedWork12/Result2/Native48, with fifteen
parked tasks. Original post-root stream, I/O, pool, Store and activation counters
were all zero. Those remain failed receipts. Removing duplicate ACK awaits and
an unused observation sink did not resolve the peak. The completion coordinator also failed its original Task16 campaign
[40143420546](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40143420546)
at source `1b5299de7c3b723ed6dd8ce24921d11388bc2ecb`: all 25 pinned source
controls passed, but zero signed cells completed. The first refusal retained
Task16/QueuedWork12/Result2/Native46 with fifteen parked tasks; original post-root
stream, I/O, pool, Store and activation counters were all zero. Artifact
`12579782624` (5,252,152 bytes,
`sha256:c2b494c6c467f83a445df1e6599fbf92d306d9b38871a7b73b68b9764071e718`)
and its failed status remain unchanged. Aggregate counters cannot distinguish
reachable parked reaction owners from untransferred reactions awaiting physical
collection; they do not demonstrate an ownership leak or identify the exact
failed CAP stage.

Task16 is the fixture's explicit stress-profile choice, not a production default
or a qualified minimum. Production activation runtime installation is opt-in
and requires operator-selected limits; no TypeScript minimum successful resource
profile has been established. That failed stress profile was Task16/Executor2/
Queued16/Wait8/Timer8/Result8/Native64.

The separately funded `node-net-reference-t32-q32-v1` profile
(Task32/Queued32/Native64, other limits unchanged) also remains **failed**:
[run 40145622418](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40145622418),
source `75132abdf208557b313c8de8475aefd4d9addabd`, artifact `12581086382`
(5,253,075 bytes,
`sha256:2b7e7cb4dc550166af9fa87889def2ebedeed7045f4db374b6a870d9538c7870`).
All 25 pinned controls passed. Its actual signed echo succeeded with normal
close events and zero post-root physical-owner scopes. The sibling cell reached
the real two-connection/two-held-read barrier, then its first refusal recorded
Native64 with Task23/QueuedWork18/Result3 and 22 parked tasks. Two refusals were
observed (`ambiguous=true`), so the original assertion failed; post-root physical
scopes were zero. One completed cell is not the six-cell programme passing.
Neither that failed status nor the original Task16 history is relabelled.

A subsequent explicit operator funding decision declares a new candidate,
`node-net-reference-t32-q32-n128-v1`: Task32/Queued32/Native128, retaining
Executor2/Wait8/Timer8/Result8 and every application, policy and broker bound.
The measured Native64 refusal funds this candidate; no accounting defect was
demonstrated. Native also pays for Promise objects, reaction records, import
storage/observers and readiness support, independently of Task lifetime. The
numerical Native-per-Task ratio is not a law, minimum or upper-cost theorem.
Reachability cannot be determined from these aggregate owner counts.

This profile is not a repair or passing relabel of either failed programme,
a production default, or a demonstrated minimum. Its six original signed oracles
remain unchanged. No automatic next increase or retry is authorized if it fails.
No engine, GC, ownership/refund or public Socket implementation change
accompanies this funding selection.

Each case and the terminal receipt must retain the actual immutable factory
runtime-limit configuration and original preparation identity, including its
configuration digest, component/release and publication. The host cross-checks
the actual factory profile against the selected limits and owned readiness key;
the reader requires exact numeric limits and the same identity in all six cases
and the terminal record. Its normal-build component digest must also match.
Authenticity still depends on the source-bound owning workflow and raw retained
command channels; these observations grant no authority. Whole #745 AC7,
broader published-client compatibility and the whole-cost criterion remain open.

The successful finite owning programme extends the existing signed stream target with
one normal no-Gate Socket component. Its six cells cover echo/EOF and ordinary
close events, a sibling write while the primary read is held, zero-contact
alternate-endpoint denial, destroy with original cancellation acknowledgements,
failed root with unclosed stream owners, and fresh success on the same
backend. It retains the normal one-billion fuel grant, 128MiB memory, 120s root
wall bound and eight OutboundRequests. That budget dimension charges connects;
it does not count every read/write/chunkBytes WIT dispatch. The unchanged
installed stream policy has an operations ceiling of 128, and the unchanged
broker maximum_calls_per_session is 16. Only the separately declared
Task32/Queued32/Native128 resource selection differs from the original stress
profile; all other bounds remain enforced. The unclosed cell requires the actual
two-read/owner sample before peer permission, control close, a failed root with its original closed public code,
no recorded admission/quota/stop refusal, physical idle, a paired closed positive
and fresh success under the same bounds. Its original public classification
must be coherent `runtime-error` or `unreachable-code`; missing, ambiguous,
stack/memory/allocation/other known trap classifications fail the programme.
Original JavaScript error text is
intentionally redacted: the original failure cause remains unknown and guard
attribution is source-only. This does not prove that the guard instruction ran;
it does not qualify the complete diagnostics or root-quiescence contract.
[Run 40147756239](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40147756239)
passed all six original signed cases at source
`a7cae2fbd6f1048bd8727792daa65e8e6de3f040`, using the declared
`node-net-reference-t32-q32-n128-v1` profile. The actual factory configuration,
preparation identity and normal component digest matched in every case and the
terminal receipt. All 25 pinned source controls passed without skips. One
normal component was built; the existing qualified engine and library were
reused unchanged, with zero engine/library builds.

| Actual signed cell | Observed result | Fuel consumed | Peak memory bytes |
| --- | --- | ---: | ---: |
| Echo/EOF/ordinary close | Succeeded | 334,705,906 | 9,949,633 |
| Held-read sibling write | Succeeded | 539,425,560 | 12,146,736 |
| Alternate endpoint denied | Succeeded; zero outbound connects | 28,794,582 | 9,801,845 |
| Destroy/cancel/close | Succeeded | 401,476,400 | 10,082,352 |
| Unclosed-root cleanup negative | Failed with unclosed stream owners, as required | 405,284,640 | 12,031,406 |
| Fresh on same backend | Succeeded | 334,705,906 | 9,949,639 |

The three held-read cells retained the measured original owners before peer
permission. All six post-root stream/I/O/pool/Store/activation samples were zero.
The unclosed-root original cause remains unknown and guard attribution remains
source-only; no private error text or particular instruction is inferred.
These measurements describe these executions, not an upper-cost theorem.

The [public evidence receipt](../testing/typescript-node-net-evidence.json)
binds artifact `12581229639` (5,605,999 bytes,
`sha256:7ad3b59202356dad17b4740e96e2de0b4221f2313bbb13b80abcdbcad92cb5d8`),
168 exact source-recipe Git blobs, 176 successful raw commands, the selected
limits and all six original case results. It preserves both failed profile
histories. That original six-case programme does not qualify automatic close drainage, arbitrary published
npm clients, full Node stream compatibility, a minimum profile, whole #745 AC7,
whole cost, the production kernel provider or production enablement.

The installed `is-port-reachable` client held its original permitted read
while the operator changed credentials. That read committed once. A subsequent
read was interrupted by a provider drain, and the same publication succeeded
after restart. Two signed runs used 39 and 607 tenant journal pages respectively.
Both retained zero stream owners after retirement. The parked-memory workload
ran on its own installation with the same guest, node and journal limits.
[Original call, restart and audit observations](../testing/evidence/typescript-signed-handoff-and-dense-drain-2026-12-07.json)

## Run the signed reachability example on a standalone node

The `stream-reachability` template calls the published `is-port-reachable@4.0.0`
package through its standard `node:net` import. Its exported `reachable(port)`
returns a WIT boolean for a loopback TCP endpoint. The project selects
`spidermonkey-activation-promises-clocks-imports-v1`, declares
`latent:network/streams@0.1.0` and budgets one outgoing request. The operator
chooses the allowed port after the program has been built.

The template passes a five-second timeout to the published library. Its default
one-second socket timer can destroy a half-closed socket before the provider's
two-second idle limit in the capacity test. The provider still enforces its own
idle and absolute deadlines. The client cannot extend either deadline.

In the memory run the node has two execution cells and one connection slot.
The peer waits for the first client's write shutdown, then holds its reply open
while two more signed calls each return `false`. Each refusal must consume CPU
and zero outbound requests, leave the original read pending, and make no new
peer contact. The peer then sends EOF. A fresh call must reach it and return
`true`, with the slot available again after retirement.

Run the following from the SDK checkout on Linux with the repository's pinned
Node and Rust toolchains. Choose a fresh directory outside the checkout.
Review the candidate package origin, exact version, integrity and captured
files before accepting its SHA-256 digest. The template already contains the
ordinary application dependency declaration.

```bash
work="$(mktemp -d)"
app="$work/port-check"
python3 tools/typescript_capsule.py new "$app" --template stream-reachability
python3 tools/typescript_capsule.py lock "$app"
python3 tools/typescript_capsule.py resolve "$app" --candidate "$work/candidate.json"
python3 -m json.tool "$work/candidate.json"
digest="$(sha256sum "$work/candidate.json" | cut -d' ' -f1)"
python3 tools/typescript_capsule.py review-lock "$app" --candidate "$work/candidate.json" --expect "sha256:$digest"
python3 tools/typescript_capsule.py dependencies "$app"
```

Build the local node, packaging tools and SDK frontend. The engine and compiler
splicer each require the matching receipt. These two source-built products
were retained by the [runtime input workflow](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/46930697862).
To build both products locally after the retained downloads expire, follow the
`source-splicer` and `promise-library` jobs in the [TypeScript guest workflow](../../.github/workflows/typescript-guest.yml).
Use the output directories from `build_typescript_source_splicer.py` and the
import-enabled `build_typescript_native_engine.py` invocation as
`$work/splicer` and `$work/engine`. The two download commands below retrieve
the same input formats.

```bash
cargo build --locked -p latentd --features development-outbound-streams --bin latentd
cargo build --locked -p latent --bin latent
cargo build --locked -p latent-packaging --example capsule_contracts --example package
cargo build --locked -p latent-policy --example capsule_authoring
python3 tools/typescript_capsule.py install-tools "$work/frontend"

repo=KirilsTurkins/latent-service-fabric
source=93044163d5a0edbc79d44dbe2fe24e8ae43c4151
gh run download 46930697862 -R "$repo" -n "typescript-fetch-engine-input-$source" -D "$work/engine"
gh run download 46930697862 -R "$repo" -n "typescript-source-splicer-input-$source" -D "$work/splicer"
python3 tools/typescript_capsule.py build "$app" --tools "$work/frontend" \
  --output "$work/artifact" --repository "https://github.com/$repo" \
  --runtime-engine "$work/engine/engine.wasm" --runtime-engine-receipt "$work/engine/engine-input.json" \
  --runtime-splicer "$work/splicer/splicer" --runtime-splicer-receipt "$work/splicer/splicer-input.json"
python3 tools/qualify_stream_reachability.py --artifact "$work/artifact" \
  --cli target/debug/latent --node target/debug/latentd --signer target/debug/examples/capsule_authoring \
  --output "$work/result"
```

The example owns two local listening peers. It signs and admits the component
to a private node and uses the public stream operator to prepare the installation
and grant the selected publication access to one destination. The unmodified
client connects, half-closes and reads peer EOF. The same client receives
`false` on the second listening port. After authenticated inspection and
revocation, the driver checks the original destination again, deletes the
deployment and verifies clean shutdown. The run writes its measured outcomes
and component digest to `$work/result/result.json`.

Pass `--drain-provider` to the same command to hold the peer open after the
client's send half-close. The driver waits for the signed invocation's read
attempt in the tenant audit and for a live pending operation in node usage
before it sends `SIGUSR2`. It records the interrupted read, the original
invocation's charge, the drain status and the refusal of a fresh invocation
while the provider is stopped. It then stops the node, waits for its configured
clock lease and reopens the same protected configuration. The original signed
publication must reach the peer again under its existing grant before revocation.
The per-read observations are in `operator-drain.json` and the successful
restart is recorded in `result.json`.

The [standalone run](../testing/evidence/stream-operator-standard-client-2026-12-03.json)
records the selected npm source, signed publication and native executable
digests. The granted peer received one connection. The alternate peer and
the revoked destination received zero. The node reported zero outstanding
stream owners and zero quarantined connections before deployment cleanup.

The same drain programme measures the installed node before its first guest call, after warm-up, during a pending socket read and after returning peer EOF. The read stays pending across both authenticated provider samples around the OS measurement. On two installations it held two I/O buffers, 32,768 staged bytes, 6,144 bytes of I/O metadata and 16,512 broker-buffer bytes. Those live charges returned to zero after the same call completed. The guest's invocation peak was 14,541,258 bytes. The separately recorded process RSS, proportional set size and private pages include the entire node. Resolving the SpiderMonkey allocator, garbage collector and individual native allocations still requires engine measurements. [Two installed-node measurements and original build identities](../testing/evidence/typescript-signed-parked-socket-memory-2026-12-07.json)
