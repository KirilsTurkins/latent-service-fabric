# Transactional aggregate guest

For a compact project start with [a broker-free counter](../how-to/application-state.md).
The aggregate described here adds an operator-approved destination for
durable events.

For a complete walkthrough using the downloaded toolkit, start with
[Create a stateful capsule](../learn/create-a-stateful-capsule.mdx).

The `transactional-aggregate` template extends each maintained guest authoring recipe with the same transaction, fresh query and deferred intent contract. Its source is an independent application project. The captured `transaction-profile.json`, WIT dependencies, `state-schema.json` and `transaction-binding.json` are build inputs; installing a template grants no namespace or provider authority.

The explicit profile is `lsf-host-abi-phase4-v1`, using `latent:state/key-value@0.2.0` and `latent:intents/staging@0.1.0`. Existing stateless templates retain their stateless profile. A node must support and authorize the selected transaction profile and each operation before executing this example. The checked companion links its capsule, deployment and binding exactly; it cannot request an early guest commit.

Create a project using the selected language's source authoring command:

```bash
python tools/rust_capsule.py new ../aggregate-rust --template transactional-aggregate
python tools/c_capsule.py new ../aggregate-c --template transactional-aggregate
python tools/typescript_capsule.py new ../aggregate-typescript --template transactional-aggregate
python tools/go_capsule.py new ../aggregate-go --template transactional-aggregate
python tools/java_capsule.py new ../aggregate-java --template transactional-aggregate
python tools/dotnet_capsule.py new ../aggregate-dotnet --template transactional-aggregate
```

Build the resulting project with that language's existing `build` command and pinned toolchain. The [Rust](rust-authoring.md), [C](c-authoring.md), [TypeScript](typescript-authoring.md), [Go](go-authoring.md), [Java](java-authoring.md) and [.NET](dotnet-authoring.md) authoring guides describe the compiler installation and captured-source packaging flow. Package and admit the component through the authorized node workflow. Compilation, a package digest and signature each describe their own boundary; executed transaction evidence requires the actual Linux node.

For every language, pass `--event-profile "$EventProfile"` to the `new`
command to capture the exact `js-window-v1:` profile observed from the intended
JetStream provider. The project includes the event requirements tied to the
exact bytes of its transaction companion. The selected node must match the
profile and independently authorize staging and dispatch.

For isolated development qualification, the `capsule_authoring` example offers `demo-sign-transaction <fresh-absolute-output> <completed-build>` for the six maintained build types. It validates the observed build, exact package inputs and linked transaction companion under the fixed transaction profile before producing short-lived demo trust. This does not install authority or provide production signing.

`update` reads the unsigned aggregate, checks overflow, stages its new value and an `approved-event` intent, and returns the new count with its original observations. `view-version` is the original namespace view (NV2); optional `key-version` is the original key version (SV2) returned by that same read, absent when the key was absent. These fields describe the pre-write snapshot, never a committed token. The host commits the writes, intent and original result together after successful validated guest completion. With `reject` set, the same guest returns the declared `rejected` business error after staging; the host preserves that terminal rejection while discarding the business writes and intent. Host failures remain platform failures.

`query` acquires a fresh read-only view. `scan` opens a bounded page and pulls entries while retaining its original view; it returns the page view identity and optional continuation cursor. No query has a command key or a mutation API. Caller command identity, stale-edit preconditions and minimum read-after-commit version belong to ingress admission, and helpers never refresh them or repeat a guest invocation.

An Aggregate query returns `view-version` from that retained view and optional
`key-version` from its single `get(aggregate/count)` observation. Keep both tokens
opaque and distinct. Use the returned original key version for HTTP `If-Match`
and its absence for the explicit absent-key precondition; the namespace view is
not a key precondition. A successful update does not make its original key token
current. Obtain a new authorized query before choosing a new edit, and preserve
the original command and preconditions when recovering an existing operation.

The shared representation uses namespace `transactional-aggregate`, key bytes `aggregate/count`, an eight-byte little-endian unsigned count, media type `application/vnd.lsf.aggregate-v1`, and empty metadata. An absent value means zero; malformed stored bytes are a declared `malformed-state` result. Opaque versions remain byte arrays, and optional values retain presence in every language.

