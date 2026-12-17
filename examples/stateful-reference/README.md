# Stateful order-draft reference

One business WIT, schema and Angular UI serve the Rust, C, TypeScript, Go,
Java and C#/.NET guest implementations. The application uses the maintained
transaction/query/intent SDK owners. A source build does not grant namespace,
publication, result lookup or provider authority.

Each draft has two related keys. Both contain the same twelve-byte revision
and units value; absent keys represent revision zero, and partial or mismatched
state is a declared malformed-state error. The explicit screen revision is a
business precondition. Commands retain it without refreshing it after an
uncertain response. A successful edit stages both keys and two deferred intents
in its original transaction. A controlled rejection follows staging so the
host must discard both state writes and both intents while retaining the
original rejection.

The sealed namespace is `order-drafts-<draft-id>`. Every guest checks that
identity before its first read or stage. Separate authenticated draft owners
use distinct namespaces; knowing another draft's ID is not a namespace grant.
The node's current namespace, result-read and effect policies remain required.

Query returns fresh read-only observations. `namespace-view` is the namespace
view, while optional `key-version` comes from the primary key read. Update
returns the original pre-write observations; its changed business revision
does not pretend to be a committed view token. HTTP acknowledgement supplies
the host-owned committed token for the next query.

Both effects carry the exact per-draft notification `draft-change-v1:<draft-id>`
as `application/octet-stream`, with empty metadata. The project captures its
bounded HTTP requirements alongside the signed transaction companion when the
configured adapter's exact profile is supplied. A recipient
can use a fresh authorized query to obtain current state after a notification;
the notification's original effect identity remains attached to its commitment.

Create an application outside the checkout through the existing captured SDK
creators:

```sh
python tools/stateful_reference_project.py --language rust --draft-id alice --name order-draft-rust-alice --output ../order-draft-rust
python tools/stateful_reference_project.py --language c --draft-id alice --name order-draft-c-alice --output ../order-draft-c
python tools/stateful_reference_project.py --language typescript --draft-id alice --name order-draft-typescript-alice --output ../order-draft-typescript
python tools/stateful_reference_project.py --language go --draft-id alice --name order-draft-go-alice --output ../order-draft-go
python tools/stateful_reference_project.py --language java --draft-id alice --name order-draft-java-alice --output ../order-draft-java
python tools/stateful_reference_project.py --language dotnet --draft-id alice --name order-draft-dotnet-alice --output ../order-draft-dotnet
```

These commands create editable sources without selecting an HTTP provider.
For a deployment that accepts edits, select both installed provider profiles
at creation with `--http-profile "qualified-http-v1:<configured endpoint digest>"`
and `--event-profile "js-window-v1:<configured event digest>"`. The package
carries each exact requirements document with the same signed transaction
companion. The node's strict edit operation installs `deferredHttp` and
`deferredEvent` with their own current staging and dispatch policies. Fresh
query operations need neither provider setting.

The Go capsule also imports the standalone monotonic clock, wall clock and
random providers for its runtime. Install scoped bindings for `now-nanos`,
`now-unix-millis` and `u64-value`. The C# capsule needs the monotonic clock's
`now-nanos` binding. Scope these grants to the exact draft publication and its
approved callers, including the read-only renderer caller. Include the same
grants in that entity's browser conductor plan. See the
[standalone provider configuration](../../docs/reference/standalone-providers.md)
for the provider identity and binding fields.

For each draft, the deployment helper can emit the runtime provider bindings,
caller policies and deployment grants. Add `--runtime-language "$GuestLanguage"`,
`--runtime-surface "$CompletedBuild/surface.json"` and `--runtime-providers
runtime-providers.json` to the ordinary draft route command. The last file is
the selected `configuredProviders` array from `latentd inspect-transaction-hosts`.
Include one matching `examples` provider for each clock or randomness import.

In each `runtimeAccess` entry, `hostBinding` describes the node configuration,
`providerBinding` and `policy` are the documents to apply with `latent policy`,
and `grant` belongs in the signed publication's deployment and conductor plan.
The host binding name and `providerBinding` ID are `<deployment>-<facility>-runtime`,
where the facility is `clockmonotonic`, `clockwall` or `random`. Configure these
host bindings before the node first starts. The rules name the draft user and
the internal read subject `ref-ssr-<draft-id>` and apply only to that publication.

For the paired browser run, create Bob's project with `--draft-id bob` and a separate name such as
`--name order-draft-c-bob`. Then sign both
completed builds together with
`capsule_authoring demo-sign-transaction <private-output> <alice-build> <bob-build>`.
For the browser workflow, build `angular` with `tools/build_angular_package.py`
and include its assembled output with
`capsule_authoring demo-sign-stateful-reference <private-output> <angular-build> <alice-build> <bob-build>`.
Use the resulting short-lived policy on the disposable node and publish each
package using its own evidence directory. The Angular frontend uses
`latent web publish`. Use `latent --phase4 release publish-package` for the
two guests and `latent --phase4 deployment apply` for their deployments.

