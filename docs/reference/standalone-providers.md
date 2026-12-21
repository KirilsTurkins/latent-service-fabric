# Configure standalone providers

An optional `scalarAliases` array gives another tenant or provider service an
explicit logical identity for an installed `clockMonotonic`, `clockWall`,
`random`, `context`, `log`, or `activationRuntime` registration. For example, alongside a `context`
installation with identity `context` and epoch `1`, this fragment makes that
same registration available for a separate foreign-tenant binding:

```text
{"scalarAliases":[{"source":"context","identity":{"id":"foreign-context","tenant":"foreign","service":"foreign-runtime","epoch":1}}]}
```

Put the fragment inside `providers`. Its binding must name tenant `foreign`,
provider service `foreign-runtime`, and the exact context contract. Provider
binding policies, activation grants, principals and publication restrictions
remain separate for each tenant; an alias grants no access. The context callback
uses the actual activation identity. An alias does not change its source epoch,
configuration digest, implementation, callback, resource limits or registration.
Installation identities and aliases together must fit the original fourteen
provider descriptor slots. Alias identities must be unique, and each scalar
contract has at most one identity per tenant and provider service. Alias chains,
ambiguous sources, and aliases for network or protected-secret implementations are rejected.

An activation-runtime alias reuses the original node-fixed registration and its
exact finite limits. It creates no second scheduler, callback or owner ledger:
Task, Wait, Timer and Native ownership remains in each original activation's
runtime context. The alias cannot select another epoch or limits, and both
identities consume the existing fourteen descriptor slots. Configure its
binding with `latent:runtime/activation@0.1.0`; each tenant still needs its own
provider-binding policy, principals, publications and grant. Missing or revoked
authority remains a concrete failure.

For a cooperative C service that starts pthreads, configure two aliases of
the installed activation runtime. Use the ordinary alias for
`latent:runtime/activation@0.1.0`. Set `nativeThreadsOnly` to `true` on
the second alias and bind it to `latent:runtime-native/threads@0.1.0`.
The source installation must enable `nativeThreads`. Give the aliases distinct
IDs, the original epoch, and a provider-binding policy and publication grant
for each contract. They can select the same tenant and provider service.
The native companion and each alias occupy one of the fourteen descriptor
slots. Each pthread start charges the invoking activation’s original limits.

The opt-in `providers` object installs the existing bounded HTTP and immutable
local-blob providers in the standalone node. Explicit `clockMonotonic`, `clockWall`
and `random` installations also enable the maintained activation-clock and
OS-entropy providers. Explicit `context` and `log` installations authorize the
existing activation context and bounded structured log host implementations.
Explicit `secrets` installs the protected local guest-secret
provider. `metrics` shares the node's telemetry exporter, and `localService`
selects a bounded local caller/callee binding. `events` installs the maintained
TLS NATS immediate publisher. `httpStreaming` explicitly installs the existing
typed HTTP 0.3 provider. `activationRuntime` selects explicit finite ownership
and wait limits for the optional V5 runtime bridge. S3 has no installation entry
here. The
[configuration schema](../../schemas/node-providers.schema.json) describes the
closed input.

An optional `providers.blob.durableRetention: true` prepares the local blob
owner for state-bound retention and requires configured state. The mode marker
persists across restarts; removing the option does not revert an existing
durable root. Startup fails if the original state identity or required bytes
cannot be verified.

A strict command with the installed local blob binding and an explicit signed
`open` grant can attach an existing immutable object to a state write or an
authorized deferred intent. Use
`application/vnd.latent.local-blob-reference.v1` as the input value's media
type. Set its bytes to the object's media type, one zero byte, and the original
value bytes. The host derives the digest and length, checks the original
caller's scoped blob permission and verifies that the local object already
exists. Metadata, media type and value bytes read back as the underlying state
value. The full input remains subject to the transaction's value and write
limits. Local object verification also charges the transaction's state read
budget. Direct blob calls from strict transactions are refused.

