# Go guests without a TCP grant

The Go WASI build contains a test-only in-memory socket implementation in
`net/net_fake.go`. Allowing a guest to use it could make a listener or a
dial appear to succeed without a provider. The
[compiler overlay](../../tools/go_guest/runtime.py) authenticates the upstream
file and replaces the socket entry with `errors.ErrUnsupported` for every
maintained profile. An unknown source fails the build.

- For ordinary TCP client calls, select the [declared stream profile](go-standard-network.md)
  and publish a grant for the target.
- For an HTTP dependency, use a [typed HTTP profile](go-standard-http-candidate.md)
  when it matches the library's calls.
- Incoming TCP and UDP listeners remain unavailable. For HTTP ingress use a
  host-managed route.

## Actual bounded reference

Run the ordinary `net.Listen` and `net.ListenPacket` cases with the upstream
test implementation and again with the compiler overlay. The unmodified
implementation can create test listeners. With the overlay the calls must
report unsupported before allocation. The upstream result proves only that
the control reached the simulated socket path.