The captured SDK and original template lock remain unchanged. The ordinary
language build captures the edited application source and binding inputs.
`order-draft-source.json` identifies the selected source/WIT/schema; the
transaction companion declares only strict `edit` and fresh read-only `query`.
The app budgets 1 MiB for the host's bounded value reads, 64 KiB of write and
intent accounting, and two intents. The node also reserves up to 1 MiB plus
record metadata from the namespace's result quota before admitting an edit.
The example can use an 8 MiB result quota per draft to accommodate several
original command results. The tenant quota must cover both drafts.
The selected language keeps its existing compiler, runtime and watchdog limits.

The shared browser client uses the existing `transaction-http-v1` routes,
`idempotency-key`, explicit abort-fence retry and minimum-view query headers.
It makes no automatic mutation retry and retains the original request bytes
and identity after response loss. Business rejection remains terminal until
the user explicitly finishes that command. After a proven technical abort,
the user may explicitly retry the original command or finish it without retry;
missing or invalid abort proof permits neither action. The client preserves all u64 bits,
limits response bytes and request time, refuses foreign origins and clears
private observations when current authority refuses access. If the tab reloads,
the browser can recover the original command from its stored opaque key for
that draft and result route. Request bytes and preconditions stay in memory.
After reload the browser can recover and finish the command, and retry requires
the original request to still be in memory.

For effects returned with the original command, **Check effect status** performs
an explicit read through the result route. Current `inspect-effect` permission
and the original command/effect association are required; the browser does not
receive provider receipts or poll automatically. Provider acknowledgement does
not establish consumer processing.

`angular/angular-build.json` uses the maintained `angular-ssr-component-v1`
and `scoped-http-get-v1` profiles. The renderer prepares only the two fixed
fresh-query URLs selected from sealed user/tenant context. Deployment must
install their static loopback address mapping, independent protected read-only
credential references and current caller policies. Each credential is limited
to its single namespace's fresh-query operation; it has no command, result or
effect authority. Neither credential is exposed to Angular or the browser.
The renderer returns no cookie or cache-policy header; shared ingress owns
the final authenticated document, immutable asset and publication behavior.

After the ordinary language package has been signed, admitted and deployed,
`tools/stateful_reference_deployment.py` derives the four purpose-specific
HTTP triggers and two installed state-operation constraints from its exact
transaction companion bytes and actual publication/revision/generation inputs.
The shared trigger schema describes commands, queries and original-result
lookup, retaining both existing buffered and static profiles. These declarations
confer no namespace, result-read or effect grants. Their policy identities,
provider installations and current-user access must be applied independently
through the maintained operator workflow. Bind each query or edit grant to
the exact draft ID in the installed operation's `entity` field. Namespace
administration uses its own namespace-level scope.

For an edit with both deferred effects, pass `--effect-bindings` a protected
JSON file with `deferredHttp` and `deferredEvent` entries. Supply the actual
provider ID and incarnation, credential reference, staging binding and policies,
and dispatch binding and policies for each provider. JetStream also requires
`dispatchAuthority` with `formatVersion` 1 and mode `signed-service-integration`.
Use `--companion` from the assembled build, alongside both original
requirements assets. The helper validates those assets against the companion,
computes their exact `requirementsDigest` values, and attaches the two
installations to the edit operation. The query requires its own read policy.

Save `latentd inspect-configured-http-effects --config <node-config>` and
`latentd inspect-configured-event-effects --config <node-config>` output to
private files. Pass them as `--http-provider-inspection` and
`--event-provider-inspection` to verify the selections before generating the
plan. HTTP uses `endpointIncarnation`. JetStream uses `configurationDigest`
with the `sha256:` prefix removed. Each inspection's
`profile.idempotency_profile` must also match the signed requirements.

Deploy the signed frontend as `stateful-reference` with the approved Angular
renderer limits and one outbound request. Use the ordinary two control workers
so the covered clock can renew during package verification. Keep two execution
cells available so a renderer can fetch a fresh query through the same listener.
Set the renderer's scoped HTTP GET output ceiling to cover the provider's
response reservation. The provider reserves the configured maximum body bytes,
twice the maximum header bytes, 64 bytes per allowed header and 1,024 bytes of
overhead before sending the request. The reservation applies even when the
draft response is smaller.
Pass `--renderer-selection ../renderer-selection.json` to the deployment helper
with the frontend's current `publication`, `revision` and `deploymentGeneration`.
Apply the emitted exact GET and HEAD document triggers alongside the draft API
triggers.
The local browser fixture uses the loopback origin
`http://stateful.localhost:19092` so Chromium can generate command identities
with Web Crypto. Configure that exact origin in the node's browser ingress.

