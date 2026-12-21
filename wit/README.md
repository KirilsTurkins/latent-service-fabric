# WIT contracts

WIT is the authoritative guest-facing contract layer for LSF capsules, platform capabilities, and component-to-component imports/exports.

Each directory is a separately versioned WIT package. The `latent:platform/capsule` world aggregates the platform contract surface across phases; declaring or granting an import does not make a provider available.

The base runtime supports `latent:context/context`, `latent:log/log`,
`latent:clock/monotonic`, and `latent:clock/wall`. The capability profile adds explicitly configured
service invocation, HTTP, blob, secret, event, random and telemetry providers.
Provider imports are rejected during preparation when unavailable. Signed package
and trust support does not install those providers or expand the supported ABI.
See the
[capability reference](../docs/runtime/capabilities.md) and
[supported value mapping](../docs/protocol/wit-values.md).

The V3 aggregate at `runtime-phase3-streaming` adds exact owned upload/body/chunk
resources in `latent:http/streaming@0.3.0`; both earlier aggregates remain
available. Other contracts may still use opaque activation-scoped identifiers.
See the [current host ABI matrix](../docs/runtime/host-abi-profile.md) and
[streaming resource contract](../docs/runtime/streaming-http.md).

The V4 aggregate at `runtime-phase3-blobs` also includes the owned immutable-blob
chunk interface. The separate `latent:web/application-service@0.1.0` world exports
the [buffered HTTP application contract](../docs/protocol/http-applications.md)
and imports trusted context. Its declaration installs no listener or provider.

The V5 aggregate at `runtime-phase3-activation` adds activation-owned runtime
operations and the separately gated network stream interface. Its recognized
interfaces do not install a language scheduler, socket provider or ordinary
standard-library adapter. The [activation runtime](../docs/runtime/activation-runtime.md)
and [stream profile](../docs/runtime/outbound-stream-profile.md) retain their
explicit installation and qualification boundaries.

The optional capability aggregates add one interface at a time.
[V6](platform/runtime-phase3-native/world.wit) adds native threads,
[V7](platform/runtime-phase3-http-phases/world.wit) HTTP phase timing,
[V8](platform/runtime-phase3-nonblocking/world.wit) nonblocking streams and
[V9](platform/runtime-phase3-named-ipv4/world.wit) named IPv4 addresses.
V5 remains the generic default. Check the [installation requirements](../docs/runtime/host-abi-profile.md#optional-host-profiles)
before importing a companion.

The distinct `runtime-phase4` world selects host-owned state/query and deferred
intent contracts. Use [transactional authoring](../docs/component-development/transactional-authoring.md)
with the exact signed companion and [installed runtime](../docs/development/installed-transaction-rpc.md).
Strict commands deny immediate external effects; an import declaration or
generated binding cannot provide namespace, result or dispatch authority.
