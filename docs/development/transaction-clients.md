# Transaction clients

The additive `latent.transaction-client.v1` models come from the exact required
StateService, TransactionService and DispatcherService descriptors. Their generated index retains
fully qualified Protobuf owners: transaction cursor paging is distinct from the
existing control-plane paging types. Existing stateless models and operations
remain supported.

## Submit the first draft edit

The [six client programs](../learn/call-a-stateful-capsule.mdx) send one
explicit create or rejection against an absent Order Draft. Each program
also offers a lookup mode with no write path. Install the selected SDK
and use the same namespace, principal and original client key across a
restart. The [receipt and query programs](../learn/recover-a-draft.mdx)
remain read-only.

## Read a committed view from an external client

Run the client as a separate process against an authenticated Linux node. Use
the original signed Java transactional aggregate fixture with a committed count
of `2`, the acknowledged namespace view token and a scoped invoke credential.
The companion contract is shared with the [Rust aggregate](../../examples/rust-capsules/transactional-aggregate/world.wit). The node runs the selected signed guest. Only the client
uses the language's native SDK transport.

1. Use the node's actual numeric `host:port` for `LSF_401_ENDPOINT` and set
   `LSF_401_TENANT`, `LSF_401_NAMESPACE` and `LSF_401_INCARNATION` from the
   installed namespace. Load `LSF_401_TOKEN` into the client process from its
   protected credential source.
2. Set `LSF_401_QUERY_MINIMUM_HEX` to the acknowledged commit's namespace
   view token encoded as hex. If the resulting count of `2` is from a later
   commit, set `LSF_401_QUERY_EXPECTED_HEX` to its independently observed view.
3. Run the fresh-query case for your SDK. Each source checks the real response
   against the committed view. Set `LSF_401_LIVE=1` for Go and TypeScript so the
   live cases execute. Set `LSF_401_MODE=query` for C and .NET to select the
   read-only mode in their shared live probe.

| Client | Maintained fresh-query entry point |
| --- | --- |
| Rust | `fresh_query_after_commit` in [the Rust live test](../../sdk/rust/tests/phase4_real_lost_response.rs) |
| C | `main` in [the C live probe](../../sdk/c/tests/phase4_real_lost_response.c) |
| TypeScript | [The Node transport fresh-query test](../../sdk/typescript-client/tests/network/phase4-real-query.test.mjs) |
| Go | `TestPhase4FreshQueryAfterCommitAgainstRealNode` in [the Go transport suite](../../sdk/go/transport/phase4_real_query_test.go) |
| Java | `dev.latent.sdk.transport.Phase4RealQuery` in [the Java transport suite](../../sdk/java-client/src/transportTest/java/dev/latent/sdk/transport/Phase4RealQuery.java) |
| C#/.NET | [The .NET live probe](../../sdk/dotnet/Latent.Sdk.Phase4RealLostResponse/Program.cs) |

With the SDK dependencies built for the selected client, run its command from
the repository root. The commands use the existing SDK build directories.

```bash
# Rust
cargo test --locked -p latent-sdk --test phase4_real_lost_response fresh_query_after_commit -- --ignored --exact

# C
cc -std=c11 -D_POSIX_C_SOURCE=200809L -Isdk/c/include sdk/c/tests/phase4_real_lost_response.c \
  target/c-sdk/liblatent.a target/c-sdk/libnghttp2.a -o target/c-sdk/phase4-real-query
target/c-sdk/phase4-real-query

# Node.js
npm --prefix sdk/typescript-client run build
node --test sdk/typescript-client/tests/network/phase4-real-query.test.mjs

# Go
(cd sdk/go && go test -count=1 ./transport -run '^TestPhase4FreshQueryAfterCommitAgainstRealNode$')

# Java, after building the transport test classes with the pinned JDK
java -ea -cp "sdk/java-client/build/test-classes:$(python3 sdk/java-client/tools/build.py classpath)" \
  dev.latent.sdk.transport.Phase4RealQuery

# .NET
dotnet run --project sdk/dotnet/Latent.Sdk.Phase4RealLostResponse
```

The fresh query carries an activation identity for observation and needs no
durable command key. Its typed result includes the authorized namespace
incarnation and exact view. The application payload's view must agree with
the host view, and the response carries neither a commit receipt nor effect
IDs. Close the client using its ordinary shutdown or disposal path.

For a later edit, retain the key version captured when the user read the
record and include it in the command's expected versions. If a command reply
is lost, start a fresh lookup in the original namespace using its operation,
entity when present, client key and current authorized result-read publication.
Use the retained receipt to decide whether a further action is possible.
After an older-history restore a previous view can be incompatible with the
new recovery epoch. Follow the recovery workflow before obtaining a new
business precondition. [Transaction recovery](../operations/transaction-recovery.md)