The captured transaction template requests finite ceilings of 4 MiB of state reads, 2 MiB of state writes and 32 staged intents. The host also enforces individual key/value/page/intent limits and its shared staging ledger. These application budgets grant no access; namespace, command/query, result and intent binding authority still require explicit admission. Immediate outbound HTTP remains at a zero budget.

<!-- lsf-example: guest/transactional-aggregate capsule -->

Each facade retains the generated WIT types and the activation's host-issued owners. A command/query owner cannot close while an accepted call or child page remains live. Pages close before their original view. C callback frames retain argument buffers until physical retirement; Rust borrows enforce the same exclusion at compilation; the other facades enforce it through shared owner cells. Disposal releases access without asserting a durable abort or replacing accepted work.

The runtime's narrow clock, entropy, logging and GC imports remain separately authorized. Application HTTP calls and synchronous child calls are immediate effects and require explicit rejection inside strict commands. Exercise them through separately authored negative components, without adding those imports to the transaction profile.

Before applying the deployment, compare its grants with the interfaces in the
built package's `surface.json`. For example, the Go aggregate needs
`latent:clock/monotonic@0.1.0`, `latent:clock/wall@0.1.0` and
`latent:random/random@0.1.0` in addition to state and intent staging. Install
the matching node providers and bind them to this service. Use
`latentd inspect-transaction-hosts --config "$NodeConfig"` to obtain each
configured provider's profile, configuration digest and epoch before applying
the provider-binding and policy. Grant only `now-nanos`, `now-unix-millis` and
`u64-value` respectively for the caller and signed publication. Keep those
runtime grants separate from the event staging and dispatcher grants.

Fix missing runtime bindings on the staged deployment before sending a business
command. If a command was already sent, preserve its original identity and
recover its outcome before choosing another attempt. See
[Recover a transaction and inspect deferred work](../operations/transaction-recovery.md).

The controlled `forbidden-http` variant adds an actual buffered HTTP import and call to `update`. It uses the same maintained creator, captured SDK, business API and transaction companion. Create it with `python tools/transaction_guest_variants.py --language rust --variant forbidden-http --project ../aggregate-forbidden-http`, substituting `c`, `typescript`, `go`, `java` or `dotnet` as needed. The guest stages its aggregate value and intent before the call. Its declared `rejected` result requires the exact typed HTTP `permission-denied` error; success or another error traps. The original input can keep `reject=false`, and its outbound HTTP budget remains zero.

The frozen transaction ABI remains unchanged. Its native transaction validator separately recognizes the existing buffered HTTP signature for preparation while requiring a zero outbound-request budget; the compatibility inspection records that descriptive exception without granting the capability. The Rust variant can capture an event profile with `--rust-event-profile`. Execution qualification must still verify the typed denial and lack of provider contact, durable rejection, no committed aggregate or outbox row, a fresh zero query and physical retirement. The loopback URL is a controlled fixture input; source capture or compilation does not establish those outcomes.

The six maintained compiler jobs also run `tools/compile_transaction_guests.py` for both authored variants. With the required pinned tools installed, run `python tools/compile_transaction_guests.py --language rust --output ../transaction-compiler-results`; TypeScript and .NET require their existing `--tools` prefix, and Java requires its pinned `--wasi-sdk` directory. Each result retains the captured source archive, SDK lock, recipe digest, generated binding checks, component identity, actual imports and bounded failure logs. These receipts identify compilation separately from signed node execution and admission rejection; the latter fields remain false until those boundaries are exercised.

### Select the transaction compiler bundle

