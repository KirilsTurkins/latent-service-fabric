# Installed transaction recovery qualification

The native gateway composes authenticated snapshot, restore, migration and
effect-close actions through the current protected store. Use the [operator
walkthrough](../operations/transaction-recovery.md) to recover a command or
inspect an effect. For repeatable checks, select the [focused native tests](#find-the-focused-native-cases),
[installed toolchains](#compare-the-six-installed-compilers-and-hosts) and
[guest and client campaigns](#check-the-executed-guest-and-client-combinations)
that match the actual deployment and source.

The gateway authenticates the protected-file administrator credential, exact
tenant and configured publication. It retains current publication/package
eligibility, signed companion and schema/source associations, purpose-specific
policy generations, the installed store profile, actual checkpoint floors and
the protected effect clock. Each physical writer consumes its original native
fence. It requires existing state identity, installed tenant accounting and the
state-mode file; offline requests cannot create a missing source store.

## Closed native input and output

Invoke `latentd transaction-recovery --config CONFIG --credential-file FILE
--tenant TENANT --request-file REQUEST` from the installed Development node
binary on Linux x86-64. The protected request is at most 16 KiB and has
`publication`, `request`, and optional `decoderSources`. Neither digests nor
paths convey authority. Decoder selectors are closed objects containing only
`componentDigest` and `publication`; at most three extra publications are
accepted, and neither duplicates nor the requested current publication may
appear in that list.
Current action fields are:

| Action | Fields in `request`, in addition to `action` |
| --- | --- |
| `snapshot` | `operationId`, `file: {root,name}` |
| `inspect-snapshot` | original `operationId` and `file: {root,name}` |
| `inspect-namespace` | none |
| `inspect-retained-capacity` | none. The current publication selects the namespace. Omit `decoderSources`. |
| `inspect-payload-owners` | `digest`, `sizeBytes`, `mediaType`, optional `cursor` or `reviewReclamation` |
| `inspect-retired-payloads` | optional `cursor` |
| `reclaim-retired-payload` | `digest`, `sizeBytes`, `mediaType`, exact `expectedView` and `reclaimToken` from a reviewed inspection |
| `compact-namespace` | exact `expectedView` byte array from `inspect-namespace` |
| `sweep-result-bodies` | exact `expectedView` and `expectedGeneration` from `inspect-namespace` |
| `inspect-result-maintenance` | none |
| `expire-result-body` | `commandId`, exact `expectedView` and `expectedGeneration` from `inspect-result-maintenance` |
| `inspect-inbox-source` | `binding` |
| `inspect-inbox-broker` | `binding`, optional `streamSequence` |
| `inspect-inbox-delivery` | `binding`, `streamSequence` |
| `review-inbox-poison` | `binding`, `operationId`, `expectedScope`, `expectedView`, `expectedCheckpointGeneration`, `expectedAbort` |
| `enroll-inbox-source` | `binding`, `expectedScope`, `expectedView`, `expectedCheckpointGeneration` |
| `inspect-restore` | `file`, `destinationRoot`, `destinationCheckpointRoot`, `operationId`, `snapshotDigest`, `manifestDigest`, optional `destinationStoreIdentity` |
| `restore` | the inspect fields plus exact `windowAcknowledgement` |
| `inspect-close-effects` | `operationId`, `effectIds`, `reason` |
| `close-effects` | `operationId`, exact inspected `plan`, `acknowledgement` |
| `review` | exact `expectedView`, `snapshotDigest` and `windowAcknowledgement` |
| `resume` | `operationId`, exact `expectedView` byte array |
| `stage-migration`, `complete-migration` | `operationId`, `file`, `expectedView`, `checkpointDigest`, `checkpointManifestDigest`, optional `targetWriter` and `pendingPause` |
| `inspect-migration` | original `operationId` |
| `resume-migration` | `operationId`, `migrationOperationId`, `file`, `expectedView`, `migrationExpectedView`, `checkpointDigest`, `checkpointManifestDigest`, optional `pendingPause` |
| `resume-restored-migration` | `operationId`, `migrationOperationId`, `file`, `expectedView`, `snapshotDigest`, `manifestDigest`, `windowAcknowledgement` |

If export completed but its result was lost, use `inspect-snapshot` with the
original operation ID and protected file. The current snapshot permission and
original operator identity are checked against the archive. The command
reopens the existing file, validates its contents and required artifacts, and
returns the original snapshot and manifest digests.

Digests use `sha256:` and 64 lowercase hexadecimal digits. Restore inspection
returns `windowDigest`; restore requires that exact acknowledgement. Namespace
inspection returns encoded `namespace`, `history`, current `view`, optional
`guard`, `restoreStatus`, `reviewDigest` and `publicationEffects`. When a
restore guard is present, `restoreStatus` reports its current status and the
original operation, snapshot and loss-window digests. An accepted review also
includes the original review digest. Review the selected publication's
pending, dispatching, uncertain, blocked and retry counts before retiring it.
These counts describe the authorized namespace view and leave retained work
available for drain or explicit reconciliation. Run the check while the
publication still has inspection authority. The bounded `retainedFormats` array names
each retained decoder dependency and reports its row, byte and unresolved
counts as decimal strings. One record can require more than one decoder.

For a closed single-namespace installation, `inspect-namespace` returns the
node's `storeCapacity` alongside `retainedCapacity`. Compare `rows` with
`ordinaryRowLimit` and `chargedBytes` with `ordinaryLogicalLimitBytes`.
The charge includes encoded keys, values and unconsumed reservations.
`valueBytes` counts the stored values alone. `rowLimit` and
`logicalLimitBytes` are absolute ceilings. After a successful pause the
ordinary limits can be exceeded until space is reclaimed. Recover the
original receipt before considering another control request.

Check `observedFileBytes`, `fileLimitBytes`, `growthHeadroomBytes` and
`compactionActive` separately. File growth depends on the underlying pages,
live readers and copy-on-write work. These observations confer no capacity
reservation or guarantee of free space on the device.

For a stopped installation with several namespaces, select one current
publication and use `inspect-retained-capacity` with `namespace-inspect`
permission. The node checks the protected installation, current grant, schema,
incarnation, clock and durable ledger. The response names only the selected
tenant, namespace, incarnation and generation alongside `retainedCapacity`.
This action makes no changes. It cannot certify full backup or restore
compatibility across namespaces.

Both namespace inspection and the narrower read report `retainedCapacity`.
With status `accounted`, each counter lists `used`, `limit` and `remaining`.
The effect byte charge includes space for delivery history. A command that
stages two effects needs room for both even when their payloads are tiny.
`reservedResultBytes` is part of `resultBytes.used` and includes the recovery
reservation. Adding those counters together would count the same bytes twice.
`not-recorded` and `legacy-unaccounted` give no headroom estimate. A missing
ledger with retained results or unresolved effects fails inspection.
Tenant limits and physical file capacity can independently restrict new work.

Namespace inspection reports the protected file through `storeCapacity`, including
its observed length, configured limit, growth headroom and compaction activity.
Writes whose retained value bytes alone exceed the configured backing limit
return a capacity error before changing the file. The physical limit also
covers indexes and copy-on-write pages. A failure at that limit can require
reopening the store and recovering the original command's disposition.
To compact a stopped installation, use `compact-namespace` with its exact
`expectedView` and the protected `state-checkpoint` permission. The worker
rechecks the view and current authority before using the bounded redb compactor.
The profile allows 8 MiB of work, 64 MiB of read and write I/O each, up to
8192 I/O operations and 256 KiB of file growth within five seconds. The
receipt reports the actual file sizes, I/O and elapsed time. Physical
uncertainty holds the store for recovery. Business records and recovery
floors are preserved by successful compaction.

The optional `state.resultRetentionMillis` setting applies to **new** claims.
A value of `60000` selects a one-minute response window for a disposable test.
The default is one day. Changing the setting and restarting cannot shorten or
extend an existing claim. Inspect its actual result deadline before planning
maintenance. Keep delivery and recovery windows long enough for real clients.

For a stopped single-namespace installation with its namespace active and
ready, use `sweep-result-bodies` with protected `purge-expired-payload`
permission. Copy the inspected `view`
and `resultMaintenance.generation` into the request as `expectedView` and
`expectedGeneration`. Use null if there is no progress yet. Each call advances
one indexed page under the protected clock. After a restart, the reviewed
generation resumes that same pass. Check `passComplete` to stop, and inspect
again after an uncertain return. Only eligible expired response bodies and
their own payload references are released. Command identities, inbox history
and unresolved effect references remain protective.

For a known command in a stopped multi-namespace installation, use
`inspect-result-maintenance` under the selected publication and copy its
`view` and `generation` into `expire-result-body`. Supply the original
64-character lowercase hexadecimal command ID. The worker checks that the
current command belongs to the selected namespace and that its response
retention deadline has passed. The receipt reports reclaimed response bytes
and the new maintenance generation. The shared sweep cursor stays in place;
related effects and inbox records retain their original identities.

For physical cleanup on a stopped single-tenant node, use `inspect-retired-payloads`
to discover candidates or `inspect-payload-owners` with `reviewReclamation: true`
for a known object. Each discovery call visits up to 16 durable ownership heads.
Follow `nextCursor` even if `candidates` is empty. Restart from the first page if
the namespace view, tenant generation or checkpoint changes. A present
`reclaimToken` identifies the object's physical generation and a known
reference history with zero remaining owners and no active reader or
provisional pin at inspection. Once pins retire, repeat the inspection to
find the eligible object. The protected `reclaim-retired-payload` permission
authorizes physical maintenance of that tenant's installed local payload
provider. Copy `view` into `expectedView` and use the exact inspected token and
payload selector. The recovery worker checks the latest reference history and
refuses while a reader or provisional reference pin is live. It then removes
the object and releases its ownership head and tenant metadata charge. If the
file was already removed during an earlier interrupted attempt, inspection
offers a new token to retire the remaining head. A successful metadata-only
retirement reports `reclaimedBytes: 0`. After an uncertain response, inspect
the original object again and use only a current token for another attempt.

## Preserve payloads during recovery

Namespace inspection reports the namespace incarnation's retained local payload
owners by state, result, effect and snapshot. The decimal bytes field sums the
size for each independent owner. When owners share a payload, every owner still
needs that content through its own retention window.

Use `inspect-payload-owners` with the exact digest, size and media type of a
local retained payload. The request takes a JSON integer for `sizeBytes`.
The response carries the byte count as a decimal string. Convert it losslessly
when making a follow-up request. The action uses the configured local durable provider
and the selected publication's `namespace-inspect` permission. It returns the
selected namespace incarnation's owner identities, generations, formats and
provider identities. Keep the same payload identity and pass the returned
`nextCursor` as `cursor` until it is null, including after a short or empty page.
A change to the namespace view, operator selection or physical owner
generation makes the continuation fail with `state-conflict`. Start again from
the first page after inspecting the new view. An empty inventory does not
grant authority to release the provider's original blob reference.

After restoring a snapshot with retained payloads, check
`destinationPayloadRoot` on the native receipt. It names the new
`provider-blobs-<id>` directory next to the restored `state` directory.
The native restore writes the snapshot's verified objects and binds them to
the new store. Preserve both directories when copying stopped publication
catalogs. Exclude the source business store, its checkpoint and the original
durable blob tree. Copying that tree can introduce newer objects or an
incompatible store identity. Treat unexpected destination entries as a
failed restore and keep both installations stopped until investigated.

Inspect the restored provider identities. Rebind the affected providers under
current policy, retaining the approved operations and scope. A changed
configuration digest can deny application requests even when the offline
administrator can inspect the restored namespace. Check the original command
and effect IDs against both providers before approving recovery. Closing a
pending effect without another dispatch records an operator decision. It
does not create a provider acknowledgement.

To review a staged restore, use the restored namespace's inspected `view` as
`expectedView`, the original snapshot digest and the restore's acknowledged
window digest. Review requires the same paused namespace and current authority
after all required work is reconciled. Resending the identical review after a
lost response recovers its original approval while that exact view remains
current. Start a separate explicit resume after reviewing the receipt.

For a Java V1 namespace with the compatible reader installed, keep its
`publication` and place the signed V2 writer in `decoderSources` before taking
the checkpoint. Set `targetWriter` to that writer's publication ID on both
migration actions. Only the installed compatible profile can use this selector.
The native owner verifies the signed writer schema, codec, recipe and package.
The operator still needs migration authority on the installed publication.
When the installed publication already supplies the reviewed writer, omit
`targetWriter`.

By default the migration requires all external work to drain. To preserve
unattempted work on the original node, supply `pendingPause` with the exact
`sha256:` receipt ID of the current durable dispatcher pause. The digest is
part of the migration fingerprint. Supply it unchanged on all three steps.
It requires an explicit `targetWriter` at stage and completion. The restored
activation path rejects this field. See [the paused writer procedure](../operations/transaction-recovery.md#carry-unattempted-effects-across-the-writer-change).

Use `inspect-migration` after an interrupted or lost migration response. This
read checks current `namespace-inspect` permission and uses the original
operator subject, operation ID and selected namespace incarnation. The
`migration` object reports `staged` or `completed` and the original checkpoint,
manifest and package digests. A null result means no current-format receipt
was found for this exact selector. The separate `view` is the current view.
Keep the original request's `expectedView` for recovering stage or completion.

After completion and before resume, install the V2 writer while ingress remains
paused. Use the writer as the current `publication` and move the compatible
publication into `decoderSources`. Keep the same four signed inputs for the
Java qualification run. Resume checks the actual writer, the original
checkpoint and the same reviewed package. It accepts no writer override.

Migration resume returns action `resume-migration`,
encoded current `receipt`, current `view`, and `resourcePhysicallyRetired`.
Generic resume refuses a retained current migration and cannot replace its
protected checkpoint and activation owner. Old v1 recipes and bytes retain
their own approval boundary.

Namespace inspection also checks required local payloads when the protected
configuration selects the original durable blob installation. Recovery reopens
the existing store and blob owner with the configured mode and verifies the
retained references and bytes. Missing, corrupt or foreign payloads refuse the
inspection.

Live point reads and returned prefix-scan entries verify any linked local
payload on the same protected view. The installed provider opens the immutable
bytes under the original read deadline and budget. A missing or corrupt link
fails the read. A staged replacement uses its own inline value until commit.

Snapshot export carries linked local payloads in a protected v3 archive.
`manifest.payloads` counts the independently retained owners and the bytes
exported for them. The archive places each byte stream after its exact owner
row, and readback checks its length and digest. The configured snapshot file
limit includes these bytes. Inline-only snapshots retain the v2 format.
To restore a linked archive, choose a fresh state root inside a separate
destination data directory on ext4. Restore stages the local blob provider as
the sibling `provider-blobs-PROVIDER_ID`. Both restore actions report that path
as `destinationPayloadRoot`. The original provider must still be configured
for the source review. The destination uses its own directory identity and
keeps the archived content and owner identities. An interrupted restore leaves
the destination paused and requires fresh destination roots for another
attempt. Adopt the verified destination state, data directory and checkpoint
together, then review before enabling ingress.

The fixed aggregate migration accepts a checkpoint with verified linked work
when its original provider and decoder profiles remain installed. It leaves
those owners and their historical records in place. Drain unresolved work
before migration. The count value transformed by this recipe must have no
durable payload attachment.

When the archive contains anchored inbox sources, restore inspection and
staging report `inboxReplay` with the exact source inventory generation and
digest and status `reconciliation-required`. It reports the number of terminal
inbox records in the archive and current store, and whether the exact records
match. A mismatch calls for review even when the counts coincide. The reviewed
window covers the original database history, including newer records absent
from the archive.
Keep the consumer paused while reviewing broker delivery and acknowledgement
positions against the retained history. The source inventory proves binding
custody only. It supplies no broker replay position or permission to resume.

For protected staging, use the same explicit `destinationStoreIdentity` in both
inspection and restore. The identity accepts one through 128 ASCII letters,
digits, dots, underscores or hyphens. Source validation remains bound to the
original source; target validation uses the immutable requested destination.
Omitting the field preserves the legacy inspection/refusal path. Require the
actual restore receipt's `destinationIdentity` to match, then select that actual
identity as the restored node's `state.storeIdentity`. Successful inspection
does not approve restoration or replace the reviewed window acknowledgement.

Copy the current catalog data into the separate staged installation after the
original node's `restore` action succeeds and its catalogs retire. That action
advances the source admission floor used to seal the restored checkpoint. A
catalog copy taken before it can have an older supply-chain floor and cause the
restored node to refuse clock continuity. Keep the original node stopped during
the handoff. Preserve the staged business files and checkpoint produced by
native restore, then revalidate current authority before recovery review.

The requested publication must match a configured current operation and its
actual current deployment. Each extra source independently captures eligible
signed package bytes and the reviewed component, companion, contract and schema.
The installed Java migration profiles also check their captured source and
effect marker. Each source must match the current tenant, capsule, logical
deployment, binding, namespace and incarnation. These sources install
no operation, grant or dispatch rule. Only the requested current source supplies
purpose-specific policy decisions. Every selected publication remains subject
to the final currentness fences; unknown or incomplete retained sources refuse.
The review digest includes all selected signed source identities and proofs.
Retained command records keep the exact schema of their original signed
companion. The shared transactional aggregate supports same-schema backup and
restore when its admitted package contains the exact maintained
`state-schema.json`. The recovery decoder checks the original key, media,
eight-byte unsigned value, metadata and linked retained records. Use the
separate reviewed Java recipe for an application schema transformation.

Ordinary runtime configuration selects one publication's three operations.
Historical decoder sources cannot bypass the runtime's current deployment and
publication checks, and a descriptive source cannot become an authority source.

The output schema is `latent.native-transaction-recovery.v2`. Its six fields
are `schemaVersion`, `operationSucceeded`, `failure`, `result`, `retirement`,
and `catalogsRetired`. Success has null `failure` and an object result. Failure
has null result and exactly `{code,message,retryable}`: the stable platform wire
code, original owner diagnostic bounded to 1024 Unicode characters, and the
original Boolean retryability. Store retirement independently records `clean`,
`physicallyRetired`, `liveWorkers`, `acceptedJobs`, and optional `threadsJoined`.
Retirement never converts an uncertain write into a known abort. Early
configuration/authentication/admission failure may refuse the process before a
store report exists. The collector must retain that failed attempt.

## Enroll a transactional inbox source

Stop the node. Use its protected configuration containing the transactional
trigger binding and select the corresponding current signed command
publication. Use `inspect-inbox-source` under the `namespace-inspect` policy.
It returns the configured source's `inputBinding` (64 lowercase hex digits),
the exact namespace `view` byte array, the `checkpointGeneration`, and whether
the source is already enrolled.

Use `inspect-inbox-broker` with the same binding, publication and policy for
live JetStream progress. The node verifies the configured stream and durable
consumer over the protected input connection. The report includes their
creation times and the exact delivery and acknowledgement positions as
decimal strings. For an enrolled source, `latestDeliveryHistory` reports a
retained commit or rejection for the last delivered stream sequence when the
inbox marker, attempt and original command agree. It reports retained pending
or technical abort when the configured trigger's recovery scope, original
command and current attempt agree. An unconfirmed sequence requires review of
the recovery window. Pending, abort and unconfirmed observations give no
permission to acknowledge or retry. This inspection performs no pull or
acknowledgement. Resume remains a separate authorized operation.
Supply a positive decimal string as `streamSequence` to look up that original
delivery instead of the latest broker position. The result uses
`selectedDelivery.history` and includes `selectedDelivery.abort` only when
the selected sequence has a retained technical-abort selector.
For each retained attempt, `selectedDelivery.retention` gives its generation,
effect count and the original response and identity deadlines as decimal
strings. Without a selector, use `latestDeliveryRetention`. On an isolated
test stream hold a rejection before settlement, advance the business data
by a separate approved command and wait past the response deadline. Inspect
the same stream sequence again. The attempt, zero effects and both deadlines
must still match. Resume the original consumer and compare the broker's
acknowledgement floor with the node's recovered terminal deliveries. A
recovered rejection terminates the delivery without another backend start
or new effects. For a held commit, confirm the original effect IDs and
a single acknowledgement instead. Keep response expiry separate from
retirement of the protected input identity.
Use `inspect-inbox-delivery` with the same protected scope and sequence during
a broker outage. This operation reports `selectedDelivery` from retained node
history, even when broker progress is unavailable.
At startup, the protected input owner qualifies each configured stream and
consumer before the node accepts traffic. Unavailable or changed broker
bindings cause startup to fail within the configured deadline.
Set `transactionalTriggers.startPaused` to true in the protected node
configuration to keep the input owner paused after a planned restart. The
node can still serve ordinary application traffic. The flag defaults to false.
An offline `resume` can reactivate an ordinarily quiesced namespace with
enrolled input when the original recovery epoch and external inbox custody
still match. Clear the pause flag on the next protected restart to accept
deliveries. A restored epoch requires explicit inbox reconciliation.

To approve one retry, stop the node and use the broker inspection report.
When the latest delivery has a retained technical abort, copy the complete
`latestDeliveryAbort` object to `approvedRetry` inside the same binding's
`transaction` declaration in the protected trigger configuration. Add your
original `requestId` to the object. Keep the sequence, command identity,
attempt generation, transaction identity and owner fence unchanged. The
sequence and attempt generation are decimal strings. The three identities
are lowercase hexadecimal strings.

The consumer uses that authorization selector only if it receives the same
sequence on the original qualified source. The normal transaction owner checks
the actual payload fingerprint, exact aborted attempt, captured source and
current policy before it accepts a retry. The same request ID recovers the
same attempt on repeated delivery. Pending or unconfirmed history remains
held for review. Remove the retry selector when recovery is complete. If the
consumer has exhausted its configured deliveries, this declaration does not
rewind its position or grant another delivery.

### Review an invalid inbox delivery

Stop the node and run `inspect-inbox-delivery` for the original binding and
sequence. If the retained technical abort proves malformed input and you have
decided to discard it, submit a protected `review-inbox-poison` request for the
same signed publication using the existing `namespace-review-recovery`
permission. Copy `inputBinding`, `view`, `checkpointGeneration`, and the entire
`selectedDelivery.abort` into `expectedScope`, `expectedView`,
`expectedCheckpointGeneration`, and `expectedAbort` respectively. Supply a
stable operator `operationId`. The request requires the original durable
`invalid-argument` result within its body retention window. Repeat the exact
request under the same operator if the response is lost.

The review and a new explicit retry both compare the original attempt at
acceptance, so only one can win. Remove any stale retry selection before
restarting the node. Inspection reports `reviewed-poison` and the review digest.
On the next qualified redelivery of the same original input, the node recovers
the review and sends a terminal JetStream acknowledgement without entering the
guest. The review does not publish to another stream or rewind exhausted
deliveries. Confirm settlement through protected broker inspection and keep
the original input scope until its approved retention horizon ends.

To approve a new logical source, run `enroll-inbox-source` under the
`namespace-enroll-inbox-source` policy. Supply the reported `inputBinding` as
`expectedScope`, `view` as `expectedView`, and `checkpointGeneration` as
`expectedCheckpointGeneration`. Keep the same binding and publication in both
requests. Enrollment preserves the dispatch floor and advances the protected
checkpoint by one source. Restart the node after the recovery report confirms
success and clean physical retirement. The broker qualifies the configured
stream incarnation and consumer during delivery.

Run `latentd inspect-transaction-hosts` with that protected configuration to read
the trigger's caller scope from `configuredTriggerCallers`. Apply the required
state and intent grants to the exact trigger subject, namespace and current
publication. Use the reported `recoveryKind` and `recoveryScope` in their state
resource scopes. Include `read-result` for the same trigger scope. Before
acknowledging the input, the node checks current permission to read the
original terminal command.

The configured trigger subject uses the recovery identity alphabet: ASCII
letters, digits and `-_.:/@`. A transactional caller that cannot derive its
original-caller recovery scope is rejected during configuration validation.
Principal registration is not a capability grant: current signed publication,
namespace and result-read policy checks still apply. The inspection reports no
input credential reference, username, credential path or credential bytes.

A stale inspection requires a fresh read. If an interrupted write leaves a
checkpoint mismatch, startup and offline enrollment hold the source for
reconciliation. Keep both the original database and external checkpoint.

The local shutdown report counts deliveries submitted to activation admission
in `executions`, including duplicates. `backendStarts` counts those that
reached backend invocation, recorded when the activation finishes or its
shutdown cleanup ends. A start alone says nothing about commit. For a single
retained duplicate on a fresh node, expect one submission, zero starts and
one recovery. These counters restart with the node.
`recoveredTerminalDeliveries` counts
deliveries that recovered a current-authorized retained commit or rejection.
The last delivery includes `recoveredTerminal` and an independent
`acknowledgement` status. A recovered disposition can remain unsettled at the
broker. The node reports `not-sent` if cancellation or refusal stops settlement
before the acknowledgement publication begins. An interrupted publication or
an unconfirmed broker reply reports `uncertain`. If shutdown interrupts source
qualification after a pull, the report preserves the original broker sequence
and delivery count. If source qualification fails after a durable commit or
rejection, the report keeps the durable disposition and shows the broker error
alongside the withheld acknowledgement.
When a transactional delivery is held, `inboxHoldReason` distinguishes
failed delivery qualification, oversized payload, admission refusal, the
delivery limit, proven abort, unconfirmed outcome and settlement refusal.
`abort-proven` describes a physically retired original attempt. Starting
another attempt still requires the approved retry proof and current authority.
Inspect the original sequence with the protected recovery command before
making a redelivery or permanent disposition decision.
The poller checks the original consumer's creation identity after each pull
and before settling a durable result. A changed identity holds the delivery.
A replacement consumer on a later poll still uses the original logical
processing scope and its retained dispositions.

## Finite current ownership

An offline snapshot of anchored inbox history includes the complete retained
source rows for the selected namespace and its current incarnation. Save the
snapshot receipt alongside the original external checkpoint. The receipt's
`inboxCustody` records the checkpoint generation, source count and inventory
digest observed during export. Restore inspection compares the archived
inventory with the retained sources before offering a loss window. Staging
preserves an exact match in the new protected checkpoint and keeps delivery
paused for reconciliation. An archive with different source history is refused.
Operators can inspect and close deferred effects using the existing recovery
plans; the clock checkpoint advances with the same verified inbox inventory.
The inbox requires its own reconciliation before delivery resumes.

The existing Java declaration remains 96 MiB native recovery capacity with a
32 MiB maximum reservation, 16 MiB retained store recovery capacity, an
8 MiB + 8 KiB recovery job, and an 8 MiB cache. Compact signed captures use the
same package/evidence/current-publication verification with stricter document
and decoded-metadata ceilings. Broad capture behavior remains available.

Signed HTTP response authorization remains 2048 encoded reply bytes. The adapter
separately prepays the unchanged 22,528-byte reply/header/codec envelope against
the existing physical provider ledger. An actual TLS held-response control
passes with the 2048-byte declaration, rejects 2047, observes the retained
physical charge, and retires after one acknowledged mutation. All 62 HTTP
library controls pass; this does not substitute for signed gateway execution.

The original gateway reservation is 32 KiB request, 9.5 MiB plus the configured
cache for Work, and 14 MiB response. The response separately charges 2 MiB result
metadata and its 2 MiB eventual stdout frame before shutdown. A frame retains
its affine owner until its actual bytes are destroyed. It does not reserve
again after closing native admission.

Exclusive custody charges the actual staged cache and descriptors against the
same retained partition; every active callback independently retains the job
limit. The single-namespace snapshot profile admits a 7 MiB callback, at most
2 MiB per row, one namespace and a 64 KiB manifest. Excess encoded lengths
refuse before allocation. The broad 8 MiB callback plus the configured staged
cache still refuses aggregate admission before destination creation.

Fresh restore creates the destination database, lock and `STATE_OWNER_MODE`
through the actual private Fresh producer. It retains all three original
physical identities and rejects byte-identical replacement files. State v2
adoption uses a fresh installation `dataDirectory` whose `state` directory is
that staged destination and a separate fresh `checkpointRoot`; it adds no
`stateRoot` override. Signed catalogs and explicit fresh policy CAS updates are
separate conductor responsibilities. No grant follows from copying catalogs.

## Read-only proposal inspection

`latentd inspect-transaction-hosts --config CONFIG` reads actual signed
companions and current configured adapter/profile proposals. It installs no
StrictCommand, dispatcher or business-store owner and does not advance the
state epoch. The exact store configuration digest is invariant to operation
selection; `operations=[]` preserves it when the state declaration is identical.
Catalog startup and shutdown still use the real protected control owners.
Their supply-chain epoch and restart floor are real control writes. A collector
waits the original admission lease interval after either catalog-owning
inspection before starting another owner; an inspection result cannot waive
that floor or renew its deadline.
The `admission-restart-clock-floor` diagnostic identifies an owner that tried
to reopen the catalogs before that lease interval elapsed. It appears in
protected inspection or private startup output without the floor timestamp.

If the configured deferred JetStream binding is refused, the command can
report a fixed `deferred-event-binding` reason on standard error. Use
`requirements-missing`, `requirements-mismatch` and `contract-mismatch` to
identify a problem with the selected signed requirements or operation.
`provider-mismatch` reports a missing or ambiguous match for the configured
provider identity and profile. `credential-mismatch` means the protected reference differs
from the selected provider rule. The reason is also available in the private
startup observation.

`latentd inspect-configured-http-effects --config CONFIG` exposes actual
constructor-derived adapter profiles before publications exist. The schema is
`latent.configured-http-effect-inspection.v1`, with `adapters` containing
`endpointIncarnation` and `profile` fields `provider`, `destination`, `adapter`,
`intent_format`, `payload_format`, and `idempotency_profile`. This is a proposal,
never an approval. The current provider guard accepts Phase 4 with all existing
protected-file/audit/policy/binding requirements; the exact counter field is
`maximumEffectCount`.

## Dispatch and restored migration

`deferredHttp.dispatchAuthority` can explicitly select
`{"formatVersion":1,"mode":"signed-service-integration"}`. This native effect
owner requires the exact signed nonoptional INTENT import and deferred
requirements, and refuses an immediate HTTP import or guest deployment grant.
The separate [HTTP denial profile](../development/deferred-http-installation.md#selecting-service-dispatch)
requires the HTTP ABI, zero outbound budget and no guest HTTP grant. It lets
a signed guest observe a permission error after staging an intent.
Every dispatch still requires current publication, provider, configuration,
credential reference and HTTP policy/binding fences for the derived service
principal. The selected scope and grant restriction remain sealed in the
dispatch registry. An absent declaration keeps the original guest-grant route;
the new selection grants no guest HTTP capability.

The separate `resume-restored-migration` action accepts `operationId`,
`migrationOperationId`, `file` (`root`, `name`), the current 67-byte `expectedView`,
`snapshotDigest`, `manifestDigest` and `windowAcknowledgement`. It rereads the
same protected single-namespace archive and exact completed Java migration.
The current ready restore guard, original restore-operation/window/review,
current package/schema/purpose and original writer/native fence remain required.
The first activation advances namespace generation once and makes the existing
namespace/history active/ready; incarnation and schema/recovery epochs stay
unchanged. Generic resume and the original migration resume retain their
completed-migration and restored-history refusals.

The result contains `action`, a byte-array `receipt`, `view`, `replay`,
`snapshotDigest`, `manifestDigest`, `windowAcknowledgement`, `reviewDigest` and
`resourcePhysicallyRetired`. The new receipt starts with `RMA\x01`, is bounded
by 8192 bytes, and has a distinct retained prefix. Exact replay returns the
original receipt/view without activating later state. Its attribution includes
the exact restore operation and protected archive progress digest. Migration
and original migration resume now consume the same scoped decoder/custody work,
retaining the existing broad-profile refusal and every qualification ceiling.

## Pending recovery conductor

For an installed run, pass the same absolute path to `latentd` for `--node`
and `--recovery-helper`. The conductor invokes `transaction-recovery` on that
binary. A separate recovery example accepts the recovery arguments directly.

`tools/run_java_pending_recovery_qualification.py` is a separate finite current
conductor. It selects six named ordinary node sessions and one empty-operation
restore-authority session. The default terminal program remains fourteen
sessions; current HTTP terminal qualification explicitly selects eighteen before
its first start. The current Java schema run makes four additional read-only calls.
It reopens each snapshot and checks its file size, manifest, attribution and digests.
It also inspects the migration after staging and after completion. Both reads
must identify the original operation, checkpoint, manifest and package. Each
must match the namespace view at that point. A mismatch stops the run before
the next write. These inspections cannot increase the limit of twelve other
recovery calls.

The pending program remains six sessions. Its twelve native
actions export an actual
unattempted pending effect, resume the original installation for real remote
acceptance and reply loss, restore the older pending bytes, inspect and close
the exact stable effect ID, replay that close, review and resume. The dispatcher
control uses the existing authenticated node operator, original owner epoch and
revision, durable audit and immutable receipt lookup. Logical pause alone cannot
satisfy the physical drain required before backup.

The separate `tools/run_java_precommit_crash_qualification.py` uses seven bounded
node sessions in its own disposable installation. It observes a staged pending
attempt, kills and positively reaps the original node, and checks the same
unknown command identity after restart without retry. Keeping that unresolved
attempt separate lets the terminal migration programme retain its normal
quiescence requirements.

The current disposable conductor declares a 30-second state startup reservation,
within the node's supported range, covering catalog opening as well as protected
store startup. Earlier runs used five seconds and retain their original
configuration and outcomes; this setting does not extend invocation deadlines
or prove the cause of an earlier startup refusal.

## Collector observations and uncertainty

Dispatcher mutation and receipt lookup retain the original operation, action,
tenant, scope, owner generation and `automaticRetry=false`. A receipt lookup
must match the original receipt and durable audit acknowledgement. It creates
no new mutation or inferred external outcome.

Explicit read-only observers may consume at most eight attempts for the closed
`resource-exhausted` transport response. Every refusal remains recorded as a
dispatched, unknown outcome. The original absolute cutoff, ten-second drain
bound and 256-call campaign limit remain in force. Mutation, receipt replay and
cancellation retain their single-call behavior.

A stored pending command may report `RECOVERY_REQUIRED`, `outcomeKnown=false`
and `metadataDurable=false`. The collector preserves those fields and checks
the original key, scope, source and distinct retention identities. A stored
record cannot replace the current original host's running staging witness or
authorize cancellation, commit or abort.

Accepted-operation bytes and resident engine/worker allocations have separate
retained owners. A zero operation counter cannot prove engine retirement.
Staging witnesses describe the original command/attempt/transaction/publication
association without making staged data durable or granting effect delivery.
Unknown stored error codes remain unavailable; they cannot manufacture a durable
abort result or retry permission.

## Withhold a single client reply

Use the signed standalone test node and the maintained external client's
lost-response probe. Set its original namespace, service, route and expected
key version, then run it through the bounded loopback fixture.

```bash
python3 tools/run_phase4_client_reply_loss.py --node "$NodeEndpoint" -- "$ClientProbe"
```

The fixture gives the probe a temporary loopback endpoint and checks for an
actual response body and either `LOST_RESPONSE_UNKNOWN` or
`LOST_REJECTION_UNKNOWN`. Restart the node and recover on its current direct
endpoint using the original command key. Check the original command, attempt
and fingerprint. For a committed result, check the original receipt and effect
and one state transition. For a rejection, check the original business outcome
and the absence of a commit or effects.

## Recover with all six external SDKs

Use a private Linux workspace with the repository toolchains. Start with the
[native inputs and recipient](java-transaction-qualification.md#run-the-signed-node)
and the reviewed `put-once-values` selection. Give each run a fresh directory
outside the checkout. The builder links back to the prepared SDK tree. Keep it
and its dependencies unchanged until the last process exits.

```bash
umask 077
python3 sdk/c/tools/build.py --build-dir "$Runs/c-sdk"
python3 sdk/go/generate.py
python3 sdk/java-client/tools/build.py build
(cd sdk/typescript-client && npm ci --ignore-scripts)
python3 tools/build_phase4_client_probes.py \
  --c-build "$Runs/c-sdk" --output "$Runs/clients"
python3 tools/run_java_values_qualification.py "${native[@]}" "${recipient[@]}" \
  --capture "$Inputs/portable/put-once-values" --selection "$Inputs/values.json" \
  --selection-digest "$ValuesDigest" --client-products "$Runs/clients" \
  --output "$Runs/external-recovery"
```

The runner compares the build inventory before and after the campaign. It uses
a real Rust, C, Go, Node.js, Java and .NET client against one signed Java
aggregate. First, a bounded loopback relay forwards the real HTTP/2 headers
and holds the entire unary command body on a unique key until the client
cancels the call. A second request uses its own key. Once the relay has
received that complete body it signals the client to shut down the whole
transport with the call still in flight. The client must retain the key,
report an unknown outcome and retire its resources in both cases.

After each interruption the operator checks the original lookup, unchanged
version, command count and pending count. Neither key is submitted again.
These operations isolate cancellation and shutdown before application
admission. The separate precommit crash campaign covers admitted requests.

Each client then loses the reply to a business rejection and to a subsequent
successful edit. A local cancellation or dropped future leaves the result
unknown. Read the original command with the current credential after restart.
The previous credential must fail. Each client uses Bob's credential and
the installed `order-support` selector to read Alice's original commit
and rejection. The server requires `read-delegated-result` on Alice's
scope. Removing both read permissions must deny the original caller and
the delegate. After restoration, Alice recovers both original outcomes,
including the rejection from before the later edit. Bob still cannot use
the same keys without the selector.

A separate stale edit receives a durable abort. For this test only, the
runner supplies `LSF_401_RETRY_ID` to request exactly one fenced attempt.
The clients preserve the original version and command key, copy the
server's proof and use a fresh activation ID. Both attempts must abort.
The CLI checks attempt 1 by ID and the latest attempt separately. Compare
the two transaction IDs, owner fences and the unchanged command fingerprint.
Queries still see the previous business value and version. The six retries
must add neither a logical command nor an effect.

Inspect `campaign-receipt.json` for `externalRecoveryQualified` and all six
participants. Each must preserve identity across recovery, refuse a changed
input and two out-of-scope callers, read at the committed minimum and abort
a stale edit without changing the business key. The seed and six commits
leave seven effects pending while dispatch is paused. For each client,
check the original commit by receipt, cancellation after commit, a pending
effect and its bounded history. The application must be refused dispatcher
inspection. After restoring result-read access the runner restarts the
same installation while delivery is paused. The new owner must authorize
the retained work under current policy. Restoring a policy does not reopen
the original process's invalidated dispatch installation.

A separate process uses the test operator role. Each SDK checks the namespace
and paused dispatcher, submits an incompatible profile that must fail, then
uses the original generation for one explicit pause. A second lookup with
the same action and generation must match the receipt. The CLI independently
checks the operator, generation change and durable audit acknowledgement.

After explicit resume the isolated HTTPS recipient must hold exactly seven
distinct records. Each client reads its own acknowledgement and walks the
history one row at a time, following a cursor even after an empty page.
Expect `pausedBeforeDispatch` and `recipientRecords` to equal seven,
`pausedOperations` to equal six and `pendingEffects` to equal zero.
Check the separate [client process costs](../../benchmarks/state-throughput/README.md#external-client-process-costs) in `campaign.clientUsage`.
Recipient acceptance covers this controlled endpoint only. Keep all
generated inputs and receipts private.

## Find the focused native cases

Start with a successful `development` push. From a matching checkout, use
the GitHub CLI account that can read its workflow log.

```bash
python3 -m tools.transaction_ci --ci-run "$CI_RUN" --checkout "$SOURCE_COMMIT"
```

The [case selection](../../tools/transaction_ci_cases.json) groups the tests by
[transaction boundary](https://github.com/KirilsTurkins/latent-service-fabric/issues/403).
The command resolves the original Rust test job, including jobs carried across
failed-job reruns. It requires the complete test name in the intended binary
and a successful suite result. It prints the job, attempt, source, digest and
line references. Recheck before logs expire.

| Criteria | Use these observations | Limits |
| --- | --- | --- |
| 1?8 | Focused native tests for isolation, cancellation, delivery, authority, process loss, migration and compatibility | A simulated sync failure, actual process termination and network uncertainty cover different failures. None demonstrates physical power-loss safety. |
| 9?11 | `application.rows` for Alice and Bob, `externalClients` for each caller and `campaigns.external` for the target | The external clients share a signed Java target. Their language labels identify the transports. |
| 12?13 | Per-guest boundary runs, `terminal`, `values`, `early`, `poststage`, `child` and the [Java composition checks](./java-preparation-diagnostics.md) | A denied signature or child import establishes refusal only. Use executed command, query and recovery cases for the positive path. |
| 14 | The compiler and packaged schedules below | A build, portable refusal and authenticated node execution have separate outcomes. |
| 15?20 | Native tests plus the browser, retry, migration and client campaigns | Compare original publications, exact attempts and retained payload ownership across restarts. |

The native checks include actual HTTPS reconciliation against a restored
pending effect. Use the broker and browser runs for real JetStream delivery
and ingress behavior. A job name alone cannot establish those outcomes.

## Compare the six installed compilers and hosts

Use the repository's authenticated GitHub CLI in the checkout to read the
small original artifacts from one successful Developer tools run on
`development`. Supply the exact checkout SHA. The collector reads data without
running any downloaded binaries.

```bash
python3 -m tools.transaction_build_matrix \
  --developer-run "$DEVELOPER_RUN" --checkout "$SOURCE_COMMIT"
```

The two templates have separate source, recipe, component, companion,
packaging and signing identities. The build host reports elapsed time in
nanoseconds for the first source-to-package build, unchanged verification and
signing. Controller CPU is in nanoseconds. Child user and system CPU are in
microseconds. The Linux runner and the node have different lifetimes. These
figures describe compilation, never guest activation or durable I/O.

For a completed [packaged schedule](../development/installed-transaction-rpc.md#check-the-packaged-workflow),
append `--packaged-run "$PACKAGED_RUN"`. Use the run with both platforms and
all six Linux compilers. The comparison checks the original producer job and
attempt, archive digest, common selection, compiler inventory and template
revision. It checks each installed component against its actual publication
and recovered result. A project with its own event profile can legitimately
produce different package bytes than the build job.

For the C control, require a corrected build after the compiler failure and
an unchanged deployment, command and stream after the next restart. With
the installed operator, check both original command decisions and their
relationship to the acknowledged effect. The Windows comparison reads the
aggregate from the recovery run. It matches the portable refusal to the
Windows frontend and all three exported files from that WSL build.

The Windows section reports the ordinary run and the recovery run separately.
For each it sums measured CPU for direct child processes in 100 ns ticks and
lists missing samples and the largest observed peak working set.
That figure excludes WSL2 compilers and node processes. The six client
selections identify installed SDK files. Use the separate external transport
campaign below to check their behavior against a live node.

## Check the executed guest and client combinations

Run the comparison on Linux with the original runtimes on `PATH`. Use the
directories produced by the [signed Java campaigns](java-transaction-qualification.md)
and the [Order Draft workloads](../../benchmarks/state-throughput/README.md).
Keep the same compiler captures for the four crash, migration and recovery schedules.
Use the same Java values component for the query boundaries and client run.
Use explicit directories for the browser run and the independent provider
comparison from that run.

```bash
umask 077
python3 tools/transaction_conformance.py \
  --inputs "$BrowserInputs" --browser "$BrowserRun" --delivery "$PairedDelivery" \
  --retry "$ConcurrentRetry" --limits "$GuestLimits" --backlog "$HeldBacklog" \
  --rollout "$RetainedRollout" --terminal "$TerminalRun" --pending "$PendingRun" \
  --migration "$PendingMigrationRun" --precommit "$PrecommitRun" \
  --early "$EarlyHttpRun" --poststage "$PostStageRun" \
  --values "$ValuesRun" --child "$ChildAdmission" \
  --external "$Runs/external-recovery" --client-products "$Runs/clients" \
  > "$Runs/executed-combinations.json"
```

Check the exit status before using the output. The comparison reopens the
twelve application builds and the SDK products, binds the original case
files to their inventories, and compares component, source and host ABI
digests. It checks all six original client effects against the seven
recipient records, including the control. For `--migration`, use the separate
`--pending-migration` run. The comparison follows the paused V1 command
and effect through the compatible reader and the V2 writer. It binds the
two publications' effects to the first acknowledgements and both remote
records after explicit resume. It makes no requests and issues
no commands to the installation.

For [recovery timing](../../benchmarks/state-throughput/README.md#measure-stopped-node-recovery),
add `--require-recovery-costs` to the comparison. The three stopped-node
schedules must include every measured process. Without this option,
a schedule recorded without timing returns `null` for `recoveryCosts`.
A partially measured schedule fails in either mode.

Read `application.rows` for six guest backends. Read `externalClients` for
six transports targeting one Java component. The admission-only child case
never starts a guest. The listed compiler inputs include negative fixtures
that were never invoked. Check each campaign's claim, executable digests,
supplied build identities and selected cases before reusing a result.
The comparison cannot authenticate a package publisher or qualify a
different runtime. Keep the output with the private run directories.
