# TypeScript network clients and Node modules

Start with the call your dependency makes. Use [Fetch](typescript-fetch-profiles.md)
for an HTTP request with an HTTP grant. For an ordinary TCP client, start
with the [TCP template](typescript-node-net.md) and a development node
with the [stream provider](../reference/standalone-streams.md). For transport
encryption select the guest TLS profile below. Each connection needs an
explicit endpoint grant. The production stream provider remains disabled.

## API compatibility matrix

| Dependency uses | Select | Important limit |
| --- | --- | --- |
| `net` or `node:net` | `Socket`, `connect` or `createConnection` with the activation imports and stream WIT | Outbound TCP only. No listener, OS handle, arbitrary socket controls or local bind. |
| `dns`, `dns/promises` or their `node:` aliases | Use a hostname on the granted connection | Resolution occurs inside authorized connect. There is no public resolver API. |
| `tls` or `node:tls` | Opt into the guest client with an issuer and server name | Direct TLS and STARTTLS verify the peer. The host cannot substitute its own TLS termination. |
| `stream` or `node:stream` | Named ESM imports of `Transform` and `PassThrough` | Byte streams use bounded queues. Check lifecycle and callback limits below. |
| Socket events and timers | `on`, `once`, `off`, listener removal and `setTimeout` | An idle event leaves teardown to the application. Provider and activation deadlines still apply. |
| `util` or `node:util` | The formatting and inspection subset below | Private Promise and native iterator state are unavailable. |

## Selection, source binding and diagnostics

The compiler resolves standard modules before captured npm packages. It
recognizes bare and `node:` forms independently of the build machine's module
list. Check the reachable imports of the final bundle, including transitive
JavaScript dependencies.

| Diagnostic | Action |
| --- | --- |
| `standard-node-net-requires-exact-stream-runtime-and-declaration` | Check the selected activation runtime and the exact `latent:network/streams@0.1.0` import. |
| `standard-node-network-module-unavailable:node:tls` | Create the opt-in TLS project and supply its public issuer and compiler tools. |
| `standard-node-network-module-unavailable:node:dns/promises` | Select a client path that uses the destination hostname directly. |
| `standard-node-network-module-unavailable:node:stream/web` | Check whether the library has a supported byte-stream entry point. |

A provider failure carries the original cause and code. A connect failure maps
to `ERR_LSF_CONNECT_FAILED`, DNS failure to `ERR_LSF_DNS_FAILED` and a provider
TLS failure to `ERR_LSF_TLS_FAILED`. Timeout maps to `ETIMEDOUT`, cancellation
to `ABORT_ERR`, refusal or revocation to `EACCES` and exhaustion to
`ERR_LSF_RESOURCE_EXHAUSTED`. A coarse connect failure cannot identify the
exact operating-system error or establish whether a remote effect occurred.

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
requests four billion fuel. Verify both the accepted name and a mismatched
name with the [TLS checks](../../tools/qualify_typescript_guest_tls.py) and
[example client](../../tools/fixtures/typescript-standard-tls/exchange.ts).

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

Delivery can be uncertain when the peer closes before the final SMTP reply.
Check the remote outcome before resending. A library send executes immediately.
To stage an effect with a business command, use a supported
[transaction intent](transactional-authoring.md) and its configured provider.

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

In the activation profile, import `finished` and `pipeline` from
`node:stream/promises` or `stream/promises`. Captured CommonJS modules can
require either spelling. These modules share the `promises` object exported by
`node:stream`. Pipelines accept an array or a sequence of maintained byte
streams and the optional `signal` and `end` settings. Passing `end: false`
leaves the destination writable after the source ends. Callback and promise
registrations share 64 lifecycle records per activation. A pipeline charges
one record per stage, and `finished` charges one per observation.

## Object formatting in mail dependencies

The activation runtime supplies Node's `util.format`, `util.formatWithOptions` and
`util.inspect` through the `node:util` and `util` module names. A pinned
node-inspect-extracted 3.3.6 implementation formats cycles, Map entries, typed
arrays, numeric substitutions and custom inspectors. These operations execute
inside the guest. Inspecting private Promise state or native iterator state
raises a TypeError. The package carries the implementation identity and its MIT
notice in `typescript-util-selection.json`.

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

Some mail libraries export both text processing and optional network or file
operations from one module. The compiler tracks bound imports in the captured
dependency tree. For residual references attached to an unused function, it
can run Rollup on the already resolved graph. Initializers and the composed
source map stay with the guest.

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
