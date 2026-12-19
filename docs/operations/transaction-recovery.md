# Recover a transaction and inspect deferred work

Use the beta operator CLI with a node configured for transactions.
The node needs the protected
store, signed transaction companion, installed deployment and current namespace,
result-read and effect permissions described in
[installed transaction RPCs](../development/installed-transaction-rpc.md).
The six [transaction clients](../development/transaction-clients.md) expose the
same original-identity recovery boundary on their existing transports.
To create a test namespace and submit its first browser command, see
[Run a stateful order draft](run-stateful-order-draft.md).

Check the [installed recovery guide](../testing/installed-transaction-recovery.md)
for native action inputs, original source identities, destination custody
and the tested guest and client combinations.

## Select credentials for each action

Set these shell variables to paths to [private CLI configurations](../reference/operator-cli.md#credentials-and-limits).
Use a separate profile for each authority. Keep tokens out of command lines.

| Variable | Use |
| --- | --- |
| `OperatorConfig` | Read or manage the selected namespace. Planning and applying an effect action each require the corresponding current permission. |
| `InvokeConfig` | The application caller for commands, queries and original results. Keep the same subject and recovery scope. Effect reads also need `inspect-effect`. |
| `DispatcherConfig` | The node operator authorized to inspect or control the dispatcher. This control affects the whole node. |
| `NodeConfig` | The node's protected service configuration for offline `latentd` commands. Never pass it to an application client. |

The `latent` examples request JSON. Read fields under `data` on
a successful call. Preserve decimal strings and padded base64 tokens exactly.

## Restart with retained state

In a toolkit workspace, `dev down` stops the supervisor and leaves its private
state in place. Start the same workspace with its original runtime selection
and configuration. Keep the protected state, checkpoint, and audit history
together when using a persistent Linux installation. [Workspace lifecycle](../development/windows-developer-workflow.md#implemented-controller-contracts)

A rapid restart after a clean stop can report the
`admission-restart-clock-floor` reason at `supplyChainCatalog`. The previous admission authority reserved a short
[clock lease](../reference/standalone-node.md) on disk. Confirm the old
process has exited, allow the full configured `supplyChain.clockLeaseSeconds`
(default five seconds) to pass on a trusted host clock, then start the
same installation again. If the refusal persists, check time continuity
and the retained admission ledger before proceeding. No edit needs to
be submitted again to restart the node.

If `dev status` reports `stateClock` with `permission-denied`, check the
[signing policy and its validity window](../reference/publisher-trust.md).
Never change the
machine clock or remove an existing
[checkpoint](../development/transaction-checkpoint.md) to force startup.

After a rootless upgrade refuses retained-state preflight, use the verified
candidate bootstrap to run the still-selected original release as the original
ordinary user. Set `LSF_ROOT` to the existing rootless installation directory.

```bash
python3 -I ./lsf-install.pyz run-local --directory "$LSF_ROOT" --original-after-refused-upgrade
```

Check the original node's authenticated readiness and keep the refused upgrade
journal. Stop the original node cleanly before using `--resume` with the same
verified candidate and profile. [Native upgrade and recovery](../../packaging/linux/INSTALL.md#reinstall-upgrade-and-recovery)

## Observe state store pressure

Run `latent --config "$OperatorConfig" --output json node get "$NodeId"` and
read the fixed `state-store-` entries in `data.inventory.topology.entries`.
The inventory reports the backing-file length and configured cap, storage workers,
and ordinary and recovery queue, accepted-job and retained-byte occupancy.
The file length is an engine observation. Underlying filesystem space is a
separate constraint. Ordinary retained bytes include the resident engine
allocation. Accepted jobs keep their charge until their physical owners
retire, even after a client disconnects.

The logical counters describe the most recent committed table on this node.
Each row exposes `activeCount` and `configuredCount`. When the writer is busy
or its outcome is uncertain the observation can be unavailable. Treat a
missing count as unknown.

| Entry after `state-store-` | How to read it |
| --- | --- |
| `logical-rows` | All committed records against the hard row limit |
| `logical-bytes` | Encoded keys, values and outstanding logical reservations against the hard byte limit |
| `ordinary-row-budget` | Subtract active from configured for rows still available to ordinary growth |
| `ordinary-byte-budget` | Subtract active from configured for bytes still available to ordinary growth |

While the dispatcher owns the store, ordinary growth leaves two rows and
8,274 logical bytes for a pause and its original operation receipt. This
margin is inside the hard limits. For example, 42 committed rows in a
44-row store can already use the full ordinary row budget. An existing
pause may occupy part of that margin. A resume must still leave space for
a future pause. Inspect the original operation before deciding whether
any work is safe to resume. These observations grant no space or permission.

The engine refuses an ordinary value that exceeds the store's configured
physical limit before staging its write. A recovery slot reserves work
capacity. A recovery write still depends on the store's actual I/O and space.
If the command response was lost, inspect its original identity before
deciding what to do next.

## Run a command once

For the precompiled example shipped with the native server, use the
[native counter instructions](../installation.md#check-a-native-counter-after-installation).
The following commands target the six-language aggregate and its event binding.
Install the signed aggregate's `query` and `update` operations with their
configured routes. Create the namespace with the authorized operator and the
signed schema, then restart the node so it binds the installed operations to
that namespace.

```bash
latent --config "$OperatorConfig" --output json --phase4 state create \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" --operation-id "$CreateOperation" \
  --expected-generation 0 --configuration "$NamespaceConfig"
```

From the invocation credential profile, read the current count and retain the
original key version if you intend to edit it. Keep the query budget read-only.

```bash
printf '%s\n' '[]' |
  latent --config "$InvokeConfig" --output json --phase4 transaction query \
    --service "$Service" --contract examples:transactional-aggregate/api@1.0.0 \
    --function query --route "$QueryRoute" --namespace "$Namespace" \
    --incarnation "$Incarnation" --input - --budget "$QueryBudget"
```

For this aggregate, the expected versions file is a JSON array with one entry
for the state key at `aggregate/count`. Base64-encode that key and put it in the
entry's `key` field. Decode the query payload's base64 `data` as JSON and encode its
original `key-version` byte array as base64 for the entry's `version` field.
If the query observed an absent key, set the entry's `absent` field to true and
omit `version`. Use one application-generated `ClientKey` for the edit and retain
the exact input and expected versions.

```bash
printf '%s\n' '[{"delta":1,"reject":false}]' |
  latent --config "$InvokeConfig" --output json --phase4 transaction invoke \
    --service "$Service" --contract examples:transactional-aggregate/api@1.0.0 \
    --function update --route "$CommandRoute" --namespace "$Namespace" \
    --incarnation "$Incarnation" --client-key "$ClientKey" \
    --expected-versions "$ExpectedVersions" --input - --budget "$CommandBudget"
```

For modest test fixtures, the query budget can set `cpuFuel` to 400000000,
`memoryBytes` to 67108864, `wallTimeLimitMillis` to 15000 and `stateReadBytes`
to 1048576. The command budget can add `stateWriteBytes` of 1048576 and
`effectCount` of 1. Keep both within the installed policy.
Take the commit receipt's `committedVersion.data` for a later query's
`--minimum-view-version`. If delivery fails, use the original key to recover
the command before choosing another edit.

## Preserve the original command

The [commit and recovery diagram](../assets/transaction-command-recovery.svg)
shows why the original command outcome and a deferred provider result must be
inspected independently. Its successful-commit path does not turn a lost reply,
unknown record or cancelled waiter into proof of an abort.

Before dispatch, retain the original client key, operation, namespace incarnation,
canonical input bytes, entity and stale-edit preconditions. After response loss,
keep any validated command/attempt/transaction IDs and commit receipt. A local
timeout, cancelled future or disconnected HTTP stream leaves accepted work
uncertain until durable evidence establishes its outcome.

For a command submitted by an installed developer scenario, you can
[inspect the saved attempt](../development/installed-transaction-rpc.md#inspect-a-settled-command)
from the same workspace after recovery. For any authorized application,
inspect the namespace and original key with the configured node CLI.

```bash
latent --config "$OperatorConfig" --output json --phase4 state inspect \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication"
latent --config "$InvokeConfig" --output json --phase4 transaction lookup \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" \
  --operation "$Operation" --client-key "$ClientKey"
```

Use the actual installed authorization publication and original identity values.
If the command supplied an entity or approved shared recovery scope, preserve
those selectors with `--entity` or `--shared-recovery-scope`. An explicit
`--attempt-id` selects a real retained historical attempt; it does not create one.
Lookup reads the protected recovery lane without invoking the guest.

Check `data.command.retention` in the JSON reply. While the result body is
available, `remainingRecoveryMillis` counts down to its original deadline.
After body expiry the same lookup can return only the receipt and metadata.
Its interval then refers to the later identity deadline. Check
`payloadAvailable` and both absolute deadlines before comparing samples.
The CLI represents the interval as a decimal string. A missing or null
interval gives no timing estimate. Allow for transit time and changes to
permissions. A pending effect can still pin its own payload after the
command response expires.

| Observation | Next step |
| --- | --- |
| Committed | Recover its original result or receipt. Obtain a new authorized query before choosing a new edit. |
| Rejected | Treat the business rejection as terminal for this command. Its staged writes and intents were discarded. |
| Aborted with a host-issued durable fence | Preserve that exact proof. A separate explicitly chosen new attempt must satisfy the original fingerprint and retry contract. |
| In progress, recovery required or unknown | Keep the original identity and restore the required connectivity/authority. Do not infer an abort or resubmit. |
| Expired result body | Inspect retained identity/receipt metadata where permitted. Expiry does not undo a commit or authorize another command. |

Lookup always requires current result-read authority. A namespace ID, retained
receipt or old publication is not a credential. Revocation or unavailable history
can prevent reading a result without proving that it never committed.

An explicit retry racing another identical retry may return that attempt's
original pending or terminal association after a definite claim conflict. It
still requires current result-read authority as well as command admission;
permission to submit does not imply permission to receive a retained result.
This bounded lookup neither starts another guest nor retries uncertain storage
I/O. Keep the original command, abort fence, retry request and fingerprint.

## Recover an original inbox delivery

Install the transactional [JetStream trigger profile](../runtime/nats-triggers.md)
with an input stream and protected input credentials separate from the outgoing
effect publisher. [Enroll the original logical source](../testing/installed-transaction-recovery.md#enroll-a-transactional-inbox-source)
before accepting deliveries. Keep its stream incarnation, logical processing
scope and enrolled namespace identity across compatible deployments.

After an uncertain broker acknowledgement, stop the node and use the protected
configuration for the same binding and publication. Put the following request
in a private JSON file, substituting the original publication and binding IDs.

```json
{
  "publication": "original-signed-publication",
  "request": {"action": "inspect-inbox-broker", "binding": "original-input"}
}
```

```bash
latentd transaction-recovery --config "$NodeConfig" \
  --credential-file "$OperatorCredentialFile" --tenant "$Tenant" \
  --request-file "$InboxInspection"
```

Compare `deliveredStreamSequence` with `acknowledgementFloorStreamSequence`
and `latestDeliveryHistory`. A retained commit or business rejection confirms
the node's original disposition. The broker progress confirms settlement
separately. If the broker redelivers that sequence, the authorized input route
can recover the same disposition and settle it without another business edit.

To observe a redelivery, use an isolated test stream with one committed,
unsettled edit. Record its sequence and effect IDs. Resume the original
consumer on a fresh node with access to that retained history. After one
redelivery, shut down cleanly and compare the local trigger report with a
second broker inspection. Expect `executions` to be 1, `backendStarts` to
be 0 and `recoveredTerminalDeliveries` to be 1. Check that the effect IDs
are unchanged. If `acknowledgement` is still `uncertain`, keep the original
identity and inspect again. These counters restart with the node. The
[ordinary stateless trigger](../runtime/nats-triggers.md#transactional-inbox-status)
can run its guest again on redelivery.
For a retained attempt, compare `selectedDelivery.retention` (or
`latestDeliveryRetention` for the latest broker delivery) before and after a
restart. The fields are unsigned decimal strings. `attemptGeneration` and
`effectCount` identify the attempt and how many effects it committed.
`resultExpiresAtUnixMillis` limits response replay. The longer
`identityExpiresAtUnixMillis` records the original protection window.
The node can still identify a duplicate and settle its original disposition
after the response body expires. Never use a local clock comparison to
authorize a retry, delete a record or acknowledge a message. The node checks
clock continuity, live ownership, source history and linked retention.

To inspect an earlier delivery after the broker has advanced, include its
original `streamSequence` as a positive decimal string in the same request.
The response includes the current `brokerProgress` and the selected sequence
and disposition under `selectedDelivery`. The broker range comes from
`streamFirstSequence`, `streamLastSequence` and `streamRetainedMessages`.
`streamPosition` shows whether the selected sequence is before the retained
range, within the observed range or beyond the observed end. A position within
the range alone cannot confirm that an individual message is still available.
The node holds a delivery outside that range before guest admission or
acknowledgement. Resolve an unconfirmed disposition under its original
identity. A retained expiry marker reports `retention-expired`. It confirms
the identity was retired under an approved policy and supplies no settlement or
replay authority.

When JetStream is unavailable, use `inspect-inbox-delivery` with that binding
and sequence. It reads the enrolled source's retained disposition from the node
store. Read broker settlement separately when the broker is available.

For a protected restart during review, set `transactionalTriggers.startPaused`
to true. On a running native node that uses transactional inputs and has no
development outbound-stream controls, the local service operator can send
`SIGUSR2` to pause intake and `SIGUSR1` to resume it. Check the
`inbox-control` record for `accepting` and `activeDeliveries`. A pause
stops new pulls between poll steps while the current delivery finishes
with its original owners.

`inboxHoldCount` counts bindings with an observed unsettled delivery in the
current configuration epoch. `inboxHolds` includes the most recent hold for up
to the first 16 of those bindings in configuration order. Successful delivery
on another binding leaves the observation available. Confirmed settlement of
the same stream sequence clears it. These observations are local to the current
node process. Use the inspection commands to check durable disposition and
current broker progress, including after an `acknowledgement-unconfirmed` hold.

An unconfirmed or pending outcome requires resolution under the original
identity. Use the [explicit inbox retry procedure](../testing/installed-transaction-recovery.md#enroll-a-transactional-inbox-source)
only when inspection returns the original durable technical-abort selector.
If the exact delivery retained an `invalid-argument` technical abort and an
operator has confirmed the input should be discarded, use
[`review-inbox-poison`](../testing/installed-transaction-recovery.md#review-an-invalid-inbox-delivery).
The returned review authorizes terminal acknowledgement on qualified redelivery.
Check broker progress separately to confirm settlement.
After restoring older history, complete its separate inbox reconciliation
before resuming delivery.

## Inspect the commit and effect separately

When an actual commit receipt or effect ID was returned, read it explicitly:

```bash
latent --config "$InvokeConfig" --output json --phase4 transaction commit \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" \
  --operation "$Operation" --client-key "$ClientKey" --receipt-id "$ReceiptId"
latent --config "$InvokeConfig" --output json --phase4 transaction effect \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" \
  --operation "$Operation" --client-key "$ClientKey" --effect-id "$EffectId"
```

Retain any original entity/shared scope selectors here too. The effect getter
checks the durable command/attempt/commit association and current `inspect-effect`
permission. It returns bounded metadata, not the payload or dispatch authority.
Command commitment and provider delivery are separate facts. A retained Pending
or uncertain effect does not become acknowledged because its delivery horizon
or the command's response body expired.

To see how an effect reached its current disposition, request one history page
with the same command and effect selectors:

```bash
latent --config "$InvokeConfig" --output json --phase4 transaction effect-history \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" \
  --operation "$Operation" --client-key "$ClientKey" --effect-id "$EffectId" \
  --limit 16
```

For another page, pass `data.page.nextCursor.data` as `--cursor` with the same
selectors. Stop when `data.page.exhausted` is true and the cursor is null. Each request checks
current authority, including when history contains an earlier uncertain attempt
followed by a broker acknowledgement. [Management paging](../protocol/state-management.md#command-commit-and-effect-inspection)

A browser uses the application's configured result route. Send a GET with the
original `Idempotency-Key` to recover the command. To check one of its effects,
send the same GET with the returned `Effect-Id` as well. The response exposes
the effect ID, disposition and dispatch attempt under current `inspect-effect`
permission. An unavailable result or a query that failed to return a view is
insufficient grounds for another edit. [Transaction HTTP](../development/transaction-http-v1.md#original-request-facts)

## Inspect unresolved effects before retiring a publication

With the node stopped, use the protected **transaction-recovery** command and
the original signed publication's current namespace-inspect grant. Set the outer
request's `publication` to that installed publication. The first request uses
this action.

```json
{"action":"inspect-publication-effects"}
```

Save the complete request to `Request` with your publication and use the
credential file provisioned for this offline operator.

```bash
latentd transaction-recovery --config "$NodeConfig" \
  --credential-file "$OfflineCredential" --tenant "$Tenant" \
  --request-file "$Request"
```


Each result lists at most 16 unresolved effects with their original command,
attempt, commit, binding, disposition and decoder profile. When `nextCursor`
is present, send it as `cursor` in the next request for the same publication.
A changed view, checkpoint generation or reviewed selection returns a
conflict. Start again at the current view before drawing a retirement decision.
Use each original effect's current status and separately authorized recovery
plan for any disposition change.

## Choose operator actions deliberately

To stop new dispatch while investigating an outage, use the authorized
node-scoped dispatcher control. Run the first command, then take `OwnerEpoch`
and `Revision` from `data.dispatcher.generation.ownerEpoch` and
`data.dispatcher.generation.revision`. Retain the original values with your
unique `PauseOperationId` before submitting the pause.

```bash
latent --config "$DispatcherConfig" --output json --phase4 dispatcher inspect --scope node
latent --config "$DispatcherConfig" --output json --phase4 dispatcher pause \
  --scope node --operation-id "$PauseOperationId" \
  --expected-owner-epoch "$OwnerEpoch" --expected-revision "$Revision"
latent --config "$DispatcherConfig" --output json --phase4 dispatcher inspect --scope node
```

Use `data.published` from the pause response and `data.dispatcher.paused`
from the next inspection to confirm the pause. The snapshot exposes claims,
active jobs and physical owners independently. Use those fields to inspect draining work. If the pause response
is lost, recover it using the original generation and operation ID.

```bash
latent --config "$DispatcherConfig" --output json --phase4 dispatcher operation \
  --scope node --original-action pause \
  --operation-id "$PauseOperationId" \
  --expected-owner-epoch "$OwnerEpoch" --expected-revision "$Revision"
```

Resume after reviewing current authority and outstanding work. Use a new
operation ID and the owner epoch and revision from a fresh inspection.

```bash
latent --config "$DispatcherConfig" --output json --phase4 dispatcher resume \
  --scope node --operation-id "$ResumeOperationId" \
  --expected-owner-epoch "$ResumeOwnerEpoch" --expected-revision "$ResumeRevision"
```

Restored histories require their own reconciliation and resume workflow.
[Dispatcher control contract](../development/dispatcher-management-contract.md)

Use the operator's current authority and the effect's original command selector
to plan a terminal disposition. Set `RecordVersion` to the exact
`data.effect.recordVersion.data` from `transaction effect` and `PolicyDigest` to
`data.namespace.namespacePolicyDigest` from `state inspect`.

```bash
latent --config "$OperatorConfig" --output json --phase4 state plan-effect \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" --operation "$OriginalOperation" \
  --entity "$Entity" --client-key "$OriginalKey" --effect-id "$EffectId" \
  --operation-id "$ActionId" --action terminate --expected-version "$RecordVersion" \
  --expected-policy-digest "$PolicyDigest" --reason "$Reason"
```

Set `Plan` to the returned `data.plan.encodedPlan.data` and submit it once. If the
response is lost, read the receipt with the same plan.

```bash
latent --config "$OperatorConfig" --output json --phase4 state apply-effect \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" --plan "$Plan"
latent --config "$OperatorConfig" --output json --phase4 state effect-operation \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --authorization-publication "$Publication" --plan "$Plan"
```

The [effect mutation contract](../development/effect-management-plans.md)
describes the separate operator grants, redrive and reconciliation, and which
receipts establish provider acknowledgement. Application callers use the
[authenticated transaction HTTP boundary](../development/transaction-http-v1.md).

For restore or retirement, preserve the coupled catalog/store/receipt history
and physically drain current owners before transferring custody. Older-history
restore preserves the business incarnation, advances the recovery epoch and
keeps dispatch paused for explicit review. Acquire a fresh authorized view
before choosing a new edit. The original command key stays with its history.
Readiness does not override an operator's durable pause. Follow the
[protected checkpoint](../development/transaction-checkpoint.md),
[snapshot custody](../development/protected-snapshots.md) and
[state/effect retention rules](../architecture/state-and-effects.md#incoming-identity-formats-and-linked-retention).
The [container backup helper](local-storage-recovery.md) copies only its fixed
`config`, `data` and `cache` roots. It refuses a checkpoint root outside
`/var/lib/lsf/state-checkpoint` or incomplete transaction storage. Its receipt
covers a stopped copy. Use the reviewed restore and reconciliation process
above before serving an earlier history or resuming delivery.
Code rollback cannot reverse an external action.

## Recover a fixed aggregate migration

Use the protected native command on a stopped node. Quiesce the single
namespace and normally drain unresolved external work while its original
publication remains authorized. Select the compatible reader as the current publication
with schema-migration permission. Include the signed V2 writer and all
required original decoders in `decoderSources`. Take a verified `snapshot`
and keep its path, snapshot digest and manifest digest.

1. Use the paused namespace's inspected view, a new operation ID and both
   checkpoint digests in `stage-migration`. Set `targetWriter` to the signed
   writer's publication ID. Use the same fields in `complete-migration`
   after the stage succeeds. Keep the compatible binding installed throughout.
2. After an interruption or lost response, use `inspect-migration` with that
   operation ID and the same authorized operator subject. `staged` identifies
   the original interrupted migration. `completed` confirms the fixed rewrite
   and leaves the namespace paused. Preserve the checkpoint and original
   request fields in either case.
3. Once completion is confirmed, install the reviewed V2 writer. Keep the
   namespace paused. Select the writer as current, move the compatible
   publication to the decoder list and keep the same set of packages.
4. Use a separate `resume-migration` operation with current resume authority.
   Supply the inspected current view as `expectedView` and the original
   stage view as `migrationExpectedView`. Confirm the receipt before starting
   normal ingress and load a fresh application view.

### Carry unattempted effects across the writer change

On the original installation you can keep unattempted intents through the
rewrite. Before stopping the runtime, pause the dispatcher with its current
generation, recover the original control receipt and wait for physical
owners to retire. Record its `receiptId`. Inspect the original publication
while it is still authorized. The selected compatible publication's pending
count covers only that publication. Check the full retained format inventory
as well.

Supply that exact digest as `pendingPause` on stage, completion and migration
resume. Use `targetWriter` on stage and completion. Keep the same checkpoint,
original packages, destination profiles and dispatch policies. The node
checks every outstanding record for the original namespace, no claim or
attempt, no send, and no retry or delivery history. Missing decoders, a
superseded pause, an uncertain clock or a restored history refuse this path.
Reconcile attempted work separately.

Resuming the namespace leaves the dispatcher paused. Verify the retained
command, rejection and pending effect identities under current permissions.
Effect status and history can cross this schema change only while the
installed namespace is active and the completed migration still matches its
incarnation and history epochs. A changed schema label alone cannot authorize
the read. Cancellation still requires the command's original schema.
A replacement publication cannot take over an older effect. With only the
new writer installed, the previous sender is absent. Resuming in that state
can leave the old effect `policy-blocked` with zero dispatch attempts while
new work proceeds. Do not retry the business command.

To drain an authorized HTTP service source after the fixed migration, keep
the dispatcher paused. On the V2 command's `deferredHttp` set
`dispatchAuthority` to `{"formatVersion":1,"mode":"signed-service-integration"}`.
Add one `retainedDispatch` object. Copy these four values from the original
V1 operation and its signed requirement.

| Field | Original input |
| --- | --- |
| `publication` | `publication` of the sending operation |
| `componentDigest` | Signed component digest |
| `companionDigest` | Signed transaction binding digest |
| `requirementsDigest` | V1 `deferredHttp.requirementsDigest` |

Keep both signed publications admitted. Check that the current service policy
still explicitly permits the original publication on the same endpoint.
Start the installed writer, inspect both pending identities, then resume
dispatch explicitly. Verify each effect and its provider receipt separately.
Remove the extra selection on the next stopped configuration change after
that source drains. See [the installation limits](../development/deferred-http-installation.md#retain-a-previous-http-sender).

[Installed recovery action schemas](../testing/installed-transaction-recovery.md)

## Stage and review an older-history restore

Use the protected native recovery command on the stopped, supported Linux
installation. Keep the operator credential in its protected file and prepare
each bounded request using the
[installed recovery action schemas](../testing/installed-transaction-recovery.md).
This walkthrough uses the profile that binds review to the exact paused view
and snapshot.

```bash
latentd transaction-recovery --config "$NativeConfig" \
  --credential-file "$OperatorCredential" --tenant "$Tenant" \
  --request-file "$RecoveryRequest"
```

1. Quiesce the original namespace and let its physical owners retire. Run
   `snapshot` with the protected archive destination and retain the returned
   snapshot and manifest digests.
2. Select the exact archive, a fresh private destination store and a separate
   checkpoint directory. Run `inspect-restore` and review the loss window.
   Pass its original `windowDigest` as `windowAcknowledgement` to `restore`.
3. Select the returned `destinationIdentity` in the restored configuration.
   Install current scoped policies through the metadata-only node
   configuration with an empty state operation list. The authorized operator
   needs `namespace-review-recovery` on the selected publication and
   namespace. Stop that node before opening another offline request. Keep
   application dispatch paused.
4. Compare retained effects with current provider records. If an original
   pending effect was accepted after the backup, use `inspect-close-effects`
   to select its exact identity. Submit its reviewed plan and acknowledgement
   through `close-effects`. The resulting `closed-without-redrive` receipt
   records the operator decision and leaves the provider's history intact.
5. Run `inspect-namespace` and use its `view` as `expectedView` in `review`.
   Include the original `snapshotDigest` and `windowAcknowledgement`.
   Inspect again after approval and pass the current `view` as
   `expectedView` in a separate `resume` request. Reopen the admitted
   application with its current grants. Query the new recovery epoch before
   choosing a new edit.
