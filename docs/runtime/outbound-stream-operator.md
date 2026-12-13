# Protected outbound stream administration

The stream installation remains explicitly gated by the development build
features and the architecture/security prerequisite in
[#737](https://github.com/KirilsTurkins/latent-service-fabric/issues/737).
The ordinary default node refuses this installation. The helper enables no
production profile and installs no socket or daemon. Preparation runs only the
selected node's bounded configuration check.

`tools.outbound_stream_operator.configure()` prepares a closed node input for
an explicitly selected development profile. It preserves existing credentials,
budgets, providers and bindings, validates the maintained provider schemas and
the original 64 KiB node input bound, and refuses an input overwrite of an
already configured stream provider. Save this input in an owned protected file
and run the actual node's `check-config` before startup; schema validation is
not a substitute for the node's platform, permission or feature checks.

The `latent-dev stream-operator prepare` command performs that protected preparation and invokes
one actual `latentd check-config` using the selected node binary. Put the
installation and its consumer bindings in a private `installation.json`:

```json
{
  "installation": {
    "identity": {"id": "streams", "tenant": "examples", "service": "stream-host", "epoch": 1},
    "configuration": {
      "formatVersion": 1,
      "profile": "lsf-outbound-streams-v1",
      "destinations": [{
        "endpoint": {"host": "127.0.0.1", "port": 32123, "transport": "tcp"},
        "addresses": {"networks": ["127.0.0.1/32"], "specialAddresses": ["127.0.0.1"]},
        "resolution": {"kind": "static", "addresses": ["127.0.0.1"]}
      }],
      "limits": {"maximumTransferBytes": 65536, "idleTimeoutMillis": 1000, "absoluteTimeoutMillis": 5000}
    }
  },
  "bindings": [{"name": "mail-stream", "tenant": "examples", "consumerService": "examples/mail", "providerService": "stream-host", "contract": "latent:network/streams@0.1.0", "providerBinding": "stream-installed"}]
}
```

Set `nonblocking` to `true` on the installation to select the optional guest
companion. A connect may then remain in flight while the guest observes its
readiness.

For opted-in C clients using named IPv4 endpoints, set
`installation.configuration.namedIpv4` and `installation.nonblocking` to
`true`. Give the publication an explicit canonical TCP name and port and
include `resolve-ipv4` and `connect` in its stream operations. Each successful
lookup and each admitted connection consumes its own outbound request. DNS
uses the configured resolver, validates the answer set, and retains the
selected IPv4 address through the shorter of its TTL and the provider deadline.
The connection revalidates the original publication grant and provider generation
before using that address. The development installation supports this profile.
[Named IPv4 workload and authority checks](../testing/evidence/c-named-ipv4-2026-12-05.json)

Installing the v1 TCP provider enables bounded journal overlap for ordinary
simultaneous reads and writes. The optional nonblocking companion uses the
same journal owner. The journal reserves an attempt and a terminal record
for each operation before admitting it. It permits up to four concurrent stream
operations, including at most one monotonic clock read for a poll deadline,
within the configured queue, disk and original memory limits. Other critical
operations retain exclusive admission. After a restart, each unfinished
sequence must be reconciled before the node admits a new critical attempt.
The journal can read this history with either installation setting.

Use an existing protected base node configuration with the Phase 3 budget,
durable audit and capability-policy owners described in the
[standalone reference](../reference/standalone-streams.md). Its credentials and
all existing HTTP providers and bindings are preserved. The output's parent
must already be private, and the output must not exist:

```sh
latent-dev stream-operator prepare \
  --node /path/to/latentd --base-config /private/node/base.json \
  --installation-record /private/node/installation.json \
  --output /private/node/prepared.json --development-profile
```

The frozen developer frontend includes this operator, both canonical provider
schemas and its locked schema-validator dependencies, using the existing
frontend file, license and provenance inventory. Contributors can invoke the
same owner with `python3.13 -m tools.outbound_stream_operator`.

The output is a new protected file. Preparation never overwrites a running
configuration or starts a node. The selected node performs its own platform,
protected-input and feature checks, with no profile fallback. A refused or
interrupted check returns failure and retains the file for private owner
review; retrying requires a separately named new output. The command invokes
no provider mutation or grant RPC. It bounds the check to 30 seconds and 64 KiB
per output stream through the existing process owner, rechecks the prepared
bytes afterwards, and emits no node output or input paths. It also reopens the
protected base and installation record and compares their original bytes before
creating the candidate and after the check. A changed or unavailable source
fails the command; a candidate already created stays private for owner review.
These local snapshots do not lock either file, detect transient changes between
checks, or establish the live node's current configuration. It binds the selected
node executable (at most 256 MiB) by its actual SHA-256 and byte size before and
after that one check; a changed executable fails explicitly. This executable
identity does not attest its source, version, publisher or installation. An accepted check
reports `providerReadiness: "not-observed"` and `executionPermission: false`:
it establishes neither actual installation nor a working stream. Current
kernel/provider qualification gates still prevent production enablement. The
frontend packaging campaign exercises the actual frozen command outside the
checkout with private files and an explicit Python configuration-check process
double, including refused-check retention. That packaging observation is not
real `latentd` installation or controlled-peer stream qualification; its receipt
keeps `realLatentd: false` and `providerReadiness: "not-observed"`.

Use a `latent` CLI built with this source for operator commands: the operator sends the retained
client-file digest through the existing temporary-file-backed stdin owner, and the CLI checks the actual
opened bytes before using credentials or issuing a request. An older CLI that
does not support this check refuses the command. This binds the bytes consumed
by each trusted CLI process; it does not attest the selected executable or
undo an already-dispatched operation.

For an already installed provider, put this specification in a private
directory. Use the actual provider descriptor from the node startup record and
the exact signed publication selected for the consumer:

```json
{
  "node": "operator-workflow-test",
  "tenant": "examples",
  "provider": {
    "id": "streams",
    "tenant": "examples",
    "service": "stream-host",
    "capability": "latent:network/streams@0.1.0",
    "profile": "lsf-outbound-streams-v1",
    "configurationDigest": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "configurationEpoch": "1"
  },
  "consumer": "examples/mail",
  "publication": "publication:sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "principal": {"kind": "administrator", "subject": "workflow-operator"},
  "destination": {"host": "127.0.0.1", "port": 32123, "transport": "tcp"},
  "operations": ["connect", "read", "ready", "inspect", "close", "chunk-bytes"],
  "ceiling": {"operations": 32, "inputBytes": 4096, "outputBytes": 16384, "wallTimeMillis": 1500},
  "bindingId": "stream-installed",
  "policyId": "stream-allow"
}
```

For a publication that needs several destinations, replace `destination` with
`destinations`, an array of one to eight distinct host, port and transport
objects in the same format. The operator binds the complete set to its private
state and uses it for both grant and revoke. Reordering the entries reopens the
same owner. A one-entry array also reopens an existing single-destination owner.
The installed provider still checks each requested connection against its
configuration.

The example limits the application to receiving data. It may open the
connection, wait for readiness, read and inspect chunks, and close. Both
the provider binding and the publication policy carry the same operations.
A library that sends bytes needs `write` in its reviewed selection.

The field accepts a nonempty set of distinct operation names. Their order has
no effect. Omitting it retains the existing eight-operation TCP policy. Reopen
a restricted operator with the same selection when inspecting, revoking,
recovering or adopting a generation. Its durable owner binds that selection.

The optional `ceiling` limits the binding and the publication policy together.
Supply all four nonnegative integers. The maximums and existing defaults are
128 operations, 1,048,576 input bytes, 1,048,576 output bytes and 10,000 ms.
A zero caps that dimension at zero. The node intersects these limits with its
other grants and the activation's remaining budget. Use the same values when
reopening this operator state to inspect, revoke or recover the original grant.

On Linux, the authenticated node stored those four example limits in both the
binding and the allow rule for a signed test publication. Omitting them on
reopen left both records intact. Revocation retained the endpoint, operations
and limits. Repeating it kept the same deny generation.
[Authenticated operator results](../testing/evidence/stream-operator-grant-ceilings-2026-12-02.json)

The digests above are placeholders. A publication identifier must use the
canonical `publication:sha256:` prefix followed by 64 lowercase hexadecimal
digits; invalid identifiers are refused before creating a new owner or
sending a new grant or revoke. An existing matching legacy owner can still
reopen and recover its original pending operation. The descriptor is
installation information, not authority. The existing policy RPC authenticates the supplied private
client configuration and requires administrator authority in the selected
tenant. Global usage inspection additionally requires the node operator claim.
Keep the specification, client configuration and state directories private;
files and ancestors must satisfy the maintained ownership/link protections.

```sh
mkdir -m 700 stream-operator-state
python3.13 -m tools.outbound_stream_operator grant \
  --cli /path/to/latent --client-config /private/client/config.json \
  --state-dir "$PWD/stream-operator-state" \
  --specification /private/operator/stream.json
```

The returned capability/policy pair belongs in the normal deployment's explicit
grants. The helper applies one exact provider binding followed by an audited
policy limited to the selected principal, consumer, publication and TCP
destination. In this example both records carry the six receive-side operations
and their selected ceilings. The grant applies only to the named TCP destination.
The node still checks the binding, publication and provider currentness during
actual admission and operations.

To investigate a call, keep the same private inputs and select its root activation.

```sh
latent-dev stream-operator audit --root-activation smtp-retired-identity \
  --cli /path/to/latent --client-config /private/client/config.json \
  --state-dir "$PWD/stream-operator-state" \
  --specification /private/operator/stream.json
```

The client needs tenant audit access. The command matches records for the
owned publication, consumer, binding, stream capability and provider configuration
within one retained tenant snapshot. Supply both `--from-unix-millis` and
`--to-unix-millis` to narrow the window. A scan reads at most 64 pages of up
to 64 records each. If it cannot reach the end, it fails without a partial total.

`operations` counts attempts and outcomes per operation. An unpaired event can
mean its counterpart lies outside the retained window. An unknown write can
have reached the peer. Neither observation authorizes a retry. The `coverage`
counters, including observation loss and unknown outcomes, describe the tenant
journal as a whole. Compare those with the activation-specific operation counts
before drawing conclusions. A committed close says nothing about mail delivery.
The output contains no request bytes, credentials, raw records or page tokens.

Use the same arguments with `revoke` to publish a durable deny at the last
confirmed owned policy generation. The helper neither deletes another owner's
record nor refunds physical resources; inspect actual node usage and retirement
after revocation. Use `inspect --deployment NAME` for the bounded existing
capability inspection RPC. It selects the exact stream contract and provider
profile, and refuses a deployment whose returned publication differs from the
protected owner, including a missing publication. Binding generations and
changed/revoked/unavailable states remain descriptive diagnostics, even when
they differ from the saved provider descriptor. Empty results and unavailable
counters remain unavailable; inspection grants no execution permission or
readiness and changes no local owner or remote grant.

A tenant administrator can use `inspect --deployment NAME --tenant-only` with
the same private CLI, client configuration, specification and state directory.
This requests the deployment and its tenant usage through the tenant-scoped
capability RPC. The response contains `nodeUsage: null`. Omit `--tenant-only`
with a node-operator credential to include node-wide usage and quarantine counts.

Add `--capacity` to either inspection command for a counts-only view.
It omits publication, tenant and endpoint identifiers. Missing readings
appear as `null`.

With tenant session accounting enabled, `--tenant-only --capacity` shows
the current reservation, largest single-root peak and number of roots
that saw a refusal for each runtime resource. The five `session_*_roots`
counts record drain, cancellation, stale wake rejection, blocked retirement
and completed retirement for roots still held by this tenant's sessions.
One root can appear in several counts. Dropping its last session reference
removes it from this view. Only node operators can inspect the cumulative
`closed_runtime_*` counters across tenants. Neither view changes admission.

The session memory fields cover direct charges on live session ledgers.
Confirmed native allocations are part of reserved native capacity. Keep
delegated envelopes separate from direct charges on child sessions.
When `session_memory_available` is zero, the ledger could not supply a
complete observation. The byte fields then have no value.

Use `inspect --capacity --require-current` before a planned rotation and again
after adopting the new provider, applying the grant and publishing the binding.
It requires the original operator state directory and node inspection rights.
The installed plan must identify the same publication, binding revision,
allow-policy revision and provider configuration digest as the retained records.
The running provider and the plan must report the recorded epoch. A pending
operation, a retained deny, a stopped provider or incomplete observations fail
the check. Ordinary inspection remains available to diagnose mismatches.

The result contains capacity counters and `ownedPlanCurrent: true`. It grants
no execution permission and cannot reserve the generation against a concurrent
change. With `--wait-idle`, each sample must also pass this check. A change
to the binding or any policy revision between samples stops the wait with
`stream-operator-plan-changed`, even if the new grant is valid. Inspect the
replacement plan separately before starting another drain check. A current
plan can have busy or quarantined connections.

The [installed SMTP rotation](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49096322496)
observed epoch 1 before reload. The original plan then failed with
`stream-operator-plan-revision-changed`. After adoption the operator reported
`stream-operator-no-owned-plan` until the replacement grant was applied.
The published epoch 2 passed inspection and the restarted node passed both
the current-plan and idle checks.

Use `inspect --capacity --wait-idle` with node inspection rights after a restart
or after adopting a rotation. It reads up to 16 snapshots with a quarter-second
pause between busy results, under the command's existing 90-second deadline.
A changed revision or epoch, a stopped provider or missing stream counters
ends the wait. The operator releases its local lock between reads. It sends
no policy changes and leaves admission open.

The `stream-usage-idle` outcome means all connection slots were available
at the observed epoch. The provider reported zero live stream bytes, owners,
operations, retained chunks, waiting reads, quarantines and retired slots or
generations. New calls can arrive immediately. This check covers tracked
streams only. Maintenance, other capabilities, operating system buffers
and the stop-time drain marker have separate lifetimes.

On a dedicated node, add `--include-sessions` to
`inspect --capacity --wait-idle` to wait for other capability sessions too.
The `sessionBalance` result shows live sessions, runtime roots, occupied
broker slots and outstanding budget references after session closure.
All four must reach zero in the same sample as the stream counters. The
option fails if the node lacks tenant session accounting or if the budget
counts reset or saturate. Busy tenants can prevent a successful result.
Admission stays open. Guarded stack mapping and unmapping totals are
available separately in `nodeUsage` because caches can retain mappings.

After stopping stream admission, look for `stream_tracked_owners_drained`
in the node counts. A value of `"1"` means the lifecycle owner observed the
current generation retired, its registries closed and all tracked connections,
pending operations, chunks, quarantines and slots released across generations.
A value of `"0"` means drain is incomplete. A running provider or an older
node can omit this observation, shown as null in the capacity view. An idle
provider with zero connections can still accept work. Check maintenance
owners separately. This marker cannot establish kernel memory retirement.

For example, compare `streamAvailableConnectionSlots`, `stream_retired_slots`,
`stream_pending_operations` and `streamQuarantinedConnections` during rotation.
The node reports these as decimal strings. A null count means that measurement
was unavailable. `unavailableCount` counts the scope's unavailable diagnostics.
Use the full inspection to see their reasons. The snapshot reserves no capacity
and grants no execution permission.

An authenticated tenant administrator inspected its deployment through the frozen
Linux frontend on a standalone node. The response identified the tenant scope
and returned `nodeUsage: null`. The same credential received a permission
denial for node-wide usage. The run used a signed test fixture with the clock
provider installed and checked that the policies and deployment stayed intact.
[Packaged inspection results](../testing/evidence/stream-operator-tenant-inspection-2026-11-23.json)

For a retained stream observation, the authenticated node-operator usage result
includes optional `nodeUsage.streamQuarantinedConnections` as a decimal string.
It counts original quarantined connections across the current and up to eight
retired provider generations using checked addition, which refuses overflow.
The bounded scan samples registry slots, quarantine and generations separately.
An opening that moves or a slot that is reused during the scan can be missed;
an opening in quarantine can be counted both as an opening and as a quarantined
connection. Consequently `stream_owners` is not an atomic observation or a
complete lower or upper bound on owners at any single instant. The observed
quarantine count is already included in `stream_owners` and
`stream_connections`; do not add it again.
An outstanding opening can exist before any physical socket is created.

`nodeUsage.streamWaitingReads` counts authorized reads that reached the socket
and are waiting for it to become readable. The signed drain test waits for one
such read while its peer holds the connection open. Once the drain finishes,
the same node must report zero.
Each provider's 32 registry rows are shared by live or retiring connections
and pre-registration openings. A connect can therefore return `Exhausted`
before pool admission if those rows are occupied, even when the pool has room.
An unexpected destructor unwind can leave its bounded opening row outstanding
until that provider is destroyed. During connected-pool cleanup the socket can
drop before the original pool lease; an empty row snapshot can also precede
retirement of the outer future allocation. Neither establishes physical
retirement.
The quarantine count reports
retained connection slots, not bytes or proof of kernel retirement. The field
is absent when the node has no valid retained quarantine observation or uses
an older protocol; absence is not zero. An inconsistent custom observation is
omitted without changing the original totals. An observed zero is `"0"`.
The local `stream-control` status also reports `quarantinedConnections`.

The local report shows `maximumConnections`, `maximumConnectionsPerTenant`
and `maximumConnectionsPerActivation`
for the current configuration epoch. Compare `occupiedConnectionSlots` to the
first limit. A pending open counts even before it dials, and a slot still held
for cleanup counts until the registry can reuse it. `retiredConnectionSlots`
counts occupied slots in previous generations separately. Both observations
use the admission table. They can change between samples. A free slot alone
cannot guarantee admission under session, tenant or node limits.

`availableConnectionSlots` drops to zero when admission stops. Check
`peakOccupiedConnectionSlots` to see short bursts between inspections.
The peak includes provisional slots while the remaining checks run.
`tenantConnectionRefusals` counts refused openings when the caller's tenant
has reached its cap and another slot is still available. A tenant can
therefore receive an exhaustion error while global availability is positive.
The provider uses the sealed session tenant across all destinations. Its
identifier never appears in the status. The counter saturates and starts
over on rotation. Old owners remain subject to shared pool limits.

`connectionCapacityRefusals` counts opening attempts that found the registry
full. A refusal by an activation limit, a closed provider or a destination
rule does not increment it. The counter saturates at the largest unsigned
64-bit value. Both measurements start over on rotation. Neither reports
successful dials or application requests.

On a node that exposes its admission table, authenticated inspection with
node usage includes six counters alongside `streamAvailableConnectionSlots`.
Tenant-only inspection omits the entire group. If an older provider supplies
no table, leave these observations unknown.

| Counter | Meaning |
| --- | --- |
| `stream_connection_limit` | Maximum slots in the current generation |
| `stream_occupied_slots` | Slots held now, including pending opens and cleanup |
| `stream_opening_owners` | While running, opening reservations observed without a live connection object across current and retired generations. Already included in `stream_owners` |
| `stream_peak_slots` | Highest occupancy in this generation |
| `stream_retired_slots` | Slots still held in earlier generations |
| `stream_capacity_refusals` | Attempts refused because the current table was full |
| `stream_tenant_refusals` | Attempts refused at a tenant limit while capacity remained |

Availability can fall below the limit minus occupancy during shutdown or
when opening sequence numbers run out. An idle table can still show earlier
refusals. Read the counters with `stream_configuration_epoch` before comparing
two samples.

Each mutation records its original intent and operation identity in protected
state before dispatch. The exact encoded policy travels as the existing private
stdin payload immediately after the client-configuration pin; the retained
selected-policy file is a private draft, not evidence of the applied bytes,
and is not reopened for dispatch. A
staging failure sends no child request and retains the original journal for
review. An uncertain response or transport exception retains
that intent and prevents subsequent mutations. `recover` reads the original
public operation receipt and current policy, validates the exact original
document, and settles local state. It never resubmits an apply. An unknown or
expired receipt remains unresolved. Confirmed repeated requests read the owned
record without applying it again; foreign or changed records require explicit
operator review. Changing the publication, endpoint, provider identity or private
client configuration fails closed under the existing owner. A new provider
generation must be adopted explicitly as described below.

Confirmation checks exact stamp types, canonical ASCII `u64` generations and
the complete retained policy document. JSON boolean/number coercion or a partial
match cannot clear the original pending intent. Malformed, changed or unknown
observations remain unresolved; recovery never turns them into another apply.

For management bearer replacement, keep the original client file available and
byte exact, even if its token has expired. Prepare a separate protected CLI
configuration that changes only the selected profile's token. Run the existing
frontend with the original specification and state:

```sh
latent-dev stream-operator adopt-client \
  --cli /path/to/latent --client-config /private/client/original.json \
  --replacement-client-config /private/client/replacement.json \
  --state-dir /private/operator/state --specification /private/operator/stream.json
```

The same default/single profile, endpoint, tenant, timeouts, limits and all other
profiles must remain exact. By default, adoption requires no pending original
operation and both confirmed owned grant receipts. Using only the replacement credentials,
the selected CLI reads the exact node and both original policy records; their
full documents and stamps must match. Node inspection requires administrator
credentials with the existing trusted node-operator claim, as does usage
inspection. The native CLI validates its complete configuration before these
read-only RPCs. An unavailable/denied/uncertain read or a changed protected
input, owner, journal or receipt refuses the handoff without replacing state.

Only the private owner's credential-file digest changes. Use the replacement
file as `--client-config` on subsequent commands; the original file no longer
matches that owner. No token or file path is copied into state or public output.
Adoption sends no grant mutation, replays no pending request and grants no new
authority. It neither revokes the old token nor rotates TLS credentials or a
live stream provider; those remain separate administrator/node-owner actions.

The installed-client qualification exercises this handoff while
`is-port-reachable@4.0.0` is waiting for EOF on an authorized TCP connection.
Both operators observed the same pending read and physical owner. Replacing
the operator credentials preserved the grant receipts. The peer then finished
the original read and its recorded attempt committed once. A subsequent
provider drain retired its maintenance worker. At restart, the node accepted
the replacement bearer, refused the previous one and ran the same publication.
[Signed operator handoff measurements](../testing/evidence/stream-operator-installed-client-handoff-2026-12-07.json)

## Recovery after management-token expiry

An expired or revoked management bearer can prevent receipt recovery while an
original grant or revocation is still pending. The development-source frontend
adds an explicit `adopt-client --preserve-pending` path for this situation.
Older published toolkits may not support this flag. From this source checkout,
use the same protected specification, state and original client file, plus a
separate token-only replacement that has the required administrator and
node-operator authority:

```sh
python3.13 -m tools.outbound_stream_operator adopt-client \
  --cli /path/to/latent --client-config /private/client/original.json \
  --replacement-client-config /private/client/replacement.json \
  --state-dir /private/operator/state --specification /private/operator/stream.json \
  --preserve-pending
```

This path requires an existing pending stream-policy intent. It validates the
original operation identity, tenant, node, request digest, complete destination
and publication scope, and retained generation precondition. Using only the
replacement credentials, it makes at most four read-only requests: the exact
node, the original operation receipt, the owned binding and the owned policy.
The receipt and current affected record must confirm the complete original
intent. The other owned record must remain exact. During a first binding grant,
a policy without a retained receipt must be affirmatively not found; an
unavailable read or a foreign existing record is not absence. A first policy
grant still requires its previously confirmed binding. A receipt already saved
before a local settlement crash is validated without settling it again.

The existing 90-second client deadline, per-call process/output bounds and
protected-file checks are unchanged. Inputs, owner, journal and retained
receipts are rechecked before one atomic credential-digest update. The command
neither changes the journal nor copies a new receipt into it. Success reports
`recoveryRequired: true` and `executionPermission: false`; grants, revocation
and provider adoption remain blocked by the original pending operation.

Use the replacement file for a separate recovery command:

```sh
python3.13 -m tools.outbound_stream_operator recover \
  --cli /path/to/latent --client-config /private/client/replacement.json \
  --state-dir /private/operator/state --specification /private/operator/stream.json
```

Recovery reads and validates the original receipt and current policy again.
The earlier handoff observation is not cached authority or an atomic remote
snapshot. Only confirmed recovery settles local metadata; it never resubmits
the mutation. Unknown, expired, malformed or changed receipts remain unresolved.
Pending-handoff failures report `uncertain: true`, including failures before
owner construction. A local write/durability failure may leave the digest
update visible: retain both private client files and inspect which one matches
the retained owner before recovery. Never delete or rewrite the journal to
make an uncertain request retryable. No bearer is revoked by this command, and
TLS credentials, live stream rotation, provider readiness and production gates
remain separate. The focused tests use explicit protocol doubles and private
filesystem state; they are not standalone-node or packaged qualification.

## Provider rotation and drain

Provider-descriptor adoption likewise rechecks the original client and exact
owner, journal and receipt bytes immediately before its local write, after the
read-only policy observations. A replacement during those reads refuses the
handoff. This is a local input fence, not a remote compare-and-swap or a guarantee
that unrelated files cannot change after the check.

The owning Linux x86-64 node built with `development-outbound-streams` supports
protected reload. Use the same owned configuration path with a strictly newer
`identity.epoch`. The new epoch can change stream limits and the digest of an existing
host TLS trust root. The node binds each root to its original file, destination and
server name. It also binds DNS/address constraints, tenant, credentials, consumer
bindings and provider identity to startup. Replacement files must
still satisfy the original protected ownership, single-link, mode, input-size
and closed-type checks. `SIGHUP` reopens and validates that file before rotating
the actual provider. Before reading, the owner reserves six finite 1 MiB scratch
charges for the bounded raw/typed/JSON/canonical/derived configuration stages
under the existing 8 MiB provider pool. Insufficient shared capacity rejects the
reload before parsing or rotation and drops any partial scratch reservations;
it never widens that pool or refunds another live owner's charge. All changes
force retirement: accepted sessions are never
migrated, and their physical charges remain until cleanup. Repeating the same
epoch is rejected without another rotation.

A same-epoch rejection preserves the live connection, its pending read and its
physical owner. Sending `SIGUSR1` for the already installed generation allows an
active request to finish on its original connection. The publication status can
arrive after the request finishes. It reports the same generation and
`executionPermission: false`. The [signed SMTP runs](../testing/evidence/stream-same-generation-smtp-2026-12-04.json)
observed both controls while the client was waiting for its greeting.

Use `latent-dev stream-operator prepare-rotation` to construct a new private
candidate for that existing reload rule. Keep the rotation record private and
set `formatVersion` to `1`, `provider` to the exact `{id, tenant, service}` from
the base file, `expectedEpoch` to that file's epoch, `newEpoch` to a strictly
newer positive `u64`, and `limits` to all three original bounded limit fields.
The [closed record schema](../../schemas/outbound-stream-rotation.schema.json)
reuses the canonical provider identity and limits. For example:

```json
{
  "formatVersion": 1,
  "provider": {"id": "streams", "tenant": "examples", "service": "stream-host"},
  "expectedEpoch": 1,
  "newEpoch": 2,
  "limits": {"maximumTransferBytes": 32768, "idleTimeoutMillis": 500, "absoluteTimeoutMillis": 4000}
}
```

```sh
latent-dev stream-operator prepare-rotation \
  --node /path/to/latentd --base-config /private/node/config.json \
  --rotation-record /private/operator/rotation.json \
  --output /private/operator/rotation-candidate.json --development-profile
```

For a host TLS certificate rollover, add an optional array named `trustUpdates`.
Each entry names the installed `host` and `port`, the existing `expectedSha256`
and the replacement `newSha256`. Write both digests as `sha256:` followed
by 64 lowercase hexadecimal digits. The operator matches all entries against
the base file before applying them. Stage each replacement public DER certificate
at its original protected path before signaling the node. An installation that
loads host TLS validates the staged bytes against the new digest before it
retires the old generation. Host TLS installation still requires its platform
accounting qualification.
The command uses the same protected-input, create-only output, selected-binary
identity, bounded `check-config`, source snapshot rechecks and redacted failure
rules as initial preparation. The rechecked sources are the base and rotation
record; this local fence does not lock them or observe the live provider.
A refused or uncertain check retains the private candidate. It never replaces
the live file, sends a signal, rotates sessions or changes grants.
`expectedEpoch` checks only the supplied file; it does not observe the live
provider generation. Separately confirm the actual node owner's currentness
before applying a reviewed candidate through its existing protected reload path.
The development flag grants no installation or production override. The ordinary
node's compiled-profile refusal remains a refusal, not readiness.

The bounded `stream-control` status line distinguishes `configuredGeneration`
from `installedBindingGeneration`. The first identifies the actual stream
manager; the second identifies the last confirmed catalog publication. If
rotation succeeds but publication fails, `bindingPublicationPending` stays
true. The old reference remains fenced; no retry or rollback follows silently.
`failureCode` contains only the platform code, and the line contains no
credentials or protocol bytes. After reviewing the failure, an explicit
`SIGUSR1` publishes the current reference without rotating it again. The
publication can still produce unavailable plans until exact grants are present;
every status and inspection response reports `executionPermission: false`.

Save the actual new `provider` descriptor from that status in another protected
file. Use `adopt --provider-record /private/operator/new-provider.json` with the
existing specification and state directory. Adoption requires a strictly newer
epoch, the same provider identity/profile/tenant, no unresolved operation, and
unchanged owned policy receipts. It only records the descriptor; it sends no
mutation and grants no execution authority. Update only `provider` in the
specification to match, then explicitly run `grant` to apply and confirm the new
provider-binding record. Send `SIGUSR1` once more to compile that exact binding
into the catalog. The original publication, principal, endpoint, client secret
owner and all finite ceilings remain fixed. No receipt recovery resubmits a
mutation or repeats a side effect.

The Go SMTP workflow can exercise this sequence on a signed installed client.
Select the published v7 client and enable both installed SMTP and provider
rotation. It holds the original TCP greeting during reload and observes peer
EOF while catalog publication is in progress. It then tries the old grant,
adopts the replacement descriptor, applies the new grant and publishes the
binding. The retained per-case results include the peer contacts and the two
generation numbers reported by the running node.
The held peer also waits for the installed provider to report one connection and
one pending operation. The tenant journal ties that activation's read attempt
to its conclusion by sequence. A read stopped before dispatch contributes zero
unknown outcomes. A dispatched read with an uncertain result contributes one,
which remains visible after the fresh invocation and revocation.

`SIGUSR2` explicitly retires/drains streams under the existing 30-second
deadline. Retained work remains charged; a timeout is not a refund. The owner
count includes the registered connections and opening rows described above.
A zero owner count is reported as `retirement-unconfirmed`: an empty
logical snapshot does not establish physical kernel retirement. A nonzero count is
reported as `retained-owners-not-refunded`. The drain result records the stream
counters observed when the drain completed or reached its deadline. A subsequent
status request may show fewer owners as the remaining work retires.
Drain permanently stops this stream
manager, so fresh work requires a normal node restart. `SIGINT` and `SIGTERM`
retain their original shutdown path and interrupt a pending control operation.
Restart uses the protected file's current generation and actual startup
provider descriptors; previous status lines are historical evidence, not
confirmation of the new process's catalog. Ordinary default builds allocate no
reload owner and register no stream signals.

The [source-bound packaging observation](../testing/evidence/stream-operator-packaging-2026-10-23.json)
records the actual Linux and Windows frozen frontend checks on source
`380c7df8f26ec3f0f6e54d616e8d08b80cb5cc73`: Linux passed all 38 source controls;
Windows passed 37 and retained one existing POSIX-only skip. Both actual
packaged preparation/refusal smoke cases passed outside the checkout, with the
explicit Python process double and no real `latentd` or provider readiness claim.
The first Linux native-library inventory failure remains recorded; the corrected
inventory accepts only original pinned-wheel RECORD hash/size members, preserving
unknown-owner refusal. Both complete artifacts, file inventories and 105 helper
source/schema materials per platform were independently authenticated. These
observations do not enable production or complete any whole #739 criterion.

The later [actual-node configuration observation](../testing/evidence/stream-operator-actual-node-2026-10-23.json)
reuses that exact Linux frontend with the separately authenticated node built on
`277c8104499d414053573bce066b5e9091e74a20`. All eight configuration cases passed:
the complete protected baseline was accepted, the explicit stream addition was
refused with the private candidate retained, and existing-output and unsafe-input
checks failed closed. The public node diagnostic is only
`configuration: invalid-argument`; attribution to the compiled feature gate depends on the
frozen source and successful baseline. The first acquisition deadline failure
remains recorded. Four bounded reads of the same sealed frontend archive reduced
the complete program to 100.3 seconds without raising its 240-second budget.
This observation starts no node or provider, invokes no socket, and establishes
neither installation nor readiness.

The signed TypeScript client workflow builds a Linux x86-64 developer frontend
from its checkout. Passing `--frontend <build-directory>` to
`tools/qualify_stream_reachability.py` selects this build for every operator
command in both installations. The runner compares the source commit and
redistributed file inventory, runs the binary outside the checkout with an
empty search directory, then checks the inventory again. A missing command
or failed invocation stops the run. The report retains the build and binary
digests and the ordered command names, without the management credentials.
This tests local packaging against a development node. Distribution signing
and production enablement have separate requirements.

The outside Go SMTP workflow uses the same packaged operator runner. The
original and renamed clients each use `prepare`, `grant`, `inspect` and
`revoke`. A separate installation of the original component also uses
`prepare-rotation` to validate the private replacement before reload and
`adopt` to select the new descriptor. A new grant and binding publication
are still required. The same binary inspects the restarted process and
revokes the grant while a read is pending. The controller checks the package
inventory at both ends of each installation and records the command order.

The Go STARTTLS workload rotates the peer certificate and issuing CA between
calls without changing the listener, destination, signed guest or stream grant.
The next client still uses the former public root. Its handshake must fail
before the first encrypted mail command. A separate tenant runs on the same
cell before the original client supplies the new public root and delivers a
fresh message. Only root fingerprints belong in the rotation receipt.

This exercises the guest trust boundary. Optional host TLS installation and
rotation still depend on the [host TLS accounting profile](outbound-stream-host-tls-accounting-plan.md)
and [kernel ownership](outbound-stream-kernel-accounting.md).

Before rotation, the installed Go SMTP probe holds the server greeting until
the node reports one pending operation. The operator then runs
`inspect --tenant-only` on that deployment. The sole tenant slot must still
hold one activation root, with no node usage or node counters in the result.
The receipt keeps only the scope, the two counts and the null node view.
