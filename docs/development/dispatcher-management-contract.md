---
title: Dispatcher management contract
---

# Dispatcher management contract

The installed dispatcher has one explicit node scope. The three methods in
`latent.control.v1.DispatcherService` are `InspectDispatcher`,
`ControlDispatcher`, and `GetDispatcherOperation`. Authentication supplies the
node operator and stable actor tenant. Knowing an epoch, operation ID, receipt
or namespace does not supply control authority.

Inspection reports the current logical pause/control state and actual ownership
counters. Durable effect counts carry their last native observation time; the
response does not claim an atomic observation across different owners. Pending
control and restored-history review keep admission paused. Pause closes new
provider admission, while already accepted claim/send/cleanup may finish.

The durable observation includes dispatching effects and unresolved payload bytes
once the native scan completes. It also includes the age of the oldest unresolved
effect when that observation has clock continuity. The CLI writes these optional
unsigned values as decimal strings and uses null when a value is unavailable.

Control carries one original operation ID, action, and positive owner epoch and
revision. The revision must have a representable successor. Its durable receipt
retains the authenticated actor, original action, before/after generation, exact
receipt digest, clock facts and committed disposition. Publication of a pause or
resume describes logical admission and supplies no physical-retirement proof.

After a lost response, receipt lookup carries the exact original control request.
Current node-operator access is required before lookup and delivery. Historical
lookup does not publish an old resume, refresh a precondition, or clear restore
review. Generic resume rejects pending/uncertain controls, quarantined owners,
unproven clock continuity, and restored-history review.

Each response carries an independent audit acknowledgement. Typed node audit
records retain the original epoch, actor tenant and revision, without business
payloads, credentials or provider targets. New audit fields are absent on
historical records; their existing canonical bytes remain unchanged. Explicit
null, unrelated target hybrids and reassigned terminal identities fail closed.

`sdk/profile/transaction-requirements-v1.json` records exact dispatcher and
supporting common/audit protobuf source digests. WIT host and preparation profile
digests remain independently versioned. This definition milestone and its pinned
Protobuf compiler check do not establish real-node management qualification;
the native gateway and CLI are qualified separately by their executable tests.

The gateway installs a sealed management handle from the existing dispatcher
and verifies that it uses the same protected engine. It captures the original
node-operator decision and global recovery reservation before returning the
operation future. The native writer holds policy, dispatcher lifecycle and the
original reservation's currentness fence through logical acceptance, then
releases those locks before committing the receipt. Receipt lookup uses the
same engine's reserved recovery reader. Accepted worker completion and response
frames retain the original request owner after the caller disappears.

The standalone state host attaches that existing dispatcher handle before
publishing readiness and registers `DispatcherService` on the same private
management transport. Node inspection is available before any signed
application operation is installed. Empty application bindings still cannot
resolve namespace selectors. Application command admission still binds the original caller. Named
management effect-recovery selectors may be explicitly installed in
`state.recoverySelections`; unknown names remain denied before native admission. Durable audit and trusted node-operator
identity remain required for dispatcher calls.

The same finite private RPC reserve used for cancellation/status also admits
exact maintained Phase 4 recovery methods while ordinary command/query RPCs
retain their slots. Response destruction releases that original reserve;
unknown method paths and new command/query execution remain ordinary. This
classification does not authorize a caller or raise the configured RPC,
control-job, connection, response-byte or deadline limits.

A selector table carries constraints, never a grant. For example, a protected
node configuration can declare:

```json
"recoverySelections": [
  {"selector": "order-readers", "selection": {"kind": "shared", "name": "orders-team"}},
  {"selector": "orders-worker", "selection": {"kind": "delegated", "delegation": "review-42", "service": "orders-worker"}}
]
```

Current state policies must separately authorize the authenticated principal,
exact tenant/publication, namespace/incarnation, selected recovery kind/scope
and read/action purpose. Delegated selections retain the authenticated subject, installed delegation
and target service in their distinct policy tuple. Selector strings, token rotation,
claims and knowledge of an operation ID cannot replace those checks. Omission
keeps the table empty, and application command/query admission keeps its
original-caller behavior.

Set `DispatcherConfig` to the node operator's [private CLI configuration](../reference/operator-cli.md#credentials-and-limits).
The CLI requires explicit node scope. Inspect before each change and copy the
decimal strings from `data.dispatcher.generation.ownerEpoch` and
`data.dispatcher.generation.revision`. Use a unique operation ID for each
change. A pause affects all namespaces.

