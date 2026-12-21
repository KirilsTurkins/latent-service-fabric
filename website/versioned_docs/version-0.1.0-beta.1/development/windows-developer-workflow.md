# Windows developer controller implementation

Use the [application workflow](../start/application-development.md) for a new project. This page explains the controller and its ownership of the Windows, WSL and portable test paths.

`latent-dev` is a separate executable. It does not replace `latent`, change the
operator CLI's single-operation behavior, or enable a production Windows node.
The Windows and Linux executables include their Python interpreter; application developers
do not need Python, Rust, or an LSF checkout to run that executable. Guest
compilers remain separate, explicitly selected build inputs.

The Linux frontend is packaged by the same build and distribution owners as the
Windows frontend. The existing Linux portable-host CI job produces its
`linux-x86_64` candidate, including the helper, portable host, dependency inventory,
licenses and exact-source provenance. Linux build inputs have a separate hashed
wheel lock. The build records its glibc version as a conservative minimum for
that artifact and observes the package owners and license texts of every
redistributed native library. All frontend files, including shared libraries,
are checked again before candidate assembly.

In a Development candidate, open `sbom.spdx.json` in the verified frontend
archive to find the `latent-dev` executable and `latent-dev-helper` zipapp.
Each record includes a path, SHA-256 digest, source revision and the declared
license for the LSF code. In the WSL bundle the helper path is relative to
the root of `rootfs.tar`. The Windows controller runs outside that image.

Read `licenses/LSF.txt` for the Elastic License 2.0 and
`licenses/LSF-NOTICE.txt` for attribution. The Python interpreter, libraries
and Ubuntu packages retain their own terms. Keep the entire archive and
[verify the signed selection](../how-to/verify-candidate.md) before use.
A matching program digest alone cannot authenticate its publisher.

## Implemented controller contracts

- `dev doctor` reads Windows/WSL prerequisites without opening a project or
  executing recipes. Its result explicitly distinguishes host observation from
  authenticated node readiness. `--workspace NAME` runs the existing Linux
  filesystem/profile checks under the selected node identity.
- `dev acquire` authenticates provisioned offline developer inputs using the
  existing runtime publisher-policy format and GitHub attestation verification
  command. The separately provisioned policy selects an exact source revision.
  An arbitrary successful build does not approve a publisher identity.
- `dev provision` imports a distinctly named, verified WSL2 image only with
  `--consent-provision`. It records intent before import, checks the actual WSL
  registration and Linux version, and changes neither the default distro nor
  the global kernel configuration. Interrupted import is uncertain, never an
  excuse to unregister an unrelated distro.
- `dev wsl-workspace` creates a distinct unprivileged Linux user per workspace
  within the owned distro. Node configuration, tokens, catalogs and build outputs
  stay in private Linux storage, outside source synchronization. WSL can assign a
  different device number after a restart. Where the filesystem supports it,
  LSF checks the recorded filesystem and directory generation, inode and user
  before removing the home. Older records and filesystems without a stable
  handle still require the original device number. If verification fails, keep
  the original registration and records for recovery.
  `wsl-status` observes the actual recorded registration. `wsl-recover` reconciles
  the original registration and Linux user nonce; it never repeats an import.
  Both recovery and `wsl-purge` require `--confirm-distribution LSF-Dev-...`.
  Distro purge refuses to run until every owned workspace user has been removed.
- `dev connect` selects a preprovisioned direct Linux or explicit SSH backend.
  SSH requires a selected identity file and known-hosts file, strict host-key
  checking and no agent forwarding, proxy command or connection multiplexing.
- `dev trust` records the exact project recipe/tool/ABI selection outside the
  repository. Recipe changes invalidate trust. `dev init` only materializes
  authenticated language-owned templates into a new destination.
- `dev install` delegates to the maintained [native installer](../../packaging/linux/INSTALL.md).
  `up` runs its real configuration and authenticated readiness checks. Profile
  changes and runtime upgrades are never automatic.
  Versioned offline input documents transfer only the named release files,
  independent publisher policy, trusted roots and independently pinned Linux
  verifier. The helper accepts chunks up to 8 MiB. On a repeated transfer it
  reports the byte count and SHA-256 of each partial file. The frontend checks
  the same prefix locally before sending the remaining bytes. Older helpers
  use 1 MiB chunks and verify identical replays. A changed prefix or a gap
  stops the transfer. Each selection is limited to 16 files and 1,152 MiB,
  with three selections per workspace and a 900-second transfer deadline.
  The installer still verifies complete file hashes and publisher identity.
  To resume an interrupted installation after transfer, set `resume: true`.
  For an upgrade, stop the workspace with `dev down` and select the separately
  authenticated candidate files and publisher policy in the runtime input
  document. Set `upgrade` to `true`. If the reviewed release changes the
  external compiler, set `approveCompilerSha256` to the exact `compilerSha256`
  from the authenticated release manifest. The installer checks the original
  predecessor, current profile and retained state before it selects a new
  version. For an interrupted upgrade, use the same input document with
  `resume` set to `true`. Start the existing workspace after installation
  and verify the current publication and namespace before issuing a new command.
  If retained-state preflight refuses the candidate, use `dev up --workspace NAME
  --original-after-refused-upgrade` to start the verified original runtime for
  recovery. Run this as a startup-only command. Stop the workspace before
  resuming the candidate install. Ordinary startup requires the install journal
  to be settled.