The value and its reference commit in one state-store transaction after the
guest has retired. A failed command releases its provisional pin. Replacing
or deleting a state value releases its state reference. Each deferred effect
keeps its own reference until terminal retention rules release it. Independent
references and active physical readers keep the object retained.

A capsule can also import the optional
[`latent:payloads/retention@0.1.0`](../../wit/platform/payload-retention/package.wit)
interface and call `retain-result` once with its original command resource.
Supply the local object's SHA-256 digest, byte length, and media type. Its
verified bytes and media type must match the part of the terminal response
that the host stores as the result value. A direct Wasmtime component result
uses the encoded value bytes and media type
`application/vnd.latent.wit-values.v1+json`. A mismatch refuses the commit.
The same association works for successful and declared rejection results.
Rejection discards staged state and effects before committing its result.

This example is the provider section of a protected node file:

```json
{
  "providers": {
    "formatVersion": 1,
    "blob": {
      "identity": {"id": "blob", "tenant": "tests", "service": "blob-host", "epoch": 1},
      "namespace": "workflow"
    },
    "bindings": [
      {"name": "blob-binding", "tenant": "tests", "consumerService": "generic",
       "providerService": "blob-host", "contract": "latent:blob/blob@0.2.0",
       "providerBinding": "blob-installed", "route": "guest-blob"}
    ]
  }
}
```

## Activation ownership and waits

Set `providers.maximumSessionsPerTenant` to an integer from 1 through 128
to limit concurrent capability sessions for each tenant. Omission leaves
the shared 128-session ceiling in effect. The broker counts sessions by
the target tenant in the compiled plan, across all installed providers
and service publications. Each nested service that opens a session uses
a slot. A tenant that reaches the cap receives `resource-exhausted` before
the broker allocates session storage. Other tenants can still use free slots.

When this limit is configured, `capability list` shows `session_limit` and
`occupied_session_slots` under `tenantUsage.counters`. The latter includes
retired sessions with outstanding resources. An authorized operator using
`--include-node-usage` can also read `broker_tenant_session_refusals`, the
cumulative number of refusals at this limit across the node. It resets when
the broker restarts. It excludes stream connection limits and cell exhaustion.

With the same limit configured, the node reports `broker_store_reuse_reports`
and `broker_store_quarantine_reports`. Each counts a cleanup decision returned
by the capability broker after the guest Store was dropped. A failed invocation
can release all of its resources. A successful response can still leave an
owner that prevents reuse. The counters exclude internal polling and retries,
saturate at the maximum unsigned 64-bit value and reset on broker restart.
Use current cell and provider counts to check whether resources remain held.

The same operator view shows `runtime_roots` for live root sessions with a
runtime profile. `runtime_tasks`, `runtime_executors`, `runtime_queued_work`,
`runtime_waits`, `runtime_timers`, `runtime_results` and `runtime_native_owners`
count reservations across those roots and their descendants. A child shares
its root's counters and contributes no second sample. Each count can change
independently. Use the broker, stream and cell observations to check physical
retirement after a root session disappears. These node totals span tenants.

With a tenant session limit, `tenantUsage.counters` reports the same eight
runtime counts for roots belonging to the caller's tenant. Each of the seven
reservation counts also has a `_max_root_peak` field. For example, if one
root has held two timers and another has held three, `runtime_timers_max_root_peak`
is three. The live total can be higher if the roots overlap. Each peak includes
provisional reservations and disappears when its root session retires.
The corresponding `_refused_roots` counter counts live roots that have hit
that slot limit during preflight or admission. A nested service shares its
root's flag. Repeated refusals count once and the flag survives slot release.
A zero timer limit can produce a refusal while the timer peak remains zero.
These observations make no promises about future admission or physical memory.

With the same tenant limit, `session_memory_available` is one when the broker
could sample every live session ledger for that tenant. A busy ledger or an
overflow sets it to zero and omits the four byte counters. Older nodes omit
the availability flag too. The operator's `inspect --capacity --tenant-only`
view returns null for missing counts.

