# Operator CLI

`latent` builds and inspects local packages, transfers exact package bytes through
OCI, and manages the [standalone Linux node](standalone-node.md). Node commands
connect once and send one generated gRPC request. In RPC commands, local paths
never name the node's catalogs. The explicit local audit-maintenance commands
below instead require stopped-owner filesystem access. The CLI does not execute
components locally.
Install the released CLI with [native installation](../installation.md). For
day-to-day capsule creation, build, test and watch, use
[`latent-dev` and `latent-dev-workspace`](../how-to/developer-commands.md).
Use `latent` when operating a persistent node or an explicit deployment pipeline.
The [website delivery guide](../how-to/deliver-a-website.md) and
[package and deployment workflows](../package-operations.md) show that path.

Contributors can instead build the binaries with
`cargo build -p latent -p latentd --locked` and follow the
[scriptable echo quickstart](../development/standalone-quickstart.md). The existing
`make echo-capsule` build produces `echo-capsule.wasm`, `capsule.json`,
`contracts.json`, `deployment.json`, and `input.json` under `target/capsules/echo/`.
The typed metadata is checked against the component's extracted WIT; the generated
deployment names the actual component digest. The generated deployment also needs the publication ID returned by the node.

## Commands

Every group and leaf supports `--help`. Global options can appear before or after
the command.

The opt-in Phase 4 `state` and `transaction` groups use the
[authenticated transaction management boundary](../protocol/state-management.md).
They require a node composed with its actual transaction runtime and current
namespace/result permissions; protocol definitions do not install that runtime.

Use the explicit global `--phase4` option when preparing transaction capsule
packages or deployments: for example, `latent --phase4 release publish-package
DIR --evidence INDEX --operation-id OP --expected-generation 0`. It selects the
supported transaction manifest validator for local `validate`, package
build/inspect/verify, signed package publication, and deployment/rollout
preparation and deployment replies. The default validator remains stateless.
The option supplies no signature, namespace, provider, execution, or dispatch
authority; the node still independently admits every request under its actual
configuration and current policy. Existing file, evidence, and request bounds
apply to both selections.

