# Installed transaction RPCs

A standalone node with state enabled composes configured targets with the existing
`NativeTransactionAdmission`, activation manager, Wasmtime backend, cleanup
owner and protected store. `InvokeCommand` and `Query` use the normal activation
lifecycle. `LookupCommand` and `LookupCommit` read original durable records on
the reserved recovery lane without starting an activation or guest.

The node rejects a mismatched transaction profile before admitting work. A typed
**incompatible-contract** refusal calls for a client and node with matching
host ABI and preparation profile identities.

Use the version-2 `state` member described by
[the configuration schema](../../schemas/node-state.schema.json). `phase4`
accounting, enforced supply-chain, audit and capability-policy owners are
required together. Each operation must select an admitted component and exact
publication, contract/function, deployment, companion digest, state binding,
namespace incarnation and result-read policy. The companion's formats are
`lsf-wit-values-v1`. This slice accepts one explicit state grant/policy per
selected deployment and preserves its operation narrowing. Additional grant
constraints refuse until their adapter is implemented.

## Check the Linux workspace filesystem

The installed helper places each node under `.lsf-dev` in its Linux account's
home directory. The store and checkpoint directories require local ext4
storage. Check this before creating the workspace. Moving the source project
or changing the frontend's `--state-root` leaves the node in the same place.

On direct Linux run the following as the account that will run the helper.
For SSH and devcontainer setups use the remote Linux account. With managed
WSL2 the helper uses the distribution's Linux home, even when your project
is on a Windows drive.

```bash
helper_home=$(getent passwd "$(id -u)" | cut -d: -f6)
if [ -n "$helper_home" ] && [ -d "$helper_home/.lsf-dev" ]; then
    helper_home="$helper_home/.lsf-dev"
fi
test -n "$helper_home" && findmnt --noheadings --output TARGET,FSTYPE --target "$helper_home"
```

Look for `ext4` and confirm with the operator that the device is local.
If you see `overlay`, `tmpfs` or a network mount, ask for a private home on
a local ext4 volume before setup. A container's writable layer can report
`overlay` even when the host uses ext4.

## Prepare managed directories

After installing the state configuration with `createIfMissing` set to `true`,
prepare the managed state and checkpoint directories in the stopped developer
workspace.

```bash
latent-dev dev prepare-state-roots --workspace "$Workspace"
```

This command uses the selected workspace's installed native runtime and its
protected configuration. It checks the current release and managed roots before
creating directories. Configure the signed operation and current namespace
permissions separately.

If the command reports `service-identity-preflight-failed-installation-unactivated`,
leave the node stopped. This is a general preflight refusal. Check the
filesystem above, root ownership and the installed node configuration.
Directories may already exist after a failed preflight. Preserve them and
the original workspace identity while investigating.

The maintained guest builders include the exact captured `state-schema.json`
and `transaction-profile.json` in the signed package. When a package carries a
schema asset, standalone selection verifies that the retained asset matches
the companion's `stateSchema` digest. A signed schema describes the
application's format. Migration still needs its own approved decoder,
authorization and checkpoint.

The state provider binding must describe the actual protected engine profile,
configuration digest and configured epoch. `ProtectedStoreConfig::inspection_profile`
computes that descriptive identity from the selected engine limits; the
namespace inspection response reports the same identity. It grants no access.
Every request still needs the actual current publication and policy decision.
The selected redb 5.0.1 engine has a different configuration digest from 4.3.0.
Existing signed provider bindings for the older digest must be reissued through
the normal authorization process before they can authorize the new engine.

Configured recovery storage must admit the signed metadata capture: 32 MiB per
job and at least 32 MiB retained capacity cover its current bounded envelope.
The default native profile provides eight recovery slots and 96 MiB. Larger
operation sets must explicitly provide enough room for startup, resident
metadata and a full serving recovery request. Eight targets share each resident
reservation; configuration derivation refuses insufficient capacity.