| Counter | What it measures across this tenant's live sessions |
| --- | --- |
| `session_native_reserved_bytes` | Native capacity held, including allocation preparations |
| `session_native_confirmed_bytes` | The portion of that capacity confirmed by its owner |
| `session_runtime_peak_sum_bytes` | Sum of each live session's own runtime memory high-water mark |
| `session_pending_growth_bytes` | Additional runtime growth reserved above those marks |

These are direct charges. Parent delegation and propagated child observations
are excluded. A closed session can disappear before its native owners finish
retiring. Use the broker, provider and stack retirement counters as well.
The sum of peaks can span different instants and does not measure process RSS.

The node operator can also compare `closed_runtime_tasks_refused_roots`,
`closed_runtime_timers_refused_roots` and the corresponding five other
owner counters before and after a workload. Each counts closed root sessions
that observed at least one refusal of that kind. The count advances when the
last reference to the session core drops, even if a diagnostic reader held
it past closure. It does not confirm the release of provider resources or
cell reuse. These node totals saturate, reset on restart and retain no
tenant identifiers. Older nodes may omit the entire group.

On a broker with tenant session limits, `broker_stack_maps` and
`broker_stack_mapped_bytes` count successful guarded Wasmtime stack mappings
for sessions on that broker. `broker_stack_unmaps` and
`broker_stack_unmapped_bytes` advance only after successful unmapping, even
if the original session has closed. The counters include the guard page.
A cached stack used again contributes no new mapping. These are cumulative
virtual mapping sizes. Use the OS sample for resident memory. Compare deltas
at idle boundaries because each counter is read separately.

The seven optional `closed_runtime_*_peak_sum` counters add the individual
root peaks at the same point. For example, two roots peaking at three and
four timer reservations add seven to `closed_runtime_timers_peak_sum` even
if those roots never overlapped. Under isolated sequential load, a difference
between settled samples measures the peak of one retired root. The counters
include provisional reservations, saturate at the unsigned 64-bit maximum
and reset on broker restart. Sample memory and physical owners separately.

With the tenant limit configured, an authorized operator can also compare
`broker_session_limit` and `broker_reusable_session_slots` in the node
counters. The latter counts empty registry slots within the remaining
session budget. A retired broker reports zero available slots. Subtracting
live sessions from the limit can overstate capacity while results still
own slots. Older nodes may omit both counters.

Closing a session with outstanding handles, calls, results, waiters or
buffers keeps its slot occupied until those resources retire. The broker's
`available_session_slots` reports the smaller of the remaining tenant
allowance and reusable node slots. It does not reserve a slot or guarantee
execution cell availability. Change this setting at startup. Stream
credential rotation leaves it unchanged.

The `activationRuntime` installation is available only with the experimental
`local-experimental` isolation profile, Linux x86_64, protected node
configuration, phase3 budgets, capability policies and durable audit. It selects
the exact `latent:runtime/activation@0.1.0` interface and fixed
`activation-owned-v1` profile from host ABI V5. Every limit category is required;
zero disables that category. Native validation requires their total to be in
1..8192. There is no default selection or environment override.

On a disposable development node, use `prepare-test --consent-test-fixtures
--admission signed-fixture --fixtures fixtures.json` with the following
fixture to install the logical runtime without enabling native threads.

```json
{
  "activationRuntime": {
    "tasks": 32, "executors": 2, "queuedWork": 32, "waits": 8,
    "timers": 8, "results": 8, "nativeOwners": 128
  }
}
```

Declare the fixture as a `real-provider` and request
`latent:runtime/activation@0.1.0` in the scenario grants. The policy binds
that service and publication to the installed runtime. Clock, entropy,
HTTP and other providers require their own selections and grants.

For a standalone installation use the full node configuration form below.