```sh
latent --config "$DispatcherConfig" --phase4 --output json dispatcher inspect --scope node
latent --config "$DispatcherConfig" --phase4 --output json dispatcher pause \
  --scope node --operation-id "$PauseOperationId" \
  --expected-owner-epoch "$OwnerEpoch" --expected-revision "$Revision"
```

If the response is lost, recover the original receipt with the exact pause
ID, action, epoch and revision. This call submits no new mutation.

```sh
latent --config "$DispatcherConfig" --phase4 --output json dispatcher operation \
  --scope node --operation-id "$PauseOperationId" --original-action pause \
  --expected-owner-epoch "$OwnerEpoch" --expected-revision "$Revision"
```

Review outstanding work and authority. Inspect again and use the fresh
`ResumeOwnerEpoch` and `ResumeRevision` for the resume.

```sh
latent --config "$DispatcherConfig" --phase4 --output json dispatcher resume \
  --scope node --operation-id "$ResumeOperationId" \
  --expected-owner-epoch "$ResumeOwnerEpoch" --expected-revision "$ResumeRevision"
```

For the full sequence see [transaction recovery](../operations/transaction-recovery.md#choose-operator-actions-deliberately).

Portable tests cover exact RPC validation, CLI preparation and real-engine
acceptance/denial schedules. The native gateway schedules use authenticated
contexts, the installed dispatcher, its protected engine, global recovery
capacity and the actual audit journal. They exercise original policy capture
before polling, revoke/reallow without reviving an old decision, current access
to the unchanged historical receipt, and audit closure preventing mutation.
An accepted audit conclusion followed by a durable journal query supplies the
readiness witness before another critical operation; the tests do not infer
readiness from the caller having received an error.

For the authenticated CLI, see [inspect unresolved effects](../operations/transaction-recovery.md#inspect-unresolved-effects-before-retiring-a-publication)
and [choose operator actions](../operations/transaction-recovery.md#choose-operator-actions-deliberately).
[Older-history restore](../operations/transaction-recovery.md#stage-and-review-an-older-history-restore)
keeps dispatch paused during reconciliation.

## Command and result access

The standalone private transport composes application `InvokeCommand` and
`Query` with the same installed state runtime and activation manager. A typed
selector must match the exact resolved admitted operation, namespace,
incarnation, entity and mode. The normal backend's captured WIT signature
canonicalizes the input before a command claim. Original expected versions and
explicit abort retry fences are retained; opaque selectors create no grant.
Direct RPCs use original-caller application scopes and a 64 KiB result
representation preflight within the existing native response
reservation. Management remains on its original backend. `LookupCommand` and
`LookupCommit` use the installed current authorization publication and the
existing read-only result admission. They check original command, attempt and
receipt associations and current original-source/result permission without
preparing a component, executing a guest or submitting a business mutation.
[Inspect the commit and effect separately](../operations/transaction-recovery.md#inspect-the-commit-and-effect-separately).
A committed command can still have an unresolved delivery.

Result admission selects the existing recovery native partition. Authorized
result metadata work uses the protected store's recovery read lane; ordinary
command namespace reads retain their ordinary lane. The response retains its
original native owner and current delivery fence through physical frame drop.
Manager activation quotas still apply, so this slice does not promise progress
when those quotas are exhausted. The native tests prove reserved native capacity
under ordinary slot pressure and preserve the original finite deadline.

The transaction conversion receives the node's configured admission ceiling
for state reads, writes and staged effects. The generic invocation endpoint
continues to reject these dimensions. Both paths keep the normal authenticated
target, lineage, retained-message bounds and original arrival deadline. Query
and command RPC payloads are checked before projection against the 64 KiB
representation limit and the original native response reservation.

`latentd`'s `transaction_rpc_probe` example consumes an already signed,
installed Java aggregate on a private loopback endpoint. Protected credential
files identify the actual original caller and a foreign tenant caller. It
checks missing/foreign identity refusal for both query and command, a fresh
query, one command with the original absent-key precondition, explicit replay
of that unchanged command, and a final query at the acknowledged commit view.
It requires exactly one original durable command/effect and a final count of
one. It also checks original command and commit lookup, rejects a foreign
caller and wrong original attempt/receipt associations, and compares retained
source, commit, fingerprint and payload with the first result. The probe
provisions no authority and runs no compiler. To exercise the installed
clients and check the original command and commit IDs, follow
[the external SDK recovery procedure](../testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks).