An absent namespace exposes authenticated namespace management for its signed
binding. Create it through the existing `MutateNamespace` RPC, stop the node
cleanly and restart with the same installed configuration. Restart captures the
real namespace lifecycle and deployment owners before transaction readiness.
Changing an installed deployment invalidates its execution selection; a new
startup captures the changed source. Configuration does not create namespaces
or install a replacement executor.

Original-result lookup derives the default caller scope from the authenticated
principal. A user requires current `read-result` permission; namespace and
dispatcher administration require their existing operator permissions. Lookup
preserves the original fingerprint, publication/schema, attempt, result and
receipt. Explicit historical attempts read their real linked rows. Lookup
reports in-progress for a pending attempt with its exact registered node owner.
A pending attempt without that owner reports recovery-required. Neither status
supplies abort proof. Policy
revocation, original deadlines and retention cutoffs remain enforced through
the final response frame. Receipt-only lookup follows identity retention after
payload expiry.

`GetEffect` requires current `inspect-effect` permission for the original caller
scope and installed authorization publication. It uses the same protected
recovery lane and retained namespace, policy and response owners. The getter
validates the original command/attempt/commit/effect association and complete
durable effect closure. It returns bounded metadata without a payload or any
dispatch permission. Response or delivery-horizon expiry cannot change the
persisted effect disposition, and an uncertain attempt supplies no inferred
provider acknowledgement. Final response frames retain the original read
authority and command identity cutoff.

For qualified HTTP, `http-operation-not-sent` means the adapter confirmed that
the recorded attempt stopped before sending its POST. `http-operation-rejected`
means the qualified recipient returned a validated rejection. Both retain the
`EFFECT_DISPOSITION_KNOWN_FAILURE` disposition. These codes describe that attempt and grant no
new execution authority. Other known failures keep the generic
`provider-failure` code.

State-only commands and fresh queries use this installation boundary. The
[deferred HTTP installation](deferred-http-installation.md) and
[transaction HTTP routes](transaction-http-v1.md) compose the same runtime with
shared ingress and separately authorized dispatch. The
[stateful reference application](../../examples/stateful-reference/README.md)
derives declarations from its exact signed companion. Each namespace
and effect still needs a current grant. For an installed example see
[run the stateful order draft](../operations/run-stateful-order-draft.md).

## Submit a command and read a fresh view

