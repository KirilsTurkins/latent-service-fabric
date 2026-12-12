# Phase 1 contract hardening

Issue [#36](https://github.com/KirilsTurkins/latent-service-fabric/issues/36)
defines the pre-stabilization contract changes that every Phase 1 implementation
must consume. This document is normative for the affected Rust models,
Protobuf APIs, JSON schemas, WIT packages, and SDK surfaces.

## Budget and deadline semantics

`ResourceBudget` is a set of hard ceilings. Every numeric value is an exact
limit, so `0` means that no amount of that resource is granted; it never means
"use a platform default." This avoids an omitted/zero ambiguity across a
request, deployment, and node policy.

`wallTimeLimitMillis` / `wall_time_limit_millis` is the one optional member:

| Value | Meaning |
| --- | --- |
| absent / `None` | This layer supplies no wall-time constraint. |
| `0` | The activation receives no wall time. |
| positive value | A relative maximum measured from admission. |

Persistent capsule, deployment, and node documents must use only this relative
field. `wallDeadlineUnixMillis` is not valid in a schema and Protobuf field
number 3 is reserved so it cannot be repurposed. A caller's absolute deadline
appears only on `InvokeRequest.deadline_unix_millis` and
`ActivationEnvelope.deadline_unix_millis`.

At admission, the granted resource counters are the element-wise minimum of
the request, deployment, and node ceilings. The effective absolute deadline is
the earliest of the caller deadline and each configured relative limit measured
from that admission time:

```text
min(caller_absolute_deadline,
    admission_time + request.wall_time_limit,
    admission_time + deployment.wall_time_limit,
    admission_time + node.wall_time_limit)
```

Missing values are omitted from the minimum. Arithmetic saturates only at the
maximum representable Unix millisecond value, never to a shorter accidental
deadline.

## Cross-layer representation audit

| Concept | Rust/domain | Protobuf | JSON Schema | WIT | SDKs |
| --- | --- | --- | --- | --- | --- |
| Resource ceilings | `ResourceBudget` | both `ResourceBudget` messages | capsule/deployment limits | context `resource-budget` | Rust, Go, TypeScript, .NET, Java, C `ResourceBudget` |
| Caller deadline | `ActivationEnvelope.deadline_unix_millis` | `InvokeRequest.deadline_unix_millis` | not persistent | context deadline | invocation options / guest context |
| Platform detail | `Vec<ErrorDetail>` | repeated `detail_items` | not a declarative resource | `list<error-detail>` | typed list/array, never a flattened map |
| Terminal outcome | `ActivationOutcome` / `ActivationStatus` | invocation/status oneofs | not a declarative resource | `invocation-outcome` | `InvocationOutcome` and retained status unions |
| Route identity | `InvocationTarget` / tenant fields on routes | tenant fields on service/binding routes | required route tenant fields | tenant option on direct service target | generic target always carries tenant |
| Local upload | `CapsuleArtifact` and bounded typed descriptor codec | `CapsuleArtifactUpload` | `ReleasePublish.artifact` | not guest-visible | generated management RPC clients; handwritten SDK surfaces remain invocation-focused |

The one intentional target difference is WIT direct service invocation:
`target.tenant = none` means the current invocation principal's tenant. The
generic external invocation API always requires a tenant. A supplied different
WIT tenant requires a future explicit grant; Phase 1 must deny it rather than
silently cross a tenant boundary.

## Invocation, errors, and status

Caller activation, root, and parent IDs are optional and are preserved across
all six SDK request surfaces. Their absence, lineage validation, known-ID
cancellation/status, local-wait cancellation, and compatibility rules are
specified in the [SDK contract](../../sdk/README.md#invocation-identity-and-cancellation).
The server assigns missing activation IDs; SDKs do not silently generate them
or reinterpret a present empty ID as absent. This does not add an automatic
retry policy or make an activation ID an idempotency key.

An invocation has exactly one wire-visible terminal result:

- `success`: a guest completed successfully;
- `declared_error`: a guest/domain result; or
- `platform_failure`: infrastructure rejected, interrupted, or failed it.

Each result includes finalized `BudgetConsumption`. A platform error carries
an ordered list of `{ kind, fields }` details; a map-only transport shape is
not permitted because it loses both the detail kind and repeated detail
boundaries.

`latent-rpc::platform_error` provides the canonical conversion between the Rust
`PlatformError` domain type and both generated Protobuf `PlatformError` types.
Stable codes use the documented lower-kebab-case spelling. Unknown wire codes
are rejected with `UnknownPlatformErrorCode` instead of being coerced to a known
classification. The conversion preserves message, retryability, detail order,
detail kind, and every bounded field exactly through Prost serialization.

The Rust execution boundary mirrors that distinction before an activation is
mapped: GuestOutcome has separate Returned, DeclaredError, Trapped, and
Interrupted variants. A backend must convert a typed guest/domain result to
DeclaredError at that boundary. The activation runner must not infer a
declared error from payload bytes, media types, or a service-specific
convention.

Cancellation returns an explicit disposition: `accepted`, `already-terminal`,
or `not-found`. Only malformed requests and transport/platform failures use an
RPC failure path. `GetActivation` retains its terminal state, typed terminal
outcome, final consumption, and terminal timestamp when known.

For a retained success, the summary carries committed_state_version,
effect_ids, and metadata; the Rust domain summary, Protobuf
ActivationSuccessSummary, and every SDK retain the same three fields.

## Local release publication

Phase 2 adds `PublishReleaseRequest.package` at field 3 and the bounded package
layer/evidence messages without changing existing field numbers or service
signatures. Exactly one of `artifact` and `package` is required; package input
forbids the optional legacy `release` descriptor. The checked descriptor golden
includes this deliberate additive change. Existing Phase 1 clients keep the
local upload representation below; enforced nodes reject it and require the
[authenticated package path](../reference/package-admission.md).

Phase 1 `PublishRelease` uses the bounded unary `CapsuleArtifactUpload`:

- `capsule_manifest_json`;
- `component_bytes`;
- `component_digest`;
- `component_media_type`; and
- `contract_metadata_json`, the bounded `{"format_version":1,"contracts":[...]}`
  typed descriptor document.

The adapter must impose configured request/artifact byte limits before parsing
or storing content, verify the component digest, and derive any local storage
locator itself. `ReleaseDescriptor.artifact_reference` is therefore a
server-assigned opaque locator, never a client-visible filesystem path. The
JSON analogue is `schemas/release-publish.schema.json`.

The implemented [management adapter](../reference/management-services.md)
requires an explicit capsule tenant matching the authenticated administrator.
It verifies typed metadata for every declared export and preserves descriptor
parameters, results, and nested value types through the public contract codec.
The JSON schema analogue requires a `contractMetadataJson` string. The checked-in
publish example demonstrates that shape with placeholder bytes/digests; it is
not an executable upload. Actual generated-client tests use complete tiny
catalog publication fixtures.

## Deployment generations and pagination

The [deployment repository](../deployment-routing.md) supplies the atomic
versioned port consumed by the implemented management adapter. The generated
`Deployment.generation` field is output-only: adapters ignore it in apply input
and preserve its full unsigned 64-bit value in responses. The optional
`expected_generation` field is the caller's only precondition:

| Expected generation | Apply | Delete |
| --- | --- | --- |
| Absent | Unconditional upsert. | Delete an existing object; missing is `NotFound`. |
| `0` | Require absence, then create. | Existing object conflicts; absent object is `NotFound`. |
| Positive | Require the exact current object version. | Require the exact current object version. |

An object version is its last mutation's catalog stamp. Unrelated writes do not
change it; unchanged applies do. Delete/recreate receives a new stamp. The
repository checks caller expectations at atomic commit and returns the committed
record/version directly. Adapters must not substitute read/check/write sequences
or read the current object afterward to construct a mutation response. Internal
compilation conflicts are separate from stale caller versions: a concurrent
unrelated write may require recompilation with the same caller precondition.

Get, list and delete requests obtain their tenant from the authenticated local
principal; the wire messages' missing tenant fields do not authorize global
catalog access. An apply's manifest tenant must match that principal. Adapters
must use the tenant-scoped repository operations, bound input and response sizes,
and map structured errors without exposing another tenant's state.

Deployment pages are ordered by deployment ID within one tenant and optional
service filter. Tokens are opaque and bound to that scope and repository
generation; any catalog publication or repository reopen expires them. They do
not authenticate or authorize callers. Limits and token validity are checked
before selecting or cloning records, and pagination does not fetch artifacts.
Changing page size between continuations is permitted within the configured
limits. The repository rejects page size zero. In #37's wire adapter, a missing
`PageRequest` or zero `page_size` selects the adapter's configured positive
default within the repository limit: Protobuf cannot distinguish an omitted
non-optional scalar from explicit zero. The repository's page byte budget covers
encoded records; adapters also bound the entire wire response. Generated-client/
server tests over an in-memory transport cover generation conversion,
preconditions, scoped pagination, and unsupported watches against real small
directory catalogs. The adapter does not expose a management listener.

## Tenant-qualified routes

Service IDs are not globally unique. Every compiled `ServiceRoute` has a
required `tenant`, and every `BindingRoute` has `consumer_tenant` and
`provider_tenant`. Resolution keys include the tenant before service, route,
contract, or function selection. A route compiler must reject or keep separate
same-named services from different tenants; it must not rely on a convention in
the service ID string.

## Standalone Phase 1 RPC subset

The invocation adapter (#12) and management adapter (#37) implement their
standalone subsets in `latent-wire`. The [standalone node](../reference/standalone-node.md)
(#14) supplies their configured loopback listener and process composition.
Generated messages and service traits alone do not make the other control-plane
services callable.

| Service/method | Phase 1 standalone behavior |
| --- | --- |
| `ReleaseService` publish/get/list | Supported locally. |
| `DeploymentService` apply/get/list/delete | Supported locally. |
| `DeploymentService.WatchDeployment` | Explicitly unimplemented. |
| `RouteService.GetRouteSnapshot` | Supported for the current tenant-scoped snapshot; noncurrent generations are `NotFound`. |
| `RouteService.WatchRouteSnapshots` | Explicitly unimplemented. |
| `NodeService.GetNode` / `ListNodes` | Supported for the local node inventory only. |
| `NodeService.RegisterNode` | Explicitly unimplemented. |
| `NodeService.ReportInventory` | Explicitly unimplemented. |
| `NodeService.Heartbeat` | Explicitly unimplemented. |
| `ContractService`, `CapabilityService`, `AuditService`, `BindingService`, `TriggerService`, `PolicyService` | Explicitly unimplemented; these service adapters are outside the completed Phase 1 standalone subset. |

An adapter must return its transport's standard unimplemented status for every
listed unsupported method; it must never return an empty successful response.

## Compatibility record

This is a deliberate pre-Phase-1-stabilization source and wire break. The
repository has not released a stable Phase 1 API, and no generated client code
is committed. The initial #36 changes removed ambiguity at the Phase 1
foundation boundary:

| Prior shape | Replacement | Protection |
| --- | --- | --- |
| `wall_deadline_unix_millis` field 3 | `wall_time_limit_millis` field 12 | Field 3 and its name are reserved in both Protobuf budget messages. |
| `PlatformError.details` map field 4 | repeated typed `detail_items` field 5 | Field 4 and its name are reserved. |
| `InvokeResponse.error` field 6 | `declared_error` field 8 and `platform_failure` field 9 | Field 6 and its name are reserved. |
| `CancelResponse.accepted` boolean field 1 | enum disposition field 2 | Field 1 and its name are reserved. |
| unscoped route services/bindings | required tenant fields | Schema fixtures and descriptor contract tests require the fields. |

The #37 implementation adds upload field 5 (`contract_metadata_json`), explicit
release and snapshot tenant fields, and complete node inventory observations
without reusing existing field numbers. Older publish callers must supply the
new typed metadata even though protobuf decodes an omitted bytes field as empty;
the adapter rejects empty metadata. Inventory preserves optional/unmeasured
values, cache and topology availability, scheduler acceptance, quotas, pressure,
and health. Snapshot digests cover a canonical tenant projection rather than
global catalog state. The descriptor golden records these additive wire fields
and their presence semantics.

api/proto/phase1-descriptor-contract.json is a normalized, checked-in
FileDescriptorSet golden. tools/validate_contracts.sh builds the authoritative
descriptor with Buf and tools/validate_phase1_descriptor.py compares field
types, cardinality, oneof membership, enum values, service signatures, and
reservations with that golden. tools/tests/test_phase1_contracts.py exercises
the validator's drift detection and the cross-SDK surface requirements.

## Integration boundary

Phase 2 lifecycle #148 adds `PublishReleaseRequest.operation` field 4 and
`PublishReleaseResponse.operation` field 3 without reusing or changing existing
field numbers. Omission preserves existing publication callers. New unary
`GetReleaseLifecycle`, `GetReleaseOperation`, `ChangeReleaseLifecycle` and
`RenewReleaseEvidence` methods expose bounded lifecycle state and operation
receipts; actor/tenant authority comes from trusted authentication. Explicit
operation preconditions preserve generation presence, including present zero
for publication versus required positive generations for later mutations.
`ReleaseDescriptor.admitted` remains historical. See
[release lifecycle](../reference/release-lifecycle.md) for retention, uncertain
outcomes and renewal semantics. Generated Rust struct literals require the
additive fields; no generated source or new management-language SDK is checked in.

`AuditService.QueryPhase2Audit` requires explicit query scope and returns typed
records, bounded pagination and coverage. Node-wide queries require the trusted
operator claim. The obsolete untyped audit projection has been removed. Omission
of audit configuration leaves this optional service unavailable.

Optional `audit_ack` fields are additive: `PublishReleaseResponse` field 4,
`ChangeReleaseLifecycleResponse` and `RenewReleaseEvidenceResponse` field 2,
and `ApplyDeploymentResponse` field 3. `AuditAck` separates persistence status
from the authoritative mutation result and preserves presence of its attempt
sequence. Delete keeps its existing `Empty` response; bounded error/Delete
acknowledgements use `latent-audit-status` and optional `latent-audit-attempt`
metadata. Existing field numbers and enum values remain unchanged. The normalized
descriptor golden includes these additions; old generated clients may ignore
them, while new Rust response literals must initialize their optional fields.
See [audit semantics](../phase-2-audit.md) for loss, recovery and response ownership.

Phase 2 rollout #153 adds `rollout.proto` to the exhaustive manifest and its
five unary `RolloutService` methods for start, change, status, listing and
operation lookup. Required preconditions preserve optional integer presence:
Start requires present rollout revision zero and a positive base object
generation; Change requires a positive rollout revision. Responses separate the
canonical committed receipt, replay flag, catalog durability and audit
acknowledgement. Omitted node enablement returns Unimplemented.

The existing audit identity gains optional rollout revision, step and combined
state version, and the attempt gains an optional expected rollout revision.
These fields are additive and distinct from lifecycle/deployment generations.
Absent fields retain historical audit canonical bytes. The descriptor golden
records the new service and fields without changing prior numbers or signatures;
see [rollout semantics](../phase-2-rollouts.md).

### Controlled canary promotion (#154)

The rollout service adds an explicit optional Start policy, a distinct Promote
command and an authenticated Evaluate RPC. Existing command tags and field numbers
remain unchanged. Missing policy preserves manual rollout semantics; zero-valid
thresholds require scalar presence. Diagnostic reports preserve candidate and
baseline counts, fixed latency buckets and loss dispositions. Mutation responses
separate durable receipts from transient observation availability.

Audit conclusions gain an optional closed decision summary and typed canary
identities. Absent additions preserve legacy canonical records. Reports and
protobuf messages cannot construct the private observation input accepted by
catalog promotion. See [canary promotion](../phase-2-canary-promotion.md).

### Atomic eligible-release rollback (#155)

Change adds rollback at oneof tag 15 with a positive target-generation comparison.
New target messages preserve the historical generation and retained manifest
digest separately from the resulting route generation. Status field 20 exposes
the plan-bound target for new plans; receipt field 19 records it only for a
committed rollback. RolledBack state, Rollback action and RollbackApplied reason
are additive enum values. Older plans without a captured target remain readable
but cannot authorize a fresh rollback.

Audit identity field 17 records the validated rollback target generation; attempt
field 11 records the caller's expected target independently. Optional absent
fields preserve legacy canonical bytes. Existing RPC signatures and field tags
are unchanged. See [rollback semantics](../phase-2-rollback.md).

### Operator workflows and managed deployment recovery (#156)

Apply/Delete request field 3 optionally selects an audited operation with a caller
ID and explicit catalog-state precondition, alongside the existing object-version
precondition. Apply adds a compact receipt, replay flag and catalog durability.
Delete retains its Empty response and adds bounded operation/audit metadata.
`GetDeploymentOperation` returns a retained receipt or explicit unknown/uncertain
coverage; missing history is not evidence that a mutation never ran.

Get request field 2 explicitly requests a coherent managed snapshot, including
object absence. Ordinary Get retains its prior store path and limits; an adapter
that cannot supply the requested snapshot returns Unsupported. Snapshot response
fields and audit attempt field 12 (`expected_state_version`) are additive. The
descriptor golden includes these changes without renumbering existing fields.
See [operator workflows](../phase-2-operator-workflows.md) for replay, authorization,
finite retention, local package verification and client recovery semantics.

Phase 0 gate #25 and the executable build foundation in #2 are complete. This
work is reconciled with the finalized Phase 0 retained/replaced classification
and with `development`'s generated Rust, Component Model, and RPC ownership.
The hardened Protobuf services compile through `latent-rpc`, and the normalized
Buf descriptor golden is verified from the same exhaustive Protobuf manifest.

No dependency gate remains on this merged contract work. Changes are checked
by the normal `CI` workflow and the path-filtered `Phase 0 runtime regression`
workflow, including Phase 1 descriptor/SDK checks and retained executable
containment coverage. The Phase 0 full completion gate and heavy catalog scale
probe require explicit manual selection; see [validation](../../VALIDATION.md).

### Explicit publication references (#267)

The additive `PublicationRef` carries an exact ID and tenant. Release Get and
lifecycle requests add it at field 2; lifecycle changes and renewal add it at
field 5. Release descriptors add publication/package fields 13/14, lifecycle
records add publication field 12 and release operation receipts add field 14.
Audit identity field 18 records the captured publication ID. Existing component
fields retain their meanings, and legacy receipts keep their canonical bytes.

Deployment adds `publication` at 11 and output-only `requested_publication` at
12. Apply adds an optional component assertion at 4, and managed operation
receipts add the captured publication at 17. Requests choose one selector;
results may describe component and publication together. Old generated clients
ignore new result fields and can still address a unique component association.
New clients sending exact selection to an older server cannot fall back: the
legacy component selector is empty and the older server rejects the request.

See [public selection and recovery](../reference/publication-api.md) for
ambiguity, unscoped local compatibility, original manifest preservation and the
deployment operation-table upgrade. The descriptor golden deliberately records
these additions without changing any existing field number or RPC signature.

StartRollout adds optional candidate component assertion field 8. RolloutRelease
adds optional captured publication field 4, and RolloutOperationReceipt adds
base/candidate publication fields 20/21. AuditIdentities adds base/candidate
publication fields 19/20. InvokeResponse adds optional publication field 10;
its component field 3 and generation field 4 retain their meaning. These result
IDs describe captured sources and never provide execution authority. Present
invalid IDs cannot be normalized to absent legacy values. All six SDK interfaces
include corresponding presence-aware models and executable contract fixtures.

### Phase 3 capability policy control addition (#203)

`latent.control.v1.PolicyService` now has a concrete bounded implementation.
All original field numbers/types and RPC signatures remain unchanged. Additions
identify the closed policy language, policy/provider-binding record kind,
content digest and revocation state; mutations carry explicit operation IDs and
receipts. `ListPolicies` adds scoped opaque pagination and `GetPolicyOperation`
adds bounded historical outcome recovery. Explanation adds exact service,
publication, capability operation, typed resource and required policy/binding IDs.

The previously descriptive generic policy requests do not constitute a supported
executable language. The concrete profile requires kind/language, operation ID
and present expected generation; unsafe legacy omissions reject. Old generic
explanation subject/action/resource/attribute overrides must be empty, because
identity comes from the trusted transport context. No existing field is silently
reinterpreted as publication identity. Full semantics and limits are in
[durable capability policies](../runtime/capability-policies.md).

The normalized descriptor baseline deliberately records these additive changes.
They do not change the guest WIT ABI or install a new provider.

### Phase 3 capability audit and inspection (#210)

The descriptor baseline records additive capability audit and inspection fields.
`AuditIdentities` field 21 carries bounded, redacted capability provenance;
`AuditControlAction` value 10 and `Phase2AuditEventKind` values 16 through 18
identify capability calls, grant decisions and provider outcomes. New typed
context, revision, digest and outcome messages distinguish observed provider
acceptance from audit durability. Historical records omit the new context and
retain their canonical bytes. Existing field numbers and types are unchanged.

`CapabilityService` keeps its RPC signatures. List request fields 4/5 select a
deployment and optional node usage; response fields 3 through 6 expose revision,
tenant/node counters and sampled state. Descriptor field 6 adds binding
inspection. Explain request fields 6/7 provide a bounded typed resource and
optional hypothetical subject; response fields 5 through 8 expose revision,
binding inspection, required-audit policy and ceilings.

The formerly descriptive surface now has a closed executable profile: List
requires a deployment, tenant scope comes from authentication, and shared node
usage requires the trusted operator claim. Explain rejects the legacy principal
and attribute overrides; hypothetical subjects inherit the authenticated tenant
and cannot supply claims. Descriptions and sampled currentness are not grants.
The [capability audit and inspection contract](../runtime/capability-audit.md)
defines redaction, pagination, resource ownership and failure behavior. These
additions do not change the guest WIT ABI.

### Phase 3 HTTP trigger control (#223)

`TriggerService` now implements a closed HTTP profile. Existing RPC signatures
and field numbers are unchanged; `DeleteTrigger` still returns Empty with bounded
receipt/audit metadata. `TriggerTarget` fields 5?7 add explicit publication,
content revision and deployment object generation. Apply/Delete add an operation
ID and present global-state CAS. Responses add receipts, state/route generations,
catalog durability and audit acknowledgement; `GetTriggerOperation` adds bounded
historical reconciliation. A trigger's output generation is not a mutation CAS.

`AuditIdentities` fields 22/23 and action values 11/12 identify trigger operations
and object versions. Historical audit records omit these additions and retain
their canonical bytes. The descriptor baseline deliberately records the additive
changes. This delivery changes no guest WIT definitions.

Profile-less Phase 1 trigger declarations remain structurally decodable but are
not executable. The concrete HTTP profile requires all target pins, six closed
configuration fields and explicit CAS; it never reinterprets a component digest
as a publication selector. See the [HTTP trigger contract](../reference/http-triggers.md)
for authorization, finite ownership, replay, recovery and listener boundaries.

### Phase 3 first-class static web targets (#495)

`TriggerTarget` adds the `TriggerTargetKind` discriminator at field 8 while
preserving application fields 1 through 7. Both variants require an explicit
discriminator; omitted, unspecified and unknown kinds are rejected. `STATIC_WEB` carries only the exact
publication and rejects application-only fields, so older buffered-v1 clients
retain their wire shape and new static targets cannot synthesize deployment or
component identity.

Trigger operation receipts add the tagged `TriggerReceiptTarget` at field 21
and its closed target-kind enum. Obsolete format-v1 fields 14 through 18 and
their names are reserved after removal. Only format-v2 tagged receipts are
accepted; static receipts have no application execution identity. There is no
compatibility reader or automatic upgrade. Current field numbers and RPC
signatures remain unchanged.
The normalized descriptor golden deliberately records the new enums, messages,
and fields. See [ADR-0043](../../adr/0043-select-static-web-publications-as-first-class-http-targets.md)
and the [HTTP trigger reference](../reference/http-triggers.md).

`AuditIdentities.static_web` at field 24 adds the exact static web manifest,
asset-layout digest and positive web generation. Static trigger records preserve
their publication and trigger identities and omit component, deployment and
revision identities. An untouched application-route generation of zero remains
valid for static-only nodes. Older application audit records omit the new field
and retain their bytes; no existing field or enum is renumbered. The descriptor
golden deliberately includes this additive message and field.

### Phase 3 componentless web control (#226)

The descriptor baseline adds six `ReleaseService` methods: `PublishWebPackage`,
`GetWebPublication`, `GetWebOperation`, `ChangeWebLifecycle`, `RenewWebEvidence`
and `PrepareWebPublication`. All existing descriptors, field numbers, enum values
and RPC signatures remain unchanged. The web methods use their own typed
request/response messages rather than reinterpret legacy component selectors.

`WebOperationReceipt` records publication, authenticated actor, exact operation
ID, action/reason, expected/resulting lifecycle generations, request digest and
replay state. The three mutation response types preserve `operation` at field 1
and `audit_ack` at field 2; their payload bytes and owned sizes match the common
preflight representation. Web lifecycle state remains distinct from sampled
eligibility and the optional renderer descriptor.

Preparation requires the exact publication, positive lifecycle generation and
an explicit bounded wait. Its response reports the selected component and ready
state, not a capsule admission grant or activation permission. Web management
does not by itself enable Angular T1, additional renderer imports or providers.
The [management reference](../reference/management-services.md#web-publication-and-preparation)
defines the trust fence, finite ownership and uncertainty boundary.

### Phase 4 transaction definitions and State capability audit (#382, #397)

The descriptor baseline adds `latent/control/v1/state.proto` and
`latent/transaction/v1/transaction.proto`. Their four `StateService` and seven
`TransactionService` methods describe bounded namespace/entity selection,
explicit management operations, commands, fresh queries and outcome/effect
recovery. The golden preserves all earlier field numbers, types, oneofs,
existing enum values and service signatures.

`AuditCapabilityResourceClass` appends `STATE` at value 11 for the typed State
capability decision already emitted by this delivery. Values 0 through 10 and
the rest of the earlier audit descriptor remain unchanged. The other twelve
earlier file descriptors are unchanged in full. The strict descriptor validator
continues to reject any unreviewed semantic change.

This record freezes transport definitions. The companion
[transaction contract](transactions.md) defines host authority, durable formats
and recovery identities; these definitions grant no access and do not install a
transactional runtime. Later methods or fields require another reviewed baseline
update.
This record freezes transport definitions. The companion
[transaction contract](transactions.md) defines host authority,
durable formats and recovery identities; adding a descriptor grants no access
and does not install a transactional runtime. Later management deliveries append
their methods and fields through separately reviewed descriptor updates.

## Alpha removal of component-only release selectors

The SDK stream substrate adds `AUDIT_CAPABILITY_RESOURCE_CLASS_STREAM = 11`
to the capability audit enum. Values 0 through 10 and all message fields keep
their existing wire numbers. Stream evidence remains distinct from an HTTP
response or protocol acknowledgement; `HOST_COMPLETED` records only the
local host operation. The descriptor baseline deliberately includes this
additive enum value.

Release get, lifecycle inspection, revoke/retire and evidence renewal now require
an exact authenticated-tenant `PublicationRef`. Their obsolete request `digest`
field 1 is removed and reserved by number and name. The CLI requires
`--publication ID`; positional component digests fail before dispatch. An old
wire message containing only field 1 decodes without a publication and is
rejected rather than resolved through a unique-component fallback.

Output component digests remain checksums. Publication/operation identities,
mutation preconditions, tenant isolation and current authority checks remain
explicit. See the [current publication API](../reference/publication-api.md).
This alpha change supersedes the earlier release-selector compatibility record;
no deprecation interval or obsolete client compatibility is promised.

## Additive privileged activation-tree inspection

Issue #709 adds `NodeService.InspectActivationTree` and its four messages and
three closed diagnostic enums. Every earlier declaration, field number and RPC
is preserved. Producer details use `activation.diagnostic.v1` internally;
public invocation and browser errors continue to discard that detail.
Unknown enum numbers and optional zero values survive all six common models
and native transports. See [activation inspection](../reference/activation-inspection.md).

Caller-supplied root/parent IDs now reject before an external activation is
accepted. These IDs cannot authorize a tree edge. Trusted local service brokers
derive lineage from the actual parent owner and authenticated tenant.

## Additive immutable target inspection

Issue #716 adds the unary `NodeService.InspectHttpTarget` method, eight bounded
inspection messages and three observation enums. The descriptor contract
preserves every existing file, message, field number, enum value and RPC. The
node descriptor additionally imports the existing release descriptor for exact
publication identities.

The authenticated tenant administrator receives coherent, stale or unavailable
observations of the selected catalog and policy owners. Optional preparation
inspects the same admitted readiness owner without materialization or guest and
provider execution. The reply reports actual provider imports and validated
structural type imports separately, and preserves numeric option presence and
future enum values. See [target inspection](../reference/target-inspection.md).

Engine configuration digests and internal sealed metadata fingerprints retain
their separate meanings. Live grant checks are explicitly absent; an inspection
does not grant execution or mutation authority. Public invocation and browser
error projections retain their existing disclosure rules.

## Phase 4 transaction and management descriptor additions

The Buf 1.72.0 descriptor baseline adds `latent/transaction/v1/transaction.proto`,
`latent/control/v1/state.proto` and `latent/control/v1/dispatcher.proto`. The seven
transaction, six state and three dispatcher methods use independent bounded
messages. Every prior file, field, enum value and service signature is preserved.
The audit descriptor adds state and dispatcher targets at fields 25 and 26,
state resource class 11 and control actions 13 through 29; all prior audit rows
remain exact.

These definitions describe [transaction and recovery contracts](transactions.md).
They do not establish that a host implements the profile or grant access from
a namespace, command, effect or receipt identifier. WIT guest ABI versions and
durable storage formats retain their separate compatibility boundaries.

## Additive immutable target inspection

Issue #716 adds the unary `NodeService.InspectHttpTarget` method, eight bounded
inspection messages and three observation enums. The descriptor contract
preserves every existing file, message, field number, enum value and RPC. The
node descriptor additionally imports the existing release descriptor for exact
publication identities.

The authenticated tenant administrator receives coherent, stale or unavailable
observations of the selected catalog and policy owners. Optional preparation
inspects the same admitted readiness owner without materialization or guest and
provider execution. The reply reports actual provider imports and validated
structural type imports separately, and preserves numeric option presence and
future enum values. See [target inspection](../reference/target-inspection.md).

Engine configuration digests and internal sealed metadata fingerprints retain
their separate meanings. Live grant checks are explicitly absent; an inspection
does not grant execution or mutation authority. Public invocation and browser
error projections retain their existing disclosure rules.
The additive baseline also includes the three `DispatcherService` management
methods and their typed request, response, generation, snapshot and operation
receipt messages, together with the typed audit state and dispatcher targets.
The 2026-10-03 regeneration used Buf 1.72.0 and retained all field names, numbers,
types, nested messages, oneof membership, enum values and service signatures
from both the earlier transaction source and current development. These are
contract definitions; they do not qualify installed dispatch or transport
execution.
`PlanEffectMutation` prepares a finite descriptive plan. Effect redrive,
reconciliation and termination require that complete original plan when calling
`MutateState`. Receipt recovery preserves the original action, record version,
policy digest and operation ID while requesting a separately current read
publication. An expired historical plan can describe an already completed
operation. It supplies neither a grant nor provider proof. Provider confirmation,
administrator declaration and scheduled redrive remain separate typed facts.
Historical effect records without the new record version remain readable and
cannot authorize a new mutation.

The golden matches the frozen sixteen-operation client descriptor and was
reviewed against every prior named row using actual Buf output. The
[transaction reference](transactions.md) describes the separate guest ABI,
durable-format, authority and production qualification boundaries.

## Captured transaction staging observation

`TransactionStagingWitness` adds a host observation to privileged activation
inspection. `ActivationTreeNode.transaction_staging` uses the previously unused
optional field 15; existing field numbers and meanings remain unchanged. The
witness records the captured activation, command, attempt, transaction and
publication identities, mutation and intent counts, state bytes, and observation
time. It appears only after the original host captures an intent and grants no
persistence, cancellation, retry or cleanup authority. Older clients may ignore
the added field; absence does not prove that no intent was captured.

## Captured namespace policy observation

`NamespaceInspection.policy_digest` adds optional string field 12. It describes
the exact captured policy/binding revision and supplies no permission, renewed
grant or mutation proof. Existing namespace-policy field 11, field numbers,
presence rules and historical meanings remain unchanged. Older clients can
ignore the addition; absence is an unavailable observation.

The October 11, 2026 descriptor regeneration uses pinned Buf 1.72.0 and verifies
every prior descriptor semantic before admitting only this field and its
synthetic optional oneof. All six transaction client models and maintained
Protobuf producers follow the same authoritative source.

## Retired command floor release

The October 12, 2026 regeneration adds only
`AuditControlAction.AUDIT_CONTROL_ACTION_COMMAND_FLOOR_RELEASE` at number 30 and
`StateMutationKind.STATE_MUTATION_KIND_RELEASE_EXPIRED_COMMAND_FLOOR` at number 6.
Pinned Buf 1.72.0 output was compared against every prior descriptor semantic;
removing exactly these two entries restores the previous golden byte meanings.
All existing enum numbers, fields, reservations and sixteen client operations
remain unchanged. The six transaction models and Node descriptor retain both
additions and exact current source identities. A descriptive enum value grants
no floor-release authority; the protected clock, native owner and audited
maintenance receipt still determine whether a release can run.

## Original command cancellation audit

`AuditControlAction.AUDIT_CONTROL_ACTION_COMMAND_CANCEL` adds the previously
unused number 31. Its durable action is `command-cancel`; all previous enum
numbers, durable action spellings, messages, services and historical records
retain their meanings. Removing only this enum entry restores the previous
descriptor contract. The selected SDK model surfaces and transaction profiles
are unchanged; the current supporting-source digest follows the new audit
definition.

The existing command cancellation RPC requests cancellation on the original
managed owner after fresh authorization and protected original-record lookup.
`Requested` describes only the accepted request. Missing live ownership or
already accepted commit I/O remains `RecoveryRequired`; neither a staging
observation nor a cancellation request proves a durable abort.

## Exact publication preparation

The October 21, 2026 descriptor regeneration records the additive
`ReleaseService.PrepareRelease` RPC introduced by #1255. Its request carries
the exact publication, lifecycle generation and maximum wait at fields 1â€“3.
Its response carries publication, lifecycle generation, component digest and
prepared status at fields 1â€“4. Preparation preserves the existing tenant,
publication and lifecycle checks; the request supplies no execution grant.

Pinned Buf 1.72.0 output was compared against the complete previous descriptor.
Removing exactly this RPC and its two new messages restores every previous
descriptor semantic. No existing field, service signature, reservation or enum
value changes. The .NET generation lock follows the same authoritative source:
the pinned Grpc.Tools 2.71.0 generators reproduced all sixteen previous outputs
before regeneration, and only `Release.cs` changes with the current proto.

## Runtime retirement diagnostics

The December 2 descriptor adds `DIAGNOSTIC_REASON_RUNTIME_OWNERS_OUTSTANDING`
at value 27. The existing `configured_bound` and `calculated_requirement`
fields carry the zero retirement bound and the outstanding owner count at
refusal. Older clients can retain the numeric reason. The six generated
client profiles name the new value.

Field 11 of `ActivationDiagnostic` carries optional `RuntimeOwnerCounts`.
Its seven unsigned fields report the task, executor, queued work, wait, timer,
result and native owners from the original cleanup refusal. Presence means the
node retained all seven counts. Older retained records and earlier clients
can still use the total in field 7. The existing tenant-scoped inspection RPC
carries the observation.

## Runtime resource diagnostic reasons

The October 25, 2026 descriptor update records the additive `DiagnosticReason`
values 17 through 26 for the original runtime owner limits, native thread-start
limit, native-memory exhaustion and engine stack exhaustion. Removing only these
ten values restores the previous descriptor golden exactly. Existing numbers,
fields, reservations, messages and service signatures remain unchanged.

The six generated client models expose the same constants and retain unknown
numeric values. These labels grant no authority and do not replace the original
invocation outcome, establish API attribution, or prove physical retirement.

## Bounded publication maintenance

The publication-retention operator adds audit actions 32 through 35 for pin,
unpin, delete and reclaim; the `PublicationMaintenanceKind` enum; fifteen new
request, response and record messages; and four unary `ReleaseService` methods:
`GetPublicationRetention`, `MaintainPublications`,
`AssessPublicationReclamation` and `GetPublicationMaintenanceOperation`.

The normalized descriptor generated by pinned Buf 1.72.0 was compared with the
complete previous golden. Removing exactly those 24 additive descriptors
restores every previous descriptor value and its ordering; existing field and
enum numbers, service signatures, oneofs and reservations remain unchanged.
The transaction requirements record follows the changed audit source digest,
and the .NET generated-protocol lock follows the changed release definition.
These protocol additions grant no maintenance authority: authenticated tenant
scope, exact selection and fences, durable audit admission and native reference
checks remain required.


## Optional outbound-stream quarantine observation

`CapabilityResourceUsage.stream_quarantined_connections` is an additive
optional `uint64` at field 4. Node-authorized diagnostics may report the sampled
count already included in stream owner and connection totals. Absent means no
observation, including an older node; present zero is an actual sampled zero.
Tenant usage never carries the field. Existing protobuf decoders discard the
unknown tag, and the fixed counter map retains exactly its previous keys, so
older closed-map CLI validation continues to accept the response. The six
profile models preserve field presence; no new permission or readiness follows.

Field 5, `stream_waiting_reads`, is an optional `uint64` in the same node-only
response. It counts authorized blocking reads awaiting readiness on their
original sockets. Its value is bounded by both connections and pending
operations. Older protobuf readers discard the field. The pinned Buf 1.72.0
descriptor and client profiles preserve absence and observed zero for each field.

Field 6, `stream_available_connection_slots`, reports how many entries the
current provider generation could reuse at inspection time. Each unpolled
opening and each connection still held for cleanup occupies its original
slot. Earlier generations retain their own slots across rotation, so their
owners are included in node totals without reducing this count.

The node operator sees `streamAvailableConnectionSlots` alongside the
configuration epoch. Zero means no reusable entries or a stopped provider.
An absent field means the node supplied no observation. A free slot reserves
nothing. A connect still needs destination authority, activation capacity
and an available I/O budget.
