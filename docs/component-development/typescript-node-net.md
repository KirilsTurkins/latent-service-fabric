# Use TCP sockets from TypeScript

The `lsf-node-net-tcp-v1` profile supplies `net` and `node:net` over
`latent:network/streams@0.1.0`. Use the
[development stream provider](../reference/standalone-streams.md) on Linux.
For an encrypted connection see [direct TLS and STARTTLS](typescript-network-compatibility.md#author-a-verified-tls-client).

Create an editable TCP project with the installed TypeScript toolkit. Run the
following command from the toolkit directory, using a fresh project path.

```sh
sdk/bin/python -B recipe/tools/typescript_capsule.py new ../tcp-client --template tcp-client
```

The generated `echo-byte` export opens a `node:net` socket, sends one byte and
checks the reply when the peer closes. The project requests one outbound
operation. Grant the TCP endpoint when publishing the application. To start
with a working npm client, use `--template stream-reachability`.

## Connect and handle events

The module factories `net.connect(options)` and `net.createConnection(options)`
accept the constructor's `allowHalfOpen` and `highWaterMark` options alongside
`host` and `port`. A positive `timeout` starts the socket's idle notification
timer during connection. The event leaves teardown to the caller. It cannot
extend a provider or activation deadline. A disabled
`allowInternalNetworkInterfaces: false` flag is accepted without inspecting
the host. Enabling interface discovery, supplying a lookup function or
binding a local address fails before the connection starts.

`net.isIP`, `net.isIPv4` and `net.isIPv6` classify numeric address text locally.
Use a hostname on the authorized connection when resolution is needed.
There is no general DNS, server, proxy or descriptor API.

A connection reserves its socket slot before timer and listener setup.
An unconnected constructor can allocate guest state without taking a slot.
Listener changes during synchronous delivery apply to the next event.
The current event keeps its callback order. A one-shot registration is
consumed before invocation.

## Read, pause and decode

A new socket reports `readableFlowing === null` and `isPaused() === false`.
Explicit `pause()` keeps it paused even after adding another data listener.
Call `resume()` to resume delivery. Each read copies the provider chunk into
an owned Buffer before releasing it. Only an absent chunk indicates EOF.

Sockets support `for await (const chunk of socket)`. Each pull returns an
owned Buffer after the host acknowledges the copy. A peer half-close completes
the iterator. Breaking a loop destroys the socket with `ABORT_ERR`. An
underlying read error rejects the pending pull with the original error.
All socket iterators in an activation share a limit of 16 pending consumer calls.

Use `socket.iterator({destroyOnReturn: false})` to leave the connection open
when exiting a loop early. Another iterator can consume the remaining bytes.
Calling `socket[Symbol.asyncDispose]()` initiates destruction and returns a
Promise. Later disposal calls observe the same socket error.

Call `socket.setEncoding('utf8')` to receive strings through a data listener
or an iterator. Changing the encoding converts any paused bytes too.
`readableLength` then counts UTF-16 code units and `bytesRead` still counts
bytes. A four-byte UTF-8 emoji adds two code units. An incomplete UTF-8
sequence at EOF produces a replacement character before `end`.

A socket can pipe incoming bytes into a writable stream. `socket.pipe(target)`
returns the target and ends it at socket EOF. With `{end: false}` the caller
ends the target. A write that returns false pauses the socket until every
backpressured target drains. `socket.unpipe(target)` detaches one registration,
and `socket.unpipe()` detaches all current targets. Each activation can accept
16 pipe registrations, including registrations that a user-supplied writable
has already removed.

## Write and flush

If `write` returns false, wait for `drain` before queuing more bytes. A
partial write advances only over its acknowledged prefix. A zero-byte result
waits for provider readiness. An uncertain effect stops the write. The
adapter never retries bytes that might already have reached the peer.

Use `cork()` to hold outgoing writes and `uncork()` to release them.
`writableCorked` counts outstanding cork calls. The final `uncork()` releases
queued writes in order. `end()` releases every outstanding cork and sends the
queued bytes before the send half-close. Corked bytes and callbacks consume
the same activation limits as other pending writes. A write already in
progress can finish its original suffix while later writes remain corked.

When pressure clears, `drain` precedes the final write callback. Calling
`end()` while that write is pending suppresses a late `drain`. Successful
send shutdown acknowledges the original borrow before `end` callbacks receive
`null` and `finish` is emitted. A no-data `end` after finish reports
`ERR_STREAM_ALREADY_FINISHED` asynchronously. An attempt to write after end
reports its error before the callback.

## Close and release resources

Call `socket.destroySoon()` to flush queued writes and then destroy the
connection. Calling it after the writable side finished starts destruction
immediately. A normal `destroy()` reports the error or `ERR_STREAM_DESTROYED`
to outstanding callbacks before `close`.

Application return waits for **completed close**. Calling `end()` or
`destroy()` expresses terminal intent. The `closed` flag describes logical
destruction. The runtime still has to acknowledge outstanding borrows and
retire the provider connection. Handle `error` as well as `close` when
joining the operation in a Promise. Persistent connection pools and idle
sockets left open at return are unsupported.

After send shutdown a paused socket can read once to observe EOF from an
empty peer response. Actual unread data fails with `paused-end-unread-data`.
Resume and consume a response before returning if the protocol sends one.

| Per activation unless specified | Maximum |
| --- | --- |
| Reserved sockets | 2 |
| Pending operations per socket | 3 |
| Queued writes and pending end callbacks, including empty writes | 16 shared records |
| Queued write bytes | 65,536 |
| Bytes per transfer | 16,384 |
| Pending iterator calls | 16 |
| Pipe registrations | 16 |

The package, provider and activation limits can refuse an operation earlier.
A callback holds its record through notification. An uncertain cleanup keeps
ownership quarantined until the runtime can establish retirement.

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

Build the matching engine and splicer from the same checkout using the
`source-splicer` and `promise-library` jobs in the
[TypeScript guest workflow](../../.github/workflows/typescript-guest.yml).
Use the output directories from `build_typescript_source_splicer.py` and
the import-enabled `build_typescript_native_engine.py` invocation as
`$work/splicer` and `$work/engine`. Keep each product with its input receipt.
Build the development node, packaging tools and SDK frontend, then run
the example.

```bash
cargo build --locked -p latentd --features development-outbound-streams --bin latentd
cargo build --locked -p latent --bin latent
cargo build --locked -p latent-packaging --example capsule_contracts --example package
cargo build --locked -p latent-policy --example capsule_authoring
python3 tools/typescript_capsule.py install-tools "$work/frontend"

repo=KirilsTurkins/latent-service-fabric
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
