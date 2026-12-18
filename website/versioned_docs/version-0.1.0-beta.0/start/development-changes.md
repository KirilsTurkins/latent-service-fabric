# Changes since alpha.5

**0.1.0-beta.0** brings host-owned transactions and deferred effects to
standalone Linux nodes. Select a guide for your exact toolkit version. The
alpha.5 runtime is stateless. Its compiler and installer cannot enable these
features by changing a manifest.

Follow [developer setup](developer-setup.md) for a disposable workspace or
[native installation](../installation.md) for a server. Use a fresh input
directory. Keep the approved selection, original command identities and
any existing node backups separate from downloads. For source work, use the
[pinned toolchain](../development/toolchain.md) and each language's supported
profile. See the [Elastic License 2.0](../../LICENSE) for this version.

## Choose the next task

[Compare the three stateful examples](application-development.md#choose-a-stateful-example)
before you begin. The two counters use different inputs. The external editor
expects an Order Draft service and its own route.

| Task | Beta guide |
| --- | --- |
| Set up a disposable workspace | [Download the signed toolkit](developer-setup.md#download-your-toolkit) and [start your workspace](development-workspace.md). Choose `standard` for a greeting or `transaction` for a stateful guest. |
| Check an installed Linux server without a broker | Run the [native counter](../installation.md#check-a-native-counter-after-installation). Look up the commit and the rejection after a restart. |
| Build a stateful guest in one of six languages | [Create a stateful capsule](../learn/create-a-stateful-capsule.mdx) and inspect the event staged for a private JetStream stream. |
| Edit an order from a browser | [Run Order Draft](../operations/run-stateful-order-draft.md) and [recover a lost reply](../learn/recover-a-draft.mdx) without submitting the edit twice. |
| Submit an Order Draft edit and check its outcome in a second process | [Install a client](../learn/install-a-transaction-client.mdx) and [call a stateful capsule](../learn/call-a-stateful-capsule.mdx) |
| Upgrade an existing stateless server | [Review the alpha.5 upgrade](../../packaging/linux/INSTALL.md#upgrade-a-stateless-alpha5-node-to-beta0) before enabling storage. |

## Deliver and recover transactions

A successful command can stage work that is still waiting for delivery.
Check the command outcome and each external effect separately.

| Task | Beta guide |
| --- | --- |
| Stage state changes and deferred work together | [Transactional aggregate guest](../component-development/transactional-authoring.md) and [state/effect architecture](../architecture/state-and-effects.md) |
| Check concurrent changes to the same draft | [Send two edits to one entity](../operations/run-stateful-order-draft.md#observe-two-edits-to-one-entity) and compare both replies with the saved revision. |
| Publish a transaction event to JetStream | [Configure deferred publication](../development/deferred-jetstream.md) and [inspect delivery](../operations/transaction-recovery.md#inspect-the-commit-and-effect-separately). |
| Process a redelivered event | Check the [transactional inbox](../runtime/nats-triggers.md#transactional-inbox-status) and [recover the original delivery](../operations/transaction-recovery.md#recover-an-original-inbox-delivery). |
| Deliver a deferred HTTP request | Check the [recipient contract](../reference/qualified-http-effects.md) and [install a signed HTTP sender](../development/deferred-http-installation.md). |
| Resolve an uncertain outcome | [Preserve the original command](../operations/transaction-recovery.md#preserve-the-original-command), then [choose a recovery action](../operations/transaction-recovery.md#choose-operator-actions-deliberately) for the effect. |
| Operate a store near its limits | [Inspect pressure](../operations/transaction-recovery.md#observe-state-store-pressure) and [review unresolved work before retirement](../operations/transaction-recovery.md#inspect-unresolved-effects-before-retiring-a-publication). |
| Change a schema or recover a checkpoint | Use the [aggregate migration](../operations/transaction-recovery.md#recover-a-fixed-aggregate-migration) for a schema change. To return to older history, [restore with dispatch paused](../operations/transaction-recovery.md#stage-and-review-an-older-history-restore). |

## Develop a guest

| Task | Beta guide |
| --- | --- |
| Work offline in a standard project | [Generate editor files](../development/editor-task-integration.md#generate-types-offline) for C, TypeScript, Java or C#. Run the installed [Rust](../component-development/rust-authoring.md#run-the-tutorial-unit-tests-offline) or [Go](../component-development/go-authoring.md#test-the-greeting-before-building) starter tests. |
| Add an application library, capture a private dependency or build offline | [Add application libraries](../how-to/add-application-libraries.md), with separate recipes for all six languages |
| Use immutable application data | [Packaged resources](../component-development/packaged-resources.md), with lookup support for selected language profiles |
| Choose an ordinary library API and its runtime | [Guest API matrix](../component-development/runtime-capabilities.md) and [compatibility diagnostics](../component-development/library-compatibility.md). Check the actual operations a library calls |
| Use standard console output, entropy or filesystem errors | The [standard facilities contract](../component-development/standard-facilities.md) and each language's selected profile |
| Use standard threads, timers or managed tasks | [Activation runtime](../runtime/activation-runtime.md), [Java fibers/scheduled executors](../runtime/java-activation-fibers.md), [Go timers](../development/go-managed-timers.md), [C cooperative context](../development/c-runtime-context.md), [Rust threading integration](../testing/rust-owned-thread-source.md) and [.NET managed closing](../testing/dotnet-managed-closing.md) |
| Use the selected TypeScript Node-style modules | [Buffer](../component-development/typescript-buffer-profile.md), [net.Socket](../component-development/typescript-node-net.md) and [published delay](../component-development/typescript-published-delay.md). Use the supported API subset inside each activation |
| Generate source with an approved build tool | [Library workflow](../how-to/add-application-libraries.md#approve-executable-build-inputs), including Java annotation processors |
| Download a Development candidate for a test workspace or Linux client | [Verify the selected packages](developer-setup.md#download-development-candidates), then choose a [standard greeting](../component-development/creating-a-capsule.md#use-a-standard-development-candidate) or [stateful capsule](../learn/create-a-stateful-capsule.mdx) |

## Connect to a service or serve a site

Direct HTTP and TCP calls belong to ordinary requests. For delivery from a
strict transaction, use the [deferred paths](#deliver-and-recover-transactions).

| Task | Beta guide |
| --- | --- |
| Use ordinary HTTP clients | [Rust WASI HTTP](../testing/rust-wasi-http-runtime.md), [Go HTTP](../development/go-http-tenant-catalogue.md), [Java HTTP phases](../testing/java-http-phase-timing.md), [TypeScript Fetch](../component-development/typescript-fetch-candidate.md) and [.NET HTTP](../development/dotnet-published-http.md) |
| Use C HTTP libraries | Use [libfetch GET, HEAD and resume offsets](../component-development/c-authoring.md#ordinary-libfetch-http-profile) or [libcurl with Mbed TLS](../component-development/c-standard-facilities.md#https-with-guest-side-tls). The latter needs an authorized TCP destination. |
| Compile ordinary Java HTTP registration | [Java HttpServer](../component-development/java-httpserver.md) and [captured server declarations](../component-development/server-source.md) |
| Connect a library to an HTTP or TCP peer | [Choose network access](../how-to/choose-network-access.md) for all six languages, including guest TLS, nonblocking sockets, named IPv4 addresses and the MailKit guest name |
| Use Fetch from a TypeScript dependency | [Choose the buffered or phase Fetch contract](../component-development/typescript-fetch-profiles.md) and [inspect same-run qualification inputs](../testing/typescript-fetch-buffered.md) |
| Check an HTTP or typed-service composition before dispatch | [Inspect a composition](../how-to/inspect-a-composition.md), then inspect actual target preparation and authorized activation diagnostics |
| Serve a custom static 404 or inspect capture headroom | [Static sites](../component-development/static-sites.md) and [static publication](../operations/static-release-workflow.md) |
| Share static assets with another browser origin | [Exact publication CORS grants](../operations/cross-origin-static-assets.md). Configure navigation, user authentication and API access separately. |
| Reclaim retired publication payloads | [Retention capacity](../operations/publication-retention.md) and [audited deletion/reclamation](../operations/publication-deletion.md). Check for readers and rollback pins first. |

## Run contributor checks and inspect resource use

| Task | Beta guide |
| --- | --- |
| Select and reproduce a contributor check | [Local tests](../development/local-tests.md), [deterministic tests](../development/deterministic-tests.md) and [CI command ownership](../testing/ci-command-contracts.md) |
| Investigate C/Rust cooperative component execution | [Selected Wasmtime profiles](../runtime/wasmtime.md#selected-continuation-and-memory-profiles), [C context](../development/c-runtime-context.md) and [component-threading source](../../crates/latent-component-threading/README.md) |
| Check host allocations and physical cleanup | [Host codec memory](../testing/host-codec-original-memory.md), [capability buffers](../testing/capability-handle-buffer-memory.md), [Audit owners](../testing/audit-connected-memory.md) and [local-service registry retirement](../testing/local-service-registry-retirement.md) |
| Reopen protected state with retained local payloads | [Startup verification and state replacement](../architecture/blob-model.md#ownership-and-retention) and [local custody package](../../crates/latent-local-blobs/README.md) |
| Prepare a protected outbound-stream installation | [Operator workflow](../runtime/outbound-stream-operator.md), [accepted design](../reference/standalone-streams.md) and [kernel accounting](../runtime/outbound-stream-kernel-accounting.md). Enable the development provider explicitly. |

## Runtime and state boundaries

Before adding a dependency, check [library compatibility](../component-development/library-compatibility.md)
for the imports, memory and runtime services it needs. A captured package
supplies build inputs. Runtime support depends on how the guest uses
threads, timers, sockets and HTTP.

The [compatibility catalogue](../compatibility-catalogue/README.md) records
the profiles exercised in each edition. See the separate checks for
[.NET Task waits](../testing/dotnet-finite-task-waits.md),
[TypeScript Buffer](../component-development/typescript-buffer-qualification.md)
and [async join accounting](../component-development/canonical-async-join-state-accounting.md).
Check the source and build profile in each result before combining features.

Beta.0 uses Wasmtime 48.0.11 and redb 5.0.1. The
[toolchain table](../development/toolchain.md#selected-versions) identifies
the exact engine sources, including the hooks LSF uses to check allocations.
Version numbers alone cannot tell you which engine and storage formats are
compatible with a node.

A guest can return while the host still holds buffers, handles, native work
or audit data. The host checks capacity before it allocates or queues work,
even for an empty payload. Cancellation can stop the caller waiting while
the host finishes cleanup. The [resource budget guide](../runtime/resource-budgets.md)
explains when each charge is released.

For transactions, select `lsf-host-abi-phase4-v1` and configure the protected
store on local ext4. The operator must also provision a namespace, admit the
signed transaction companion and grant access to individual operations,
results and effects. A stateless service can keep its existing profile.

Use the [storage profile](../architecture/state-and-effects.md#incoming-identity-formats-and-linked-retention)
and [protected checkpoint procedure](../development/transaction-checkpoint.md)
to plan recovery. The container backup helper copies a fixed set of roots.
Check external checkpoint locations separately. Rolling back code cannot
reverse a committed edit or withdraw a notification. Restoring older
history preserves the namespace incarnation and advances the
[recovery epoch](../architecture/namespace-history-epochs.md). Keep
dispatch paused until you reconcile pending work.

## Check a build

The [packaged workflow](../development/packaged-developer-qualification.md)
distinguishes actual application builds from transferring a dependency graph
and running a prebuilt portable component. Native Windows portable tests do
not install a Windows production node.

For protected state, follow the [installed transaction workflow](../development/installed-transaction-rpc.md)
and [recovery guide](../operations/transaction-recovery.md). See the
[roadmap](../roadmap.md) for current limits and plans for clustering and workflows.