```json
{
  "providers": {
    "formatVersion": 1,
    "activationRuntime": {
      "identity": {"id":"activation","tenant":"examples","service":"runtime-host","epoch":7},
      "limits": {"tasks":8,"executors":2,"queuedWork":8,"waits":16,
                 "timers":8,"results":8,"nativeOwners":8}
    },
    "bindings": [
      {"name":"activation-binding","tenant":"examples","consumerService":"guest-runtime",
       "providerService":"runtime-host","contract":"latent:runtime/activation@0.1.0",
       "providerBinding":"activation-installed"}
    ]
  }
}
```

This example installs a provider identity and backend ceilings. The explicit
provider binding, capability policy and deployment grants must also name the
same runtime contract, allowed operations, publication and configuration digest
and epoch. Clock-read grants do not authorize runtime operations. The immutable
configuration digest includes all seven limits, fixed operation names, profile
and host ABI identity; changing limits requires fresh corresponding authority.
The separately pinned epoch retains the existing revocation/currentness rules.

Installation starts no task, timer, worker or language executor. The first
authorized runtime operation creates bounded activation-local ownership under
the original native-memory ledger. Each operation reserves at least 100 CPU
fuel in the original broker call. Existing memory, fuel, cancellation and
absolute deadlines remain authoritative through cancellation and physical
destruction. Omission leaves the backend runtime disabled. This installer does
not establish default CLR/Java task scheduling, sibling host-I/O progress, or
complete language client compatibility. ADR-0060 and language qualification
remain separate; see [activation runtime support](../runtime/activation-runtime.md).

## Existing scalar and storage profiles

Each scalar installation takes only `identity` (the same closed fields as the
blob example). The corresponding contracts are `latent:clock/monotonic@0.1.0`,
`latent:clock/wall@0.1.0`, `latent:random/random@0.1.0`,
`latent:context/context@0.1.0`, and `latent:log/log@0.1.0`. Installation does not
grant access: an explicit binding, provider-binding policy, capability policy
and deployment grant are still required for each consumer. Clock profiles
charge 100 fuel per call. Entropy uses the existing nonblocking OS provider,
with at most 4096 bytes per call and 65536 per activation; no seeded test source
or fallback entropy can be configured. Registrations are shared node-owned
objects, with no per-service worker, timer, listener or persistent guest heap.

The `activation-context-v1` profile reads only the current invocation's host-owned
context, including its live remaining budget and original deadline. The existing
host preflight and context exposure policy bound its strings, claims, baggage and
metadata. `activation-log-v1` uses the existing shared bounded node sink and
original activation log-byte ledger, with a 256-byte message, at most 16 fields,
64-byte field names and 256-byte values. Neither profile accepts a callback,
replacement context, unbounded sink or caller-selected implementation.

An ordinary Capsule declaring context or log imports needs those exact provider
bindings alongside its other imports. An HTTP application Capsule follows the
same rule. Its shared listener and WIT export do not create provider grants. The
separately sealed browser-renderer context projection keeps its existing rules.

Installation requires Linux x86_64, a protected configuration file, `phase3` or `phase4`
budgets, `capabilityPolicies`, and durable audit. Omission disables installation;
explicit null and unsupported fields fail closed. `check-config` validates the
configuration without installing providers or opening credential/blob storage.
Actual startup separately verifies protected credential storage and may fail.

HTTP configuration is the existing `latent_http::HttpProviderConfig`: explicit
origins, address policy, static or bounded DNS resolution, redirects, roots and
finite request/response/header limits. Credentials are file references under an
explicit protected `credentialDirectory`, relative to the node file if not
absolute. Each reference binds one configured destination, tenant, provider ID
and approved credential header. Secret bytes are neither configuration values
nor public configuration digests, CLI outputs, guest imports, or diagnostics.
The shared workflow writes a clearly public test-only credential, not a real
credential. Production credentials must be supplied by the operator.

## Streaming HTTP installation

