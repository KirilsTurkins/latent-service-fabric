# Bounded Go node client

This native client implements the ten-operation [shared SDK profile](../profile/README.md).
It is not a Go guest runtime, a browser client, a provider credential API, or an
installed-bundle/production qualification. `*transport.Client` implements
`profile.ClientProfile`. Use its complete request, response and error models.
The obsolete root-package client and `NewLegacy`/`Legacy` adapters have been
removed during alpha; there is no compatibility facade.

| Package | Responsibility |
| --- | --- |
| `latent.dev/sdk/go/profile` | Shared, generated public DTOs and ten-operation interface |
| `latent.dev/sdk/go/transport` | Explicit connection ownership, admission, unary wire transport and conversions |
| `latent.dev/sdk/go/transaction` | Additive owned StateService, TransactionService and DispatcherService DTOs, original recovery identity and sixteen-operation interface |
| `internal/rpc` | Private generated Protobuf/gRPC bindings; reproducible, ignored build output |
| `cmd/provider-workflow` | Executable native HTTP/blob guest example and separate-node qualification participant |

## Build and focused validation

The selected development toolchain is Linux x86-64 with Go **1.27.5**, Buf
**1.75.0**, and Python 3.10 or newer. The repository's development image supplies
these tools. Other OS/architecture combinations are not qualified by this
delivery; the native participant deliberately requires Linux file permissions.

From the repository root:

```sh
python3 sdk/go/generate.py
python3 sdk/go/generate.py --check
cd sdk/go
go test -timeout 30s ./...
go test -race -timeout 60s ./transport \
  -run 'TestCancellationQueueAndReservedRecovery|TestConcurrentCloseReapsPendingAndQueuedCalls|TestFailedStartupAndAdoptedConnectionOwnership|TestTransaction'
go vet ./...
go build -trimpath -o target/provider-workflow ./cmd/provider-workflow
```

Generation uses nine authoritative common, policy, capability, invocation,
release, state, transaction and dispatcher Protobuf sources. State and dispatcher
bindings have a separate private Go package so they can reference transactions
without introducing an import cycle with the stateless control types. Protobuf
wire names are unchanged. Generation builds local `protoc-gen-go v1.36.12` and the maintained
`internal/rpcgen` unary-interface generator under this SDK's ignored
`target/tools`, verifies the upstream plugin version, and compares byte-for-byte
with fresh staged generation in `--check` mode. The private generated interface
accepts Protobuf messages without depending on grpc-go. `GOTOOLCHAIN=local`
prevents silent compiler upgrades. First use requires access to the pinned Go
modules; dependencies and checksums are in `go.mod` and `go.sum`.
`python3 sdk/go/dependencies.py --check` reproduces the complete selected graph
and generator from those manifests; security checks include all three selected
modules and the Go standard library. No generated RPC files or globally
installed plugins are committed.
The repository's `tools/validate_sdks.sh` runs generation, checking, the Go suite
and the focused race checks. A plain Go build before generation is not the
clean-checkout build procedure.

## Endpoint, authority and lifecycle

`transport.DefaultConfig(endpoint, bearerToken)` supplies finite bounds; `New`
requires an explicit config and a non-nil context. Endpoints must be canonical
`http://127.0.0.1:PORT` or `http://[::1]:PORT`-style numeric loopback addresses
with an explicit nonzero port and no user information, path, query or fragment.
DNS names, HTTPS/mTLS and remote endpoints are rejected. The client does not
consult ambient proxy settings, cookies, gRPC metadata or environment credentials.
There is no redirect, resolver, cluster-balancing or TLS fallback.

The constructor dials one TCP socket and verifies its HTTP/2 handshake under
the earlier of the caller's deadline and `ConnectTimeout`. The constructor's
context owns startup only; after success the caller owns the client until
`Close`. A failed startup closes its socket. `AdoptConnection` instead accepts
an already connected `*net.TCPConn` to the exact configured loopback endpoint:
ownership transfers on entry, **including failure**, and the caller must stop
using or closing that connection. Borrowed/shared gRPC connections are not a
supported ownership mode.

The owner has one reusable HTTP/2 connection, bounded call admission, and a
single lifetime watcher. It never creates replacement connections. The Go 1.27
standard-library `http.ClientConn` owns that one connection; after finite
admission and one successful wire reservation, the client calls its `RoundTrip`
exactly once. It does not use the retrying `http.Transport.RoundTrip` path.
Controlled `REFUSED_STREAM` and GOAWAY peers each observe one request, not an
automatic invocation or mutation replay. `Close` is concurrent-safe and
idempotent: it stops
admission, wakes queued calls, cancels local waits, closes the actual socket and
waits for call and socket-I/O owners. It sends no implicit `Cancel` RPC.

