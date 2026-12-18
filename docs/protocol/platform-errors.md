# Platform error model

Component domain errors are declared by each WIT contract. Infrastructure failures use stable platform codes.

| Code | Meaning | Generally retryable |
|---|---|---|
| `unavailable` | Required node, provider, backend, or route temporarily unavailable | Sometimes |
| `deadline-exceeded` | Activation deadline elapsed | No automatic write retry |
| `cancelled` | Caller or platform requested cancellation | No |
| `resource-exhausted` | CPU, memory, host-call, payload, queue, or quota limit exceeded | After policy change or backoff |
| `permission-denied` | Principal or capsule lacks a grant | No |
| `unauthenticated` | Identity could not be established | After reauthentication |
| `invalid-argument` | Envelope or platform call is invalid | No |
| `not-found` | Service, release, state, effect, or capability not found | Usually no |
| `already-exists` | Requested identity or activation already exists | Usually no |
| `incompatible-contract` | Consumer and provider contracts cannot bind | No |
| `state-conflict` | Catalog, object-generation or optimistic transaction conflict | Only when declared safe |
| `dependency-failed` | Child invocation or capability operation failed | Depends on cause |
| `guest-trap` | Guest code trapped | Only under explicit policy |
| `corrupt-artifact` | Digest, validation, or preparation failure | No until artifact changes |
| `route-unavailable` | No eligible revision or node | Sometimes |
| `admission-rejected` | Quota, overload, deadline, policy, or placement rejection | Depends on reason |
| `internal` | Fabric defect or uncategorized failure | Conservative |

Every platform failure carries a stable code, human-readable message, explicit retryability hint, and structured details. The hint does not override operation-level idempotency rules.

A platform code describes a failed observation, not durable command or effect
disposition. Timeout, cancellation, `unavailable`, status absence and response
expiry can follow a possible commit or external send. Recover the original
command/operation/effect identity under current authority before choosing a
retry. `state-conflict` does not authorize refreshing a stale-edit precondition
or rerunning a guest. Only the explicit durable-abort/attempt contract can
authorize a technical-abort retry; provider uncertainty keeps its independent
reconciliation rules. See [commit recovery](commit-protocol.md#recovery) and
[provider outcomes](../architecture/state-and-effects.md#immediate-calls-and-deferred-durable-intents).

For a native transaction, a proven precommit quota or result-size limit can
produce a durable `aborted` result carrying `resource-exhausted`. The original
physical owners must first retire and establish that the business envelope was
not accepted. A metadata-only writer then uses finite reserved recovery capacity
and fresh authority to preserve the same command, attempt and fingerprint. The
failed attempt's staged state and effects are discarded; previously committed
state and outbox entries are not removed to make room. This also applies when an
oversized declared rejection cannot fit its permitted result envelope.

A refused recovery reservation, revoked authority or unavailable host-result
capture does not manufacture a durable quota abort. An uncertain metadata write
still requires recovery of the original identity. Equal duplicate requests replay
the retained abort under current result-read authority rather than execute the
guest again. Starting another attempt requires the explicit retry contract, not
just the `resource-exhausted` observation or its retryability hint.

Guest failures keep the public `guest-trap` code. When the backend supplies a
known classification, the node adds an `activation.guest-trap-kind` detail with
one `kind` field. Public invocation and retained-status conversion and the CLI
accept only the fixed vocabulary in
[`GuestTrapKind`](../../crates/latent-core/src/error/guest_trap_kind.rs): Wasmtime
trap labels and `runtime-error` for host-import or component-model failures.
Unknown, contradictory or text-bearing classifications stay unclassified.
This detail identifies a failure category; it does not establish a cause or
authorize a retry. Engine messages, backtraces, request bytes and credentials
remain outside the public diagnostic.

`latent-rpc::platform_error` is the canonical Rust/domain-to-Protobuf conversion seam for both invocation and control-plane `PlatformError` messages. It preserves ordered detail items and every detail field exactly. Unknown wire codes return `UnknownPlatformErrorCode`; they are never coerced to `internal` or another known meaning.

The Prost regression suite covers every current code, unknown-code rejection, empty and multiple detail lists, multiple fields, and both generated message types at the configured 512-byte message, eight-detail, 16-field, 64-byte kind/name, and 256-byte value boundaries.
