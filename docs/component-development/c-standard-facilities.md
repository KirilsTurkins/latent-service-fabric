# C standard clock and entropy profile

The opt-in `c-standard-clock-entropy-v1` compiler profile ports the pinned Zig
0.16.0 WASI libc clock and entropy calls onto existing typed LSF providers. It
does not install an ambient WASI host. The compiler selects the maintained port
automatically beneath ordinary application and dependency calls.

**Qualification: signed-node qualification for this finite profile.** The
[recorded corrected programme](../testing/evidence/c-standard-facilities-passed-2026-10-16.json)
passed all 38 expected invocation outcomes on the captured ordinary native tuple.
Source, compiler, component and retirement identities remain bound to that
receipt. This profile does not
complete [resource and runtime facilities #681](https://github.com/KirilsTurkins/latent-service-fabric/issues/681)
or [C runtime #744](https://github.com/KirilsTurkins/latent-service-fabric/issues/744).

The maintained contributor qualification captures a new outside-checkout
library using ordinary libc calls, removes its original sources, builds all
five existing C authoring controls and signs them on an explicitly selected
ordinary native tuple. It adds sequential missing-grant observations and eight
finite clock/entropy error and budget probes to the existing node suite. Run
as an unprivileged user on the supported Linux compiler host with the pinned
tools and bubblewrap containment:

```bash
python3 tools/qualify_c_standard_facilities.py \
  --native-directory "$NATIVE" --native-tuple "$NATIVE/native-tuple.json" \
  --zig "$C_TOOLS/zig/zig" --wit-bindgen "$C_TOOLS/wit-bindgen" \
  --wasm-tools "$C_TOOLS/wasm-tools" --output /tmp/c-standard-qualification
```

This explicit disposable test setup grants random byte input/output ceilings
of 128 and 65,536 bytes to exercise the provider's existing activation limit;
it does not change application budgets or install application grants. All
original authoring cases and failed attempts remain part of the result.
The same qualifier accepts `--build-native` instead of the two native input
arguments. The separate C standard-facilities CI job uses that mode to capture
default-feature native products from its own tested commit; it retains public
node observations without copying private node configuration or signing keys.

Set `runtimeProfile` in the captured `capsule-project.json` to
`c-standard-clock-entropy-v1`. If the application has a dependency lock whose
selection declares a runtime profile, select the same profile and resolve and
review that lock again. Existing projects default to `closed-synchronous-v1`.
The profile change changes source and runtime selection identities; it does
not install providers or grant authority.

| Ordinary API | Port and finite semantics |
| --- | --- |
| `clock_gettime(CLOCK_MONOTONIC, ...)` | Full-width `latent:clock/monotonic@0.1.0` nanoseconds; no truncation through milliseconds. |
| `clock_gettime(CLOCK_REALTIME, ...)` | `latent:clock/wall@0.1.0` Unix milliseconds, checked multiplication to nanoseconds; effective resolution remains one millisecond. |
| `clock_getres(CLOCK_REALTIME, ...)` | One millisecond, reflecting the selected wall contract. |
| Other raw WASI clock IDs; monotonic `clock_getres` | `ENOTSUP`; the provider contract does not declare monotonic resolution or CPU clocks. |
| POSIX `CLOCK_PROCESS_CPUTIME_ID` | The pinned libc does not declare this constant; an ordinary source use fails compilation. The actual retained failure is separate from the raw WASI runtime-denial probe. |
| `getentropy(buffer, length)` | The pinned libc enforces its 256-byte limit; accepted requests use genuine `latent:random/random@0.1.0` bytes. |
| Lower-level WASI `random_get` | At most 4096 bytes per call. Zero length requires no host call. Invalid memory is rejected before dispatch. |
| Entropy errors | Invalid length maps to `EINVAL`, provider budget exhaustion to `EAGAIN`, and unavailable/invalid provider output to `EIO`; no fabricated bytes. |

The compiler adds `_POSIX_C_SOURCE=200809L` and `_DEFAULT_SOURCE` only when the
captured dependency defines do not already select those feature macros.
It derives a fresh WIT world with monotonic, wall and random imports from the
captured original; generated application bindings, derived contracts, package
inputs and runtime selection bind that transformation. The SDK binding check
and original-source recheck remain separate. Neither original WIT nor the
vendored SDK is edited during compilation.

The [first hosted qualification failure](../testing/evidence/c-standard-facilities-failed-2026-10-16.json)
records the unavailable POSIX CPU-clock declaration. The replacement runtime
probe calls the pinned raw WASI clock API with CPU-clock ID 2, requires
`ENOTSUP`, and verifies that its output remains unchanged. This does not add a
POSIX CPU clock or turn the original compiler rejection into a pass.

The later native attempt compiled all five C applications and reached signed
node execution. Its ungranted clock activations were rejected before guest
execution. The random-grant probe incorrectly expected a guest declared error;
the corrected probe requires the original rejected admission receipt for every
ungranted capability, with known outcome and zero guest fuel and memory. Failed
denial observations are retained before assertions. The [corrected native programme](../testing/evidence/c-standard-facilities-passed-2026-10-16.json)
passed all 38 invocations: three rejected grant admissions, eight facility
checks, and the 27 existing tutorial and recovery cases. The five ordinary
default native products, compiler inputs and actual components are digest
bound. The source library was removed before compilation. Provider idle checks,
clean node shutdown, compiler retirement and all three held peer connections
were confirmed within the original limits. This is an isolated signed fixture;
it does not claim authenticated publisher access or a production release.

The initial profile supports one selected lower-kebab-case world declaration
in a root WIT file. Explicit profile imports in that file, duplicate world
declarations and ambiguous selection are rejected. The real WIT parser and
final component inspection remain authoritative. Missing provider or grant
follows the existing host failure path; a clock call is not replaced with zero
or a requested duration.

Logging, stdio buffering and flush, filesystem and process environment,
CPU-time emulation, pthreads, sockets, concurrent callbacks and persistent
workers are outside this profile. No larger execution budget is implied.
See the [C authoring guide](c-authoring.md) and
[library compatibility and runtime selection](library-compatibility.md).

The separate [standard stdio logging profile](c-standard-logging.md) selects
only the bounded log contract; it does not implicitly select these clocks or
entropy providers.

## Combined ordinary libc facilities

The explicit `c-standard-facilities-v1` profile selects the union of the clock,
entropy and [standard stdio](c-standard-logging.md) ports. An ordinary captured
library can use `clock_gettime`, `getentropy`, `printf` and `fprintf(stderr, ...)`
in the same component, including during its activation-local initializer.
The compiler selects both existing bridge sources and the existing closed stdio
adapter; it derives exactly the monotonic, wall, random and log imports. The
individual profiles and default closed profile keep their existing selections.

Select this profile in both `capsule-project.json` and the application dependency
selection, then resolve and review changed dependency inputs. Each of the four
typed capabilities still needs its own installed provider, binding and explicit
grant. Profile selection supplies no authority and installs no ambient WASI host.
All existing clock, entropy, log encoding, byte and operation bounds apply.

The contributor qualifier accepts `--combined-profile` alongside the same native
tuple and compiler arguments above. It captures an outside library, deletes its
original sources, and builds and signs the five original authoring controls.
Four activations, each omitting exactly one grant while retaining the other three,
must be rejected before guest execution
with zero guest fuel and memory. Six combined cases then check initializer state,
ordered calls, wall time, stderr and existing entropy/clock errors; ordinary
tutorial calls also use the combined library. Provider idle samples follow the
denials and successful combined cases. The original 27 authoring, fault and peer
outcomes remain required, with clean node and peer shutdown.

The C workflow adds this programme after the original clock/entropy and stdio
programmes, reusing their exact native tuple within the unchanged job and node
deadlines. The [combined-profile signed receipt](../testing/evidence/c-standard-combined-passed-2026-10-19.json)
records the actual 37 successful outcomes: four independent pre-admission grant
denials, six combined calls and the 27 original outcomes. All invocation
processes retired, all 16 sampled provider inventories were idle, and the node
and three held peer connections shut down cleanly. The compiler library's
original files were removed before compilation. The original clock/entropy
38-case and stdio 41-case campaigns also passed on the same ordinary native
tuple. This evidence retains its exact historical source and component identities;
it does not qualify later recipe changes or the separate C23 resource campaign.
This finite slice advances facility composition in issue #681; concurrency,
pthreads, asynchronous initialization, full six-language parity and production
publisher authentication remain separate requirements.

## Standard sockets and stream grants

A C application using `socket` and `connect` needs a stream grant for its
numeric destination and port. The installed provider enforces the same grant
when the application calls the generated `latent:network/streams` binding
directly. A typed HTTP permission for `GET /status` on that host and port
leaves both socket paths denied.

With only the HTTP policy, `connect` returned `EACCES` and `getpeername`
returned `ENOTCONN`. The direct binding reported `denied` with zero accepted
bytes. With a stream grant, two fresh activations each delivered `xyz` to
the selected peer. Neither interface contacted a second listening port.
Missing and revoked grants stopped before guest execution. The [eight signed
observations](../testing/evidence/c-standard-stream-grant-isolation-2026-12-03.json)
include both policy decisions, peer counts, and the five native product digests.

### Optional nonblocking streams

Select `c-stream-nonblocking-v2` or `c-stream-nonblocking-stdio-v2` with the
cooperative threading profile. The signed component imports both the original
stream interface and its nonblocking companion. Enable `nonblocking` in the
protected stream installation and grant the `ready` operation alongside the
stream operations the application actually uses.

`SOCK_NONBLOCK` and `fcntl(fd, F_SETFL, O_NONBLOCK)` select descriptor-local
nonblocking I/O. A pending connect returns `EINPROGRESS`. Use `poll` to observe
the connection and `getsockopt(fd, SOL_SOCKET, SO_ERROR, ...)` to consume its
terminal error. `MSG_DONTWAIT` selects immediate I/O for one send or receive.
An empty read on an open connection returns `EAGAIN`. A receive after the peer
has closed its write side returns zero after the available bytes are drained.

One `poll` can watch eight entries on two distinct stream descriptors. Negative
descriptors are ignored and duplicate entries receive their own requested events.
Positive timeouts share one monotonic deadline across connection handoff and
socket readiness. The component retains the original stream grant and
connection limits throughout. The signed qualification exchanges `PING` and
`PONG` on two fresh activations and checks denial under an HTTP-only grant and
on an undeclared port.

The optional nonblocking profile also supports public `select` and `pselect`
on two stream sockets, including readable EOF, write readiness, exceptional
data, and finite or zero timeouts. They count each ready bit across the three
sets. A closed descriptor in range returns `EBADF` before the sets change.
Finite waits round submillisecond intervals up to the provider clock resolution.
The signal-mask argument of `pselect` must be null.

The signed C client opens two connect-only sessions through libcurl. A peer
holds the first reply until the client reads and acknowledges the second.
The stock client uses the same source, and both verify an elapsed wait, two
ready bits on one socket and EOF after the peer half-closes.
[Stock and signed socket selection](../testing/evidence/c-libcurl-select-2026-12-05.json)

With libcurl 8.23.0, one multi handle can drive two HTTP transfers on separate
sockets to one granted endpoint. The peer received both requests before replying.
The fast transfer completed while its sibling waited. Refusing the fast write
callback produced `CURLE_WRITE_ERROR` for that handle and the other transfer
finished normally. Removing the pending handle closed its socket without a
body callback or a completion message for it. Each pair consumed two outbound
requests. [Stock and signed multi-handle results](../testing/evidence/c-libcurl-simultaneous-http-2026-12-06.json)

Two pthreads can each call blocking `curl_easy_perform` against separate granted
ports. The write callback runs on its calling pthread with the original user
pointer. A callback error or a truncated reply on one handle leaves the other
transfer able to finish. Both calls share the original activation budget. The
provider admits one connection setup at a time for each destination. A second
initial dial to that destination can return `CURLE_COULDNT_CONNECT` while the
first dial is active.
[Stock and signed pthread results](../testing/evidence/c-libcurl-blocking-pthreads-2026-12-06.json)

### Name-bound IPv4 sockets

Select `c-stream-named-ipv4-stdio-v1` when every translation unit that exchanges
socket addresses can be built from source. On the pinned wasm32-wasi target,
this profile uses a 32-byte `struct sockaddr_in` with 16-byte alignment.
The numeric ABI uses 16 bytes. Both place the family, port and IPv4 address at
offsets 0, 2 and 4. The named profile adds two opaque words at offset 16.
The captured compiler applies the same header and ABI to application code,
CMake feature checks, upstream library units and the SDK adapters.

Use `getaddrinfo` with the granted canonical name, a nonzero decimal service
and `SOCK_STREAM`. A successful lookup returns a real IPv4 address. A complete
structure copy retains the hostname association after `freeaddrinfo`. The
binding expires at the earlier of the resolver TTL and the provider deadline.
An activation can hold four name records within the eight-entry stream table.
A numeric address needs a separate literal grant.

The signed libcurl check uses two names at the same address and port, observes
their distinct HTTP Host headers, and connects copied addresses in reverse
order. It also checks DNS traffic, request charges, retirement, and denials
after changing the tuple or moving the address to another invocation.
[Signed named IPv4 evidence](../testing/evidence/c-named-ipv4-2026-12-05.json)

## Configuring a published CMake dependency

For cooperative C sources, pass the installed
`tools/c_guest/cooperative_toolchain.cmake` as `CMAKE_TOOLCHAIN_FILE` and the
absolute path of the captured validator as `LSF_C_FEATURE_WASM_TOOLS`.
Together with the feature loader, this compiles each upstream configure probe
with the selected target flags, validates the probe object against the
cooperative instruction set, and links it with the captured SDK objects.
Published libcurl 8.23.0 then selects its POSIX mutex implementation, socket
and numeric address lookup. Its poll check links the declared `poll.h` ABI.

`tools/qualify_c_libcurl.py` builds the HTTP-only easy and multi client from
the authenticated release archive. It retains the upstream translation units,
generated configuration, reviewed dependency lock, signed component and
per-invocation observations. The peer receives `GET /status` at the numeric
endpoint granted to the component. The typed HTTP policy is exercised
separately as a denial control for the same socket-based client.
The same signed program observes the status and response body for HTTP 404,
the original error with `CURLOPT_FAILONERROR`, the confirmed prefix of a
truncated response, a rejected write callback and the client's request
timeout. Each case records how many TCP connections reached the peer.

Redirects are disabled by default. With `CURLOPT_FOLLOWLOCATION` and a
one-redirect limit, libcurl follows one eligible redirect, preserves the
authorization header on the same origin and strips it on the cross-origin
request. The operator grants both numeric endpoint tuples explicitly. A
configured but ungranted redirect target receives zero connections. With one
outbound request left, even a granted second endpoint receives zero connections.
A second redirect returns `CURLE_TOO_MANY_REDIRECTS` before a third connection.
The signed run used 17 connections across 18 cases, with clean node shutdown.
[Signed libcurl qualification](../testing/evidence/c-libcurl-redirects-2026-12-05.json)

For a binary POST, `CURLOPT_POSTFIELDSIZE_LARGE` selects four bytes, including
an embedded NUL. The peer receives the caller's later mutation with
`CURLOPT_POSTFIELDS` and the original bytes with `CURLOPT_COPYPOSTFIELDS`.
Both successful replies expose HTTP 201 and the body `saved`. When the peer
commits the mutation and loses its reply, libcurl returns `CURLE_GOT_NOTHING`
and a response code of zero. The peer counts one connection with two requests
available in the invocation budget.

The one-cell cancellation check waits for the four-byte mutation to be recorded by
the peer and waits for a second invocation to enter the node queue. Cancelling
the queued invocation consumes zero guest fuel, memory and outbound requests.
Cancelling the original invocation closes the connection after one charged
request. The committed bytes remain at the peer and a fresh GET succeeds.
[Signed POST and cancellation results](../testing/evidence/c-libcurl-post-2026-12-05.json)

Ordinary libcurl uploads can supply binary data incrementally with
`CURLOPT_READFUNCTION`. The client pauses after a prefix and resumes from its
progress callback on the same thread. The signed client sent the same seven
bytes to the peer with a declared content length and with HTTP/1.1 chunked
framing. Returning `CURL_READFUNC_ABORT` after resuming ended the transfer
with error 42. The peer received three bytes and closed without a complete
request. The subsequent GET succeeded.
[Stock and signed uploads](../testing/evidence/c-libcurl-upload-2026-12-05.json) ·
[libcurl read callbacks](https://curl.se/libcurl/c/CURLOPT_READFUNCTION.html) ·
[libcurl pause and resume](https://curl.se/libcurl/c/curl_easy_pause.html)

The opt-in named IPv4 build compiles released libcurl at `-O2` with
`-fno-unroll-loops`. The derived client contains 158,619 instructions under
the cooperative verifier's 163,840-instruction limit. The previous build
produced 163,887. All 18 signed hostname cases passed on a disk-backed node,
including the three SMTP dispositions checked against stock libcurl. Every
case finished with zero stream owners and zero quarantined connections.
[Compiler and signed SMTP measurements](../testing/evidence/c-libcurl-named-compiler-2026-12-06.json)

### HTTPS with guest-side TLS

A C capsule can use released libcurl 8.23.0 with Mbed TLS 3.6.8 over the
named IPv4 socket ABI. The public libcurl API accepts the trust bundle with
`CURLOPT_CAINFO_BLOB` and an optional public-key pin with
`CURLOPT_PINNEDPUBLICKEY`. The library checks the certificate chain and the
URL hostname before it writes the HTTP request. The deployment grants the
destination as a TCP endpoint because the guest library performs the TLS
handshake. The guest obtains entropy and time from the standard C runtime.

With the ordinary libcurl redirect option enabled, a relative or same-origin HTTPS redirect
retains a caller's Authorization header. A redirect to a second granted origin omits it.
A target outside the grant returns curl error 6 before DNS or a second connection.
The stock and signed clients returned the HTTP 418 status and its body, curl error 18
for an incomplete body with a TLS close notification, error 56 after an abrupt TLS close,
and error 23 when the response callback refused a 17-byte body. A subsequent transfer
succeeded on a fresh connection. [Stock, signed and peer observations](../testing/evidence/c-libcurl-https-redirects-and-responses-2026-12-06.json)

This build selects `c-context144-sync-cooperative-large-library-v1` during
authoring. Enable the corresponding development node feature and reserve the
96 MiB of verification capacity before preparation. The qualification command
accepts the released Mbed TLS archive with `tools/qualify_c_libcurl.py
--guest-tls <archive>` alongside the ordinary libcurl and toolchain inputs.
The signed fixture and the native reference use the same generated Mbed TLS
configuration. Both exercised TLS 1.2 and 1.3, the trust-root, hostname and
pin rejection paths, and recovery on the next invocation.
[Preparation profile](../development/c-thread-preparation.md) ·
[Stock and signed HTTPS measurements](../testing/evidence/c-libcurl-guest-https-2026-12-06.json)

### SMTP with required STARTTLS

On the same named TCP profile, ordinary libcurl can require an in-place SMTP
upgrade with `CURLOPT_USE_SSL` set to `CURLUSESSL_ALL`. The client sends its
initial EHLO in plaintext. It verifies the configured server trust and public-key
pin, then sends a second EHLO inside the TLS channel before the envelope or
message. A peer that omits or refuses STARTTLS receives no envelope. The normal
SMTP upload callback also runs over this channel.

If the peer accepts the complete message and closes before returning the final
reply, the client reports a receive error. The peer may already have delivered
that message. The qualification records the accepted bytes and the number of
connections alongside the ordinary libcurl result. In the signed run, the
journal paired all 69 original stream operations. It recorded one uncertain
final write and a committed close. The peer had already accepted all 42 bytes.
[Stock and signed STARTTLS measurements](../testing/evidence/c-libcurl-smtp-starttls-2026-12-06.json)

The HTTPS and STARTTLS qualifications each use a node with a 4,096-record journal and an 8 MiB
node metadata allowance. All eight SMTP upgrade cases run together, including the lost reply and
the subsequent fresh delivery. The two nodes retained 2,680 and 2,891 records after cleanup.
[Journal usage and signed deliveries](../testing/evidence/c-libcurl-signed-audit-capacity-2026-12-06.json)

## Derived WIT source handling

The maintained C standard-profile derivation identifies the selected world and
profile-owned imports in a same-offset lexical view. Line comments, nested block
comments and quoted literals cannot impersonate declarations or imports. Comments
between tokens remain whitespace, following the [WIT lexical structure](https://github.com/WebAssembly/component-model/blob/main/design/mvp/WIT.md#lexical-structure).
The derived file retains the original text and inserts only the selected profile's
imports at the actual world opening. Captured application/platform files are not
modified. Real duplicate imports and ambiguous worlds still fail; unterminated
comments or strings fail before a derived directory is published.

The pinned generator and component validator enforce the derived contract.
The lexical controls cover source selection. The published libcurl component
above exercises the derived socket world. The separate libfetch and libucl
components exercised the typed HTTP backend. Issue #690 tracks the remaining
client and lifecycle coverage.
[Signed typed HTTP client cases](../testing/evidence/c-http-pair-signed-2026-10-31.json)

### HTTPS connection reuse

With one ordinary libcurl 8.23.0 easy handle, two requests to the same TLS 1.3
origin reused the original connection. The peer saw both request paths on one
TLS session. Libcurl reported one new connection on the first transfer and zero
on the second. A server close or `CURLOPT_FRESH_CONNECT` opened a second connection
and consumed a third unit of outbound authority. Changing to another granted host
used four units, even though both names mapped to the same controlled listener.

Changing the URL to a denied host returned `CURLE_COULDNT_RESOLVE_HOST` before any
DNS query or second connection. The first request had already completed with HTTP
200. A fresh activation then completed both same-origin requests. Each signed
activation finished with zero observed stream owners and quarantined connections.
That connection-reuse run used a libcurl build with cookies and proxies disabled.
[Stock and signed connection reuse](../testing/evidence/c-libcurl-persistent-https-2026-12-06.json)

### In-memory session cookies

On the named IPv4 profile, the HTTPS build includes the released libcurl cookie
engine. Set `CURLOPT_COOKIEFILE` to an empty string on an easy handle to enable
an in-memory cookie store. A newly created handle starts empty. Passing
`"ALL"` to `CURLOPT_COOKIELIST` clears the current handle's store.

The stock Linux and signed guest clients received the same host-only, Secure
cookie scoped to `/pool`. Only the next HTTPS request to that host and path
sent it. A different path, a second granted hostname on the same address,
plain HTTP, clearing the store and creating a fresh handle all omitted it.
Leaving the ordinary cookie engine disabled also omitted it. The seven cases
made ten connections. Each signed invocation returned with zero live and
quarantined stream owners.

This runtime has no cookie-jar filesystem. Its ordinary `rename` and
`unlink` calls return `-1` with `ENOTSUP`. Proxies remain disabled in the
qualified build. [Stock and signed cookie exchanges](../testing/evidence/c-libcurl-session-cookies-2026-12-06.json)

## Sleeping on a selected clock

With a cooperative threading profile and the standard clock facilities, a compiled
library can call `clock_nanosleep` from `<time.h>`. Use `CLOCK_MONOTONIC` or
`CLOCK_REALTIME` for relative intervals. For an absolute deadline, use
`CLOCK_MONOTONIC` and `TIMER_ABSTIME`. A deadline already reached completes
immediately. A future deadline parks the calling thread and lets a sibling run.

The function returns zero or a POSIX error number and preserves the caller’s
`errno`. An absolute realtime request returns `ENOTSUP`. The activation
deadline still bounds every admitted sleep.
