# TypeScript networking compatibility and prerequisite boundary

Dependency implementation reviewed on 2026-11-09, with #738/#739 open status
rechecked on 2026-11-10; compiler-gate, Socket event and idle-timeout
continuations on 2026-11-10 for issue #745 and integration into
`feat/typescript-runtime-745`, starting at
`83c339673b87afabfa06f3a8e818324f46c1ae6f`. The development comparison used
`b3e296215d764d22e4c683ab32c9926072610db7`. This is a partial integration
boundary, **not production enablement or completion of #745**.

The TCP profile supplies the finite, activation-local Socket API.
The import-capable Promise runtime also supplies guest-local Node events and byte
transforms. Their selection requires no network grant. The socket and MIME
workloads use separate signed guests. The opt-in TLS client below uses the same
TCP authority and verifies the peer inside the guest. Public DNS remains open.
[Byte stream evidence](../testing/evidence/typescript-nodemailer-byte-streams-2026-12-06.json)

## Dependency status

| Prerequisite | Reviewed status | What exists | What this does not authorize |
| --- | --- | --- | --- |
| [#737](https://github.com/KirilsTurkins/latent-service-fabric/issues/737) | Closed for design | ADR-0061 accepted on 2026-10-16; review #1007 and acceptance record #1050. Finite TCP, separately selected host TLS, original authority/budgets and uncertainty/retirement rules are specified. | Production installation, a guest TLS port, public DNS calls, generic Node compatibility or changed resource limits. |
| [#738](https://github.com/KirilsTurkins/latent-service-fabric/issues/738) | Open; implementation and qualification incomplete | `latent:network/streams@0.1.0`, V5 recognition, bounded provider, development-only logical-library reference, real provider/component controls. Merged #1894 fences abandoned writes and preserves known prefixes without replay. | Production kernel/native final-retirement qualification or qualified TLS. `ACCOUNTING_QUALIFIED` in `crates/latent-streams/src/tls.rs` is still false at the reviewed development source. |
| [#739](https://github.com/KirilsTurkins/latent-service-fabric/issues/739) | Open; operator qualification incomplete | Protected configuration, journal/currentness and recovery work. Merged #1825 retains pending operations across credential handoff; merged #1903 sends the exact journaled policy/binding bytes and retains uncertain mutations. | Qualified installed-provider lifecycle, live TLS/credential rotation or complete physical retirement. The #1903 loopback parser probe did not apply a policy to an authenticated node. |

The authoritative contract is [ADR-0061](../../adr/0061-bound-standard-outbound-streams.md),
the [finite outbound profile](../runtime/outbound-stream-profile.md) and its
[owner acceptance](../runtime/outbound-stream-acceptance-2026-10-16.md). The design
chooses a qualified **guest** TLS port for ordinary-library TLS observables.
Replacing `node:tls` with provider `host-tls` would lose STARTTLS, verification
callbacks, pinning and client-identity semantics and is not an approved shortcut.

At the reviewed development source, `StreamProvider::install` still requires
`kernel::require_supported_profile` and the test/development feature gate.
`install_for_qualification` is explicitly a nonproduction logical-library
reference; descriptor/future destruction is not a kernel-final-free certificate.
The TLS accounting reference is test-only. Do not select those references as
production providers, make the qualification constant true, or treat an ABI
import as authority.

## API compatibility matrix

“Mapped” below means implemented source, not unrestricted Node compatibility.
“Historical signed” refers only to the retained finite TCP programme described
later, not to every operation or adversarial case in a row.

| API or behavior | Maintained mapping | Boundary and evidence |
| --- | --- | --- |
| `net` / `node:net`: `Socket`, `connect`, `createConnection` | `net_profile.py` selects the exact activation-import runtime and stream WIT shape; `net_builtin.mjs` supplies `node_net.mjs`; `node_net_bindings.mjs` supplies the private transport. | TCP outbound only. Exact endpoint/port/transport grant is independent. Historical signed direct client exists; no general socket or ambient OS API. |
| `connect({host, port})` and finite positional overloads | Broker `streams.connect` with transport `tcp`; bounded host/port validation. | Hostname resolution is internal to the authorized provider operation. No custom `lookup`, `family`, `localAddress`, descriptor adoption, address racing or implicit reconnect. |
| `write`, callback, return-value backpressure, `drain` | Bounded copied queue; partial `streams.write`; zero progress waits on `streams.ready` before another write. | Callback reports local transfer outcome, not peer commit. Known prefix and uncertain effects are retained; no hidden replay. Partial-write and callback behavior have host controls; signed TCP echo is narrower. |
| `data`, `pause`, `resume`, EOF/`end` | `streams.read`, owned chunk, `chunk-bytes`, original borrow acknowledgement, chunk disposal, copied Buffer. | EOF is an absent chunk, never an empty/failed transfer. Paused graceful end retains at most one received window until the consumer resumes; accepted close still waits for actual EOF and close. If unread data is never consumed or destroyed, the activation can reach its original deadline. Each socket iterator processes its requests in order. Iterator calls and pending async disposals share a limit of 16 per activation. The socket supports the byte-stream `pipe` and `unpipe` operations described below. Full `Readable` inheritance and object mode remain outside this profile. |
| `setEncoding`, `readableEncoding`, text events and async iteration | A socket decodes the bytes received on its granted TCP connection. It carries an unfinished character or base64 group across reads and flushes once at EOF. | Stock Node comparisons cover UTF-8, UTF-16LE, Latin-1, ASCII, hex, base64 and base64url. Both UTF-8 consumption paths ran in a signed component. |
| Readiness | Internal writable wake hint through `streams.ready`; finite `connect`/`ready` Socket events. | The public `ready` event follows connect; it is not a reusable native poll handle. Readiness does not promise bytes, successful transfer or retirement. No libuv, OS descriptor or cross-activation polling API. |
| `end`, send half-close, `finish` | TCP send shutdown after queued writes. Accepted terminal intent can join actual peer EOF/borrow release/close before root completion. | End initiation is not consuming close. Receive-only shutdown, host-TLS send half-close, listeners and servers are not silently emulated. |
| `destroy`, errors, `close` | Cancel pending originals, join their acknowledgements and callback tails, consume connection close. | Logical `destroyed`/`closed` flags are not physical-retirement evidence. Failed close or acknowledgement cannot certify an empty registry. Open sockets without accepted terminal intent fail root completion. |
| `on`, `once`, `off`, `removeListener`, `removeAllListeners`, `emit` | Finite event facade; one-shot registrations are consumed by identity before invocation. | Duplicate functions remain distinct registrations. Nested emission cannot replay a consumed one-shot row; removals do not cancel an in-progress snapshot or erase a replacement registration. Current host controls compare the ordinary Node Socket facade; not full `EventEmitter` or signed execution qualification. |
| `setTimeout` / `timeout` | Application idle notification before/during connect and on a connected socket, using the selected activation timer runtime. Zero disables the timer and removes only the supplied matching callback. | A stale/replaced timer cannot notify or clear the current timer. Notification does not itself destroy the socket, extend an original provider/activation deadline, or refund an owner. Finite integer milliseconds only; actual native clock and signed deadline-race qualification remain separate. |
| `dns`, `node:dns`, `dns/promises`, `node:dns/promises` | Explicit compiler refusal. | WIT has no public lookup/resolve/reverse/resolver operation or standalone DNS authority. A dummy connect must not be used to implement DNS. |
| `tls` / `node:tls`, `TLSSocket`, `tls.connect`, STARTTLS | The opt-in TLS project links the verified guest Mbed TLS client. It accepts a direct TCP destination or an already connected Socket. | The captured public CA and server name must verify. The signed client exchanged TLS 1.3 and TLS 1.2 application data with the peer and rejected a different name. |
| `stream` / `node:stream` | Named ESM imports of `Transform` and `PassThrough` select the reviewed byte-stream runtime. `events` / `node:events` selects `EventEmitter` and `once`. | Stream subpaths, legacy `_stream_*` specifiers and additional exports remain outside this profile. |
| `createServer`, listening, Unix/OS handles, arbitrary socket options | Outside the finite runtime declaration; runtime methods that exist for refusal throw. Other missing named exports fail the normal compiler. | No successful no-op, ambient Node fallback or automatic gateway. Full POSIX/Node emulation is not the approved goal. |

The selected profile remains two socket states, three pending operations per
socket, 64 KiB/16 queued write records and 16 KiB transfer windows. These are
model limits, not proof that engine, captured objects, TLS/native or kernel bytes
are fully bounded. This change modifies no native admission policy, limit, provider,
AbortSignal implementation, cleanup owner or capability declaration. The idle
clock is now admitted before a connect reserves its socket, rather than being
silently deferred until connection success.

### Flushing a socket before destruction

Call `socket.destroySoon()` to finish writing, wait for the queued writes and then destroy the connection. It returns `undefined`. A pending connection or corked write keeps its original order, and the peer receives the queued bytes before EOF. On a socket whose writable side has already finished, destruction starts immediately.

A new socket can finish an empty writable side before its first connection. Its callbacks and `finish` event run asynchronously. A new socket passed to `destroySoon()` closes without opening a connection.

### Retaining a socket between iterators

Use `socket.iterator({destroyOnReturn: false})` to leave the connection open
when a loop exits early. A second iterator on that socket can read the remaining
bytes. The default iterator destroys the connection on early return. Calling
`socket[Symbol.asyncDispose]()` initiates destruction and returns a promise.
The socket reports its original error to subsequent disposal callers.

Stock Node v24.22.3 and the signed component each received one byte, left the
first loop, acknowledged it on the same connection and consumed the peer's
second byte with a new iterator. A separate peer sent one byte and waited for
EOF. Explicit disposal closed that connection, and a second disposal rejected
with the same `ABORT_ERR` seen by the socket error listener. Each invocation
used one outbound request and ended with zero measured stream owners and
live Stores. [Signed and stock results](../testing/evidence/typescript-socket-iterator-lifetimes-2026-12-07.json)

### Receiving text

Call `socket.setEncoding('utf8')` before consuming a text protocol. Both
`socket.on('data', handler)` and `for await (const chunk of socket)` then
deliver strings. Changing the encoding on a paused socket also converts its
buffered bytes. In text mode, `readableLength` counts UTF-16 code units and
`bytesRead` counts the original bytes. For example, a four-byte UTF-8 emoji
contributes two code units. An incomplete UTF-8 sequence at EOF delivers the
replacement character before the `end` event.

Two signed TCP exchanges exercised the event and iterator paths through a
multibyte character split across reads. Each peer observed the acknowledgement
and each activation released its stream owners.
[Signed outcomes and stock Node comparisons](../testing/evidence/typescript-socket-text-reads-2026-12-06.json)

### Error translation is deliberately coarse

The source maps provider `connect-failed` to `ERR_LSF_CONNECT_FAILED`,
`dns-failed` to `ERR_LSF_DNS_FAILED`, `tls-failed` to `ERR_LSF_TLS_FAILED`,
`timeout` to `ETIMEDOUT`, `cancelled` to `ABORT_ERR`, denied/revoked to `EACCES`,
and exhaustion to `ERR_LSF_RESOURCE_EXHAUSTED`. The original cause and provider
code survive. The WIT does not distinguish every OS error: do not fabricate
`ECONNREFUSED`, `ENOTFOUND`, a certificate error or remote rollback from a coarse
tag. Libraries depending on those exact distinctions require qualification or
an explicitly reviewed contract extension, not optimistic aliases.

## Selection, source binding and diagnostics

The normal compiler selects the module from the runtime profile and the exact
`latent:network/streams@0.1.0` graph, never from an npm package name. Both bare
`net` and `node:net` resolve to the same compiler-owned module. The rule applies
inside captured direct and transitive ESM/CommonJS dependencies. An application
cannot choose `standardNet*` fields or import
`lsf:typescript-node-net-transport`; only the maintained module identity can
reach that private binding.

`net_profile.identities` binds the backend, transport, bindings, resolver,
declaration and WIT bytes. The selected-module receipt carries those identities;
a changed resolver cannot reuse an earlier receipt. A tree-shaken unused module
does not produce a selected-network receipt. Merely parsing a declaration or
installing a library adds no grant and does not make an unavailable provider
available.

The diagnostic boundary is a closed list of **standard module specifiers**, not
an allow/deny list of package identities. The resolver handles supported byte transforms and refuses DNS, TLS and the remaining
stream-module families before captured npm or browser-shim resolution. It reads a
fixed module list independent of the build host's Node builtin inventory. Bare and `node:` aliases emit the
same canonical diagnostic, for example:

```text
standard-node-network-module-unavailable:node:dns/promises
standard-node-network-module-unavailable:node:tls
standard-node-network-module-unavailable:node:stream/web
```

Each diagnostic includes the missing semantic boundary and points here. Type
checking can reject a missing declaration earlier; these resolver diagnostics
also cover reachable imports inside captured JavaScript dependencies. Type-only
or erased unused imports are not evidence of installed runtime support.

`standard-node-net-requires-exact-stream-runtime-and-declaration` is preserved
for an unselected TCP profile, now with guidance to use the maintained runtime
and exact WIT through the normal compiler. That guidance is not a grant or a
recommendation to enable an unqualified provider. A distinct package such as
`dns-packet` or `readable-stream`, and a relative `./dns` import, is left to the
normal captured-module rules; its name does not select or authorize networking.

An application that requires an unavailable API must use a genuinely supported
library/profile or wait for the owning implementation and qualification. Do not
replace TLS with cleartext, disable verification, supply a fake DNS response,
return successful empty streams, add a browser/Node fallback, or require a
hand-written LSF transport as a substitute for the standard-module work.

## Execution evidence and required remaining cases

The retained [ordinary TCP guide](typescript-node-net.md) and
[published-client receipt](../testing/typescript-node-net-client-evidence.json)
record run `40157957656` at source
`d94290f662172df734029874d0c1d8188f56b7d7`: one normal signed Component Model
build and eight actual cases using the approved nonproduction reference
provider. Six finite socket cases were followed by granted/denied executions of
unchanged published `is-port-reachable@4.0.0`, with the normal `net` import, all
five published files and the original npm archive retained. The granted case
contacted its peer once; denied contact was zero. A later same-backend activation
is part of the finite programme. These are not Nodemailer, TLS, full DNS, general
stream or published-transitive-library qualification.

The historical reference used its already approved Task32/Queued32/Native128
profile. It is neither a new budget request nor evidence that lower budgets or
all physical costs are sufficient. Zero post-root logical counters do not prove
kernel final-free. Those original receipts and failures remain unchanged.

| Required case | Available evidence / gap |
| --- | --- |
| Denied endpoint, ordinary connect, EOF, close, fresh activation | Historical signed finite TCP cases; current source needs fresh signed execution. |
| Real connection refusal and DNS failure | New host controls inject the corresponding closed WIT tags and verify one attempt, original cause, error-before-close and no retry. Actual signed provider/DNS failures remain pending; a denied endpoint is not connection refusal. |
| TLS verification/handshake failure and successful TLS | Translation of an injected `tls-failed` tag is covered. No TLS port, handshake or signed TLS result is claimed; prerequisite remains blocked. |
| Partial read/write, no-progress readiness, backpressure | Existing source/transport controls pass. Historical signed echo/held-read evidence does not cover every adversarial short-transfer schedule. |
| Cancellation, callback exceptions, distinct cancel/borrow acknowledgements | Existing captured-initializer/host controls and narrower historical signed destroy case. They do not certify final native/kernel retirement. |
| Idle timeout, late callback and repeated activations | Controls cover pre-connect/pending-connect notification, identity-fenced replacement, zero-disable/callback removal, snapshot refusal, timer-admission refusal before socket reservation, reentrant rearm and callback faults. A pending-connect model retains distinct cancel/result/borrow acknowledgements across two fresh instances. Actual signed timeout/deadline races remain pending. |
| Direct/transitive selection and fallback refusal | Resolver/source-binding controls pass; a separate actual pinned-bundler control exercises transitive CommonJS through ESM and fake npm/browser fallbacks. The compiler gate now also checks caught CommonJS imports, side-effect imports, transitive profile disablement and relative filename lookalikes. It is selected by a separate compiler-only workflow; its new hosted result remains pending; local supplementary discovery still skips the two pre-existing frontend cases. |
| Unchanged published library | The historical direct `is-port-reachable` programme is real. No new published-library or signed transitive execution was performed in this change. |

The initial diagnostic slice used Node 22.16.0 for host-only controls, not the
pinned 24.19.0 qualification toolchain: five boundary cases plus the unchanged
30-case socket suite ran with 33 passes and two existing frontend skips. The
2026-11-10 continuation adds two preflight/result-gate controls: 37 tests ran
with 35 passes and those same two skips. No compiler or signed pass is inferred.
Those first two compiler-only slices left supported `node:net` emission
unchanged. The subsequent Socket event repair below changes the emitted backend;
both backend and resolver identities now require a fresh normal receipt.

### Socket one-shot event repair (2026-11-10)

The parent `99d122fbce0b2dc55519686923558f54c9db7247` consumed a one-shot
listener through public `removeListener(name, function)`. That operation removes
the **last** matching registration, so it could erase a persistent duplicate and
leave the one-shot registration live. Its emission snapshot could also invoke a
one-shot row already consumed by a nested emission. Removing all listeners and
re-registering the same function during emission exposed a third manifestation:
the old snapshot removed the replacement. Callback exceptions did not repair the
incorrect registry state.

The repair consumes the exact original registration before invoking its callback
and skips a row already consumed by nested emission. It reuses the existing
`once` field (persistent/pending/consumed); it adds no listener field, queue,
transport owner or limit. Public `removeListener`/`off` still removes the last
matching registration. Existing in-flight snapshots, callback receiver and
arguments, original thrown values and the transport tail `finally` are preserved.
This follows the [Node event contract](https://nodejs.org/api/events.html#emitteronceeventname-listener),
not a broader claim of `EventEmitter` support.

All four new regression tests failed with the exact original backend and passed
with the repair. The direct comparisons use real Node 22.16.0 `Socket` objects
without connecting them: duplicate registration orders, nested emissions,
removal/replacement during a snapshot, public removal order, and original thrown
values including `undefined`, `null`, false and zero. A separate control uses the
actual LSF facade and transport with the existing provider/ACK doubles: a caught
synchronous callback fault leaves the connected model usable and its existing
close path completes in two fresh instances. That control is not a native socket,
physical-retirement or cross-tenant signed observation.

The combined boundary and unchanged socket suites ran 41 tests: 39 passed and the
two existing pinned-frontend controls skipped. The four new controls are selected
automatically by the existing no-skip compiler gate; no workflow, fixture
inventory or exact test-count assertion changed. The pinned Node 24.19.0 gate
and fresh signed TCP execution remain pending. Historical signed receipts do not
qualify the changed backend.

### Socket idle-timeout repair (2026-11-10)

Parent `7e3817f69610b670e7228138b16cc890aaeaf6ad` only armed an idle timer
on a connected socket. A library setting its ordinary timeout before a connect
could therefore wait indefinitely for the connection from the facade's point of
view (the independent provider/root deadline still applied). Disabling a timer
with `setTimeout(0, callback)` added that callback instead of removing its newest
matching registration. A callback already selected from a replaced timer could
also notify and clear the slot holding a newer timer, preventing later cleanup
from clearing the actual current timer. Calls on destroyed sockets retained new
callback state.

The facade now arms the existing bounded timer before/during connect as well as
after it. Connect refreshes the timer before publishing its supplied listener or
reserving a socket; a refused refresh therefore cannot dispatch a connection or
strand a reserved socket without a connect result. A failed timer admission
publishes no supplied timeout callback. The configured interval remains a
configuration value, not proof that admission succeeded; retrying is explicit.
Zero disables the timer and removes only the supplied matching callback. A call
on a destroyed socket changes neither timer nor listeners. Nonzero snapshot-time
arming is explicitly refused, including before any connection is attempted.
The supported argument subset remains integer milliseconds from zero through
`2147483647`; this is not all Node timer coercion behavior.

Each callback captures its actual returned timer identifier and runs only while
that identifier is still current. The selected native activation timer owner
uses monotonically increasing, non-reused IDs and fails on ID exhaustion;
`native_timers.h` and its policy are unchanged. Clear/replacement invalidates the
facade slot before calling the original clear operation. A stale callback cannot
steal a replacement, and a callback may install a new timer without the old
callback subsequently erasing it. No timer owner, budget, clock, cancellation
acknowledgement or physical-retirement rule is replaced by this identity check.

Timeout remains a **notification**, not implicit destroy, reconnect, operation
rollback, success, deadline extension or retirement. The existing transport
owns callback tails: an escaping callback fault, including a falsey value,
poisons that original socket rather than certifying a clean root return. The
pending-connect control observes timeout without cancellation, then explicitly
destroys and requires distinct cancel, logical-result and borrow acknowledgements
before consuming close. Two fresh modeled instances execute that sequence.

Eight focused controls pass on the repair. Against the exact published parent
backend (Git blob `98080307950dd5cd0c9c298f4b319bba86dccd87`), seven fail and the
original callback-fault custody control passes. All earlier event controls and
the unchanged socket suite remain selected: **49 tests ran, 47 passed and the two
existing pinned-frontend tests skipped**. No exact-count gate was changed.
Node 22.16.0 supplies a real unconnected-Socket timer and callback-removal
reference; the selected Node 24.19.0
[`setStreamTimeout` source](https://github.com/nodejs/node/blob/v24.19.0/lib/internal/stream_base_commons.js)
was also reviewed. That source comparison is not execution of Node 24.19.0.
The LSF facade/transport execute unchanged provider/ACK and deterministic-clock
doubles; they are not signed execution, actual LSF native clock, DNS/contact,
root-deadline or physical-retirement evidence. Fresh pinned compiler and signed
TCP results are still required for this changed backend.

### Fail-closed compiler gate

Run the gate with the normal installed pinned frontend:

```sh
python3 -B -m tools.tests.test_typescript_network_boundary \
  --frontend /absolute/path/to/normal-installed-tools
```

This checks the pinned Node version, unchanged tool manifest/lock and installed
esbuild/Acorn/TypeScript versions before running the actual bundler controls.
It then runs every current boundary and original socket test with the selected
frontend and Acorn. Missing tools, zero tests, skips, expected failures and
ordinary failures all refuse. There is no exact-test-count inventory to update
when a test is added. Ordinary unittest discovery remains supplementary:

```sh
python3 -B -m unittest -v tools.tests.test_typescript_network_boundary \
  tools.tests.test_typescript_node_net
```

The `TypeScript networking compiler boundary` workflow invokes the gate with
the normal pinned tools and Python requirements. It is independent of the native
engine/Fetch jobs, so their failures cannot skip these compiler controls. The
new compiler-only job has a 15-minute limit and a five-minute gate limit; it
installs the normal frontend but builds no engine or native provider. Existing
TypeScript workflows and their source/provider/origin gates are unchanged.
Separate `typescript-network-boundary-<source>` artifacts retain `controls.log`
and `result.json` even if a later job fails. A failed gate can leave an empty
result file: artifact presence alone is never a pass. Only a successful step
and a complete `latent.typescript.network-boundary.v1` result establish this
compiler/model observation. The result records unchanged before/after source
hashes, observed compiler cases and actual test totals; `signedExecution` and
`providerQualification` are explicitly false. It is not a signing attestation,
physical-retirement receipt or qualified provider installation.

The first hosted integration at `a11228373ecd403e30f71ac1a1cb9ede2e2bc57e`
executed synthetic merge `1df7c56c2500f30a3c75f1ba7f4dff388e3dec6c` in
[CI run 42699479553](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/42699479553).
Retained artifact `13724619433` (ZIP SHA-256
`154773c1189ece9b0f4144749437a864b8985d1d2d401678db13802a95294c29`)
records the five initial boundary cases without failure; it did not invoke the
explicit compiler control. Its four failures are in AOT input agreement,
composition source binding and embedded/Java shared-runner preservation tests.
The Rust lane and the separate signed Fetch lane also failed; those results
are not green CI and do not supply signed TCP evidence. This continuation does
not modify their runtime, budget or AbortSignal owners.

The existing signed owner is `tools/qualify_typescript_borrow_signed.py
--programme node-net`. Its authenticated source, provider and native-product
prerequisites and fixed workflow-origin checks must be satisfied; running an old
binary or relabelling an old receipt is not a new result. A generic successful
Fetch run also does not qualify the socket or TLS mapping.

On 2026-11-10 the signed owner's required producer run `40077087832` listed
zero artifacts. `borrow_signed_inputs.py` still authenticates producer artifact
`12553639081`, source `6d834e502beea33fbae9347fbaf23ff8c37223b3` and its exact
size/digest. A fresh signed TCP run therefore requires a retained matching
producer or a separately reviewed source-authenticated replacement chain, plus
the owner workflow's origin and native/provider inputs. Substituting the recent
Fetch engine, widening the allowed workflow origins or attributing the old
client receipt to this branch would not satisfy that gate. Those checks are
unchanged here; no fresh signed TCP execution is claimed.

The complete acquisition chain was traced on 2026-11-10; restoring just the
engine ZIP would not unblock execution:

| Required input / origin | Existing binding | Observed blocker |
| --- | --- | --- |
| OWN compiler/engine prerequisites | `borrow_signed_inputs.py`: run `40077087832`, artifact `12553639081`, source `6d834e502beea33fbae9347fbaf23ff8c37223b3` | Producer lists zero artifacts. Exact executed native/source controls and receipt are required; a successful Fetch build is not equivalent. |
| Native CLI/tool products | `java_phase_native_products.py`: run `39420914927`, artifact `12265176239`, source `77bf0e3f3b68e17342b6146abd6f2de34a3efa00` | This producer also lists zero artifacts. Its authenticated five products are mandatory to build/admit the ordinary client. |
| Retained library used to rebuild OWN prerequisites | `owned_result_library.py` consumes `typescript_borrow_retry_inputs.py`: run `40042939576`, artifact `12541695434`, source `e2dfcf6d1b48b650fee585e83cd15720bf7f745c` | This producer lists zero artifacts as well. Re-running the old OWN job alone cannot restore its missing library input. The old failed producer's successful library products were never a full qualification pass. |
| Signed TCP workflow origin | `borrow_signed_controls.py` requires push/attempt 1 on `feat/typescript-accepted-close-20261025` through `typescript-borrow-signed.yml` | The Agent 4 integration branch is not an accepted origin. This fixed gate is unchanged; no environment spoofing or broadened allow-list is used. |

These immutable checks cannot be satisfied by editing an artifact identifier,
copying recent Fetch products, or marking an unavailable job as passed. A
replacement needs a reviewed current-source producer chain, normal compiler and
engine validation, actual prerequisite controls, authenticated native products,
and a narrowly owned signed-run origin. It must retain the original provider,
authority and resource gates and record new identities rather than rewriting the
historical receipts. No replacement producer or new signed run is claimed here.

## Scope of the signed TypeScript profile

[The runtime port](https://github.com/KirilsTurkins/latent-service-fabric/issues/745)
closed with [signed engine accounting](../testing/evidence/typescript-engine-heap-2026-12-08.json),
[queue and timer drain](../testing/evidence/typescript-signed-handoff-and-dense-drain-2026-12-07.json)
and [direct and upgraded TLS](../testing/evidence/typescript-verified-tls-2026-12-07.json).
The [six-language socket report](../testing/sdk-network-qualification.md)
records the installed TypeScript client separately.

## Sending a message with the published SMTP client

The [Nodemailer example](../../tools/fixtures/typescript-standard-tls/mail.ts)
uses `createTransport` and `sendMail` from Nodemailer 10.6.3. It delivers a
single text message to a controlled loopback peer. Give the capsule one
outbound request and grant the exact numeric TCP destination. Authorize
both `bytes` for message identifiers and `u64-value` for the library's
`Math.random()` address selection on the random provider. Set the public
EHLO name explicitly and disable file and URL access. The example uses
plaintext SMTP with no credentials. Keep it on the test network.

For a disposable development test that needs both forms of entropy, select
`{"random":{"maximumOperations":16,"maximumOutputBytes":4096,"allowU64Value":true}}`
in the fixture file. A scenario still has to request the random grant. This
setting alone provides no networking or clock access.

The signed mail project requests 10 billion units of fuel and the test node
accepts components up to 32 MiB. The smaller TLS client keeps its 4 billion
unit ceiling. The two components have independent digests. The TLS tests
exercise direct TLS, STARTTLS and rejection of a wrong server name. The
SMTP test checks the envelope, subject, body and final server reply.

In the TLS client profile, captured ESM dependencies can import certain
optional backends without using them. Accessing an unavailable HTTP, HTTPS,
DNS, OS or filesystem backend, or calling the unavailable child process
`spawn`, raises `ERR_LSF_UNSUPPORTED_OPERATION`. This does not grant application
code direct access to those modules. Provider-side resolution also grants
no public DNS lookup API. Production host installation and operator
conformance remain tracked in #738, #739 and #740.

## Author a verified TLS client

Create the ordinary TCP project with one public DER issuer. The compiler
captures the issuer in the project and builds its Mbed TLS client from pinned
source. The toolkit packager selects the optional offline tools with
`--typescript-guest-tls-source`. The standalone build accepts the unpacked
compiler directory through `--guest-tls-tools`.

```sh
python3 tools/typescript_capsule.py new ./mail-client --template tcp-client --tls-ca ./issuer.der
```

Use `connect({host, port, servername})` from `node:tls` for a direct
connection. For STARTTLS, read the protocol's acceptance response on a
`node:net` Socket, pause the cleartext reader, and call
`connect({socket, servername})`. Send application bytes after `secureConnect`.
Use `error` and `close` to handle handshake or transfer failures. The
connection supports TLS 1.2 and 1.3 with AES-GCM. The API requires certificate
verification and a public trust anchor. Client certificates, custom verification
callbacks, and arbitrary OpenSSL configuration are outside this client profile.

The deployment needs the exact TCP endpoint grant and the public wall-clock and
random capabilities. The provider resolves the authorized hostname. Certificate
validation uses the requested server name. The TLS engine has a 4 MiB maximum
linear memory and exchanges records through 16 KiB windows. The opt-in project
requests four billion fuel. In the signed workload, direct TLS used 1.96
billion fuel and STARTTLS used 2.63 billion. Each invocation used one outbound
request. The stock and signed workload also rejected another certificate name.
[Signed results and measurements](../testing/evidence/typescript-verified-tls-2026-12-07.json) ·
[Qualification](../../tools/qualify_typescript_guest_tls.py) ·
[Application source](../../tools/fixtures/typescript-standard-tls/exchange.ts)

## Published Node byte transforms

The standard compiler links the original readable-stream 4.7.0 and events 3.3.0
sources from its locked frontend. The package records all selected source hashes
and third-party notices. The stream implementation shares the guest Buffer and
schedules internal callbacks through the activation microtask queue.

Each byte stream admits up to 65,536 buffered bytes and 64 queue records per
direction. A capacity refusal leaves earlier callbacks intact. The internal timer-free
scheduler accepts 256 pending callbacks and dispatches up to 64 per microtask.
Scheduling stream work during snapshot creation raises an error. Application
code uses ordinary imports and the captured library keeps its original source.

Nodemailer 10.6.3 used its published Base64 and quoted-printable encoders with
empty, contiguous and fragmented input. Stock Node and the signed guest agreed
on the bytes and callback order. The suite also exercised nested event delivery,
PassThrough, three capacity refusals and a fresh invocation. The signed node
installed only clocks and the activation scheduler and recorded zero outbound
requests for every call. The full SMTP factory passed four stock STARTTLS cases.
The signed mail example above covers a separate plaintext transport.
[Stock and signed results](../testing/evidence/typescript-nodemailer-byte-streams-2026-12-06.json)

In the activation profile, import `finished` and `pipeline` from
`node:stream/promises` or `stream/promises`. Captured CommonJS modules can
require either spelling. These modules share the `promises` object exported by
`node:stream`. Pipelines accept an array or a sequence of maintained byte
streams and the optional `signal` and `end` settings. Passing `end: false`
leaves the destination writable after the source ends. Callback and promise
registrations share 64 lifecycle records per activation. A pipeline charges
one record per stage, and `finished` charges one per observation.

The published Nodemailer SMTP DATA transform produced identical line endings
and dot stuffing under both call forms on stock Node and the signed guest.
Aborting before or during a pipeline rejected both observations and closed
both streams. A failure from its source closed all three stages. The 25 cases
ran on three freshly installed nodes with a zero outbound-request budget.
[Promise pipeline results](../testing/evidence/typescript-nodemailer-promise-streams-2026-12-06.json)

## Object formatting in mail dependencies

The activation runtime supplies Node's `util.format`, `util.formatWithOptions` and
`util.inspect` through the `node:util` and `util` module names. A pinned
node-inspect-extracted 3.3.6 implementation formats cycles, Map entries, typed
arrays, numeric substitutions and custom inspectors. These operations execute
inside the guest. Inspecting private Promise state or native iterator state
raises a TypeError. The package carries the implementation identity and its MIT
notice in `typescript-util-selection.json`.

The [signed formatting results](../testing/evidence/typescript-node-inspection-2026-12-08.json)
compare the values with stock Node and include a fresh MIME transfer.

## Optional Node modules in installed dependencies

The activation profiles support the global `setImmediate(callback, ...args)`
and `clearImmediate(handle)` functions used by SMTP clients. Each accepted
callback holds one ordinary invocation timer. A ready timer dispatches the
oldest remaining immediate, then the engine drains microtasks. The callback
receives the original handle as `this`. Cancelling a handle twice is harmless.
The profile accepts up to 16 arguments and 64 outstanding immediates, subject
to the smaller remaining activation limits. The synchronous profile and
snapshot initialization cannot schedule callbacks.

The handle supports `hasRef()` and `ref()`. Background execution through
`unref()` is unavailable. The guest makes no ordering promise against network
polls or ordinary timeouts. The mail workload uses these turns to normalize a
domain, cancel an earlier callback and schedule a nested callback.

The activation profile with clocks and imports also recognizes
`node:timers/promises` and `timers/promises`. Its `setTimeout`,
`setImmediate`, `setInterval`, `scheduler.wait` and `scheduler.yield` use the
same activation. An aborted wait rejects with `AbortError`, code `ABORT_ERR`
and the original reason in `cause`. An interval starts on the first read.
It allows one pending read and holds at most 64 elapsed ticks. Falling
further behind closes it with a range error. Leaving a `for await` loop
stops its timer. Use finite numeric delays and keep the default `ref`.

Import `timers` or `node:timers` for callback-style `Timeout` handles.
The installed globals keep their numeric handles. Use the matching module
functions with the returned object to clear a timeout or interval. The
callback receives that object as `this` and up to 16 arguments. Calling
`refresh()` restarts the delay, even after a timeout fires, until the
handle is explicitly cleared or closed. A rejected restart leaves the
timer stopped. The module shares its immediate callbacks and promise API
with the profiles above. It supports referenced work only. Numeric coercion
of these handles and unreferenced background timers are outside this subset.

Some mail libraries export both local text processing and optional network or file operations from the same ES module. The compiler tracks bound imports in the captured dependency tree. If esbuild retains references attached to an unused function, the host compiler invokes Rollup 4.70.0 on the already resolved module graph. The SDK keeps the original module initializers and composes the TypeScript source map.

An unavailable service normally fails the build if its import remains reachable.
The explicit TLS client profile allows captured ES modules to bind a small set of
disabled alternatives. Reading a property on an unavailable default import of
`node:dns`, `node:fs`, `node:os`, `node:http` or `node:https`, or calling
`spawn` from `node:child_process`, throws `ERR_LSF_UNSUPPORTED_OPERATION`.
The bundle records those bindings in `deniedNodeBuiltinImports`. A selected
packaged filesystem takes precedence. Direct application imports, side-effect-only
imports and CommonJS calls to unavailable modules still fail at build time.
The socket omits `setNoDelay` and `setKeepAlive` so clients can detect the absence
of these optional TCP controls.

The SMTP fixture uses Nodemailer's public `createTransport` and `sendMail` with
an explicit sender name and numeric loopback destination. It sends a fixed message
without authentication and with file and URL access disabled. The peer checks the
envelope and content before acknowledging delivery. This is a plain TCP test.
Direct TLS and STARTTLS run separately on the same component.

The signed offline workload executes Nodemailer's original Unicode and ASCII domain conversion with an outbound budget of zero. A second capsule uses the same published function in direct TLS and STARTTLS exchanges. [Signed domain and socket results](../testing/evidence/typescript-nodemailer-domains-2026-12-08.json)