Set `InvokeConfig` to the [private CLI configuration](../reference/operator-cli.md#credentials-and-limits)
for the application principal authorized to run the operation and read its
result. The namespace operator's credentials stay with the operator. Select
the installed namespace, exact service, contract, function and any configured
route. Supply canonical WIT JSON values in the input file and the approved
`phase4` ceilings in a budget JSON file. The read budget must leave
`stateWriteBytes` and `effectCount` at zero.
Fresh queries prepay a 16 MiB native work allowance for the bounded read
view, authorization and codecs. Commands prepay the larger work allowance that
also covers state and intent staging. Both retain their original request,
response and activation owners through physical retirement.

```bash
latent --config "$InvokeConfig" --phase4 --output json transaction invoke \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --service "$Service" --contract "$Contract" --function "$CommandOperation" \
  --route "$CommandRoute" --client-key "$OriginalClientKey" \
  --input command-input.json --budget command-budget.json

latent --config "$InvokeConfig" --phase4 --output json transaction query \
  --namespace "$Namespace" --incarnation "$Incarnation" \
  --service "$Service" --contract "$Contract" --function "$QueryOperation" \
  --route "$QueryRoute" --input query-input.json --budget query-budget.json \
  --minimum-view-version "$CommittedView"
```

Omit the route flag when the selected operation has no explicit route. Set
`$CommittedView` to `data.command.commit.committedVersion.data` from the
command response.
Omit the minimum view for a fresh read with no prior version expectation.
Preserve the original entity and requested shared scope on the command and any
subsequent command lookup.

A stale-edit command can supply `--expected-versions` with a JSON array of original state-key
expectations. Each row uses a padded base64 key and either a padded base64
version or `"absent": true`. The query's minimum view and a key's expected version serve
different purposes. If the command response is lost, keep the original input
and expectation files and look up the result using the original key.

`--retry-attempt` supplies a previously observed durable abort fence for an explicitly
chosen retry. The file contains `requestId` and `expectedAbort`, with `commandId`, `attemptId`,
`transactionId` and the exact padded base64 `ownerFence`. Keep the same original command ID,
input and expectations and use a new request ID for the expressly approved
retry. An ambiguous timeout or an unconfirmed cancellation supplies no fence.

## Private aggregate stream

Use this optional fixture on a new `test-` workspace with the matching
beta frontend, helper, transaction compiler and signed development
test node. It supports the six maintained transactional aggregates on
the local experimental profile. The operator must control the disposable
node. For the full command sequence, follow
[Create a stateful capsule](../learn/create-a-stateful-capsule.mdx#prepare-a-private-event-stream).

The toolkit download option `--aggregate-peer` stages the
[NATS 2.14.6 Linux archive](https://github.com/nats-io/nats-server/releases/download/v2.14.6/nats-server-v2.14.6-linux-amd64.tar.gz).
Its size is 6,874,606 bytes and its SHA-256 is
`61c3d55f69f61ec616b75782250936445f2819e9e5f2ae6159b10a31abd2200c`.
Download and setup alone do not extract or run the server. With explicit
operator consent the Linux helper checks the transfer and the selected
binary again. It runs the peer on loopback with TLS, separate operator and
publisher credentials and a private file store. No broker port is forwarded
to the frontend. The application receives only the public stream profile.

### What the operator reviews

Use `dev prepare-aggregate --workspace test-stateful --consent-test-fixtures`
with one `--step` at a time. Stop if the signed publication, configuration,
caller or plan has changed. Only use the installation's own operator login.

| Step | Node | Expected observation |
| --- | --- | --- |
| `configure` | Fresh, stopped | A new `--output` file for the selected guest and the stream observed at creation. Use `--peer-archive` from the staged inputs. |
| `profile` | Configured | The same profile at a new output path. Never overwrite a reviewed project. |
| `review` | Stopped after publication | Three selectors for the signed component, with delivery bound to the observed stream. |
| `plan` | Running with operations disabled | The proposed namespace, grants and review digest. No policy changes. |
| `grant` | Same running node | Exact live plan matching `--review-sha256`. Each confirmed policy has its own receipt. A changed generation stops setup. |
| `activate` | Stopped after deployment | The exact deployed publication and reviewed selectors. |
| `create` | Running with management access | A committed, audited creation for `examples` and `transactional-aggregate`, incarnation one. Restart before invoking. |
| `observe` | Running after creation | Application lookup of `--client-key` and `--effect-id`, then a bounded check of the original stream. |

From review onward, include `--publication` with the full signed ID.
Review the three provider bindings and three policies. The application
caller `aggregate-user` may access the example state, stage an event and
inspect its effect. The operator may create and inspect the namespace.
Only the dispatch service may publish `updated`. Add one binding and one
policy per mandatory runtime import in the
[guest table](#publish-and-bind-a-disposable-aggregate). The namespace
has room for 64 state keys, 64 results and 96 effects. Check the byte
quotas and schema in the plan as well.

### Delivery and recovery

The private stream `DURABLE` accepts the single subject
`lsf.deferred.allowed`. It holds at most 64 messages or 1 MiB and has a
30-second duplicate window. The fixture checks one first update with a
message ID derived from its effect ID. A broker acknowledgement proves
acceptance there. It cannot prove downstream consumption.

Use `--with-aggregate-peer` only with the explicit update test on this
fresh workspace. It checks the original stream incarnation before allowing
the command and waits for the dispatcher separately. A commit can outlast
the observation window. For a lost response check `dev status`, then
`dev recover` when an operation is pending. Recovery looks up the
original ID. For policy installation review the same plan again after
recovery. Previously confirmed grants must still match. For namespace
creation require its original audited receipt before restarting. For a
settled update, [read the outcome](#inspect-a-settled-command) first.
Use `observe` to allow a pending delivery and check the matching stream
message. Do not retry the update to obtain an acknowledgement.

After confirming the outcome, stop the node and explicitly purge the
disposable workspace. This removes its private broker files and node
credentials. The project, downloaded archives and exported profile stay
with the developer. A new workspace creates a different stream identity.
Rebuild with that profile instead of copying the previous grants.

## Publish and bind a disposable aggregate

Start with the [reviewed aggregate profile](../component-development/transactional-authoring.md#bind-the-aggregate-to-a-reviewed-event-destination).
The following sequence uses the local experimental profile on a disposable
Linux node. Use the same toolkit commands through direct Linux, SSH, the
devcontainer or the tool-owned Windows WSL2 backend. The portable runner
cannot exercise this node profile.

The guest's mandatory imports determine the additional runtime bindings.
Review the selected component before publishing it. The
[operator example](https://github.com/KirilsTurkins/latent-service-fabric/blob/development/tools/dev_packaged_transaction_operator.py)
uses the following settings for the maintained aggregate.

| Guest | Runtime bindings alongside state and staging | Standard cell memory limit |
| --- | --- | ---: |
| C, Rust | None | 64 MiB |
| TypeScript | None | 128 MiB |
| .NET | Monotonic clock | 128 MiB |
| Java | Monotonic and wall clocks | 64 MiB |
| Go | Both clocks and one unsigned random value per request | 64 MiB |

Select the Java guest engine for Java. Each clock or random operation has its
own installed provider identity, epoch, configuration digest, operation and
policy. Match the user, service and exact publication. A compiler selection alone
grants no provider access.

1. With the node stopped, the operator installs the state configuration
   with `formatVersion: 2`, the `phase4` budget, protected checkpoint and
   store locations and the reviewed event provider. Start with an empty
   operation list. Keep the installation operator credential for management.
   Create a separate `invoke` credential for the `examples` tenant. Store its
   local client configuration as `transaction-caller.json` in the protected
   Linux test workspace, outside the project. This is the installation's
   single-profile client document with only the token replaced. Keep it
   owner-readable only and use the same subject for recovery after rotation.
   Run `latent-dev dev doctor --workspace test-stateful --transaction`
   against the accepted build. Look for `prepare-signer` before signing a
   fresh project. The [local stage table](../component-development/transactional-authoring.md#bind-the-aggregate-to-a-reviewed-event-destination)
   describes what the helper can check offline.
2. Run `latent-dev dev prepare-test --workspace test-stateful --admission signed-fixture --consent-test-fixtures --tool-root "$Tools"`
   using the directory returned by `install-tools`. Then run
   `latent-dev dev prepare-state-roots --workspace test-stateful`. The signer
   is local, time-limited and scoped to this test. It grants no capabilities.
3. Start `latent-dev dev up --workspace test-stateful` in one terminal.
   From another terminal run
   `latent-dev dev deploy --workspace test-stateful --publish-only`.
   Keep the returned publication and operation IDs. This stops before a
   deployment switch. On uncertainty, use `dev recover` before proceeding.
4. Stop the node with `dev down`. Inspect the event profile and the
   transaction hosts against the selected publication. Bind the real
   configuration digests and epochs for state, staging and dispatch.
   Grant the application caller only the reviewed state operations and
   staging. Grant delivery of `updated` to the inspected dispatch service.
   Use the original caller scope for reading results and a separate
   operator scope for namespace creation. The
   [disposable operator example](https://github.com/KirilsTurkins/latent-service-fabric/blob/development/tools/dev_packaged_transaction_operator.py)
   constructs these documents from the installed hosts.
5. Start with operations still disabled, apply the reviewed bindings and
   policies, then run `latent-dev dev deploy --workspace test-stateful`.
   An unchanged signed input reuses the original publication. Stop again,
   activate the reviewed update, query and scan selectors, restart and
   create the namespace with the exact signed schema, incarnation and
   finite quota.
6. After the audited create succeeds, run `latent-dev dev down --workspace test-stateful`
   and wait for a clean stop with the data retained. Start the same workspace
   again. Only this startup can bind the handlers to the newly created
   namespace. Run the read-only query, then the rejection before the first
   update.

Use `latent-dev dev up --workspace test-stateful --watch --build-only --project "$Project"`
to keep the last deployment live while compiling changes. A successful edit
emits `built` with `publicationAttempted` set to false. A compiler failure
leaves the selected deployment unchanged. Review, sign and admit a changed
component separately. Never replace the original signing receipt or journal
to make an edit current.

## Check the packaged workflow

[Check the candidate inventory](packaged-developer-qualification.md#check-qualification-inputs-before-scheduling-hosts)
to review required bundles and download sizes for each platform.
After a maintainer approves both candidate policies and the disposable hosts,
run the [packaged qualification workflow](../../.github/workflows/developer-packaged-qualification.yml)
for the selected developer tools and development-test node builds. They must
share the same commit. Choose `all` for both platforms, `linux` for the
Linux jobs or `windows-recovery` for the Windows transaction checks and
the two unresolved Rust workspaces. The `windows` selection runs only the
ordinary six-language WSL and native portable checks.

Each direct Linux job uses an isolated, disconnected container with one
transaction compiler. It verifies the frontend, runtime and compiler, creates
a project outside the checkout, signs and admits its component, and exercises
a fresh query, a durable rejection and a committed JetStream intent. The
runner discards the reply before recording it locally, restarts the node,
recovers the original command and checks the value and broker acknowledgement
before purging the workspace. A read-only lookup of each original key must
return the original rejection or commit. Pairing the rejected key with the
committed effect must fail with `transaction-status-effect-not-in-original-commit`.
Each compiler then builds the [zero-increment edit](../learn/create-a-stateful-capsule.mdx#6-edit-restart-and-clean-up).
The next save omits the zero. Check for a build failure with a known
outcome. Restoring it must reproduce the edited component without a new
publication. Restart with the edit cached and verify the original deployed
result and single event again. Purge must keep the corrected source.

The C control repeats the same checks over SSH, in the terminal devcontainer
and on Windows with WSL2. Its direct Linux job separately checks all six
external SDK selections.
Keep the six guest results distinct from client execution and from the portable
runner. After stopping the WSL node, export its three public build files
and use the native frontend on the same project. Expect
`portable-transaction-profile-not-qualified` without creating a portable
backend or test report.

## Test a deployed command from the developer toolkit

Select a `test-` workspace with the exact installed transaction operation. In the
project's scenario file, add `transactional-state` and `transactional-command`
to the case's `requires` list and include its scope in `transactionCommand`.
The following scope selects the `alice` entity, supplies the original absence
precondition for `aggregate/count`, and expects one durable effect ID.

```json
{
  "namespace": "transactional-aggregate",
  "incarnation": "1",
  "route": "transaction-rust-aggregate",
  "entity": "alice",
  "expectedVersions": [{"key": "KEY_BASE64", "absent": true}],
  "expectedEffectCount": 1
}
```

Replace `KEY_BASE64` with the output of `printf %s aggregate/count | base64`.
Use the case's actual installed namespace, route, entity and operation. The
optional `expectedEffectCount` checks the durable commit receipt. Provider
acknowledgement can be checked separately. Run the named case explicitly.

```bash
latent-dev dev test --workspace test-stateful --environment node \
  --allow-transaction-commands --select commit-change
```

The six packaged `transactional-aggregate` templates include the optional
`transactional-aggregate-update` case for a fresh namespace with the exact
signed JetStream staging and dispatch configuration. Run the optional
`transactional-aggregate-reject` case against a fresh namespace before the
update case. It expects a durable business rejection with no committed
business state or effects, so the update still uses its original absence
precondition. After the update commits, run
`transactional-aggregate-0` to query the retained aggregate.

To exercise a stale edit, keep the exact version from the original read in
`expectedVersions` after another command changes that value. A command case with
expected category `platform-failure` and code `state-conflict` requires a durable
abort for the original attempt, with no business commit or new effects.

The toolkit records a fresh client key, original target and request digests
before submission. If a response is lost, the operation stays in the workspace
journal. Run `latent-dev dev recover --workspace test-stateful` to look up that
original client key. Recovery issues a read against the retained command and
keeps the operation pending when its disposition is still unknown.

### Inspect a settled command

Use the original `transactionCommand.clientKey` from the scenario result,
or the operation ID used by `dev recover`. If the terminal output was lost,
`latent-dev dev status --workspace test-stateful` lists the saved keys under
`result.workflow.recentTransactionKeys`. They follow settlement order and
share the workspace's 32-entry history with other operations. They identify
requests, not grants. Match the key to your request before using the result.

With the retained node running, read the selected attempt as its original
application subject. Use an effect ID from that commit for the second
command. A rejected edit has no receipt or linked effects.

```bash
latent-dev dev status --workspace test-stateful --client-key "$ClientKey"
latent-dev dev status --workspace test-stateful --client-key "$ClientKey" \
  --effect-id "$EffectId"
```

Check `result.transactionCommand.disposition`, `attemptId`, `receiptId`,
`payloadAvailable` and `effectIds`. The second call reads the same command,
verifies membership, then asks the node for that one effect. Check
`result.effect.disposition` and `dispatchAttempt` independently. These two
observations can occur at different times. A provider acknowledgement
does not establish that the final recipient acted on the message.

Compare the command, attempt and receipt IDs when checking the same
decision again. `remainingRecoveryMillis` is measured on lookup. It can
be absent on the initial response and decrease between reads. Looking
up the original decision does not extend its payload or identity expiry.
Keep the original key even if the remaining time reaches zero.

Status uses the saved namespace incarnation, publication, entity, caller
and attempt. The node rechecks the caller's current permissions. Neither
lookup submits a mutation, clears a pending operation or returns payloads,
provider receipt contents or credentials. If the operation is still pending,
use `dev recover` first. If you have an older helper or the local selector
has aged out, use the [authenticated node CLI](../operations/transaction-recovery.md)
with the original identity. Local history rotation says nothing about the
node's retention window.

### Exercise a packaged order draft

Create a [named draft](../component-development/transactional-authoring.md#create-a-named-order-draft)
with its reviewed event and HTTP profiles. Follow the [publication sequence](#publish-and-bind-a-disposable-aggregate)
in a fresh test workspace. Install **both** delivery providers before
publication. Derive the operation selectors for `edit` and `query` from the
signed draft companion. Use the [reference installation](../operations/run-stateful-order-draft.md)
for the draft schema, state quota, ingress and each dispatch service's
independent policy. The aggregate's event-only operator example cannot install
these bindings. The application receives state, staging and its declared
runtime facilities. Only the dispatcher can contact either recipient.

On the first incarnation of an empty namespace, run the rejection first.
It leaves the two business keys absent and stages no committed effects.
The first successful edit writes nine units at revision one and commits two
intents. The query reads the retained draft without submitting a command.

```bash
latent-dev dev test --workspace test-stateful --environment node \
  --allow-transaction-commands --select order-draft-reject
latent-dev dev test --workspace test-stateful --environment node \
  --allow-transaction-commands --select order-draft-edit
latent-dev dev test --workspace test-stateful --environment node --select order-draft-0
```

Check delivery separately using the two retained effect identities. After an
ambiguous response, use `latent-dev dev recover --workspace test-stateful`
before initiating any new edit. The scenarios keep the initial absent-key
preconditions. A second edit against the same namespace requires a new
revision and the actual versions from a fresh read.

For the operational lookup sequence, use [transaction recovery](../operations/transaction-recovery.md).
The [installed native recovery helper](../testing/installed-transaction-recovery.md)
now composes authenticated snapshot, restore, migration and effect-close actions
through the current protected owners. These actions require exact source and
destination identity, current authority and positive physical retirement; they
are separate from the read/control lookup sequence. A successful native recovery drill covers its selected runtime and
state format. The packaged workflow also verifies source and installer identity,
retained restart, acknowledgements and application cleanup.

`latentd transaction-recovery --diagnose-startup` runs ordinary startup and shutdown
and may advance the durable node epoch. Its result is a startup observation,
not restore approval or a successful recovery programme.