`Snapshot().Reaped` reports closed transport, retired call/queue/socket owners
and the retired watcher. It is not proof of remote guest/provider retirement,
zero process RSS or zero global Go runtime goroutines. Library concurrency
slots remain distinct from the SDK's active calls; live wire reservations count
against admission until the standard-library connection retires them.
When a request is interrupted, Go's HTTP/2 implementation can count a reset
until it observes the peer's ping acknowledgement. That count can remain on
a closed connection. Check `Closed`, `Reaped`, `Queued` and `InFlight` for
local retirement and use a separate authorized lookup for the durable outcome.

The explicit bearer is sent only on this connection. Config/client formatting
and local errors are redacted; the client's own bearer is redacted from typed
remote diagnostic messages and field values. HTTP/2 verbose logging is rejected
at construction. Opaque application payloads remain opaque, not a general
secret-scrubbing service. Caller-supplied lineage and metadata are transmitted
as claims, never interpreted as principals or authority. Redacted capability
inspection is diagnostic data, not permission to access a provider.

## Finite resource and time profile

| Limit | Default | Configurable ceiling |
| --- | --- | --- |
| Startup time | 2 seconds | 30 seconds |
| Local RPC time | 5 seconds | 30 seconds, additionally bounded by caller context |
| In-flight calls | 8 | 32 |
| Recovery reservations | 2 | At least 1 and less than in-flight capacity |
| Queued calls | 8 | 64; zero disables waiting |
| Encoded request/response | 1 MiB each | 4 MiB each |
| HTTP/2 header list | 16 KiB | 32 KiB |
| Conversion/decoding graph budget | 8 MiB / 8,192 nodes | 32 MiB / 16,384 nodes |
| Nested Protobuf depth | 16 | Fixed |
| HTTP/2 frame / HPACK tables | 16 KiB / 4 KiB each | Fixed |

Graph budgets are conservative conversion/accounting limits, not a process-RSS
claim. Encoded buffers, caller-owned inputs, generated messages and the pinned
HTTP/2 library's finite stream/connection flow-control buffers are additional
bounded owners. Compression and streaming RPCs are unsupported. The decoder
checks frame length before allocation, rejects extra unary frames and malformed
or contradictory oneofs, and bounds graph work before unmarshalling.

Policy requests/responses have additional 128 KiB/1 MiB bounds. Capability
inspection uses 8 KiB/128 KiB. Policy pages explicitly request 1–32 entries and
have at most a 117-byte opaque cursor. Capability pages are at most 128 entries
(absent/zero means that default) and use at most a 160-byte opaque cursor. The
client never walks subsequent pages automatically.

Effective admission also respects the peer's advertised stream limit, retaining
the configured recovery capacity for `Cancel`, `GetActivation` and
`GetPolicyOperation`. Startup rejects a peer that cannot supply that capacity
plus a normal call. A peer that later reduces capacity or stops responding can
still make a call fail within its original deadline; reservations are not a
remote availability guarantee.

One absolute local deadline covers queueing, conversion, wire-slot reservation,
sending, reading, decoding and local completion. The remaining `grpc-timeout`
is refreshed at the one wire reservation, never restarted. Optional local
`CallOptions.TimeoutMillis = 0` expires without dispatch; unrepresentable full
width values and values above the finite ceiling are rejected without wrapping.
`InvokeRequest.DeadlineUnixMillis` remains a separate absolute node deadline;
`ResourceBudget.WallTimeLimitMillis` remains a separate relative guest budget.
Both retain native full-width `uint64` values in the model and wire conversion.
In particular, the maintained real-node guest fixture caps both its wall budget
and incoming `grpc-timeout` at **5,000 ms**: use the example's **3,000 ms** calls,
not a generic longer transport ceiling. Its held absolute-deadline case is
**500 ms**.

## Outcomes, bytes and explicit recovery

The shared profile generates ten RPCs. Use `Invoke`, `Cancel`,
`GetActivation` and `InspectActivationTree` for invocation and diagnostics.
Use `GetPolicy`, `ListPolicies`, `ListCapabilities`, `ApplyPolicy`,
`GetPolicyOperation` and `InspectHttpTarget` for policy and target inspection.
Public DTOs are converted directly through authoritative descriptors; opaque
bytes are copied, not converted through floating-point JSON. Keep the complete
input graph unchanged until a call returns, including while queued. Returned
byte slices and maps do not alias a reusable receive buffer or another response.

Nil, present-empty optional identity and present-zero numeric values remain
distinct. The server validates invocation lineage/identity claims. A successful
RPC still distinguishes success, declared application error and platform
failure, with publication identity and final consumption. Responses retain
management and audit metadata. Future management enum values and signed raw
gRPC status values stay
lossless. Unsupported invocation phase/terminal/error values fail with bounded
raw evidence, not invented success.