For separate providers in different tenant and service scopes, configure
`providers.additionalHttpStreaming` with the same installation shape as
`providers.httpStreaming`. Each identity owns its credentials and epoch.
The node still shares its descriptor and worker limits across installations.
See [independent installations](../development/http-independent-installations.md).

Set `phaseTiming` to `true` on an installation that needs
[`latent:http/phase-timing@0.4.0`](../testing/http-phase-timing.md). Use its
own binding and grant. Connect covers DNS and the connection handshake.
Waiting for headers uses the read limit. Neither limit extends the activation.

The `httpStreaming` entry uses the same explicit HTTP destination, DNS, TLS and
protected file-credential configuration. Its `limits` object is required and
selects finite transfer, chunk and retained-chunk ceilings. This example installs
one plain HTTP test origin; it does not grant a consumer access to that origin:

```json
{
  "providers": {
    "formatVersion": 1,
    "httpStreaming": {
      "identity": {"id": "http-streaming", "tenant": "tests", "service": "http-stream-host", "epoch": 1},
      "configuration": {
        "formatVersion": 1,
        "destinations": [{
          "origin": {"scheme": "http", "host": "127.0.0.1", "port": 32123},
          "addresses": {"networks": ["127.0.0.1/32"], "specialAddresses": ["127.0.0.1"]},
          "resolution": {"kind": "static", "addresses": ["127.0.0.1"]},
          "allowedRequestHeaders": ["accept", "user-agent", "x-conformance"],
          "redirectDestinations": []
        }],
        "limits": {"maximumRequestBodyBytes": 4096, "maximumResponseBodyBytes": 4096,
          "maximumEncodedResponseBytes": 8192, "maximumHeaderBytes": 1024,
          "maximumHeaders": 8, "maximumRedirects": 0},
        "extraRoots": [], "publicRoots": false
      },
      "limits": {"maximumInputBytes": 4096, "maximumOutputBytes": 4096,
        "maximumChunkBytes": 1024, "maximumOutstandingChunks": 2}
    },
    "bindings": [{"name": "http-stream-binding", "tenant": "tests", "consumerService": "guest-http",
      "providerService": "http-stream-host", "contract": "latent:http/streaming@0.3.0",
      "providerBinding": "http-stream-installed"}]
  }
}
```

Use the actual `bounded-streaming-http-identity-v1` descriptor's configuration
digest and epoch in the provider-binding policy. Its digest includes the stream
limits. A changed limit/configuration or provider epoch requires the corresponding
current binding; a buffered HTTP 0.2 binding does not match this interface.
Capability policy and deployment grants still authorize exact method/path/header
resources. This entry does not install opaque sockets or infer their authority.

The existing hard ceilings remain 63 MiB input/output, 64 KiB per chunk and 32
outstanding chunks. Root budgets, policies, broker/I/O windows and shared pool
limits can be narrower. Increasing a setting cannot raise those other ceilings.
Requests retain their original deadline and owners through upload, response,
trailers, cancellation and physical destruction. The provider adds no automatic
retry, redirect, decompression or background HTTP driver; nonidentity response
encoding is rejected explicitly. See [streaming HTTP](../runtime/streaming-http.md)
for the authoritative body and uncertainty behavior.

Credentials are independently scoped to this provider identity and origin and
are unavailable to guest secret reads without their separate authority. Startup
retains the credential store before later provider/binding steps can fail, and
rollback and normal shutdown close it through the existing owned cleanup path.
The node's stopped report includes its actual retained secret generations and
references. Installation opens no destination connection and creates no guest
Store. At source `4c47482b`, all four new configuration/startup controls pass on
the pinned Linux Rust 1.97.1 image with ordinary production features. The lifecycle
control starts and stops 32 normal nodes, observes no destination contact, and
requires zero retained credential generations/references and I/O owners after
shutdown. These controls do not qualify ordinary default language HTTP clients.

## Other provider installations