## Recover an Order Draft after restart

[Install a transaction client](../learn/install-a-transaction-client.mdx)
for a single-language project outside the repository. The table below
links to the equivalent source examples for contributors.

Use the [signed Order Draft](../operations/run-stateful-order-draft.md) with
the Rust backend and the Alice and Bob identities. Save Alice's client key
before each edit. Retain one successful edit with its two effect IDs and one
durable business rejection. Record the command and attempt IDs from the
committed record. Restart the node against its retained state and run any
of the following clients from a separate process.

| Client | Build and run |
| --- | --- |
| Rust | [Cargo example](../../sdk/rust/README.md#recover-an-order-draft-after-restart) |
| TypeScript | [Node.js example](../../sdk/typescript-client/README.md#recover-an-order-draft-after-restart) |
| Go | [Go command](../../sdk/go/README.md#recover-an-order-draft-after-restart) |
| C | [Native example](../../sdk/c/README.md#recover-an-order-draft-after-restart) |
| Java | [Java example](../../sdk/java-client/README.md#recover-an-order-draft-after-restart) |
| .NET | [C# example](../../sdk/dotnet/README.md#recover-an-order-draft-after-restart) |

Every example takes the same eight positional arguments in order.

1. `ENDPOINT` is the restarted node's numeric loopback management URL with
   the `http://` scheme. The application HTTP listener serves a different API.
2. `INCARNATION` selects the original `examples/order-drafts-alice` namespace.
3. `PUBLICATION` is the current Alice publication authorized for result reads.
4. `COMMITTED_KEY` and `REJECTED_KEY` identify the two original `edit` commands.
5. `COMMAND_ID` and `ATTEMPT_ID` identify the committed attempt.
6. `ROUTE` is the [installed Alice service name](../operations/run-stateful-order-draft.md#give-the-client-its-route)
   without the `examples/` prefix. For instance, the default Rust deployment uses
   `order-draft-rust-alice` for every client language.

Supply Alice's current token followed by Bob's token on private standard
input, each one to 256 printable non-space ASCII bytes followed by LF for the shared
exercise. The C transport sets this common limit.
Use an owner-only file outside the checkout or a protected pipe. The examples
never submit an edit. They check the original command, its exact commit,
both linked effects, rejection without business writes and Bob's denial.
The query uses the committed version as a lower bound. A newer coherent
view is valid even when it differs from the original response. An effect
record alone does not establish that the recipient processed its payload.

For a reviewed older-history restore, append `--verify-restored` to the same
example command. The commit and rejection must both survive. The original
minimum must conflict with gRPC status 10 and no observed outcome. Only then
does the example make a separate read without a minimum and require a different
view. Use the independent [restore checks](../testing/installed-transaction-recovery.md)
to confirm the recovery epoch changed. A conflict by itself cannot establish
that. Leave this option off after an ordinary restart.

To check the shorter response window, use a disposable namespace. Pause and
drain the dispatcher before submitting the original pair so both effects stay
pending. Save both keys and the committed receipt. Stop the node and follow
[installed result maintenance](../testing/installed-transaction-recovery.md)
to expire both bodies after their recorded deadlines. Restart the same node
before identity expiry, leaving dispatch paused. Append `--verify-expired`
after `ROUTE` instead of using the restore mode.

Each reader requires two retained identities, unavailable response payloads,
a result deadline earlier than the identity deadline and both pending effects
on the committed edit. The original minimum still works. A missing rejection
body means its business reason may be unavailable. Never reconstruct the reason
from current state or resubmit the command to obtain it. Review outstanding
effects before resuming dispatch.

## Transport and recovery APIs

Rust exposes `latent_sdk::transaction::TransactionClient` on the existing
`network::RpcClient`. Use `RpcClient::invoke_command_cancellable` with a
cancellation future when the caller needs a typed result from stopping its wait.
A cancellation before channel dispatch reports `NOT_DISPATCHED` for that
submission. After dispatch, it reports `UNKNOWN` and preserves the original
command selector and preconditions for lookup. The server may still commit.
Use a live lookup of the original key after cancellation.

TypeScript exposes the same sixteen current operations on
`RpcClient` from `@latent/sdk/node`, with types under the pure `transaction` and
`transactionClient` exports. .NET exposes `Latent.Sdk.Transactions.ITransactionClient`
on the maintained `Latent.Sdk.Transport.BoundedClient`, returning owned
`TransactionResponse<T>` values or native cancellation/exception types with
independent `TransactionFailure` recovery metadata.
Go exposes them through the existing `transport.Client`, with context-aware
methods and independent `transaction.ClientFailure` recovery metadata. Java
implements `dev.latent.sdk.TransactionClient` on the existing transport
`RpcClient`, returning typed `CompletableFuture` responses or transaction
exceptions that preserve the original identity and any validated observation.
C exposes `latent_transport_transaction(owner)` and
`latent_transport_transaction_vtable()` from `<latent/transaction_client.h>`.
It uses the existing numeric-loopback HTTP/2 owner, explicit poll loop and
local call handles. Typed response, failure and recovery pointers are borrowed
through the completion callback; copy needed fields before returning.
The profile helpers construct the exact wire, host ABI and
preparation descriptor. These strings describe a request and confer no authority.
Every namespace/recovery request still needs its explicit current publication
selector, and the node checks the authenticated caller's current rights.

Each command carries the caller's original client key, canonical input format,
optional entity, stale-edit preconditions and explicit attempt fence. Responses
preserve committed, rejected, aborted, in-progress, unknown, expired and recovery
required states. Dropping a future, losing a response, gRPC `ABORTED`, local timeout
and cancellation never supply a durable abort fence. Callers retain the original
application request; lookup/inspection and any explicit new attempt are separate
calls. The SDK never resubmits a command or refreshes a generation/version.

All six clients retain a validated durable observation through a later transport, audit or
cleanup failure. Failure recovery metadata excludes the application payload;
the caller can explicitly recover the original result using its preserved
identity. Effects retain their separate dispatch disposition; a provider
acknowledgement does not prove the command's outcome or ordered dispatch.

For an explicit retry, first obtain a durable aborted command with its
`provenAbort` fence. Keep the command key, payload, expected versions and
target fixed. Set the retry request ID once for this decision and supply the
exact proof as `retryAttempt.expectedAbort`. Give the invocation a fresh
activation ID. Reusing the first activation ID can return `ALREADY_EXISTS`
before a new attempt starts. If the reply is lost, look up the command and
the original attempt. Do not invent another retry ID or refresh a stale
precondition. A user who edits a newly loaded view is creating a new command.

The [six-client recovery scenario](../testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks)
checks that a stale edit still aborts on the selected second attempt.
Each attempt has its own transaction and ownership proof. The command ID
and fingerprint remain identical. Copy C response fields inside the
callback before releasing the call.

Recovery snapshots are bounded before dispatch. Java, .NET and Node retain
independent copies of selectors, abort fences and stale-edit preconditions.
At most 128 expected-version entries can be submitted. An oversized collection,
text field or encoded request fails locally. Editing a caller-owned buffer
after submission cannot change the key or precondition used for recovery.
Go bounds the request graph before traversing its shape. The
[wire limits](../protocol/transactions.md#bounds-presence-and-encoding) also
apply to callers supplying their own transport.

Use `GetEffect` for the current disposition and `ListEffectHistory` to page
through retained attempts. Each page requires the original command and effect
association and current authorization. Browser callers have the narrower
[HTTP result projection](../development/transaction-http-v1.md#original-request-facts).

Effect management is explicit: `PlanEffectMutation` prepares finite checked data;
`MutateState` applies that exact plan and its original record version, policy
digest, action, reason and operation ID; `GetStateOperationReceipt` recovers the
original plan and receipt with a fresh current read publication. A prepared plan
remains an unknown mutation outcome and supplies no authority or provider proof.
The host rechecks current rights, the original row and physical attempt retirement.
Recovery accepts an expired historical plan when the recorded completion belongs
to its original finite window. Redrive scheduling, administrator declaration and
provider confirmation remain distinct typed receipt facts. Missing historical
record versions remain readable and cannot authorize a new plan.

Rust and Node transaction calls use the existing connection, credential, monotonically
decreasing deadline and physical request/response lease. The protocol ceiling is
2 MiB per request/response; configured client ceilings can be lower. Before native
conversion, owned model collections are bounded. Before Protobuf decoding, the
exact descriptor schemas reject malformed UTF-8, invalid full-width integers,
duplicate singular/oneof/map fields and excessive graphs. The original lease
reserves an additional 8 MiB graph allowance and 384 KiB recovery allowance;
active calls also share the existing configured byte ceiling. Capacity stays
charged until the original transport body retires. Shutdown closes admission
and waits for physical calls, sockets and executor work to retire. Node settles a
transaction await after the original HTTP/2 stream closes and returns its lease;
a later cancellation or audit error retains any validated durable observation.
Each failure's `transactionIdentity` contains the original key/preconditions and
its optional `observedTransaction` contains bounded receipt data without copying
the application body. An `AbortSignal` stops the local wait; explicit recovery
uses a fresh signal and the original identity.

.NET uses that same physical connection and reserved recovery admission, with
a 2 MiB wire ceiling, 8 MiB graph and 4096-node ceiling, bounded repeated fields
and metadata maps checked before native allocation. Its transaction deadline
is the minimum of the configured timeout, call timeout and original embedded
wall deadline. The canonical request and independent recovery data are copied
before the first asynchronous admission wait, so subsequent caller mutations
cannot replace a client key, attempt fence or stale-edit precondition. A later
audit failure retains validated bounded receipt data in `TransactionFailure`;
`CancellationToken` remains a local wait scope. Explicit recovery uses a new
live token and the original identity. C# `ulong` values and optional fields
retain their full width and presence.

Java preserves unsigned 64-bit values in `long` using unsigned comparisons and
formatting. Its immutable Protobuf request captures input, metadata and stale-edit
preconditions before dispatch; response buffers are read-only. The transaction
marshaller checks the exact descriptor before native parsing, including a shared
4096-node limit, 128-entry pages, 256 linked retention IDs, metadata limits,
duplicate fields/maps and strict UTF-8. The call uses the existing physical
owner, connection and finite executor/shutdown path. A cancelled future leaves
durable recovery explicit and uses a new live call for lookup.

C preserves unsigned generations and times in `uint64_t`. Its charged call arena
contains the original request snapshot and decoded response, with an 8 MiB
configured maximum. An exact descriptor walk checks wire fields before nanopb
allocation. Configured wire ceilings can be lower than the 2 MiB transaction maximum;
the existing stateless method limits remain in force. Cancellation or stop closes
the shared physical connection before callbacks, and dispatched unfinished calls
remain unknown. Recovery stays explicit on a live owner.

The TypeScript package root exposes the pure `transaction` models, including
`bigint` uint64 values. Privileged RPC transport remains under the Node export.
Browser command/query/recovery execution must use the purpose-built authenticated
HTTP boundary rather than private management RPC.

Regenerate models with the repository's Buf, Rust and Go formatters. The
[toolchain manifest](../../tools/toolchain.toml) pins Buf 1.75.0, Rust 1.97.1 and Go 1.27.5.

```bash
python3 tools/transaction_client_models.py --check
python3 tools/transaction_client_conversions.py --check
python3 tools/transaction_client_rust_shapes.py --check
```

The six clients use a common operation profile. The [installed client
walkthrough](../learn/install-a-transaction-client.mdx) selects the SDK without
a guest compiler. Compare the [client and guest executions](../testing/installed-transaction-recovery.md#check-the-executed-guest-and-client-combinations)
separately. The [browser application](../../examples/stateful-reference/README.md)
uses only the purpose-specific HTTP routes.

The real-node command, query, stale-edit, rejection and lost-response probes
share the `examples:transactional-aggregate/api@1.0.0` fixture contract. Set
`LSF_401_AGGREGATE_SERVICE` and `LSF_401_AGGREGATE_ROUTE` to the installed
service and command route of the selected signed aggregate. If the query is
installed on a separate route, set `LSF_401_AGGREGATE_QUERY_ROUTE`. Use the
matching namespace, incarnation, publication and original command or view
values for each scenario. Omitting all three variables selects the original
Java fixture. Each client uses a distinct command key.

For the fresh-query probes, set `LSF_401_QUERY_EXPECTED_COUNT` to the
fixture's expected committed count as a canonical unsigned decimal string.
The existing two-update fixture defaults to `2`. Keep the original minimum
view token and independently supplied expected view when selecting a different
signed aggregate.

For the caller-scope refusal probe, set `LSF_401_SCOPE_TOKEN` to the other
caller's credential. Use the same namespace, incarnation, publication, command
key and operation as the original successful request. Set `LSF_401_OPERATION`
when the operation differs from `update`. Set `LSF_401_ENTITY` when the original
command is entity-scoped.

### Recover a result as an authorized delegate

A support user can recover one command through `LookupCommand` when the
operator has [installed a result delegation](../protocol/state-management.md#delegate-a-result-read).
Use the delegate's own credential. Set `sharedRecoveryScope` on the command
selector to the installed name, for example `order-support`. Keep the
original tenant, namespace, incarnation, operation, entity and client key.
Supply the current authorization publication. The owner and delegate
subjects come from the node configuration.

An omitted selector uses your own caller scope. An unapproved selector,
a different entity or a withdrawn grant must fail. Stop there. A failed
lookup cannot authorize an edit, retry or cancellation. In particular,
never substitute a different identity or a refreshed precondition.
The [six-client scenario](../testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks)
checks that both the original commit and the original rejection survive
delegated recovery, then verifies permission removal.
