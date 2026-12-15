# Standard Go HTTP transport

Declare `latent:http/streaming@0.3.0` in the capsule's WIT world and select
a [Go activation profile](../runtime/go-activation.md) that runs initializers
on the admitted root (v4 through v7). The compiler checks both conditions
before applying the `go-net-http-typed-streaming-v1` transport overlay.
The operator must separately install the provider and grant access to the
destination, method and path.

The overlay preserves Go's original Client and Request implementations.
Applications can use [ordinary HTTP libraries](go-default-http-libraries.md)
without a custom dialer. A library that opens a socket directly needs the
[separate TCP profile](../component-development/go-authoring.md#standard-tcp-projects).

## Finite API contract

The transport supports ordinary default Client calls, DefaultClient,
DefaultTransport, cloned DefaultTransport, and a concrete Transport with
DisableCompression true. It maps GET/HEAD/POST/PUT/PATCH/DELETE/OPTIONS, URL,
structured media type/idempotency key, bounded headers, upload length/body,
status and response headers. HTTP errors return a normal Response. Transport
failures preserve finite host categories; cancellation uses the original
subtask terminal fence. Request body Close runs on success or denial.

The transport accepts HTTP URLs only. HTTPS and negotiated TLS/protocol
state are unqualified; Response protocol/TLS fields remain unavailable instead
of inventing wire metadata. Direct or transitive raw net, TLS sockets, HTTP/2/3,
custom dialers, proxy use, wire tracing, custom Host, legacy Request.Cancel,
upload trailers and transfer encoding are explicitly unsupported.
Client and request-context timeouts retain their original deadline ownership.
Nonzero ResponseHeaderTimeout, MaxResponseHeaderBytes, ReadBufferSize and
WriteBufferSize fail before dispatch: this typed ABI does not expose their
distinct wire phases, wire header size or physical socket buffers. A timeout
around the whole typed Finish would incorrectly include DNS/connect time.
The maximum body is 1 MiB, header count 32, header storage 8 KiB, and each
guest-owned read/upload chunk is at most 16 KiB. These guest chunk bounds do not
claim to implement the native wire-buffer fields. Unsupported values fail before dispatch.

The typed contract reserves wire compression/credential/framing headers. The
compiler sets DisableCompression true on the default Transport and replaces its
exact pinned built-in socket DialContext initializer with nil to select the
typed backend. These are documented differences from native Go's default;
application-supplied dialers still fail before invocation. A concrete Transport requesting automatic
compression fails explicitly. Authorization, cookies and other reserved request
headers fail before contact. Content-Type and Idempotency-Key are structured
typed request fields. No source-level credential or raw-header exception is
introduced for any library.

Cloning a supported Transport preserves its explicit field copies and the
original Once/nil-map distinction, but the compiler-owned profile does not
initialize an unused wire HTTP/2 implementation during Clone. Upstream
Go1.27.2 otherwise creates an HTTP2Config as that side effect, which the finite
backend correctly rejects as unsupported configuration. Explicit application
HTTP2, Protocols and dialer selections remain rejected; the clone correction
does not erase them or make an HTTP/2/TLS claim.

The guest Transport owns no connection pool. Guest idle-pool bounds therefore
cover zero retained connections; CloseIdleConnections has no guest connection
to close. Host provider reuse, if any, belongs to its separately approved typed
HTTP profile and budget. A nonzero MaxConnsPerHost is rejected because a logical
request limiter is not proof of a concrete connection limit. DisableKeepAlives
or Request.Close true is rejected
before dispatch because host reuse is not controlled by that guest field.
Invalid negative request lengths and positive lengths without a body fail
before upload creation instead of being replaced with a different length.
HTTP-only requests do not execute TLS-specific fields. Other protocol/custom connection state
remains outside this finite profile.

## Higher-level behavior and ownership

The authenticated original Request implementation supplies its standard User-Agent
when the field is absent. A canonical explicit field uses only the first value,
trims surrounding SP/HTAB, and an empty value suppresses the field. Noncanonical
direct-map User-Agent spellings fail explicitly before contact. The peer records
only header presence, byte length and SHA256 to check these semantics without
retaining header bytes. These four User-Agent cases passed in the recorded
33-case signed gate; the result retains that gate's original source identities.

Original Client code owns redirects, cookies, authentication and request
repetition. Every attempt reaches the typed backend and must independently pass
current target/grant/framing policy. The glue adds no retry or reconnect, and
never invokes GetBody. An uncertain POST remains uncertain. The explicit public
custom RoundTripper path remains open. Registered Transport protocols delegate
to their ordinary handler; ErrSkipAltProtocol fails explicitly instead of
replaying a body or effect the handler may already have consumed.

Response reads preserve partial buffered reads and explicit EOF. A chunk's bytes
are copied before its resource is destroyed. Read and Close serialize ownership;
Close first cancels the original request child context, then waits for any
pending read's actual terminal fence before dropping its borrowed resource.
Guest buffers remain bounded while idle, cancelled or partially consumed.
Cancellation is not external mutation rollback or physical-owner proof. Root
drain, sibling progress, late wakeups and physical retirement must be established
by the signed runtime/provider gate under the unchanged original deadline.
