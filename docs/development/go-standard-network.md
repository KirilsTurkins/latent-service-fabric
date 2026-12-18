# Outbound TCP from a Go guest

Use the [standard TCP project](../component-development/go-authoring.md#standard-tcp-projects)
and a Linux node with the [development stream provider](../reference/standalone-streams.md).
Production installation is disabled. Publish a TCP grant for each destination.
An HTTP grant authorizes a different operation.

The compiler supports `net.Dial`, `net.DialTimeout` and `Dialer.DialContext`
when the world imports `latent:network/streams@0.1.0` and the selected runtime
is `go-component-activation-v5` or `go-component-activation-v7`. With no stream
import, the ordinary [closed network](go-closed-network.md) remains in force.
An incompatible runtime, import version or generated package fails the build.

## Addresses and resolution

Use `tcp`, a nonzero numeric port and a canonical IP literal or ASCII DNS name.
The host resolves a name only during an authorized connect and checks address
policy before connecting. For [SMTP and guest TLS](go-smtp-starttls.md),
keep the approved hostname for certificate verification.

| Operation | Behavior |
| --- | --- |
| `LookupHost`, `LookupIPAddr`, `LookupIP`, `LookupNetIP` | Parse literals locally. Standalone name queries return `errors.ErrUnsupported`. |
| `ResolveTCPAddr`, `LookupPort` | Numeric address and port conversion, including scoped IPv6. Service queries are unavailable. |
| `LocalAddr`, `RemoteAddr` | The WIT has no local endpoint, so `LocalAddr` returns nil. `RemoteAddr` describes the declared target. For a numeric target it is a `*net.TCPAddr`. |
| Dial errors | A parsed literal remains on `*net.OpError`. A malformed address or name cancelled before resolution leaves the error address nil. An expired context matches `context.DeadlineExceeded` and reports a timeout. |

Keep the package's original `DefaultResolver`, `PreferGo`, `StrictErrors`
and `Dial` settings. Replacing the resolver or changing those fields returns
`errors.ErrUnsupported` before dispatch. The profile does not expose a native
`*net.TCPConn`, UDP, listeners, custom controls, local binds, explicit
keepalive or address-family and fallback policies.

## Read buffer ownership

An ordinary Go socket read accepts up to 16,384 bytes into the caller's buffer.
The adapter copies the canonical bytes before releasing its original chunk.
The exported chunk API still returns an independently owned byte slice to callers
of `BytesContext`. A short read leaves the remainder of the caller's buffer
untouched.

Only an absent chunk means EOF. One read and one write may proceed concurrently.
An overlapping operation in the same direction is refused. Empty reads check
for close and overlap before returning locally, even with an expired deadline.

## Writes, deadlines and close

A public `Write` advances across acknowledged fragments of at most 16 KiB
under one owner and one absolute deadline. An error stops the write with the
cumulative accepted byte count. Zero progress returns `io.ErrShortWrite`.
Accepted bytes are never sent again by the adapter. If a failure leaves the
remote effect uncertain, resolve the application outcome before retrying.

Before each dispatch the adapter samples the remaining time. It passes a
relative timeout capped at ten seconds. Time between sampling and admission
can shift the observed timeout. The original root, connection lifetime and
idle bounds still apply. A deadline cannot be changed while its direction
is active. Even equal timestamps need the same monotonic or wall-clock
basis to be treated as unchanged.

`CloseWrite` uses the connection, provider and activation limits independently
of the Go write deadline. Final close cancels active operations, waits for
their acknowledgments and then consumes or drops the handle. The compiler
keeps the original buffer pins until acknowledgment. Cancellation alone
cannot establish that a previous write or close had no effect.