The Developer tools workflow captures the compiler once for each language.
Use the [signed developer download](../how-to/verify-candidate.md#download-a-release-with-a-signed-toolkit)
with `--profile transaction` for both `transactional-aggregate` and
`order-draft`. The downloader places the verified compiler under
`<language>-transaction` in the input directory. A Development candidate
run calls this archive `developer-<language>-transaction-tools-candidate-<commit>`.
Use `rust`, `c`, `go`, `typescript`, `java` or `dotnet` for the language.

With a fresh `test-` workspace, the [workspace setup](../start/development-workspace.md)
accepts `-Transaction` on Windows or `transaction` as the fifth argument on Linux.
Use the returned `TransactionTemplate` and `OrderDraftTemplate` identities.
For a named draft, proceed to [its two delivery profiles](#create-a-named-order-draft)
before creating the project. The aggregate's private event stream alone
cannot supply the draft's HTTPS destination.

For manual setup, point both `dev acquire` and the tool input's
`bundleDirectory` at that same candidate. Set `hostAbi` in the tool input
to `lsf-host-abi-phase4-v1` before `dev install-tools`. Omitting the field
selects the stateless profile. Verify the returned ABI, source and language,
then read the identity for `transactional-aggregate` from the verified cache.

```powershell
$Index = Get-Content -LiteralPath (Join-Path $State "bundles/$Bundle/templates.json") -Raw | ConvertFrom-Json
$Identity = $Index.templates.'transactional-aggregate'.identity
dev init "$Project" --bundle $Bundle --template "$Language/transactional-aggregate" `
    --template-sha256 $Identity
dev trust --workspace $Workspace --project "$Project"
dev build --workspace $Workspace --project "$Project"
```

The installer checks the requested ABI before transfer and again against the
authenticated Linux archive. The project records its template revision,
compiler inventory and binding lock. The package includes the exact
`transaction-binding.json` bytes. Configure the node's state and provider
authority separately before running the [node scenarios](../development/installed-transaction-rpc.md).
The portable host refuses this profile.

### Bind the aggregate to a reviewed event destination

For a deployable aggregate, obtain the operator's public profile before
running `dev init`. The operator can calculate the profile on an unprivileged
Linux host with the selected native package before a signed node exists.
Read the exact `configuration` and the selected topic's `qualification`
from the reviewed JetStream provider inputs. Include the stream creation time
observed at the broker. Keep all tokens, client files and signing keys out
of the application tree.

```bash
latentd compute-event-profile < event-input.json
```

The input is one JSON object of at most 128 KiB with `formatVersion` set to
`1`, `tenant` set to `examples`, `topic` set to `updated`, and the two
objects `configuration` and `qualification`. The result identifies those
bytes after typed decoding. It neither contacts a broker nor authorizes a
publication. The operator must compare the result with
`latentd inspect-configured-event-effects --config "$StoppedConfig"`
on the installed, stopped node before activating those operations. A changed
stream incarnation, topic mapping, endpoint or trust root requires a fresh
selection and build.

Create `aggregate-profile.json` outside the project. Replace the example
fingerprint with the returned `idempotencyProfile` and use the exact names
of the policies the operator will install for the publication.

```json
{
  "schemaVersion": "latent.dev.transaction-profile.v1",
  "idempotencyProfile": "js-window-v1:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "policies": {
    "state": "aggregate-state",
    "staging": "aggregate-stage"
  }
}
```

C, Rust and TypeScript use these two references. Add `clockMonotonic`
for .NET, both `clockMonotonic` and `clockWall` for Java, and both clocks plus
`random` for Go. Every value is a distinct policy name. Provider delivery
uses a separate service policy and never appears in this file.

```powershell
dev init "$Project" --bundle $Bundle --template "$Language/transactional-aggregate" `
    --template-sha256 $Identity --transaction-profile ./aggregate-profile.json
dev trust --workspace $Workspace --project "$Project"
dev build --workspace $Workspace --project "$Project"
```

Run `dev doctor --workspace $Workspace --transaction` on a disposable
workspace after the build. The same check works for a named order draft.
Compare the selected template, component, companion and state schema digests
with the application you reviewed. Check the required imports and dispatch
providers against the installation. Keep policy names and credentials in
their protected files.

| Local stage | Next action |
| --- | --- |
| `configure-node` | With the node stopped, install state format 2, the `phase4` budget, providers and a separate invoke credential with its client file. Leave operations empty. |
| `prepare-signer` | Sign this accepted build with `dev prepare-test` and prepare the protected state roots. |
| `operations-disabled` | Follow the publication and binding steps. Keep the original operation ID if the response is lost. |
| `recorded-scope-matched` | Check live authority. If the operator just created a namespace, stop and restart this node to capture its incarnation. Run the read-only query before sending a command. |

This inspection reads the last accepted snapshot. Rebuild after edits.
It checks the installed ABI and packager, signer when present, local caller
and the recorded deployment selectors. It sends no request to a node or
broker and cannot confirm live grants, available storage, or delivery.
Use the normal `dev doctor --workspace $Workspace` for host checks.

The controller binds the profile to the trusted recipe and captures the
application's event requirements as a package asset. It checks the signed
companion, exact import set and package bytes before publishing. Continue
with the [operator handoff and original-key recovery](../development/installed-transaction-rpc.md#publish-and-bind-a-disposable-aggregate).

### Create a named order draft

Use the [transaction compiler bundle](#select-the-transaction-compiler-bundle)
for your language. Find `order-draft` in its verified template index.
Each draft uses one state namespace and stages both a JetStream event and
an HTTPS notification with each successful edit.

Save the following selection outside the project as `alice-draft.json`.
Replace both example fingerprints with the exact profiles of the approved
[JetStream topic](#bind-the-aggregate-to-a-reviewed-event-destination) and
[HTTPS recipient](../development/deferred-http-installation.md). Choose
distinct installed policy names. For .NET, Java and Go include the same
additional runtime policy fields as for the aggregate.

```json
{
  "schemaVersion": "latent.dev.order-draft-profile.v1",
  "draftId": "alice",
  "eventProfile": "js-window-v1:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "httpProfile": "qualified-http-v1:fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210",
  "policies": {
    "state": "alice-draft-state",
    "staging": "alice-draft-staging"
  }
}
```

In the setup terminal, use the returned `OrderDraftTemplate` for your
selected transaction compiler. For manual setup read that identity from
`templates.order-draft.identity` in the verified bundle's `templates.json`.
From the folder containing the public profile run these commands in Bash
or PowerShell. Use a fresh project destination.

```shell
dev init "$Project" --bundle "$Bundle" --template "$Language/order-draft" --template-sha256 "$OrderDraftTemplate" --transaction-profile ./alice-draft.json
```

Check the generated `app/transaction-binding.json` against the operator's
[service and namespace](../operations/run-stateful-order-draft.md#give-the-client-its-route)
and review `latent.project.json` before trusting the build.

```shell
dev trust --workspace "$Workspace" --project "$Project"
dev build --workspace "$Workspace" --project "$Project"
dev doctor --workspace "$Workspace" --transaction
```

Use lowercase ASCII letters and digits with single hyphens between groups.
The draft ID can contain up to 32 characters and the full project name
`order-draft-<language>-<draftId>` must fit in 48. The sample ID `demo`
uses the shorter name `order-draft-<language>`. The controller verifies the
original template before deriving the service, binding, namespace and
scenario inputs. For Alice the namespace is `order-drafts-alice` and the
first edit checks that both `drafts/alice/draft` and `drafts/alice/summary`
are absent.

For Bob, use a fresh destination and workspace, set `draftId` to `bob` and
select Bob's policies. Keep recipient credentials with the dispatcher.
Follow the [order draft installation](../operations/run-stateful-order-draft.md#create-and-admit-the-guest)
for admission, the two dispatch bindings and the Angular frontend. Use
[the explicit edit cases](../development/installed-transaction-rpc.md#exercise-a-packaged-order-draft)
on separate disposable namespaces when testing the package before a browser run.

### Build a local candidate

Select `--host-abi lsf-host-abi-phase4-v1` on
`tools/build_dev_guest_tools.py` to assemble only the transaction compiler.
To exercise both profiles from the default build, pass
`--transaction-projects` with a fresh absolute output directory outside the
checkout. This runs the transaction build probe and writes its separate
archive under `transaction/candidate` in the build output.

After assembling the transaction compiler candidate, run its outside-checkout
build and packaging probe as an unprivileged Linux user. Use the same language
as the candidate and a fresh output directory.

```bash
python tools/run_dev_guest_tools_tests.py --language c --host-abi lsf-host-abi-phase4-v1 \
  --payload target/dev-phase4/payload --packager target/dev-phase4/latent-test \
  --output ../phase4-c-tool-build
```

The probe builds both transaction templates, assembles each through the
operator CLI and verifies that rebuilding unchanged input returns the same
receipt. It signs each component with disposable test trust, checks the
portable refusal and removes the private signing workspace. The build
receipt leaves node execution unqualified until the installed cases run.

The source-region manifest covers the six guest implementations. External RPC clients have separate contracts and qualification. The completion matrix must record each component digest, captured source and compiler identity, host/profile, actual signed-node cases, failures and cleanup. Definition feasibility and native type checks do not mark those execution cases passed.
