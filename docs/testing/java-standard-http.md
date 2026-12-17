# Java ordinary URLConnection provider controls

Use this check for the [plain Java HTTP profile](../component-development/java-httpurlconnection.md).
The fixture uses ordinary `URL.openConnection()` and `HttpURLConnection`
request/response APIs, including APIs called after construction, stream close
and `disconnect`. It supplies no application transport and makes no direct SDK
HTTP request. The maintained compiler installs the shared standard backend.

## Expected behavior

The [standard HTTP fixture](standard-http-conformance.md) uses controlled
loopback peers. Check both missing runtime and missing HTTP grants before
allowing a call. Then exercise the twelve scenarios below.
- UTF-8 JSON, HTTP 404 and HTTP 500 preserve actual response bodies/status.
- Truncated and oversized bodies preserve transport errors.
- Reserved Authorization and an alternate destination are denied with no peer contact.
- Early body close retires actual owners while the peer still has a gated suffix.
- The unsupported default redirect reports an error and makes no secondary contact.
- Ordinary POST sends the exact binary body and media/framing semantics.
- A peer accepts one mutation and loses its reply. The result stays `uncertain`,
  with exactly one mutation and no hidden reconnect/replay.
- A final invocation sees fresh static state and completes after the failures.

Across the 12 scenarios the peer records exactly ten started requests, no
rejected requests, one committed mutation and no contact at the secondary origin.
The two missing-grant denials and two denied HTTP operations produce no extra
contacts. Observations keep requests and actual mutations distinct.

After every scenario the maintained outbound owner checks all activation-scoped
and service-resident topology entries, cell availability, queues and quota usage.
The explicit cleanup-slot owner and every existing active broker/pool/I/O counter
must be zero. Join the peer and node. The node's final report requires
clean provider, compiler and cleanup shutdown. Peer socket close alone is never
treated as host retirement. The receipt includes sampled Linux process memory,
descriptors and threads. Sampled RSS is not an allocator or native/kernel bound.

The fixture permits an 8 KiB response to accommodate the existing 4,109-byte
gated partial-body vector, with 4 KiB chunks and at most two outstanding chunks.
The 64 KiB oversize vector still fails. These limits apply to the fixture.

## Run both client paths

The [Java authoring checks](java-guest-authoring.md) build the
[direct example](../../examples/java-standard-http/Capsule.java), then
resolve and review `com.github.kevinsawicki:http-request:6.0` for the
[published client](../../examples/java-http-request/Capsule.java).
The latter uses `HttpRequest.get/post`, body, stream and disconnect
through its default connection factory. Compare `standardHttp` with
`standardHttpLibrary` in the output. Both must exercise the same provider
without an application-supplied transport.

To isolate the direct example, set `OUT` to a fresh directory outside
the checkout. Set `GRADLE`, `WASI_SDK_PATH` and `PINNED_GRADLE_MODULES`
to the Gradle executable, WASI SDK and verified compiler cache. Use
native tools from the same build in `NATIVE`.
```bash
python3 tools/java_standard_http_project.py "$OUT/project"
python3 tools/java_capsule.py build "$OUT/project" --output "$OUT/build" \
  --repository https://github.com/KirilsTurkins/latent-service-fabric \
  --wasi-sdk "$WASI_SDK_PATH" --gradle "$GRADLE" \
  --read-only-cache "$PINNED_GRADLE_MODULES" \
  --contracts-tool "$NATIVE/capsule_contracts" --packager "$NATIVE/package"
python3 tools/java_standard_http_node.py --artifact "$OUT/build" \
  --native "$NATIVE" --output "$OUT/node"
```

`$NATIVE` contains the exact `latent`, `latentd`, `capsule_authoring`,
`capsule_contracts` and `package` products. A supplied `native-tuple.json` is
checked against the actual binaries. Keep the read-only dependency
inputs separate from the compiler's mutable Gradle home. Inspect
`qualification.json` for the node and peer observations.

Use the [published clients](java-published-http.md) and
[phase timing](java-http-phase-timing.md) checks to exercise additional
client behavior and the separate timed provider.
## Nullable response-message metadata

The typed streaming provider supplies the actual numeric status, headers, media
type and body, but it does not export a reason phrase. `getResponseMessage()`
therefore completes the normal response operation and returns `null` for the
unavailable optional message. It propagates the original transport, policy and
closed-state errors. A `null` message never replaces a failed operation. No status-derived
phrase, HTTP version or raw status line is invented. The source-bound profile
records this metadata absence explicitly.

This follows the nullable result in the [JDK API contract](https://docs.oracle.com/en/java/javase/25/docs/api/java.base/java/net/HttpURLConnection.html#getResponseMessage())
and the [OpenJDK 25 implementation](https://github.com/openjdk/jdk/blob/jdk-25%2B36/src/java.base/share/classes/java/net/HttpURLConnection.java#L528).
Separate nonzero connect/read phase timeouts remain unsupported and refuse before
opening a provider operation; the original provider deadline remains in force.

A bounded installed-JDK reference and six SDK-source controls check nullable
metadata without losing a valid status, replaying a request, reading a body early,
dropping a live body, suppressing an uncertain completion or admitting unsupported
timeouts. Run the signed node separately for component coverage.
