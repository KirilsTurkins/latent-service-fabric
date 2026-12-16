# Changes since alpha.5

The published developer toolkit and native binaries are **0.1.0-alpha.5**.
The Development documentation also describes source changes merged after that
release. Select alpha.5 in the website version menu when following its downloaded
tools; a Development example can require commands or profiles those binaries do
not contain. Install releases through [developer setup](developer-setup.md) or
[native installation](../installation.md).

For the newer workflows below, use a source checkout and its pinned
[toolchain](../development/toolchain.md). Follow each language's authoring recipe
and its stated qualification boundary. These changes do not select a new runtime
automatically or upgrade an existing toolkit installation.

## Choose the next task

| Task | Development guide |
| --- | --- |
| Add an application library, capture a private dependency or build offline | [Add application libraries](../how-to/add-application-libraries.md), with separate recipes for all six languages |
| Use immutable application data | [Packaged resources](../component-development/packaged-resources.md); standard lookup support depends on the language profile |
| Choose an ordinary library API and its runtime | [Guest API matrix](../component-development/runtime-capabilities.md) and [compatibility diagnostics](../component-development/library-compatibility.md); a captured dependency is not runtime qualification |
| Use standard console output, entropy or filesystem errors | The [standard facilities contract](../component-development/standard-facilities.md) and each language's selected profile |
| Use ordinary HTTP clients | [Rust WASI HTTP](../testing/rust-wasi-http-runtime.md), [Go HTTP](../development/go-http-tenant-catalogue.md), [Java HTTP phases](../testing/java-http-phase-timing.md), [TypeScript Fetch](../component-development/typescript-fetch-candidate.md) and [.NET HTTP](../development/dotnet-published-http.md) |
| Use ordinary C HTTP libraries | [libfetch GET/HEAD and resume offsets](../component-development/c-authoring.md#ordinary-libfetch-http-profile), plus the independent captured-library and signed execution boundaries |
| Use standard threads, timers or managed tasks | [Activation runtime](../runtime/activation-runtime.md), [Java fibers/scheduled executors](../runtime/java-activation-fibers.md), [Go timers](../development/go-managed-timers.md), [C cooperative context](../development/c-runtime-context.md), [Rust threading integration](../testing/rust-thread-development-integration.md) and [.NET managed closing](../testing/dotnet-managed-closing.md) |
| Use the selected TypeScript Node-style modules | [Buffer](../component-development/typescript-buffer-profile.md), [net.Socket](../component-development/typescript-node-net.md) and [published delay](../component-development/typescript-published-delay.md); these are finite ports, not a Node server |
| Generate source with an approved build tool | [Library workflow](../how-to/add-application-libraries.md#approve-executable-build-inputs), including Java annotation processors |
| Compile ordinary Java HTTP registration | [Java HttpServer](../component-development/java-httpserver.md) and [captured server declarations](../component-development/server-source.md) |
| Connect a library to an HTTP or TCP peer | [Choose network access](../how-to/choose-network-access.md) for all six languages, including guest TLS, nonblocking sockets, named IPv4 addresses and the MailKit guest name |
| Use Fetch from a TypeScript dependency | [Choose the buffered or phase Fetch contract](../component-development/typescript-fetch-profiles.md) and [inspect same-run qualification inputs](../testing/typescript-fetch-buffered.md) |
| Check an HTTP or typed-service composition before dispatch | [Inspect a composition](../how-to/inspect-a-composition.md), then inspect actual target preparation and authorized activation diagnostics |
| Download a Development candidate for a test workspace or Linux client | [Verify the selected packages](developer-setup.md#download-development-candidates), then choose a [standard greeting](../component-development/creating-a-capsule.md#use-a-standard-development-candidate) or [stateful capsule](../learn/create-a-stateful-capsule.mdx) |
| Submit an Order Draft edit and check its outcome in a second process | [Install a client](../learn/install-a-transaction-client.mdx) and [call a stateful capsule](../learn/call-a-stateful-capsule.mdx) |
| Stage state changes and deferred work together | [Transactional aggregate guest](../component-development/transactional-authoring.md) and [state/effect architecture](../architecture/state-and-effects.md) |
| Create a namespace and edit or recover the first browser command | [Run a stateful order draft](../operations/run-stateful-order-draft.md) |
| Recover a command or inspect its deferred effect after response loss | [Transaction recovery](../operations/transaction-recovery.md) |
| Serve a custom static 404 or inspect capture headroom | [Static sites](../component-development/static-sites.md) and [static publication](../operations/static-release-workflow.md) |
| Share static assets with another browser origin | [Exact publication CORS grants](../operations/cross-origin-static-assets.md); separate from document navigation, end-user authentication and API access |
| Reclaim retired publication payloads | [Retention capacity](../operations/publication-retention.md) and [audited deletion/reclamation](../operations/publication-deletion.md); visibility removal does not refund bytes |
| Select and reproduce a contributor check | [Local tests](../development/local-tests.md), [deterministic tests](../development/deterministic-tests.md) and [CI command ownership](../testing/ci-command-contracts.md) |
| Investigate C/Rust cooperative component execution | [Selected Wasmtime profiles](../runtime/wasmtime.md#selected-continuation-and-memory-profiles), [C context](../development/c-runtime-context.md) and [component-threading source](../../crates/latent-component-threading/README.md) |
| Check host allocations and physical cleanup | [Host codec memory](../testing/host-codec-original-memory.md), [capability buffers](../testing/capability-handle-buffer-memory.md), [Audit owners](../testing/audit-connected-memory.md) and [local-service registry retirement](../testing/local-service-registry-retirement.md) |
| Reopen protected state with retained local payloads | [Startup verification and state replacement](../architecture/blob-model.md#ownership-and-retention) and [local custody package](../../crates/latent-local-blobs/README.md) |
| Publish a transaction event to JetStream | [Signed deferred publication](../development/deferred-jetstream.md) and [incoming trigger availability](../runtime/nats-triggers.md#transactional-inbox-status) |
| Inspect a command's deferred effect from a browser or CLI | [Original key, effect selector and history pages](../operations/transaction-recovery.md#inspect-the-commit-and-effect-separately) |
| Prepare a protected outbound-stream installation | [Operator workflow](../runtime/outbound-stream-operator.md), [accepted design](../reference/standalone-streams.md) and [kernel accounting](../runtime/outbound-stream-kernel-accounting.md); design acceptance does not enable a production provider |

## Runtime and state boundaries

Ordinary library APIs still need compatible imports, finite resource owners and
an explicitly supported runtime profile. Capturing a package is not proof that
every API in it runs. Consult [library compatibility](../component-development/library-compatibility.md)
and the language guide before choosing threading, timers, sockets or HTTP.
The Rust standard runtime, TypeScript runtime, Java continuation profiles and
.NET clock/resource paths have different executed coverage and remaining work.

The matrix is a versioned evidence snapshot, not a live feature switch. Later
profile-specific records include [finite managed Task waits](../testing/dotnet-finite-task-waits.md),
[TypeScript Buffer qualification](../component-development/typescript-buffer-qualification.md)
and [canonical JoinState accounting](../component-development/canonical-async-join-state-accounting.md).
Read their actual source identities rather than combining independent receipts
into a claim that every current runtime/profile combination passed.

The maintained Wasmtime source now includes selected allocation-admission hooks;
the engine source cohort is part of compatibility identity alongside its version.
Current source selects Wasmtime 48.0.11 and redb 5.0.1. The
[toolchain table](../development/toolchain.md#selected-versions) owns exact pins;
the persisted state decoder label remains a separate compatibility contract.
Capability handles, output bytes, native work and audit buffers may retain original
owners after a guest returns or its Store is destroyed. Logical completion never
refunds backing that is still physically retained. The [resource budget guide](../runtime/resource-budgets.md)
distinguishes these owners from terminal consumption reports.
Selected host paths also admit actual future/factory/callback and scheduler
backing before allocation or publication, including empty-payload operations.
Cancellation, park/wake and timer readiness arbitrate on the original owner;
uncertain queue/result settlement cannot manufacture successful retirement.

Transactional applications select `lsf-host-abi-phase4-v1` explicitly. They need
the configured protected store, signed transaction companion, namespace and
current operation/result/effect permissions. Installing compiler inputs does
not install these node owners. Existing stateless applications retain their
stateless profile; portable Windows testing does not provide transaction storage.

Do not point current source at an older state directory and assume it can be
upgraded. Follow the selected [storage profile](../architecture/state-and-effects.md#incoming-identity-formats-and-linked-retention)
and [protected checkpoint contract](../development/transaction-checkpoint.md).
The container backup helper's fixed roots do not establish Phase 4 restore
custody or include every possible external checkpoint location.
Supported upgrades preserve pending commands and effects; code rollback does
not roll back business state or external actions. Older-history restore preserves
business incarnation, advances the [recovery epoch](../architecture/namespace-history-epochs.md)
and keeps dispatch paused pending reconciliation.

## Check a development build

The [compatibility catalogue](../compatibility-catalogue/README.md) compares
dependency, HTTP, runtime and socket profiles. The [packaged workflow](../development/packaged-developer-qualification.md)
distinguishes actual application builds from transferring a dependency graph
and running a prebuilt portable component. Native Windows portable tests do
not install a Windows production node.

For protected state, follow the [installed transaction workflow](../development/installed-transaction-rpc.md)
and [recovery guide](../operations/transaction-recovery.md). See the
[roadmap](../roadmap.md) for remaining state, cluster and workflow work.