Guest secrets use a separate `secrets` entry with `identity`, a protected
`directory` and one to eight `references`. Each reference contains a public
`reference`, a relative single-file `file` name and optional unsigned
`expiresAtUnixMillis`. Relative directories anchor to the node configuration
file; parent traversal and duplicate reference/file selections are rejected.
Inline values, environment sources and provider-credential purposes are not
accepted. Startup checks private storage and loads file bytes through the
existing local-secret store before readiness. `check-config` never reads them.

Bind `latent:secrets/reader@0.1.0` to the configured service and use the actual
`protected-local-secrets-v1` descriptor in the public provider-binding policy.
Guest disclosure still requires explicit reference-scoped policy and deployment
grants. Files are limited to 4096 bytes, eight references and 32768 reserved
bytes per generation, with at most two retained generations. Expiry uses the
system clock. Values and value digests are excluded from the provider identity.
This entry adds no separate listener, background refresh or ambient credential
discovery. Reload requires explicit node lifecycle management.

Custom metrics use a `metrics` entry containing `identity` and one to sixteen
`descriptors`. Each descriptor declares `name`, `kind` (`counter`,
`up-down-counter`, `gauge` or `histogram`), `unit`, bounded `labels` (each with
`key` and allowed `values`) and `histogramUpperBounds`. The ordinary registry
rejects reserved names, duplicate descriptors/labels/values and nonfinite or
unordered histogram bounds. `check-config` validates this data without starting
an exporter. Bind `latent:telemetry/custom@0.1.0` with the actual
`custom-metrics-v1` provider descriptor and explicit metric-name policies.

The provider shares the node's existing telemetry owner. It adds no exporter
thread or remote destination. Its one configured tenant is limited to 32 series,
128 observations per second and 65536 queued bytes; each activation is limited
to 32 observations, 16 series and 1 MiB of record bytes, further restricted by
its policy and fuel budget. Source identities accept the node's canonical
`revision-v1:sha256:...` values without changing guest metric-name rules.

After provider retirement and exporter shutdown, the bounded stopped report
includes metric attempt/outcome counters, queue bytes, sink loss counters and
up to sixteen captured records containing only exported name, unit and exact
floating-point value bits. Exported names retain the `latent.application.`
prefix. Source/guest labels and other diagnostics are omitted. Truncation and
sink loss are explicit; a finite retained series catalog is not a live exporter.

The optional `localService` entry selects one local deployment through the
existing `lsf-local-service-invocation-v1` dispatcher. It contains `identity`
(whose service is the callee), `deployment` and the callee's exported `contract`.
An explicit consumer binding uses `latent:service/invoke@0.1.0`; its configured
provider service must match the entry. This compiles an `isolated-local` binding
to the exact configured deployment and contract. Self-bindings, foreign binding
tenants, ambiguous provider identities and remote endpoints are rejected.

Only configured consumer services acquire their canonical node-derived service
subjects in tenant admission. Child calls carry service identity without the
operator's administrator claims. The binding compiler verifies the caller ABI,
callee exports, exact publication eligibility and current route; policies and
deployment grants still have to permit the selected callee publication. No
per-capsule worker, listener, VM or persistent guest instance is installed.
Configure a nonzero `maximumChildCalls` and enough cell capacity for parent and
child; delegation remains bounded by the existing depth, descendant and parent
budget rules. Startup does not publish or deploy either component.

For a chain from A through B to C, install B as `localService`. Add C to
`additionalLocalServices` using the same fields. Give A a binding to B and
B a separate binding to C, each with its own caller grant and its own
provider binding ID. No permission is transitive. All local installations
must be in the first target's tenant. Use different provider IDs, service
names and deployment IDs. The shared ceiling of 14 provider descriptors
and 16 consumer bindings still applies. Three live activations need three
available cells, two permitted descendants and sufficient depth, fuel,
memory and time at each hop.

