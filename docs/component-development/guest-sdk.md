# Guest SDK capability reference

Use the current engine and compiler pins in the
[toolchain baseline](../development/toolchain.md#selected-versions).
Earlier qualification receipts retain their original engine and source identities;
the [security update record](../development/wasmtime-security-update.md) explains
prepared-artifact invalidation across engine changes.

For your first application, follow [Creating a capsule](creating-a-capsule.md).
It has one shared workflow and selectable examples for all six languages. This
reference explains the SDKs' capability types, ownership and runtime limits.
To use code from another project, start with [Add a library to your capsule](application-dependencies.md#add-a-library-to-your-capsule).
It covers the native declaration, lock review, offline build, runtime grants,
and checks on the deployed handler for all six languages.
The [dependency compatibility report](library-compatibility.md) distinguishes
final import checks, missing runtime support and observations that still need
actual execution evidence.
The [packaged resource profile](packaged-resources.md) defines immutable declared
bytes, bounded logical paths and source/dependency/package identity checks.
The [server source contract](server-source.md) defines finite listener-free
endpoint declarations and authenticated trigger selection; language lowering
and real ingress qualification remain explicit per-profile requirements.

The explicit [transactional aggregate authoring path](transactional-authoring.md)
adds scoped state/query and deferred intent facades for all six guest languages.
It selects `lsf-host-abi-phase4-v1` and captures an exact `TransactionBinding`
companion. Stateless authoring remains the default. Run the
[six guest checks](../testing/guest-runtime-checks.md#verify-a-stateful-change-across-the-six-guests)
to verify execution and cleanup on Linux. Check [external clients](../testing/installed-transaction-recovery.md#recover-with-all-six-external-sdks)
separately against the installed node.

Rust transaction projects select the `latent-guest` feature `transaction`, which
enables the exact transaction guest bindings. The maintained transactional
template captures this selection in its Cargo manifest and authoring validation.
The default SDK leaves these bindings disabled. `latent-component-bindings`
also exposes `guest-activation` for the separate activation world; a Wasm guest
selects either the activation `capsule@0.5.0` world or the SDK-only
`transaction-bindings@0.5.0` staging world. The binding generator gives the
transaction SDK this private metadata world while keeping the public Phase 4
WIT profile and transaction host ABI unchanged. These build selections confer
no installed state, provider or invocation authority.

[Packaged application development](../start/application-development.md)
is the starting point for installing their compilers and creating a project.
[Rust `latent-guest`](../../sdk/rust-guest/README.md) provides the Rust owners.
The [C guest SDK](../../sdk/c-guest/README.md) provides explicit allocation and
async ownership helpers over generated canonical ABI bindings.
The [Go guest SDK](../../sdk/go-guest/README.md) adds typed capability packages
with shared owner state, explicit close and no finalizer-driven release. Its
runtime needs separately granted LSF clocks and entropy, including for pure
application functions. See its guide for exact compiler and dependency pins.
The [TypeScript guest SDK](../../sdk/typescript-guest/README.md) generates typed
WIT imports/exports and supplies affine resource owners with explicit close.
Its SpiderMonkey heap belongs to one activation; no Node process, timer loop,
ambient WASI or initialized dormant heap is introduced.
The [C# guest SDK](../../sdk/dotnet-guest/README.md) uses pinned NativeAOT LLVM,
typed WIT bindings and explicit disposable resource owners. Only its monotonic
GC clock is granted as runtime authority; no CLR process or dormant heap remains.
External client interfaces in Go, TypeScript, Java, .NET, C and Rust are separate
from guest execution profiles. They do not establish general Go/JVM/.NET/JS guest
support or a Node.js/WASI environment inside an LSF activation.

## Library runtime and network profiles

The common wrappers below cover direct SDK calls. A library using ordinary
threads, timers or sockets also needs a compatible [runtime](runtime-capabilities.md).
Follow [network access](../how-to/choose-network-access.md) to choose between
typed HTTP and TCP. Check the [host profile](../runtime/host-abi-profile.md#optional-host-profiles)
for native threads, per-operation HTTP timers, polling or named addresses.

## Exact toolchain and host surface

Use the pins in [tools/toolchain.toml](../../tools/toolchain.toml): Rust 1.97.1,
the Rust `wit-bindgen` macro 0.63.0, the separately pinned CLI generator 0.62.0, `wasm-tools` 1.256.0, Python 3.13.17 and Zig 0.16.0 for C.
Rust guests target `wasm32-unknown-unknown`. The C reactor uses Zig's libc and
64 KiB stack without importing WASI. The node and compiler use the workspace-pinned
Wasmtime engine. The maintained capability examples below generate
`latent:platform/capsule@0.4.0` (host profile V4). The separately selected V5 and
transaction worlds are described in the [host ABI matrix](../runtime/host-abi-profile.md);
this example profile does not install those additional providers.
Each example imports only the capability it needs; the service callee has none.

| SDK module | Exact WIT interface | Ownership and failure contract |
| --- | --- | --- |
| `http` | `latent:http/client@0.2.0` | One bounded buffered call; owned response, exact typed error, no retry. |
| `streaming` | `latent:http/streaming@0.3.0` | Owned upload/body/chunk resources. Drop aborts I/O or releases the chunk; finish/abort consumes the owner. |
| `blob` | `latent:blob/blob@0.2.0` | Private writer/reader handles with async close/seal; owned chunks materialize once. |
| `secrets` | `latent:secrets/reader@0.1.0` | One zeroizing byte owner, borrowed access, exact read error. Copies made by applications have their own lifetime. |
| `events` | `latent:events/publisher@0.2.0` | Exact broker receipt or typed error, including uncertainty. No durable outbox, consumer-processing promise or retry. |
| `service` | `latent:service/invoke@0.1.0` | Exact returned, declared-domain and platform outcomes with host-controlled descendant budgets. |
| `random` | `latent:random/random@0.1.0` | Exact bounded entropy operations and errors. |
| `metrics` | `latent:telemetry/custom@0.1.0` | Bounded configured instruments and labels; no implicit series or exporter. |

Context, log and monotonic/wall clock bindings also re-export their authoritative
interfaces. The obsolete blob 0.1 interface is not an SDK wrapper. Import
recognition is separate from provider installation and per-activation authority.
There is no grant constructor, global provider, hidden worker or automatic retry.

Blob writer/reader handles are primitive WIT values, so Rust `Drop` cannot call
their asynchronous close. Use explicit `close` or consume a writer with `seal`.
Abandonment remains charged to the original activation until host cleanup; the
SDK does not report an early refund. HTTP and blob chunks are real Component
Model resources and use generated destructors. A retained chunk keeps its own
charge after its reader/body is closed. `Chunk::bytes(self)` consumes the wrapper.

Cancellation and deadlines remain host-controlled. Stopping a wait cannot prove
an external effect did not happen. Existing synchronous secret WIT has only
not-found, permission-denied, expired and unavailable: cancellation can produce
`Unavailable` before activation interruption wins. The wrapper preserves that
contract and does not invent a success, cancellation disposition or retry.

## Build, inspect, sign, admit and execute

On the maintained Linux conformance environment, install the pinned tools and
run from the repository root:

```sh
python3 tools/build_guest_capsules.py --output "$PWD/target/guest-capsules"
LSF_GUEST_CAPSULES="$PWD/target/guest-capsules" \
  cargo test -p latent-wasmtime --test guest_sdk --locked -- \
    --ignored --nocapture --test-threads=1
```

The driver builds nine maintained Rust examples under
[tools/toolchain-smoke/examples](../../tools/toolchain-smoke/examples): buffered
HTTP, streaming HTTP, blob, secrets, events, random, metrics, service caller and
callee. It also compiles equivalent C capability peers. Each output directory contains the
actual component, exact capsule/contract metadata, locked WIT,
`package-source.json` and `build-observation.json`. The manifest enables only the
selected import and needed resource dimensions. It requests no durable effects,
threading, snapshots or fusion. Outputs remain temporary, not source artifacts.

The [admission helper](../../crates/latent-wasmtime/tests/guest_sdk/package.rs)
checks the completed build marker and source inventory, then uses the production
capsule packager with an embedded bounded inventory. Ephemeral test publisher and
builder keys sign the exact package and observed component. Production verifiers
check both signatures and current policy before `open_enforced` catalog admission.
The inventory describes these package inputs; it does not assert a complete
transitive dependency inventory. The helper contains no fixed private keys,
trusted-local admission switch or injectable eligibility proof.

The separately approved [guest build profiles](../reference/build-provenance.md#guest-build-recipes)
identify explicit worktree inputs. Their revision is a source-inventory hash,
not a Git commit claim. Existing echo builder approvals do not authorize them.
For an application, inspect its package and configure real publisher/builder
policy, revocations and tenant admission through the
[package workflow](packaging.md). Test keys and fixture policies grant nothing
to a running deployment. Arbitrary build recipes need their own reviewed profile.

## Least-privilege deployments and executable checks

The integration compositions below contain the actual checked deployment,
policy and provider-binding documents. They bind the admitted publication and
tenant at setup, instead of copying a stale digest into a runnable example.

| Capability | Exercised deployment/policy configuration | Runtime checks |
| --- | --- | --- |
| Buffered HTTP | [HTTP fixture](../../crates/latent-wasmtime/tests/http/fixture.rs), one local test origin and `/allowed` path | GET/HEAD/POST, owned payload and denied path. |
| Streaming HTTP | [Streaming fixture](../../crates/latent-wasmtime/tests/streaming_http/fixture.rs), bounded local origin | Verified EOF, repeated trailers, body abandonment and chunks surviving body drop. |
| Blobs | [Blob fixture](../../crates/latent-wasmtime/tests/local_blobs/fixture.rs), tenant `tests`, namespace `private` | Rust/C close, abandonment, stale handles, C repeated materialization, queued cancellation and reuse. |
| Secrets | [Secret fixture](../../crates/latent-wasmtime/tests/local_secrets/fixture.rs), explicit logical references | Value ownership, provider-only/foreign references, expiry, cancellation and recovery. |
| Events | [Event fixture](../../crates/latent-wasmtime/tests/nats_events/fixture.rs), exact mapped topic | TLS protocol peer, acknowledged/uncertain results, denial, exactly one publication attempt. |
| Service calls | [Node fixture](../../crates/latent-wasmtime/tests/local_service/fixture.rs), exact caller/callee publications and isolated-local binding | Real node admission, declared errors, target denial, descendant charges and reused cells. |
| Random | [Random fixture](../../crates/latent-wasmtime/tests/random/fixture.rs), explicit entropy capability | Byte/scalar APIs, invalid length and reuse. |
| Metrics | [Metrics fixture](../../crates/latent-wasmtime/tests/metrics/fixture.rs), four configured instruments | Each metric kind and typed invalid-name failure. |

Most tests use the actual Wasmtime backend and broker/provider owners directly;
the service pair also traverses the activation manager and deployment store.
The event peer is a bounded TLS JetStream protocol fixture, not a live broker
benchmark. Provider-specific suites retain their separate conformance coverage.
These small tests make no performance or hostile-production qualification claim.

## Generated-source drift and CI

`tools/build_guest_capsules.py` regenerates the exact aggregate Rust and C
bindings and compares their hashes with
[tools/guest_bindings.lock.json](../../tools/guest_bindings.lock.json).
An intentional WIT/generator change requires review and an explicit
`--update-bindings` run. The examples map imports to the same generated Rust
types and C builds against the generated headers.

The full-profile Repository contracts CI job installs the SHA-verified binding
generator, compiles all examples and runs the signed guest suite. Docs-only CI
selection remains unchanged. No generated source dump, private key or large
benchmark report is committed or uploaded by this guest gate. `--skip-c` is a
local Rust iteration option; it is not the complete conformance gate.