- `dev install-tools --workspace NAME --tool-inputs PATH` transfers a selected
  compiler bundle and authenticates it inside the workspace before extraction.
  The JSON input has `schemaVersion: "latent.dev.tool-inputs.v1"`, the explicit
  `bundleDirectory`, `version`, `language`, `publisherPolicy`, `trustedRoot`,
  Linux `verifier` and its `verifierSha256`, plus `allowCandidate: true` and
  `consent: true`. Paths name separately provisioned host files. The policy must
  independently approve the exact candidate commit. The installer cannot
  supply that approval. For a [transaction compiler](../component-development/transactional-authoring.md#select-the-transaction-compiler-bundle),
  include `"hostAbi": "lsf-host-abi-phase4-v1"`. Omission selects the stateless
  tutorials. At most two compiler selections remain in private
  workspace storage, each within the existing bundle limits. Installation has
  a 600-second deadline. Interrupted extraction requires `resume: true`, checks
  the original ownership record and authenticates the same inputs again.
  A completed but changed cache fails without repair. The returned tool
  selection records its bundle, source, language, ABI and inventory digest.
  `build` and `up --watch` use that selection when `--tool-root` is omitted and
  reject a project whose template or compiler pins differ. Explicit tool roots
  remain available for reviewed custom/source development recipes. Purge removes
  the owned compiler cache along with the workspace's other generated data.
- Build, immutable source transfer, deployment and watch use bounded resources.
  A persisted mutation intent contains the original operation identity and
  observed preconditions. Recovery looks up that identity and does not replay
  an Invoke, publication or deployment. Unknown/expired receipts remain unknown.
  Confirmed publication/deployment metadata is persisted before clearing the
  intent; interruption between those writes repeats only local settlement.
  Invocation history retains result digests rather than unbounded payloads.
- Each build uses a fresh private attempt directory. Cache keys include source,
  trusted recipe, template, tools, host, ABI, target and installed packager bytes.
  A hit rechecks the tools, source, artifacts and actual package inspection.
  The compiler emits package inputs; the existing operator assembles the package
  afterward. Recipes cannot silently supply an already assembled package.
  An explicitly selected maintained Rust executable-input approval is additional
  cache and receipt material. Omitting it preserves the original cache key.
  `dev executable-approval-request` privately observes only the last owned,
  failed/reaped attempt under both controller and build-control locks; it never
  approves execution or accepts an arbitrary path. `build` and `up --watch` accept
  the reviewed digest as typed operation data, without descriptor/source edits.
  Current source, recipe and compiler inputs must still satisfy the actual Rust
  consumer. The full request is absent from ordinary status and public evidence.
  Failed builds preserve the accepted build and deployment. Recovery retains the
  exact attempt alongside the original publication/deployment operation identity.
- Watch checks source and recipe changes during compilation and sends cancellation
  for that exact build identity. The Linux owner confirms child reaping before
  releasing the attempt. A final source check precedes deployment. `down`,
  `status`, `logs` and `build-status` remain available while a build holds the
  command lock. Interrupted transport requires an explicit cleanup observation;
  controller restart never adopts or signals an old numeric PID.
  Use `up --watch --test-select CASE` in a `test-` workspace for focused node
  scenarios after each confirmed deployment. Test failure is a separate event;
  it leaves that deployment selected and does not trigger rollback. Without a
  selection, watch reports that no post-deploy tests were selected.
- `down` addresses the workspace supervisor and retains data. `purge` requires
  the exact workspace name and delegates runtime removal to the existing
  installation owner before removing owned snapshots.
  A reaped node is reported separately from a clean shutdown: the latter requires
  a zero exit and the node's complete `stopped` record. A bounded reader drains
  diagnostics during readiness/shutdown and redacts credentials before retention.
  A changed guest boot/PID namespace proves old processes were reaped, while
  reporting that their shutdown was interrupted. A lost connection in the same
  guest instance remains uncertain.

The packaged platform handoff supplies the later installed-artifact runs. The
historical source observations below remain separately labeled; an adapter unit
test is not a WSL provisioning receipt.

## Resume candidate setup

Use a fresh name on the build host as well as in the frontend state
directory. This matters when two terminals or computers use the same
Linux account over SSH. A name conflict leaves the existing workspace
untouched. Inspect it using its original state directory. Choose a new
name for an independent project.

If a candidate setup loses its connection, keep the same input directory,
state directory, port, backend and approved selection digest. In the
[setup session](../start/development-workspace.md) check
`dev status --workspace NAME`. A `setup-pending` response describes the
frontend's progress. `workflow.backendConfirmed` says whether it received
the reservation reply. The remote operation may still be running.

For `setup-conflict`, another controller owns the backend name. Choose
a fresh name. The losing frontend has released its slot and cannot purge
the other controller's application.

For `setup-pending`, repeat the original workspace script with these changes.

- On Windows, omit `-Provision` and add `-Resume`. If importing WSL itself
  was interrupted, first follow [WSL recovery](../how-to/developer-commands.md).
- In Bash, put `--resume` before the language, for example
  `source "$WorkspaceScript" --resume rust test-stateful "$HOME/Projects/My counter" 18083 transaction "$SelectionSha256"`.
  Keep the SSH backend path at the end if you used one.
- When using the CLI directly, add `--resume` to the original
  `dev setup-transaction` or `dev setup-standard` command. Keep
  `--consent-install` and omit `--consent-provision`.

Setup verifies the signed inputs again. Only the original controller can
continue its reservation. An in-progress install must release its lock
before another attempt can finish. Setup will refuse a different selection,
a completed setup or a workspace already in use for an application.
For a lost business response, use `dev recover` in the original workspace.

### Reopen a completed candidate

If installation finished but you lost the setup reply or closed the terminal,
use `--reopen` in Bash or `-Reopen` in PowerShell. First
[verify the same script](../start/developer-setup.md#verify-the-workspace-script).
Keep the original settings and selection digest. Select the same guest
language below. On Linux, use the original `LSF_INPUTS` and `LSF_STATE`.

```bash lsf-command=guest
source "$WorkspaceScript" --reopen rust test-stateful "$HOME/Projects/My counter" 18083 transaction "$SelectionSha256"
```

On Windows use the same WSL2 user and state directory. Omit `-Provision`.

```powershell lsf-command=guest
. "$WorkspaceScript" -Reopen -Transaction -Language rust -Workspace test-stateful `
  -Inputs $Inputs -Project "$HOME/Projects/My counter" -Port 18083 -SelectionSha256 $SelectionSha256
```

For SSH keep the same backend file argument. For a standard candidate, keep
`standard` in Bash or leave out `-Transaction`. With the CLI, replace
`--consent-install` with `--reopen` on the original setup command and omit
`--consent-provision` and `--resume`.

Reopening verifies the signed inputs, frontend cache, original reservation,
runtime, port and installed compiler on the selected backend. It restores
the bundle, template and tool variables. No workspace, project or service
is created. The project path is your terminal setting. Confirm it before
continuing. If the project already exists, skip `dev init`. A changed
selection, incomplete install, unavailable backend or retired workspace
stops this check. Inspect the original status before acting.

Reopening does not sign a new build, repeat a command or extend a fixture.
If all you need is the `dev` shortcut in another terminal, use
`--session-only` or `-SessionOnly`.

## Project, transfer and test boundaries

`latent.dev.project.v1` is closed and versioned. It identifies the language
owner (#544–#549), immutable template revision, ABI, build host, pinned tools,
explicit input roots, exclusions, output paths and application scenarios.
It integrates the six merged language owners' artifacts and build recipes.

The Linux helper uses pinned Python 3.13.17, negotiated before any operation.
The managed guest provides it at `/usr/local/bin/python3.13`; the distro's own
system Python is separate. A preprovisioned SSH host needs that same reviewed
helper/interpreter layout. Direct Linux connections explicitly select both paths.
Each RPC authenticates the helper before loading it and uses that same opened
file for imports. No shell program or project recipe is supplied by RPC data.

Source snapshots retain exact bytes, including CRLF. A second observation checks
the full selected tree before accepting a coherent snapshot. Absolute paths,
traversal, reparse points, symlinks, hardlinks, Windows device names, case and
Unicode aliases are rejected. `.git`, `.env`, `.ssh`, `.aws`, `.azure`, generated
output and dependency trees are excluded. Declared inputs are not a secret
scanner: authors must deliberately exclude any additional confidential files.

The frontend and Linux helper each allow eight active or retained workspaces.
A stopped workspace keeps its slot. A successful explicit purge releases the
slot on both sides and retires that workspace name. Use a new name for the
next application. Keep the original operation journal until all outstanding
commands have been recovered.

Purging retained compiler outputs can take several minutes. The frontend
allows ten minutes for the helper. After a lost connection inspect
`dev status --workspace NAME`. If `workflow.purgePending` is true, the
workspace cannot start or build. Check the original workspace name, confirm
the node is stopped, then finish the requested removal with
`dev purge --workspace NAME --confirm-workspace NAME`. The helper checks
the remaining cache directories and ownership receipts before continuing.

For a transactional test workspace the helper records the installation ID,
a fingerprint of the verified caller file and the private fixture inventory
before removing the node configuration. This lets it finish removing the
same files if the connection drops during cleanup. The record contains no
caller token. If ownership cannot be verified, preserve the workspace and
inspect the original installation. Never recreate the credentials, delete
the receipts or move another project into a partially purged workspace.

Other bounds are one active command/build per workspace,
2,048 source files, 16 MiB per source file, 64 MiB per source snapshot, four
retained snapshots, 256 KiB of supervisor logs, 32 retained operation receipts,
900 seconds per build and bounded command cleanup. Cancellation gives a Linux
language recipe six seconds to reap its nested process groups, then allows five
seconds for the outer group sweep. The transport allows twelve seconds for the
helper to finish that cleanup. Exceeding the grace period remains uncertain.
Four build attempts are retained, each monitored every 500 ms for a 65,536-entry,
4 GiB ceiling. The entry count includes directories, extracted Cargo registry
sources and the private linker SDK; compiler inputs are not exempted from the
limit. The larger entry ceiling accommodates the reviewed Wasmtime 48 Rust
closure without raising the byte or attempt ceilings. This is an observed limit,
not a filesystem quota: temporary overshoot can occur before cancellation.
Known failed or superseded attempts can be removed; accepted, deployed and uncertain attempts stay protected. A full
cache of protected attempts rejects a new build. Package assembly shares the
original build deadline. Compiler timeout/output overflow is distinguished from
unconfirmed child cleanup, which requires inspection before purge.
Eight verified bundle directories bound the host cache, covering the Windows
frontend, WSL image and six language tool sets. Developer inventory documents
have a separate 2 MiB bound; ordinary protocol documents remain at 256 KiB. These are controller
limits, not a claim of hostile compiler or whole-process memory containment.

`latent.dev.scenarios.v1` keeps application inputs and results as exact bytes
and supports focused selections plus JUnit rendering. Tests must explicitly
choose `node` or `portable`; unsupported required checks fail coverage.
An optional `nodeTimeoutMillis` selects a separate bounded node deadline, up to
120 seconds. Managed-language templates use their maintained 120-second node
ceiling because a cold node charges compilation to the activation. Their portable
guest deadline remains five seconds, with separate native preparation. Each
result records the selected deadline; output comparisons do not claim identical
cold-start timing. The complete selection remains bounded to five minutes.
Fresh query scenarios use the authenticated, installed node with the
version-2 state configuration. Set `requires` to include `transactional-state`
and set `transactionQuery` to the intended `namespace` and exact decimal
string `incarnation`. The optional `route`, `entity`, and
`minimumViewVersion` select the original route, entity and padded base64
view version. Before sending the query, the runner matches the declared
fresh-query operation against the captured signed companion and the installed
publication, route, entity, and namespace incarnation. The node still applies
its current read authority. Keep the captured namespace incarnation in the
scenario and explicitly update it after provisioning a different namespace.
The distributed templates select incarnation `"1"` for the first namespace.
For a two-recipient example, [create a named order draft](../component-development/transactional-authoring.md#create-a-named-order-draft)
with public HTTP and event profiles. The default query is read-only. The
[edit and rejection cases](installed-transaction-rpc.md#exercise-a-packaged-order-draft)
require explicit selection and command permission.
Configure the node's protected storage and runtime first. In a disposable test
workspace, `prepare-test --admission signed-fixture` can then sign the captured
transaction package while preserving the existing store and provider
configuration. Supply the deployment's reviewed state grant and authorize the
caller for the query in the node's installed policy.

The current node runner requires an explicitly selected `test-` workspace.
The following fixture preparation applies to the stateless scenario profiles.
After building its first project, stop that workspace and run
`dev prepare-test --workspace test-NAME --consent-test-fixtures --admission
signed-fixture` before its first deployment. This uses the workspace's installed
tool selection; `--tool-root ABSOLUTE_LINUX_TOOL_PATH` explicitly overrides it.
This selects the language's bounded memory/engine profile and, when
needed, installs its maintained clock/random providers. It preserves the private
operator credentials and refuses existing provider configuration, a running node,
a pending operation, another project or changed configuration bytes. The command
does not grant capabilities. Each scenario's explicit grants become scoped
policies through the public operator API and a confirmed deployment generation.
Policy recovery looks up the original operation and checks the current policy's
scope, document and receipt; unknown or changed policies never trigger replay.
An explicit `localService` fixture builds one additional project from beneath the
caller's source snapshot. Its closed selection contains `project` (relative
directory), `recipeSha256` (the exact `project.trust_identity` of that project's
descriptor), `service`, `deployment` and exported `contract`. Review that recipe
before passing it to `prepare-test --fixtures`: fixture consent authorizes this
additional pinned build. Preparation allows at most 900 seconds for that build
and 150 seconds for verification/signing/configuration, with one fixed callee and
the same bounded build-cache limits as the caller.

The caller and callee are signed together under one private short-lived policy,
then published and deployed separately through the ordinary operator APIs. Both
run on the same node with two cells, one live child per parent and depth two.
Declare `real-provider`, bind the fixture configuration digest and require
`local-service-fixture`. A scenario grant permits only the callee's exact
service/publication. The fixture is unavailable on the portable host. Status
reports a pending callee operation separately; `dev recover` queries that
original operation if the caller has none pending. It never repeats publication,
deployment or Invoke after an unknown result. Cleanup requires the owned node
to stop and refuses callee build attempts with unconfirmed process cleanup.

The runner compares each invocation with the generation selected for that case.
The `signed-fixture` option calls the pinned language bundle's maintained
`capsule-test-signer` utility. It verifies the actual build observation, produces
a signed package and scoped evidence, and creates a private, 30-minute test
policy. The utility holds signing keys only in memory. Deployment then uses the
normal public `release publish-package` API and enforced package admission.
The report distinguishes the original compiled package from the signed fixture's
package, which also contains its SBOM. An expired fixture or a changed accepted
build requires a new test workspace; the controller never silently re-signs it.
`--admission trusted-local` remains available for templates without provider
imports. Go, Java and C# require signed package admission for their runtime
capability bindings. These test profiles require `local-experimental-v1` and do
not qualify the external-capsule profile.

The controller joins a completed compiler observation with its separately
completed packaging step, preserving the original compiler bytes. This unsigned
local observation becomes authenticated test evidence only through the explicit
fixture signer. It grants no production builder approval. After a confirmed
shutdown, an enforced restart waits five seconds for the runtime's persisted
clock lease before opening the same catalogs. It neither edits the ledger nor
retries a rejected mutation. Lost Invoke results use bounded status queries for
the original activation ID. A terminal status without the original typed result
still fails the scenario; an unknown status retains the pending operation.
Retained status reports the last lifecycle phase (such as `running`) separately
from its terminal state. Recovery requires a coherent terminal state/outcome,
completion timestamp and final accounting; a lifecycle phase alone cannot settle
the original invocation. The [recovery source observation](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/development/recovery-source-observation.json)
records actual lost signed-publication, deployment and Invoke responses recovered
by fresh helper processes, with one original mutation each. It also covers wrong
token/tenant invocation denial, retained restart and concurrent-deployment rejection.
The explicit never-dispatched unknown-intent case remains private and unreplayed;
it is not evidence of an expired receipt. Run `tools/dev_recovery_fixture_probe.py`
with the installed source-observation kit for this focused contributor check.

An explicit `execution.cancelWhenRunning: true` requires
`requires: ["running-cancellation"]`. The node adapter starts one Invoke, polls
that original activation at most 64 times within five seconds, and sends one
public Cancel only after observing `running`. It persists the cancellation intent
before dispatch. An accepted Cancel is insufficient: the original invocation
must return `cancelled` with its confirmed revision. Lost responses remain
uncertain and never cause a second Invoke or Cancel. This node-only requirement
blocks portable execution; portable `cancelBeforeStart` remains a separate test.

Resource-failure scenarios may explicitly declare
`expect.platformCodes: {"node": "resource-exhausted", "portable": "fuel-exhausted"}`
or the corresponding `memory-exhausted` portable detail. Both environments must
return the declared platform-failure category and their exact declared code.
Comparison retains both codes and recognizes only these reviewed public-node
versus engine-detail mappings. Typed values, errors, component bytes and node
revisions keep their existing exact comparisons.
The [failure source observation](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/development/failure-fixture-source-observation.json) records
13 signed real-node scenarios, a retained restart, and 12 shared cases on each
portable host. The separate native `after-cancel` case checks a fresh Store;
running cancellation itself is evidenced only by the node's explicit receipt.
The probe is `tools/dev_failure_fixture_probe.py`; the Windows comparison is
`tools/run_dev_failure_portable.py`. Both preserve failed reports and run within
the existing Rust/Windows CI owners. These source observations do not qualify
an authenticated final installation or a clean Windows host.

The native portable host reuses the production component engine, WIT surface,
canonical value codec, fresh-store ownership and capability policy broker.
It executes prebuilt controlled development components without Linux. Its
initial exercised Windows subset is Rust typed success/declared error,
missing-import denial, cancellation, traps, fuel/memory/deadline interruption,
and subsequent fresh-state success. Additional actual Rust SDK capsules cover
random bytes and unsigned values, all four custom metric kinds, explicit policy
denials, and buffered HTTP through the production provider and an owned loopback
peer. The C provider subset and all six languages' tutorial applications are also
exercised below; real-node differential qualification remains required work.

The selected verified Windows bundle must contain the portable executable.
Use `dev test --environment portable --controlled-development --workspace NAME
--portable-bundle DIGEST --project PATH --artifacts PATH`. Artifact paths are the
descriptor's relative output paths beneath `--artifacts`. Execution uses exact
component/manifest/contract bytes, does not invoke a guest compiler, and never
falls back to Linux. Scenario `execution.grants` explicitly names the supported
imports; absent bindings fail before execution. `execution.deniedCapabilities`
selects explicit deny policies for otherwise bound imports, using the same
policy evaluator as the node. Optional decimal-string `fuel`
and `memoryBytes`, Boolean `cancelBeforeStart`, and `timeoutMillis` narrow the
selected component's limits. Required Linux-only checks remain failures.
The report states actual OS, architecture, Wasmtime version, component digest,
cleanup, explicit guest clock/entropy fixtures and omitted node/security behavior.

The closed `latent.dev.portable-request.v1` import profile is:

| Import | Implementation and fixture boundary |
| --- | --- |
| `latent:context/context@0.1.0` | Production activation context, explicit per-call grant |
| `latent:log/log@0.1.0` | Production bounded activation log sink |
| `latent:clock/monotonic@0.1.0`, `latent:clock/wall@0.1.0` | Production authorization and accounting; system readings or explicit fixed guest readings |
| `latent:random/random@0.1.0` | Production provider; system entropy or an explicitly selected repeatable byte fixture |
| `latent:telemetry/custom@0.1.0` | Production metric provider, bounded declared metric/label sets and joined exporter |
| `latent:http/client@0.2.0` | Production HTTP provider, one owned authenticated IPv4 loopback peer, exact approved methods/paths and reply bytes |

No implicit WASI, filesystem, environment, other socket, secret or cloud import is
installed. Imported streaming/resource interfaces outside this table are rejected
before guest execution. Canonical arguments and results use the production value
codec, including decimal-string unsigned 64-bit values and explicit absent values.
One request runs at most 128 calls sequentially with fresh Stores, 16 MiB component
bytes, 1 MiB input per call, 64 MiB guest memory (128 MiB for the explicitly
selected .NET NativeAOT or TypeScript SpiderMonkey profile), ten billion fuel, five seconds per
call and 2 MiB aggregate results. Native compilation remains a controlled-workload
operation; these guest limits are not compiler or whole-process RSS containment.

A scenario fixture may include `configuration`, a relative project file, and its
exact `sha256:` digest in `identity`. A `test-adapter` file contains `clock`, `entropy`
(base64 bytes, 1–4096 bytes) or `metrics` (up to 16 production metric descriptors).
A shared node/native metrics dependency uses `real-provider` with only `metrics`.
A `controlled-peer` file contains `http`, with an explicit unprivileged `port` and
up to 16 `exchanges`. Each exchange declares `method`, `path`, base64 `requestBody`,
`status`, and base64 `responseBody` (each body at most 32 KiB). The host binds the
port before installing the provider; an occupied port fails the request. HTTP
redirects and ambient roots/credentials are disabled. A fresh private credential
authenticates the owned peer; the production provider injects it for the exact
fixture origin. Guest arguments and public reports contain no credential value.
Denied requests cannot reach the peer. The receipt identifies selected fixtures,
their digest, authenticated exchanges and completed provider cleanup.
Fixture changes start a separate owned helper, preserve scenario order and never
silently change an adjacent scenario's entropy or replies. At most eight such
groups run in one selection. Shared scenario assertions remain byte-exact.

The optional `clock` object has exactly `monotonicNanos` and `wallUnixMillis`,
both canonical decimal strings from `"0"` through `"18446744073709551615"`.
Each guest clock import returns its selected constant after the ordinary
capability authorization and budget charge. The report labels these as
`fixed-guest-readings-fixture`; `controlClock` remains the real system clock.
The `development-clock-fixture` Cargo feature is disabled by default and cannot
be selected with an external-capsule profile. It does not change admission,
certificate validity, provider currentness, scheduler time, activation deadlines,
fuel or cancellation. Without a clock fixture, guest readings use the system
clock.

For a stopped, disposable `test-` node, add `--fixtures path/to/clock.json` to
`dev prepare-test --consent-test-fixtures --admission signed-fixture`. The JSON
file contains `{"clock":{"monotonicNanos":"0","wallUnixMillis":"0"}}`.
The node must come from an explicitly selected development-test runtime
candidate. Ordinary runtime builds reject this configuration. The controller
checks the installed executable against the proposed configuration before
replacing the workspace's configuration. Existing configuration, consent,
fixture identity and signed-test scope remain checked on recovery. Each node
keeps one fixture selection; another selection requires another disposable
workspace. Scenario files must reference the same fixture bytes and digest.

The native candidate workflow's explicit `development_test_node` dispatch input
builds this artifact with `latentd/development-test-node`, which is disabled by
default. Its authenticated manifest marks it as a disposable test candidate.
Verification rejects release authority for that artifact, and installation
rejects system-wide, ordinary development and external-capsule destinations.
Use a local directory such as `.lsf-dev/test-clock/runtime`. This does not
authorize publication or supply an independently approved publisher policy.

An HTTP fixture uses the same `prepare-test` command with a file containing
`{"http":{"port":43127,"exchanges":[{"method":"GET","path":"/fixture","requestBody":"","status":200,"responseBody":"b2s="}]}}`.
Choose an available unprivileged loopback port explicitly. Each node workspace
keeps its own private provider credential and immutable fixture selection;
changing the selection requires another disposable workspace. The node uses
the production HTTP provider and local secret store. HTTP alone works with an
ordinary compatible runtime; fixed clocks still require the development-test
runtime. The capsule must declare a nonzero `outboundRequests` budget and the
scenario must grant `latent:http/client@0.2.0` explicitly.

The node supervisor binds the peer before node startup, checks its readiness,
and owns all its sockets. It accepts at most four simultaneous connections and
128 total connections, with a two-second request deadline and a 900-second
lifetime per node start. Header storage is bounded to 8 KiB/32 headers, each
request/reply body to 32 KiB, and the complete fixture to 192 KiB. A live listener
on the selected port causes startup failure. Node shutdown closes the owned
listener/connections; retained restart uses the same scoped credential. The
native host owns one sequential peer with the same request count and time
bounds. Its credential comes from system entropy independently of any guest
entropy fixture and uses zeroizing storage for its owned secret value.

Declare this dependency as `controlled-peer` with its configuration file and
digest, and require `buffered-http-fixture`. The common runner accepts it only
after the actual node reports the matching authenticated peer ready. Reports
record request counts before and after execution. Comparisons require identical
public fixture data and completed exchanges on both hosts; they do not equate a
controlled loopback peer with an external-service qualification.

An event fixture uses the same explicit setup command with a file such as
`{"events":{"port":43128,"exchanges":[{"topic":"dev.example","payload":"b2s=","mode":"ack"}]}}`.
Declare `controlled-peer`, bind its configuration digest and require
`immediate-event-fixture`. The capsule must declare outbound operations and
grant `latent:events/publisher@0.2.0`. The production NATS publisher connects
through TLS to an owned loopback protocol peer. This fixture does not establish
live JetStream broker or consumer-processing qualification.

The pinned bundle's fixture utility generates a private TLS key and certificate;
setup generates a separate private token. Both remain in the owned workspace,
are checked on retained restart and are removed by explicit owned purge.
No ambient OpenSSL executable, broker, network discovery or user credential is
needed. Public receipts exclude private key/token bytes and their value digests.

Select at most sixteen exact topic/payload exchanges, with modes `ack`,
`duplicate`, `drop-ack`, `wrong-stream`, `malformed-ack` or `no-responders`.
Payloads are canonical base64, at most 32 KiB each; the fixture is at most
192 KiB. Peer ownership is bounded to four simultaneous connections, 128 total
connections and publishes, 128 commands per connection, two seconds per partial
frame and 900 seconds per start. TLS and authentication precede publication.
The supervisor owns and closes every socket. The guest's production provider
returns `uncertain` after a lost or invalid acknowledgement and never resends it.
Before/after per-topic receive counts expose accidental duplicate sends.
Portable hosts reject required event fixtures before running selected cases.

A blob fixture selects `{"blob":{"namespace":"dev-blobs"}}` through the same
explicit `prepare-test` command. Declare its dependency as `real-provider`, bind
the configuration digest and require `immutable-blob-fixture`. This installs the
production Linux immutable-blob provider in the private test workspace, with a
separate provider service identity and a policy restricted to this namespace.
The capsule must explicitly budget outbound operations and blob read/write
bytes. Fixture configuration supplies no host path, ambient files or grants.

Use guest APIs to create and seal test data. Blobs persist across a retained
node restart. Writer/reader handles and component chunks retain their normal
activation ownership; abandoning a writer does not publish its bytes. The
provider bounds durable stages at 16 and reclaims a retired stage when admitting
another writer at capacity. Charged durable stages may remain after a clean
shutdown, while live handles and work must be zero. Explicit owned-workspace
purge removes that retained test data. Portable hosts reject required blob cases
before executing any selected scenario.

A secret fixture selects only public development references, for example
`{"secrets":{"references":[{"name":"dev-allowed"},{"name":"dev-expired","expired":true}]}}`.
The explicit test setup generates a separate private 64-byte value for each
reference and workspace. Values, file paths and environment sources cannot be
supplied in the fixture. Existing values are never silently rotated or replaced;
a changed selection or value fails closed. Declare `real-provider` with the
configuration digest and require `scoped-secret-fixture`. The production local
secret provider receives named, protected files and exact reference policies.
An `expired` entry uses a past system-clock deadline; it does not change any
clock. Public receipts carry references and outcomes, with no secret bytes or
secret-value digests. Shutdown observes released in-memory generations and
references; retained private files follow the owned-workspace purge lifecycle.

Explicit `purge` also removes the owned HTTP authorization file, event TLS key
and authorization material, and generated secret fixture files. Before removing
runtime or build state, it checks every fixture directory for private ownership,
recognized bounded files and safe paths. Unknown files, links, changed inputs or
an unrelated owner stop cleanup. Interrupted fixture preparation is covered by
the same checks. `down` retains these files for a later restart; purge returns
the names of removed fixture directories and preserves author sources and other
workspaces.
Required secret fixtures cannot execute on the portable host.

A metrics fixture selects `{"metrics":[{"name":"dev.calls","kind":"counter","unit":"1","labels":[{"key":"region","values":["east"]}],"histogramUpperBounds":[]}]}`.
Declare `real-provider`, bind the configuration digest and require `metrics`.
The stopped test node installs the production metric provider with its existing
shared telemetry exporter. Actual startup must report the matching provider;
declaring a fixture cannot count as initialization. Each scenario needs an
explicit grant, with a policy restricted to the selected metric names and the
actual per-call cost, including one Boolean output byte. The provider separately
bounds cumulative observations and record bytes per activation; a per-call
policy ceiling is not a cumulative activation limit.

`dev down` returns bounded actual metric exports after the exporter joins: name,
unit and exact floating-point value bits, with no source or guest labels. The
exported name starts with `latent.application.`. Queue bytes, accepted/captured
counts, truncation and sink-loss counters make missing data visible. Node/native
comparison requires the same descriptor bytes, typed results, exact exports and
confirmed exporter/queue cleanup. A truncated observation cannot pass this
comparison. Runtime catalog series remain bounded metadata until owner drop.

### Watch a signed aggregate without switching releases

Use [the aggregate operator handoff](installed-transaction-rpc.md#publish-and-bind-a-disposable-aggregate)
before testing on WSL2. `dev deploy --publish-only` provides the publication
ID an operator needs to bind scoped policies. `dev up --watch --build-only`
compiles edits without publishing, switching a route or running deployment
tests. These actions leave an uncertain command in the original workspace.
Run `dev recover` as its original application subject. Purge refuses a
pending transaction and removes the private application client only after
the runtime has retired. After settlement, [read the original command and
one linked effect](./installed-transaction-rpc.md#inspect-a-settled-command)
using `dev status --client-key` in the same workspace.

## Editor tasks and compiler locations

The [optional terminal devcontainer](../component-development/devcontainer.md)
uses the same packaged frontend and explicit SSH backend. Its generated files
require an authenticated Linux bundle and explicit consent; building and
starting remain separate terminal actions. See the guide for the pinned inputs,
private ownership locations, networking boundaries and exercised environment.

After separately acquiring the frontend, connecting a workspace and selecting its
guest tool inventory, run `dev editor --workspace NAME --project PATH --frontend
ABSOLUTE_FRONTEND_PATH`. Tasks use the installed workspace compiler selection;
an explicit `--tool-root ABSOLUTE_LINUX_TOOL_PATH` can override it. This explicitly
writes a new `.vscode/tasks.json`; it preserves an existing task configuration.
The generated init, trust, build, up, watch, test, status, recovery, logs and down
tasks use process arguments and the same frontend as terminal commands. They do
not run on folder opening, provision a VM, acquire a tool or select credentials.

VS Code's [Workspace Trust](https://code.visualstudio.com/docs/editing/workspaces/workspace-trust)
still applies. Separately review the project recipe before using the explicit
trust task; editor trust does not satisfy the controller's recorded recipe trust.
The test task asks for an already provisioned isolated `test-` workspace. Other
editors can run the identical commands in a terminal; VS Code is optional.

With `--editor-diagnostics`, bounded compiler records also appear on stderr for
the maintained problem matcher. Rust errors include the primary span label,
so a type mismatch can show the expected and actual types. The recipe drops
source excerpts and long explanations and puts errors before warnings. Up
to 32 locations and 128 KiB of compact Cargo records can reach the editor.
The source mapper retains line and column numbers, strips terminal control
sequences and maps only declared source files back to the host. Paths outside the
captured project are not made into editor links. Spaces, Unicode names, drive
letters and CRLF messages are covered by the controller tests. A real failing
subprocess test confirms that diagnostics do not replace the last accepted build.
Source bytes and generated bindings are checked again after successful compile.

Interrupt watch to request owned shutdown. After a closed terminal or lost
connection, run status and, for a pending mutation, recover the original operation
before continuing. Closing an editor is not proof that the Linux node stopped.
The [editor setup guide](editor-task-integration.md) covers offline language
services, task execution, live diagnostics and shutdown.
Watch uses build start/end markers to flush and clear its background problem
matcher while the task remains running. The separate clean-machine newcomer
walkthrough and final authenticated package qualification passed; their exact
identities are in the [final handoff](windows-qualification-handoff.md).

`dev up` stays in the foreground until interruption or an explicit `dev down`
from another terminal. Its private WSL session remains open while the node is
running, so ordinary distro idle shutdown does not silently discard the node.
The session ends when the controller exits; it does not change `.wslconfig` or
create a Windows service. Status, invocation and down commands remain available
while the foreground controller waits. Use another terminal for those commands.

## Contributor verification

```powershell
python -m unittest tools.tests.test_dev_workflow tools.tests.test_dev_contracts tools.tests.test_dev_build_cache tools.tests.test_dev_watch tools.tests.test_dev_tools tools.tests.test_dev_tool_install tools.tests.test_dev_node_policies tools.tests.test_dev_http_fixture tools.tests.test_dev_blob_fixture tools.tests.test_dev_secret_fixture tools.tests.test_dev_metric_fixture tools.tests.test_dev_local_service_fixture tools.tests.test_dev_event_fixture tools.tests.test_dev_fixture_cleanup tools.tests.test_build_process
python tools/latent_dev.py dev doctor
python -m pip install --require-hashes -r tools/dev-frontend-windows.lock
python tools/build_dev_frontend.py --output target/dev-candidate
```

Use Python 3.13.17 for the reproducible Windows packaging environment. The
`--output` directory must be new. `build.json` records source dirtiness, actual
frontend/helper/lock digests and the precise smoke-test boundary. It never
asserts authenticated publication or managed-node qualification.