An `events` entry contains `identity`, `configuration`, `credentialDirectory`,
`credentialReference` and `credentialFile`. Set `credentialUsername` for a
broker user and put its password in the credential file. Omit the username
to use the file as a broker token. Configuration uses the maintained
`latent_nats::NatsConfig`: one explicit IPv4 peer and TLS server name, approved
roots, one to sixteen exact tenant/topic/subject/stream mappings, a stable
idempotency namespace and finite payload/timeout limits. Every mapping must
belong to the configured tenant. Nonpublic peers require explicit approval;
wildcards, discovered servers and ambient credentials are unavailable.

The protected local-secret store binds the credential to the exact tenant,
provider ID, TLS server name and port. The credential bytes and their digest
stay private. For a shared broker, configure a publish-only user here and set
the transactional trigger's `username` to a separate pull and acknowledge user.
The same broker socket requires distinct named users. A TLS name alias on the
same socket still requires separation. Token mode remains available for
publisher and inbox installations on separate brokers.
Bind `latent:events/publisher@0.2.0` and the
actual `nats-jetstream-publish-v1` descriptor, then grant only approved logical
topics. Installation grants no publish authority. A missing or invalid reply
after a possible publish is `uncertain` and is never automatically replayed.
The existing shared provider pool owns connections and work; shutdown closes
the credential generation and checks that live resource counters are zero.

For an outbound transaction event, configure the topic in
`providers.events.deferred` and install the signed operation's matching event
requirements. Staging needs its own `stage` binding. The dispatcher needs
current `publish` permission for the exact destination. It checks the actual
stream configuration before publication and reuses the original effect ID
within the qualified duplicate window. Broker acknowledgement records acceptance
by that stream. For inbound events, the ordinary pull trigger has different
authority and acknowledgement rules.
[Deferred event installation](../development/deferred-jetstream.md) · [Trigger profiles](../runtime/nats-triggers.md)

The node's bounded `ready` record includes actual installed descriptors:
`id`, `tenant`, `service`, `capability`, `profile`, `configurationDigest`, and
decimal-string `configurationEpoch`. Use those exact descriptors when applying
the typed provider-binding policy record; do not manufacture a matching digest.
Installation alone grants no consumer authority. Deployment grants, current
policy, binding restrictions, publication admission, budgets and provider
currentness still apply independently.

For a stateful node serving only deferred HTTP or JetStream, use an empty
`providers.bindings` array. The signed transaction installation and its current
staging and dispatch policies authorize the deferred work.

Configured bindings are durably established once. Restart requires the exact same
definitions and reattaches live providers without changing catalog bytes,
deployment revisions or route generations. Changed or missing bootstrap
definitions fail closed; this profile does not silently migrate bindings.
Shutdown retires capabilities and reports actual pool, broker, I/O, blob and
retained secret-generation/reference
reclamation counters. A failed or incomplete cleanup is not reported as clean.

Combining the resident rollout worker with capability policy/provider work
requires two bounded control blocking slots, not one. The CLI derives this
fixed node-wide ceiling; embedders can use `NodeSettings::control_blocking_threads`.
Otherwise the rollout worker would occupy the only slot and starve protected
credential reads, blob work and policy operations. This adds no per-service
thread, pool or listener.

## Validate a configured node

Use [the capability guide](../learn/use-capabilities.md) for allowed and denied
operations, and [provider diagnostics](../how-to/operate-capability-providers.md)
when a request fails. The [node reference](standalone-node.md) describes complete
configuration, startup and authenticated management.

The maintained test fixture, exported package format and startup regression
history belong to [the contributor validation reference](../development/standalone-provider-validation.md).

The separately gated [development outbound TCP installation](standalone-streams.md)
requires an explicit build feature and retains its architecture/security and
qualification gates.


The [activation alias native controls](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/activation-runtime-aliases-native-2026-10-20.json)
passed exact binding-scope/configuration refusal checks and two repeated node
startup/shutdown cycles with both tenant descriptors. All 456 previous native
cases remain registered. These controls do not claim guest cross-tenant execution.