Choose an activation ID before sending. Local `context.Context` cancellation
only aborts the local wait; `errors.Is(err, context.Canceled)` and
`errors.Is(err, context.DeadlineExceeded)` work through `profile.ClientFailure`.
Use `errors.As` for dispatch state, raw status, identity and uncertainty. After
cancellation, use a fresh live context for explicit `Cancel`/`GetActivation`
with the original ID. Accepted, already-terminal and not-found cancellation
remain distinct. Not-found is not proof of nonexecution. If the connection
itself failed, explicitly construct a new client for lookup; do not resend
the invocation implicitly.

Mutations require a caller-known operation ID and an explicit expected
generation, including zero for creation. Recover a lost mutation response using
`GetPolicyOperation` with that same ID, then perform an exact replay only as a
separate caller decision. Changed documents and stale generations are not
silently repaired. Audit facts remain independent of mutation receipts: current
policy RPCs provide **no audit metadata**, so all three audit fields stay absent.
Known future responses retain acknowledgement, raw status and independent u64
attempt; unknown textual status retains raw status/attempt without fabricating
an `AuditAck`. A durable attempt alone never proves commit.

## Native HTTP/blob example

`cmd/provider-workflow` is the maintained executable example. It accepts exactly
`--config /absolute/input.json`; it never receives a bearer or provider secret
on argv. Input is the parent's shared `latent.sdk.provider.workflow.input.v1`
contract: protected client credential file (0600), private directories (0700),
numeric node endpoint, tenant, exact signed `http`/`blob`/`callee` targets,
controlled upstream URL and one empty-rule policy document. The participant
rejects unknown/duplicate JSON fields, oversized input and policy authority.
It does not create providers, sign packages, start a second CLI fixture, or
invent a generic provider proxy.

Build the binary as above. On an integration checkout containing the centrally
owned shared runner and the fresh three-guest #226 fixture, run:

```sh
python3 tools/run_sdk_provider_workflow.py \
  --cli /absolute/latent --node /absolute/latentd \
  --fixture-root /absolute/fresh-signed-inputs --language go \
  -- /absolute/latent-fabric/sdk/go/target/provider-workflow
```

The runner and provider setup belong to the shared SDK qualification work, not
this client; follow its `docs/testing/sdk-provider-workflow.md` when integrated.
The Go PR can run controlled-peer tests independently before that stack merges.
The example invokes the authorized HTTP/blob guest with
`application/vnd.latent.wit-values.v1+json` payloads `[0, URL, "0"]` and
`[0, "", "0"]`, checking `["2201"]` and `["4"]` without losing u64 precision.
Only the guest and node access HTTP/blob providers; the Go process has no
provider credential or direct HTTP/blob client.

The complete example exercises eight of the ten common operations and the runner's 18
assertions, with four distinct held-upstream cases for local cancellation,
explicit cancellation, the original deadline and shutdown. Started/closed
markers are test rendezvous only: closure is accepted only after the runner's
actual provider-socket EOF/reset marker and retained terminal status. Output is
one bounded, redacted result line, no stderr, original `go-` admitted IDs,
`go-policy-create`, and `auditAttempt: null` after asserting all three current
node audit fields absent. Controlled peers separately verify real/future audit
headers and full-width values; the native example never fabricates one.

The [signed recovery workflow](../../docs/testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks)
runs the Go transport against a separate node. For a local concurrency check,
`TestTransactionRecoveryAndShutdownWithFullQueue` holds a command on the wire,
fills the queue and reads an earlier receipt through the reserved slot. Closing
the client must distinguish the active command (unknown) from the queued
command (never sent). Both retain their original keys and expected versions.

## Recover an Order Draft after restart

The [Go recovery example](cmd/order-draft-recovery/main.go) uses the
[signed draft and private input format](../../docs/development/transaction-clients.md#recover-an-order-draft-after-restart).
It reads the original commit, both effect records and a durable rejection,
checks Bob's access denial and matches the current draft to its query view.
The example opens two reusable channels and closes both after the bounded recovery context.

Run from the repository root with the numeric loopback management URL and
two LF-terminated credentials on private standard input.

```sh
python3 sdk/go/generate.py
mkdir -p target
(cd sdk/go && go build -o ../../target/go-order-draft ./cmd/order-draft-recovery)
target/go-order-draft "$ENDPOINT" "$INCARNATION" "$PUBLICATION" \
  "$COMMITTED_KEY" "$REJECTED_KEY" "$COMMAND_ID" "$ATTEMPT_ID" "$ROUTE" < "$PRIVATE_CREDENTIAL_INPUT"
```