| Command | Behavior |
| --- | --- |
| `validate capsule FILE` | Bounded schema and semantic checks for the selected profile, with no credentials or connection. |
| `validate deployment FILE [--capsule FILE] [--component FILE]` | Check the deployment alone or [compare the proposed files and transaction binding](#check-a-deployment-offline). |
| `release publish --manifest FILE --component FILE --contracts FILE [--operation-id OP --expected-generation 0]` | Publishes raw component inputs once, optionally with a managed publication identity; the configured node admission mode still applies. |
| `release get --publication ID` | Gets one exact tenant-scoped publication summary. |
| `release list [--service S] [--page-size N] [--page-token TOKEN]` | Returns one release page. |
| `deployment apply FILE [--expected-generation N] [--operation-id OP --expected-state-version S]` | Applies once. Managed mode requires both operation flags and an explicit object generation. |
| `deployment get ID [--operation-snapshot]` | Gets the canonical manifest/object version; opt in to one coherent global state/route/durability snapshot, including for an absent object. |
| `deployment list [--service S] [--page-size N] [--page-token TOKEN]` | Returns one deployment page. |
| `deployment delete ID [--expected-generation N] [--operation-id OP --expected-state-version S]` | Deletes without a preliminary read. Managed mode requires a positive object generation and returns operation/audit metadata. |
| `deployment operation OP` | Looks up the tenant's bounded retained managed-operation receipt; unknown does not prove absence of execution. |
| `route get [--generation N]` | Gets the current tenant route projection; unavailable generations are not found. |
| `route target --service S --contract C --function F [--route R] [--revision ID] [--publication ID] [--routing-key K] [--include-preparation] [--maximum-wait-millis N]` | [Inspects exact immutable target candidates](target-inspection.md), existing HTTP binding versions and safe preparation identities under tenant administrator authorization. Does not invoke or change routes. |
| `invoke --service S --contract C --function F --input FILE` | Invokes once using the selected profile tenant. Additional options are below. |
| `activation get ID` | Gets bounded retained lifecycle/status information. |
| `activation cancel ID [--reason TEXT]` | Preserves `accepted`, `already_terminal`, or `not_found`. |
| `node get ID` | Gets operator-authorized node inventory. |
| `node list [--trust-class C] [--region R] [--zone Z] [--page-size N] [--page-token TOKEN]` | Selects the standalone node and returns its actual inventory. |

Package commands use explicitly supplied local files and a separate OCI profile:

| Command | Behavior |
| --- | --- |
| `package build --source FILE --input-root DIR --output-dir DIR [--sbom-inputs FILE] [--validate-web]` | Packages selected existing bytes and optional SBOM inventory. Use `--validate-web` for web-package validation. Does not compile source, run scripts, sign, or manufacture provenance. |
| `package inspect DIR` | Checks exact package inventory, digests and supported semantics; does not establish trust. |
| `package verify DIR --evidence-index FILE --evidence-root DIR --policy FILE --tenant TENANT` | Checks publisher, builder, SBOM and tenant using an explicit local policy; returns a diagnostic report without execution authority. |
| `package push DIR --registry-profile FILE --reference REF [--evidence-index FILE --evidence-root DIR]` | Publishes exact package and selected referrers. Evidence flags must be supplied together. |
| `package pull --registry-profile FILE --reference REF --output-dir DIR --evidence-output DIR` | Resolves a tag once, then exports its immutable package and selected evidence into new directories. |

Release lifecycle commands use the node's current policy and catalog. Reads and
mutations require `--publication ID` from an admission receipt or scoped release
list; positional component digests are unsupported:

| Command | Behavior |
| --- | --- |
| `release publish-package DIR [--evidence INDEX] --operation-id OP --expected-generation 0` | Submits a checked package and explicit evidence to node admission. Omitted evidence means no detached evidence. |
| `release lifecycle --publication ID` | Reads current lifecycle state and generation. |
| `release prepare --publication ID --lifecycle-generation N [--maximum-wait-ms N]` | Waits once for exact admitted code preparation, under separate bounded control timeout; creates no activation or execution permission. |
| `release operation OP` | Reads the tenant's retained publication/lifecycle operation outcome. |
| `release revoke --publication ID --operation-id OP --expected-generation N` | Explicit operator revocation at an exact positive lifecycle generation. |
| `release retire --publication ID --operation-id OP --expected-generation N` | Explicit operator retirement at an exact positive lifecycle generation. |
| `release renew-evidence --publication ID --package-digest SHA --evidence INDEX --operation-id OP --expected-generation N` | Rechecks new evidence against the stored exact package; does not replace component bytes. |

For publication/renewal, evidence paths resolve below the index file's parent.
The index must be a file, not standard input. Local `package verify` and OCI push
instead take an explicit evidence root. See the [evidence and registry formats](../package-operations.md#local-packages-and-evidence).

Componentless web packages use a separate typed command family:

| Command | Behavior |
| --- | --- |
| `web publish DIR --evidence INDEX --operation-id OP --expected-generation 0` | Submits the exact web package and evidence to the node's current web admission policy. |
| `web get --publication ID` | Reads one exact tenant-scoped web lifecycle record, current eligibility and optional renderer descriptor. |
| `web operation OP` | Looks up a retained web operation; Unknown and Uncertain remain distinct from a committed receipt. |
| `web revoke --publication ID --operation-id OP --expected-generation N` | Revokes the selected web publication at an explicit positive lifecycle generation. |
| `web retire --publication ID --operation-id OP --expected-generation N` | Retires the selected web publication without changing its immutable bytes. |
| `web renew-evidence --publication ID --package-digest SHA --evidence INDEX --operation-id OP --expected-generation N` | Rechecks evidence for the exact stored web package. |
| `web prepare --publication ID --lifecycle-generation N --maximum-wait-ms N` | Waits once for shared immutable renderer preparation; creates no activation or execution permission. |

Web preparation accepts 1 through 300000 milliseconds, intersected with the
explicit RPC timeout. The standalone node permits up to 30000 milliseconds for
web publication/evidence renewal and 300000 for preparation only. Other RPCs
retain their existing transport ceilings; a five-second guest budget is not
extended by preparing first. These are maximum waits, not hidden retries.
Web responses never turn package, component or publication digests into authority.
Use exact selected-publication deployment CAS to switch or restore web releases;
the capsule staged-rollout compatibility protocol does not support web packages.
The [Angular T1 qualification workflow](../testing/angular-t1-workflow.md)
records the separate admission and runtime qualification boundary.

Rollout operations retain their own revision and operation identity:

| Command | Behavior |
| --- | --- |
| `rollout start ID --base ID --expected-base-generation N --candidate FILE --weights 2500,5000,10000 --operation-id OP --expected-revision 0 [--canary-policy FILE]` | Starts one bounded base/candidate rollout with explicit increasing weights ending at 10000. |
| `rollout get ID` | Reads the rollout, including its exact rollback target when available. |
| `rollout list [--service S] [--state STATE] [--page-size N] [--page-token TOKEN]` | Returns one bounded page. |
| `rollout operation ID OP` | Looks up an exact retained rollout operation. |
| `rollout advance ID --operation-id OP --expected-revision N --next-step N` | Advances a manual rollout one stage; cannot bypass a canary policy. |
| `rollout pause ID --operation-id OP --expected-revision N` | Pauses coordination while retaining route weights. |
| `rollout resume ID --operation-id OP --expected-revision N` | Revalidates and resumes at the same declared step. |
| `rollout abort ID --operation-id OP --expected-revision N` | Stops coordination; it does not restore old traffic weights. |
| `rollout evaluate ID --expected-revision N` | Returns diagnostic canary evidence without changing routes. |
| `rollout promote ID --operation-id OP --expected-revision N --next-step N` | Uses the node's complete, exact-cohort canary evidence to authorize the next stage. |
| `rollout rollback ID --operation-id OP --expected-revision N --target-generation N` | Restores the recorded pre-Start target through a fresh eligible publication; the historical target generation is not the new route generation. |
| `audit query [--scope tenant\|node] [--kind KIND] [--actor ACTOR] [--from-unix-millis N] [--to-unix-millis N] [--page-size N] [--page-token TOKEN]` | Reads one authorized typed audit page, filtering durable accepted-at timestamps. |

There is no automatic pagination, cursor restart, retry, stale-precondition
replacement, operation-ID generation, or hidden reconciliation request. Source
compilation, signing/key creation, watch, cluster registration,
and benchmark commands remain outside this CLI. Capability policy, shared HTTP ingress, web publication and native SDK
transports are implemented. Development's explicit `--phase4` selection adds
namespace management, original command/commit/effect inspection and checked
operator effect actions through the configured transaction runtime. Follow
[transaction recovery](../operations/transaction-recovery.md) for the sequence
and authority requirements. It is outside alpha.5 and retains its separate
acceptance gates; clustering remains planned.

## Check a deployment offline

A deployment can pass its own checks and still be incompatible with the
capsule. Supply `--capsule FILE` to compare the service, tenant scope,
release digest, grants and resource ceilings. Add `--component FILE` to hash
the proposed component. Omit `--phase4` for an ordinary stateless pair.

For a Development native package, set `PREFIX` to the verified installation
prefix, such as `/opt/lsf` or `$HOME/lsf-evaluation`. The supplied counter
includes a command and a fresh query. Check all five files together.

```bash
COUNTER="$PREFIX/current/examples/counter"
"$PREFIX/current/bin/latent" --output json --phase4 validate deployment \
  "$COUNTER/deployment.json" --capsule "$COUNTER/capsule.json" \
  --component "$COUNTER/component.wasm" \
  --transaction-binding "$COUNTER/transaction-binding.json" \
  --binding native-counter --namespace transactional-aggregate \
  --state-schema "$COUNTER/state-schema.json"
```

The expected binding and namespace come from the deployment plan. Use
independently reviewed values when checking your own application. The
binding check needs `--transaction-binding`, `--binding`, `--namespace` and
`--state-schema`, plus the capsule and the explicit transaction profile. It verifies the required state
import, companion format, host ABI and declared identities, then compares
the SHA-256 digest of the original schema bytes. A whitespace change alters
that digest. The component check is independently optional.

A successful check returns `data.capsuleChecked`, `data.componentDigest`
when requested, and `data.transactionBinding` with `companionDigest`,
`stateSchema` and the declared operation count. The counter reports two
operations and `requestDispatched: false`. A mismatched deployment, binding
or digest returns exit code 2. Compare the selected inputs with the original
build before trying again. Do not edit the installed files.

Each manifest and schema has a 1 MiB limit, the binding 128 KiB and the
component 16 MiB. Only one input may use `-` for standard input. Validation
opens no credential configuration, makes no connection and never compiles
or invokes the component. The checks cover the
[manifest profile](../protocol/manifest-codec.md#transaction-profile)
and selected file identities. Package authentication, schema migration
compatibility, namespace authority, provider policy and live preparation
remain separate checks.

## Local audit maintenance and archive commands

These **current-development** Linux commands are not in the released alpha.4 or
alpha.5 CLI. They operate through effective-UID ownership of private filesystem
paths, not through tenant RPC credentials. Stop the whole node and its restart
supervisor before journal maintenance. Every invocation requires
`--local-operator` and accepts `--deadline-seconds 1..120` (default 60). The
deadline is cooperative; a blocked physical I/O owner is not reported as released.

| Command, in addition to `--local-operator` | Behavior |
| --- | --- |
| `audit maintenance status --journal DIR` | Reads verified stopped-epoch identity, sequence, retained counts and pending attempts; does not reserve future capacity. |
| `audit maintenance rollover --journal DIR --archives DIR --expected-epoch EPOCH --operation-id OP` | Seals an epoch and opens its linked successor, or resumes the original interrupted operation. |
| `audit maintenance custody --archives DIR --journal-id ID` | Verifies the finite local archive suffix and labels external history availability separately. |
| `audit maintenance transfer --journal DIR --archives DIR --destination DIR --epoch EPOCH --expected-seal HEX --operation-id OP` | Copies and durably verifies the oldest local archive before releasing its local capacity. |
| `audit archive verify --archive DIR --epoch EPOCH` | Verifies one selected sealed epoch, not all historical observation coverage. |
| `audit archive query --archive DIR --epoch EPOCH --scope tenant --tenant TENANT` | Reads one bounded offline tenant-scope page as the filesystem owner. For node scope use `--scope node` and omit `--tenant`. |

Maintenance rejects `--tenant`. Archive verification also rejects it; archive
query requires it only for tenant scope. These commands reject `--config`,
`--profile`, `--endpoint`, `--connect-timeout-ms`, `--rpc-timeout-ms` and
`--phase4`; they do not connect to a node. Offline scope filters grant no RPC
authority. Live `audit query` retains its existing authenticated authorization.

Journal/epoch/maintenance-operation identities use 32 lowercase hexadecimal
characters. `--expected-seal` is exactly 64 lowercase hexadecimal characters,
without a `sha256:` prefix. Retain original identities and paths before mutation;
resume interrupted maintenance with those same selectors, never a new retry ID.
Archive query additionally accepts `--actor`, `--from-unix-millis`,
`--to-unix-millis`, `--page-token`, `--page-size 1..128` (default 128), and
`--maximum-bytes 32768..262144` (default 65536). Tokens stay within one epoch and
scope; there is no automatic pagination or cursor restart.

Follow the [audit-journal lifecycle](../operations/audit-journal-lifecycle.md)
for exclusive ownership, finite custody, version-2 mode markers and interruption
recovery. The [static-site renewal runbook](../operations/static-evidence-renewal.md)
connects maintenance to live evidence renewal without conflating their authority.

## Credentials and limits

`latent policy` also supports bounded capability-policy and provider-binding
apply/get/list/revoke, operation recovery and read-only explanation. Mutations
require explicit operation IDs and expected generations; historical replay cannot
restore a revoked policy. See the [policy command examples and
contract](../runtime/capability-policies.md#operator-api-and-recovery). Returned
`allow` explanations never authorize execution.

Node RPC commands require an explicit `--config FILE`. The CLI performs no automatic
directory search or environment-based credential selection. Keep this JSON file
private; tokens have no command-line flag and are never printed in diagnostics.

```json
{
  "formatVersion": 1,
  "defaultProfile": "local",
  "profiles": [{
    "name": "local",
    "endpoint": "http://127.0.0.1:50051",
    "tenant": "examples",
    "token": "REPLACE_WITH_THE_PRIVATE_NODE_CONFIGURED_TOKEN",
    "connectTimeoutMillis": 2000,
    "rpcTimeoutMillis": 1000,
    "limits": {
      "maximumComponentBytes": 16777216,
      "maximumPayloadBytes": 1048576,
      "maximumResponseBytes": 4194304
    }
  }]
}
```

Choose `--profile NAME`, otherwise `defaultProfile`, otherwise the sole profile.
Multiple profiles without a selection fail locally. `--endpoint`, `--tenant`,
`--connect-timeout-ms`, and `--rpc-timeout-ms` override the selected nonsecret
values. The profile tenant selects invocation targets and must match publication
and deployment manifests; the node's authenticated credential remains authoritative.
An operator credential supports inventory and the tenant's management/invocation
calls. Lesser roles retain the permissions described in the node reference.

Endpoints must be literal loopback HTTP addresses with a positive port, such as
`http://127.0.0.1:50051` or `http://[::1]:50051`. DNS, non-loopback addresses, TLS,
paths, redirects, queries, fragments, and userinfo are not accepted. Credentials
use the node's 32â€“256-byte ASCII token vocabulary and become one Bearer header.

Configuration is limited to 64 KiB, 16 profiles, depth 16, and bounded structural
counts. Unknown/duplicate fields, duplicate names, unsupported versions, and
invalid integer values fail locally. Timeouts allow 1â€“300000 milliseconds.
Component input defaults to 16 MiB and permits at most 64 MiB; payload input is
at most 1 MiB; response input defaults to 4 MiB and permits at most 16 MiB. All
three limits must be positive. Response HTTP/2 headers are bounded to 16 KiB;
typed error details are decoded only within 8 KiB. The node's independent limits
still apply.

Package build/inspect/verify need no node credential. OCI push/pull use
`--registry-profile FILE`, separate from node tokens: a fixed origin/repository,
explicit numeric addresses or an approved bounded DNS policy, and credential/CA
files below the profile's parent. The
[version 2 challenge profile](oci-bearer-read-auth.md#configure-the-cli) separates
token-service authority from registry and optional content-redirect authority.
HTTPS is required except explicitly configured version 1 loopback fixtures.
Transfers use one absolute `--rpc-timeout-ms` allowance (default 60000 ms), with
separately bounded cleanup; a partial multi-referrer push is not a transaction.
See [OCI transfer](../package-operations.md#oci-transfer).

Package layers are bounded to 16 MiB each and 32 MiB in total. Detached evidence
has a separate 16 MiB ceiling, at most eight entries per kind and a 16 KiB index.
Build/pull output directories must be new. The package manifest and the separate
evidence index are published last; partial output is not reported as complete.

Manifest and contract documents are each bounded to 1 MiB. Identifiers are at most
512 bytes; invocation metadata allows 64 unique keys and 32 KiB in total; cancel
reasons allow 256 bytes. Operation and rollout IDs are at most 128 bytes. Release,
deployment and node page sizes are 0â€“1000, with zero selecting the node's
default; rollout and audit pages allow 0-128. Continuation tokens are opaque and
at most 8192 bytes. A catalog mutation or reopen can expire them; the CLI reports the error instead of restarting a list.
`-` means standard input for file inputs and may be used only once per command.
Readers enforce actual bytes read rather than trusting file metadata alone.

## Versions, identity, and execution

Apply input and rollout candidate manifests require `spec.publication`, copied
from the admission receipt, alongside the `spec.release` checksum assertion.
Missing publication IDs are local errors before any network dispatch.

Without `--operation-id`, deployment apply/delete uses object-version preconditions:
omitted `--expected-generation` is unconditional, zero requires absence, and a
positive integer compares the live object's exact version. Delete with
zero conflicts when present and is not found when absent.

Managed Apply/Delete adds an explicit `--operation-id`, `--expected-state-version`
and `--expected-generation`. Delete requires a positive object generation; Apply
uses zero to create an absent object. First read `deployment get ID --operation-snapshot` to obtain the object and global state version together.
The node requires configured audit and never silently drops the requested audit or operation preconditions.
Actor and tenant come from authenticated credentials, not caller-supplied identity
fields. See the [managed receipt contract](../package-operations.md#managed-deployment-receipts).

Keep the original operation ID and exact request. A retained exact replay returns
the original receipt before current-state or execution checks and does not mutate
routes or restore a revoked release. Changed request fields conflict. The default
deployment receipt ring has 256 slots, so lookup can become Unknown after eviction.
The global state precondition prevents an evicted creation from running again after
a later deletion; unrelated catalog changes can also cause an explicit conflict.
Read and reconsider that conflict before choosing a new operation.

Release lifecycle generation, deployment object generation, catalog state version,
route generation and rollout revision are distinct. Rollback requires the recorded
historical target generation and publishes a newer route generation. Restoration requires the recorded target and current eligibility. Obsolete
catalog formats are rejected; see the [storage contract](publication-catalog.md#supported-storage-and-fresh-state).
Pause/abort, receipt lookup and diagnostic evaluation never imply that traffic was
restored or a release became eligible.

Audit results are separate from catalog durability. A lost response or unknown
terminal audit acknowledgement does not undo a committed mutation. Query the
original release, deployment or rollout operation explicitly. Unknown includes
missing/evicted history; Uncertain indicates that durable confirmation is absent.
Audit pages may be empty with a continuation because scan work is bounded. Preserve
the returned cursor and coverage, including previous-session loss uncertainty; the
CLI neither restarts the query nor claims a complete history from an empty page.

Invoke supports `--route`, `--activation-id`, `--root-activation-id`,
`--parent-activation-id`, `--media-type`, `--deadline-unix-millis`, `--priority`,
`--idempotency-key`, repeated `--metadata KEY=VALUE`, `--budget FILE`, `--cpu-fuel`,
`--memory-bytes`, `--wall-time-ms`, `--log-bytes`, and `--payload-output FILE`.
Priority is 0â€“255. Duplicate metadata keys fail. An absent activation ID requests
server assignment; an explicitly empty ID fails. Supplied lineage is preserved,
parent requires root, and lineage does not confer authority. Idempotency metadata
does not promise redispatch deduplication. The server supplies a fresh trace and
retry attempt zero.

The default payload media type is `application/vnd.latent.wit-values.v1+json`.
Inputs are positional arrays, for example `["hello"]` for echo. The
[canonical WIT value mapping](../protocol/wit-values.md) defines integer strings,
tagged options/results/variants, and composite values. The node validates the
actual export types; the CLI does not infer a function or input encoding from arbitrary payloads.

Budget files use the resource budget's camelCase JSON fields. Omitted fields use
CPU fuel `100000000`, memory `67108864`, log bytes `16384`, no relative wall limit,
and zero for optional capability dimensions. Present scalar flags override the
corresponding file values. Explicit zero remains zero, including wall time.
For capability budgets, select `--budget-profile phase3` and use a budget file;
the default basic profile rejects unsupported nonzero dimensions. The selected
node profile and installed provider must support the requested operation. Request
ceilings are intersected with capsule, deployment and node grants; a larger
request does not grant additional authority. State transactions and deferred
effects remain unsupported. See [resource budgets](../runtime/resource-budgets.md).


One monotonic RPC allowance starts after local preflight and covers connection
and response waiting. Connection also obeys its smaller configured ceiling. An
explicit absolute invocation deadline can tighten the allowance and is forwarded
unchanged; it cannot extend server limits. A cold compilation can exhaust a short
allowance, so configure client and node time ceilings deliberately.

Invoke's transport allowance must also fit the node's
`execution.maximumWallTimeMillis`. A smaller `--wall-time-ms` request does not
make an oversized `--rpc-timeout-ms` transport header valid. A profile chosen
for longer management operations can use an explicit smaller RPC timeout for
Invoke; the CLI does not silently rewrite that choice.

Ctrl-C drops the client future and exits 130. It does not send a hidden Cancel or
claim server cancellation was accepted. Use a second process to explicitly cancel
or query a known activation ID while the first call is pending. After a lost
server-assigned receipt, identity can be unavailable. Not-found status can also
mean eviction, restart, or foreign scope; it never proves that no work ran.

A successful warm-call percentile is not a cleanup deadline or a reason
to retry an invocation whose outcome is unknown.

## Output and exits

`--output json` emits one bounded JSON document and newline on stdout. Help and
version remain ordinary text. Syntax/profile/input failures also use the JSON
envelope when JSON output was selected. `--quiet` is a human-output option and
cannot be combined with JSON; it suppresses optional success chatter while
preserving explicitly requested invocation output. Human returned data goes to
stdout, including failed-operation data; fixed diagnostics go to stderr. Untrusted
text is quoted/escaped rather than rendered as terminal control sequences.

```json
{
  "schemaVersion": "latent.cli.result.v1",
  "command": "deployment get",
  "category": "not-found",
  "data": {"deployment": null, "stateVersion": null, "routeGeneration": null, "durability": null},
  "error": null,
  "requestDispatched": true,
  "outcomeKnown": true
}
```

Every `u64` version, timestamp, size, and consumption value is a decimal JSON
string; `u32` counts remain integers. Canonical manifest objects preserve their
schema-defined numeric budget representation. Missing optional values are null.
List data contains items and `nextPageToken`, without fabricated totals or catalog
versions. New typed lifecycle, rollout and audit enum values preserve canonical
protobuf enum names; CLI categories and explicit durability strings keep their
own documented spellings. Release locators remain opaque and are not client paths.
A publication timestamp of `"0"` reflects the wire's unavailable timestamp; `admitted:true`
means catalog validation passed, not that an invocation has run.

Invocation data preserves `activationId`, optional `resolvedRevision`, and final
consumption. Success includes `payload` with `encoding:"base64"`, `mediaType`,
`data`, and decimal `byteLength`. Declared errors preserve their typed payload and
use a separate category. Pre-resolution failures have a null revision pin. Status
keeps spellings such as `completed` and `deadline_exceeded`; cancellation keeps
its exact disposition. These differ from hyphenated platform error codes.

`--payload-output FILE` creates a new file containing successful returned bytes;
existing files are never overwritten. Failure to write after completion reports
local-error while preserving the remote receipt and `data.remoteCompleted:true`.
It does not make the remote invocation unexecuted.

| Exit | Category | Meaning |
| --- | --- | --- |
| 0 | `success` | Validation/read/mutation success, returned guest success, or accepted/already-terminal cancellation. |
| 2 | `local-error` | Arguments, profile, input, or local output failure. |
| 3 | `declared-error` | Declared guest result with typed error payload and consumption. |
| 4 | `platform-failure` | Valid explicit platform outcome or definitive application rejection. |
| 5 | `transport-failure` | Connection, timeout, malformed response, or ambiguous transport failure. |
| 6 | `not-found` | Absent optional read, explicit not-found response, or Cancel not-found. |
| 130 | `interrupted` | Local interruption, with no fabricated cancellation acknowledgment. |

`requestDispatched:false` records failure before a call was submitted.
`outcomeKnown:false` warns that a submitted mutation or invocation may have run.
The client never retries, even when an explicit platform error says retryable.
Validated `committed:true` object-versioned deployment details preserve commit evidence.
Managed Apply includes the compact receipt, replay flag, durability and audit
acknowledgement. Managed Delete keeps an Empty protobuf body and projects its
bounded operation/audit metadata; `deployment operation OP` returns the full
receipt. On uncertain control responses, `data.recovery` retains the caller's
selectors and tenant for an explicit lookup, without issuing that request. Raw
status messages, paths, credentials, arbitrary platform diagnostics, and backtraces are excluded from error output.

Malformed/unknown contracts are protocol failures. Bare ResourceExhausted or
OutOfRange statuses are conservatively transport failures because local message
limits can produce them. Valid bounded structured platform details retain their
typed classification. See [validation tiers](../../VALIDATION.md) for the bounded
CLI/unit/real-process tests.

## Publication retention and deletion

`release retention` has snapshot, pin, unpin, delete, assess, reclaim and operation subcommands. All mutations use explicit retained operation IDs; the CLI never retries or invents a new ID after uncertainty. The [deletion guide](../operations/publication-deletion.md) documents both fences, mandatory audit, capacity and recovery.
