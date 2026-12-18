# Run a stateful order draft

## Choose the runtime

Use the 0.1.0-beta.0 CLI, Linux x86-64 node and matching signed transaction
companion. Choose the `transaction` profile when
[selecting developer tools](../start/developer-setup.md).

For a persistent node, follow the [native installation](../../packaging/linux/INSTALL.md#persistent-server)
using the enforced external-capsule profile. For a Development candidate, use
its independently approved publisher policy and `--allow-candidate` in the
verification and installation commands. [Verify the candidate publisher](../development/native-release-gate.md#publisher-identity-and-offline-verification)

For a developer workspace, use the Windows x86-64 frontend with its owned WSL2
workspace, or select a direct Linux or SSH backend. Use the
[transaction workspace setup](../learn/create-a-stateful-capsule.mdx#2-prepare-a-workspace-outside-the-repository)
with a fresh project path and workspace for each guest. Stop before preparing
the private aggregate stream. This draft uses the operator's two destinations.
Keep the test node, compiler and templates from the same signed selection.

Configure the protected state store and checkpoint, enforced supply-chain
policy, audit owner and current capability policies. Use a separate test
namespace. [Configure installed transactions](../development/installed-transaction-rpc.md)

Keep the node's private `NodeConfig` separate from `OperatorConfig`, the path
to an [authenticated CLI configuration](../reference/operator-cli.md#credentials-and-limits)
for the tenant operator. Run `latentd` with the node configuration. Use
`latent` with the operator profile for preparation and namespace management.
Give the browser and the external clients their own caller credentials.

## Select the two destinations

On the stopped node, set `NodeConfig` to the protected configuration with
the [HTTPS recipient](../development/deferred-http-installation.md) and
[JetStream publisher](../development/deferred-jetstream.md) installed.
Run the inspections as the node operator.

```bash
latentd inspect-configured-http-effects --config "$NodeConfig"
latentd inspect-configured-event-effects --config "$NodeConfig"
```

For each draft, select the approved HTTP and event entries in `adapters`.
Record their
`profile.idempotency_profile` values as `HttpProfile` and `EventProfile`.
The prefixes are `qualified-http-v1:` and `js-window-v1:` respectively.
Give the author those public values. Keep tokens and inspection files on
the protected host. The inspection identifies the configured destination.
It grants no authority to send and does not check reachability.

## Create and admit the guest

In an installed developer workspace, [create a named order draft](../component-development/transactional-authoring.md#create-a-named-order-draft)
for each of `alice` and `bob`. Use a separate project, policy selection and
workspace for each. The `order-draft` template in the transaction tool
bundle takes the two public delivery fingerprints at initialization. Keep
the keys absent for a fresh browser exercise. If you also want to try
[the command scenarios](../development/installed-transaction-rpc.md#exercise-a-packaged-order-draft),
use a separate disposable installation for those writes.

To create the same application from the LSF source checkout instead, set
`GuestLanguage` to `rust`, `c`, `typescript`,
`go`, `java`, or `dotnet`. The creator writes an editable project outside the
checkout, with the selected language's captured SDK and the common order-draft
schema.

```bash
python tools/stateful_reference_project.py \
  --language "$GuestLanguage" --draft-id alice \
  --http-profile "$HttpProfile" --event-profile "$EventProfile" \
  --output "../order-draft-$GuestLanguage"
```

Set `HttpProfile` and `EventProfile` to Bob's approved values before creating
his project.

```bash
python tools/stateful_reference_project.py \
  --language "$GuestLanguage" --draft-id bob \
  --http-profile "$HttpProfile" --event-profile "$EventProfile" \
  --output "../order-draft-bob-$GuestLanguage"
```

Each named draft has its own service and deployment. For example, the Go
commands create `order-draft-go-alice` and `order-draft-go-bob`. When upgrading
an existing deployment, pass its original project name with `--name` to keep
its service identity. Use a distinct name for each guest and draft pair.

Use the [guest authoring workflow](../component-development/transactional-authoring.md)
for the selected compiler, package, signing and admission steps. Install each
build's actual publication and signed transaction companion. Compare the signed
requirements with both provider profiles before activating the guest.
Install the separate staging and dispatch policies for each destination.

For Java, set `engine.javaGuest` to `true` in the protected node configuration
before starting the node and preparing the backend. Apply the scoped runtime
clock grants in the [Java authoring guide](../component-development/java-authoring.md#4-start-a-node-with-enforced-admission).

Prepare each admitted backend before opening the browser. Set `Publication`
to its admitted publication ID. Read the lifecycle generation and set
`GuestGeneration` to that value before running the second command. Repeat for
Bob's backend.

```bash
latent --config "$OperatorConfig" --phase4 --output json release lifecycle \
  --publication "$Publication"
latent --config "$OperatorConfig" --phase4 --rpc-timeout-ms 120000 release prepare \
  --publication "$Publication" --lifecycle-generation "$GuestGeneration" \
  --maximum-wait-ms 120000
```

Expect a prepared response for that publication. Preparation uses the current
node profile and leaves command execution to the authorized ingress route.

Use the [reference deployment workflow](../../examples/stateful-reference/README.md)
to derive the shared ingress routes from the signed companion and actual
publication, revision and generation. The
[transaction HTTP binding](../development/transaction-http-v1.md) defines the
command, query and original-result routes and their separate permissions.

## Give the client its route

Read the signed `transaction-binding.json` from the admitted package. Check
its `capsule`, `deployment` and `namespace` against the active selection.
The editor and recovery examples send the deployment as `ROUTE` and add
`examples/` to it for the service. They use `order-drafts-alice` separately
as the namespace. Select the row for the installed **guest**. A client
in another language uses the same row.

| Default Alice guest | Service | `ROUTE` |
| --- | --- | --- |
| Rust | `examples/order-draft-rust-alice` | `order-draft-rust-alice` |
| C | `examples/order-draft-c-alice` | `order-draft-c-alice` |
| TypeScript | `examples/order-draft-typescript-alice` | `order-draft-typescript-alice` |
| Go | `examples/order-draft-go-alice` | `order-draft-go-alice` |
| Java | `examples/order-draft-java-alice` | `order-draft-java-alice` |
| C# | `examples/order-draft-dotnet-alice` | `order-draft-dotnet-alice` |

For a custom project name use the actual selection. A mismatch between
`capsule` and `examples/$ROUTE` means these clients would address a
different service. Stop and review the deployment before sending an edit.
Give the [client operator](../learn/call-a-stateful-capsule.mdx#prepare-a-fresh-draft)
the management endpoint, route, original namespace incarnation and current
authorized publication. Provision Alice's credential separately.

## Install the signed Angular frontend

Use the [Angular build recipe](../development/angular-build-evidence.md) with
`examples/stateful-reference/angular` as the input root. Sign the assembled
frontend and the two completed guest builds with
`capsule_authoring demo-sign-stateful-reference` for a disposable node. Publish
the frontend with `latent web publish` and deploy it as `stateful-reference`
with the approved Angular renderer budget and one outbound HTTP request.

Keep the two read credentials in the protected HTTP provider configuration.
Each origin uses a separate static loopback destination and an independently
authorized GET on its draft's query path. The outbound policy ceiling must
cover the installed provider's bounded response body, header copies and
response framing. Keep two execution cells available for a renderer and its
upstream query on the shared listener.

When using the ingress browser origin allowlist, include
`stateful.localhost:19092`, `alice-read.test:19092` and `bob-read.test:19092`
for tenant `examples`. The listener checks the two upstream authorities as
well as the browser authority. The document selector expects the browser
subjects `alice` and `bob`. Give the two upstream GET credentials their own
subjects and restrict each to its draft's fresh-query policy.

On a new reference node, include the renderer's host binding alongside any
event bindings before the first start. Use `stateful-reference` for its consumer
service and route, `latent:http/client@0.2.0` for the contract and
`reference-render-installed` for the provider binding identity. Set the provider
service to the installed HTTP service name. Startup checks that the configured
host bindings agree with the durable definitions.

Save the exact installed buffered HTTP provider descriptor from the node's
startup `providers` array as `renderer-provider.json`. After publishing the
frontend, generate its two scoped GET rules and the exact installed binding.

```bash
python tools/stateful_reference_deployment.py \
  --renderer-provider renderer-provider.json --renderer-publication "$FrontendPublication" \
  --output renderer-access.json
```

Apply `providerBinding.document` and `policy.document` under their respective
IDs using `latent policy`, and add `grant` to the frontend deployment. Each rule
ties one signed frontend publication and browser user to that user's query
origin and path. The provider credentials stay in their protected files.

Pass the frontend's current publication, revision and deployment generation
to `--renderer-selection` in the reference deployment helper and apply the
emitted GET and HEAD triggers. Before opening the page, use the first
command to read the renderer's lifecycle generation. Set `FrontendGeneration`
to that value and prepare the approved publication in the running node.

```bash
latent --config "$OperatorConfig" --phase4 --output json web get \
  --publication "$FrontendPublication"
latent --config "$OperatorConfig" --phase4 --rpc-timeout-ms 120000 web prepare \
  --publication "$FrontendPublication" --lifecycle-generation "$FrontendGeneration" \
  --maximum-wait-ms 120000
```

After a node restart, prepare both draft publications and the renderer again
in the running node before opening the application. The browser conductor
prepares the selected pair and the frontend before beginning each browser phase.

## Create the namespace and submit a draft

Start the node with the signed operation installed. Set `Publication` to its
actual authorization publication, `CreateOperationId` to a unique operation ID,
and `NamespaceConfig` to the bounded schema and quota configuration for
`order-drafts-alice`. Use the signed companion's state schema and quotas within
the limits granted to the installed tenant.

```bash
latent --config "$OperatorConfig" --phase4 --output json state create \
  --namespace order-drafts-alice --incarnation 1 \
  --authorization-publication "$Publication" --operation-id "$CreateOperationId" \
  --expected-generation 0 --configuration "$NamespaceConfig"
```

If the create response is lost, look up the original operation. Keep the
same publication, namespace, incarnation and operation ID.

```bash
latent --config "$OperatorConfig" --phase4 --output json state operation \
  --namespace order-drafts-alice --incarnation 1 \
  --authorization-publication "$Publication" --operation-id "$CreateOperationId"
```

Repeat the creation with the installed Bob publication, its configuration
for `order-drafts-bob` and a fresh operation ID. After successful creation,
stop the node cleanly and restart it with the same installed configuration.
Readiness captures the actual namespace and current deployment. For each
backend, set `Namespace` and `Publication` to its own pair and inspect it.

```bash
latent --config "$OperatorConfig" --phase4 --output json state inspect \
  --namespace "$Namespace" --incarnation 1 --authorization-publication "$Publication"
```

Open the installed draft application with Alice's authorized credential.
Change the units and choose **Save draft**. The command keeps the screen's
business revision and sends the originally observed key version as `If-Match`.
A committed update changes both state keys and stages two notification intents.
Open the draft in two tabs before saving to exercise a stale edit. After the
first tab commits, the second tab's original version can conflict. Resolve
the original command and load the current draft before choosing a new edit.

Select **Reject this edit** before saving to exercise a durable business
rejection. Check that the revision and units stay the same and the original
command has an empty effect list. Recover that command again after another
authorized edit changes the draft. The result route returns the original
rejection.

### Observe two edits to one entity

Alice's draft uses entity `alice` in namespace `order-drafts-alice`. With
two tabs showing the same draft, change the units to different values and
save both. Keep each command ID. Look up both replies and reload the draft.
At most one of the two edits can commit against the original version.
The node serializes local execution for that entity and still checks the
expected version. Arrival order at the browser cannot tell you which edit won.

A busy entity has a bounded queue. New requests and observers waiting on
duplicates both count towards the limits. On backpressure, stop submitting
edits, let the queue drain and check the original command before deciding
what to do next. Closing a tab cannot free a running guest or its cleanup
work. Independent keys can make progress within the shared limits.

For a reproducible pressure test from a source checkout, run
`cargo test -p latent-state --lib --locked entity_lanes`. Check [lane
ownership](../development/entity-lanes.md#check-lane-ownership) for queue
limits, independent keys and cancellation. The [dormant entity
exercise](../../benchmarks/state-throughput/README.md#dormant-namespaces-and-entities)
shows why stored drafts need no resident guest or per-entity worker. The
lane table empties after physical cleanup and the drafts survive a reopen.
## Recover the original result

If the command response is lost, choose **Recover original command** before
editing again. The [reference browser journey](../../examples/stateful-reference/README.md)
can exercise this by dropping delivery of a real node response. Recovery uses
the same command identity through the application's result route and rechecks
the current caller. The same authorized subject can recover after credential
rotation. A different user in the tenant needs an explicit delegation.

When the result includes effect IDs, choose **Check effect status** with the
required current permission. A provider acknowledgement describes the
notification's dispatch disposition. For the original command, inspect the
commit and effects separately. See [transaction recovery](transaction-recovery.md).
For the isolated six-language fixture, [check both providers](../../examples/stateful-reference/README.md#check-the-paired-deliveries)
against the browser receipt after the HTTPS recipient has stopped. The check
uses the original JetStream history and performs no additional edits.

External applications can run the same command, fresh query and lookup on the
maintained client transport. Select the language-specific SDK from the
[transaction clients](../development/transaction-clients.md) and keep the
original request and preconditions through cancellation or response loss.
The [six recovery examples](../development/transaction-clients.md#recover-an-order-draft-after-restart)
all read the same retained records. You can [install one client](../learn/install-a-transaction-client.mdx)
without a source tree. For repeatable request timings and idle
resource checks, run the [signed workload](../../benchmarks/state-throughput/README.md#six-signed-order-draft-backends)
on a dedicated installation.

### Compare the six guest builds

Use a private working directory outside the checkout. Keep the original
browser conductor input and both build directories for each language. Use
the same guest publications and language order for each workload. Run
`--concurrent-retry`, `--failure-limits`, `--hold-backlog` and `--rollout`
on separate, freshly provisioned installations with one workload binary.
Point each directory argument below at its completed run. The delivery
argument is the output file from the paired provider check.

```sh
python3 tools/stateful_reference_matrix.py \
  --inputs "$private/browser-input.json" --browser "$private/browser" \
  --delivery "$private/paired-delivery.json" --retry "$private/retry" \
  --limits "$private/limits" --backlog "$private/backlog" \
  --rollout "$private/rollout"
```

The command reads local files. It checks the source, compiler materials,
component, ABI and transaction binding against both original publications.
It compares the browser and delivery effect IDs, the losing retry, the
failure and recovery counts, idle owners and the two publication changes.
A mismatch stops the comparison before it prints any rows. Use the
original run directory to investigate. The six rows omit caller tokens,
result bodies and local paths. The executable digest identifies the four
workload runs. Verify the browser host and provider observations separately
from their original runs.

### Change a draft backend

Before switching the HTTP triggers, check the candidate's signed state
schema, namespace incarnation and supported retained formats. Select its
own reviewed grants and keep the original dispatch bindings available
while their work is pending. A matching draft ID does not transfer access
to historical results. If the replacement must read them, bind the same
operator-approved result policy to the same caller and entity on both
publications. Keep different users' grants separate. A 403 after a switch
is a reason to check those bindings while preserving the original key.

Use the [rollout exercise](../../benchmarks/state-throughput/README.md#switch-publications-with-outstanding-work)
to verify an old success and rejection before and after the response body
expires. Check each original effect separately. A receipt without a body
still identifies the original command. Never create a replacement edit to
reconstruct its reply.

When finished with the test namespace, quiesce it using its observed generation.
Inspect outstanding effects and durable commands before retiring it. Keep the
state and checkpoint together when stopping the node. [Operator recovery](transaction-recovery.md#choose-operator-actions-deliberately)
