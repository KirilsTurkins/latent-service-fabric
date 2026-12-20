# Protobuf APIs

These files are the authoritative transport-neutral service definitions for the control plane, node registration, route distribution, trigger management, policy explanation, generic invocation, cancellation, and activation inspection.

Rust message types plus Tonic client and server surfaces are generated at build time by `crates/latent-rpc`. The generated Rust remains under Cargo `OUT_DIR`; it is never checked in beside the authoritative `.proto` files. `latent-api.protos` is the sorted, exhaustive input manifest used by both the build script and repository validator, so adding a `.proto` without adding it to generation fails validation.

WIT remains authoritative for typed component-to-component calls. The generic invocation API carries encoded payloads for tooling and gateways; generated RPC types do not implement service semantics.

[Capability audit and inspection](../../docs/runtime/capability-audit.md)
adds typed broker evidence to `AuditService` and bounded `CapabilityService`
list/explain methods. Inspection requires a configured broker/catalog source and
policy owner; explanatory responses never grant execution permission.

`latent-wire` implements the bounded invocation and management
adapters. See the [management service reference](../../docs/reference/management-services.md)
for typed release uploads, tenant authorization, atomic deployment generations,
pagination, node-operator inventory access, and explicit unsupported methods.
The optional `PublishReleaseRequest.package` alternative performs
[authenticated package admission](../../docs/reference/package-admission.md);
enforced nodes reject the retained trusted-local `artifact` alternative.
The additive [release lifecycle APIs](../../docs/reference/release-lifecycle.md)
add tenant-scoped status, revoke/retire, evidence renewal and bounded operation
receipts. Publication's optional operation precondition preserves existing
callers; actor identity still comes from the listener's trusted principal.
Management also exposes managed deployment operation receipts, scoped
durable audit queries and rollout/canary/promotion/rollback operations. See the
[operator workflows](../../docs/package-operations.md) and generated
management reference for exact current methods and recovery semantics.
Release, deployment and rollout RPCs require
[an exact publication](../../docs/reference/publication-api.md).
Invocation receipts and audit entries record the selected source IDs.
The wire number and name of the component-only request field remain
reserved. Component fields in output receipts identify checksums.
The [standalone Linux node](../../docs/reference/standalone-node.md) serves this
subset through a bounded loopback listener with configured credentials.
[HTTP trigger management](../../docs/reference/http-triggers.md)
implements scoped Apply/Get/List/Delete and operation lookup on this listener.
It requires exact publication, deployment revision and object-generation pins.
The [componentless web methods](../../docs/reference/management-services.md#web-publication-and-preparation)
add exact web publication/lifecycle control and one bounded shared preparation
wait. These methods preserve the legacy release protocol and never turn a web
receipt or digest into capsule admission authority.
The optional [shared HTTP/TLS application listener](../../docs/reference/http-ingress.md)
serves explicitly installed application and static-web routes. NATS triggers
retain their separately configured embedding; declaring a trigger type does not
install an adapter. Clustered registration/watch remains a later delivery.

The compatibility record for the original wire profile and checked-in descriptor contract are in [`docs/protocol/contract-requirements.md`](../../docs/protocol/contract-requirements.md) and `phase1-descriptor-contract.json`, which is validated from a Buf-built `FileDescriptorSet` by `tools/validate_phase1_descriptor.py`.

The negotiated transaction profile is defined in
`latent/transaction/v1/transaction.proto` and the management state API is in
`latent/control/v1/state.proto`. The descriptor also adds the state resource
class at audit enum number 11. Existing fields, methods, reservations and enum
numbers retain their meaning. See the [transaction contract](../../docs/protocol/transactions.md)
for command identity, retained outcomes, version preconditions and recovery.

The [installed transaction runtime](../../docs/development/installed-transaction-rpc.md)
implements command/query and state management only when the original protected
store, signed operations, namespace and policies are installed. Dispatcher
inspection and preconditioned controls use the same original effect authority;
they do not grant provider access or establish an external outcome. Current
[native recovery qualification](../../docs/testing/installed-transaction-recovery.md)
keeps terminal/pending and packaged acceptance separate from generated APIs.