For an incoming edit, pass `--inbox-binding ../protected-inbox-binding.json` to
the deployment helper and install its `transactionalTrigger` in the node's
protected `TriggerConfig.bindings`. Supply the trigger ID, principal subject,
stream, consumer, literal filter subject, logical processing scope, root budget,
duplicate window and recorded stream qualification. Use an incoming subject and
credential separate from the draft-change output. Publish the command's existing
`lsf-wit-values-v1` edit input on the qualified incoming stream. The binding
pins the same draft entity and namespace incarnation as the signed edit operation.
Approve its exact inbox custody before starting the consumer. A second delivery
of the same stream sequence resolves the original command.

For a retained technical abort, include the broker inspection's complete
`latestDeliveryAbort` and your original `requestId` together under
`approvedRetry` in the same protected `--inbox-binding` input. The helper
carries that selector into the installed trigger. The node rechecks the
original broker source, command fingerprint, aborted attempt and current
authority when the matching sequence is redelivered. [Review an inbox retry](../../docs/testing/installed-transaction-recovery.md)

`tools/check_stateful_reference.mjs` drives one frontend against the selected
actual node backend. It checks SSR DOM reuse, the captured immutable client
asset, submit/query freshness, a stale storage precondition, recovery of the
original committed and business-rejected replies, stable-subject token rotation
and same-tenant result refusal. Its
response-loss schedule obtains the node's actual terminal response and then
aborts delivery; it creates no substitute browser response. The node conductor
must attest each selected guest's admitted component/compiler/ABI identities
and actual command records before treating the browser receipt as qualification.

`tools/run_stateful_reference_browser.py --inputs ../private-conductor.json
--output ../browser-evidence` coordinates that journey on the preinstalled
ordinary node. The private input uses schema
`latent.stateful-reference.conductor-input.v1`, the actual `latent` executable,
protected operator/Alice client
configurations, the pinned Node executable, and the browser inputs above. Each
backend entry has its language and two `entities` entries, `alice` and `bob`;
each supplies the ordinary assembled build directory, its actual admitted
publication, result/state policy identities and exact installed deployment grants.
Set the scope to `single-backend` for one language, `partial-backend-matrix` for
two to five distinct languages, or `six-backend-matrix` for all six. The browser
and conductor preserve the declared scope in their receipts.
Apply those deployments and configure their state operations before starting the
node. The conductor verifies each selected deployment and switches its HTTP
triggers while the node retains the deployments captured at startup. It keeps
the 240-second browser deadline and records trigger CAS receipts and original
command and effect inspections.
It writes private inputs and evidence outside the checkout. Its receipt describes
the common browser boundary separately from inbox, provider recovery, schema,
retention, dormancy and packaged-workflow qualification.

## Check the paired deliveries

Use isolated loopback fixtures for this check. Start the qualified HTTP test
recipient with `--profile order-draft` and an empty private record directory.
The endpoint declaration must bind the same HTTPS origin and incarnation and
allow 64-byte payloads. The default Java profile retains its own limit. Use a
dedicated TLS JetStream fixture with the test client's credentials, stream
`DURABLE`, subject `lsf.deferred.allowed`, a 64-message limit, discard-new
policy and delete and purge disabled. Record the stream creation timestamp
and last sequence before starting the six-backend journey. Reserve room for
18 messages and keep other publishers off that subject.

After all effects settle, stop the HTTP recipient cleanly and leave the same
broker available. From the repository root, use the actual fixture paths and
the TLS name on the broker certificate.

```sh
python tools/stateful_reference_delivery.py \
  --browser-receipt ../browser-evidence/receipt.json \
  --recipient-root "$recipient_root" --declaration "$endpoint_json" --session 1 \
  --ca "$broker_ca" --port "$broker_port" --server-name localhost \
  --stream-created "$stream_created" --previous-sequence "$last_sequence"
```

The check reads the stopped recipient's records and the exact JetStream
sequence range. It matches each delivery to the original command, attempt,
effect ID, acknowledged provider, payload and recorded receipt. It refuses
missing, extra, duplicate or reordered receipt associations. The browser
performs five edits per language. Three commit and emit one effect per
provider, the stale edit aborts and the business rejection emits no effects.
The [browser protocol](browser-evidence.md) describes the bounded evidence
and failure handling. Incoming events, restart and reconciliation use
separate schedules.
