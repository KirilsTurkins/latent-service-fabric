# Use HttpURLConnection from Java

The opt-in source profile `lsf.java.httpurlconnection.streaming.v1` supplies a
capability-backed implementation underneath the maintained TeaVM URL parser.
Select it with `"httpClient": {"profile": "lsf.java.httpurlconnection.streaming.v1"}`
in `capsule-project.json` and declare `latent:http/streaming@0.3.0` in the selected
WIT world. Operators still install the provider and exact HTTP grants separately.
The project continues to use ordinary `URL.openConnection()` and
`HttpURLConnection` calls, including calls inside captured JARs. It supplies no
LSF transport or executor. The compiler replaces the default browser HTTP handler
at its standard runtime boundary; it preserves URL parsing and application/JAR
identities. User-supplied URL handlers remain optional guest extensions.

## Choose the HTTP profile

| Application need | Selection |
| --- | --- |
| Ordinary HTTP with no nonzero phase timeouts | `lsf.java.httpurlconnection.streaming.v1` and `latent:http/streaming@0.3.0` |
| Connect and per-read timeouts or the response reason | [Phase timing](../testing/java-http-phase-timing.md) with the fiber I/O runtime and its matching provider |
| Other Java work while an HTTP operation is pending | [Java fibers](../runtime/java-activation-fibers.md) with `teavm-activation-fibers-io-v1` |
| Ordinary TCP or guest TLS in a socket library | Use the separate [socket profile](java-authoring.md#use-the-default-tcp-socket-factory). It requires its own grants. |

The selectors do not enable `java.net.http.HttpClient` or grant ambient
network access. An immediate request cannot serve as a staged transaction
intent. Use [transactional authoring](transactional-authoring.md) for
supported durable actions.

## Request and response behavior

The current handler accepts HTTP URLs, exposes GET, HEAD, POST, PUT, DELETE and
OPTIONS, keeps raw query bytes, and omits a URL fragment from the request target.
GET changes to POST when an unconnected connection opens its configured output
stream, matching that selected standard operation. TRACE is unsupported.
Request and response bodies are bounded to 262144 bytes each, transferred in
chunks of at most 4096 bytes. Fixed request lengths are verified before completion;
overruns and underruns terminate the operation. Request metadata is bounded and
ambiguous duplicate field casing is rejected. Content-Type is mapped to the typed
media field. Protected framing, credentials and destination policy remain owned
by the installed HTTP provider.

HTTP 4xx/5xx stay responses: their code and error stream remain available.
Provider failures are catchable `HttpFailure` IOExceptions with a closed `code()`;
`uncertain` retains uncertainty and grants no retry. Failure freezes the operation:
another getter does not open or finish another request. The header methods that
cannot declare IOException wrap the same error in `UncheckedIOException` rather
than returning invented empty metadata. Response field names are grouped without
regard to case under their first observed spelling. Repeated values retain wire
order, and a named getter returns the last value. The response map and value lists
are immutable copies. The provider verifies EOF and trailers before the
stream reports EOF. A failed or truncated body remains a failure after
a valid prefix.

The compiler supports long fixed-length requests, `usingProxy`,
`getContentLengthLong` and `getHeaderFieldLong`. The getters parse actual
metadata and return the standard fallback for malformed values. The
fixed-length upload checks the requested length without truncation.

`URL.openConnection(Proxy.NO_PROXY)` uses the ordinary direct handler.
An explicit proxy is refused before contact. Set
`setInstanceFollowRedirects(false)` to inspect a redirect response.
The provider does not forward credentials or retry on the caller's behalf.
The streaming profile has no reason phrase, so `getResponseMessage()`
returns `null` after a successful response.

Libraries can test for `javax.net.ssl.HttpsURLConnection`. A plain HTTP
connection never satisfies that test. The standard HTTPS URL factory,
custom certificate verifier and socket factory are outside these URL
profiles. They cannot silently select a TLS socket. Conditional date
requests, interactive authentication, explicit chunk framing and indexed
status-line and header views remain unsupported.

## Close resources and check library behavior

Close the response stream and disconnect the connection on every path.
Releasing a guest resource does not cancel a remote effect. If a POST
reply is lost, check the domain outcome before retrying.

Use the [published and private JAR checks](../testing/java-published-http.md)
for dependency and factory selection. For a held response, cancellation
or delayed cleanup see the [fiber and body checks](../testing/java-http-fiber-lifecycle.md).
For the plain profile see [standard HTTP checks](../testing/java-standard-http.md).
