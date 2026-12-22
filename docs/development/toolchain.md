# Toolchain and reproducibility baseline

The workspace uses the exact versions in [the tool manifest](../../tools/toolchain.toml) and the root Cargo lockfile.

See the [build foundation](build-foundation.md) for generated sources, checks and clean builds.

## Selected versions

| Area | Version | Purpose |
| --- |-------------------------------------:| --- |
| Rust toolchain | 1.97.1 | Default formatter, compiler, Clippy, tests, code generation, and component build |
| Rust MSRV | 1.95.0 | Oldest compiler checked for all native workspace targets |
| Rust binding-check target | `wasm32-wasip2` | Compile generated Rust guest bindings against Preview 2 |
| Rust component-core target | `wasm32-unknown-unknown` | Build self-contained cores before explicit componentization |
| Tokio | 1.55.0 | Fixed node runtimes, async adapters, and explicit test runtimes |
| Prost | 0.14.6 | Generated Protobuf message implementation |
| Tonic / `tonic-prost` | 0.14.11 / 0.14.11 | Generated RPC clients, servers, and Prost codec |
| `tonic-prost-build` | 0.14.11 | Build-time Rust generation from every authoritative `.proto` |
| Hyper | 1.13.1 | Native HTTP/OCI clients and optional Rust SDK HTTP/2 transport |
| `protoc-bin-vendored` | 3.3.0 | Pinned cross-platform `protoc`; no ambient compiler lookup |
| `tokio-rustls` | 0.26.6 | Direct TLS adapter dependency |
| Tracing / tracing-subscriber | 0.1.45 / 0.3.24 | Structured instrumentation baseline and compile probe |
| Wasmtime | 48.0.12 | Maintained source package with selected value/native-allocation hooks; exact cohort participates in runtime identity |
| redb | 5.0.1 | Protected host-state engine; the retained record-layout identifier is a separate format contract |
| `wasmparser` | 0.264.0 | Direct component binary validation; the threading source profile uses 0.264.0 alongside its matching encoder, and WIT tooling retains separately locked parser dependencies |
| `wasm-encoder` | 0.264.0 | Component fixtures; `waitable_set_wait(memory)` retains the zero immediate used by the pinned runtime |
| `wit-parser` | 0.264.0 | Direct WIT parsing and component decoding; guest tooling retains its separately locked parser dependencies |
| `wit-bindgen` Rust macro | 0.64.1 | Rust guest bindings generated from WIT |
| `wit-bindgen-cli` | 0.62.0 | Separately pinned C/C#/Java and canonical ABI source fixtures |
| Serde / `serde_json` | 1.0.230 / 1.0.157 | Rust contract serialization |
| TOML | 1.2.3 | Configuration parsing and serialization |
| BLAKE3 / SHA-256 | 1.8.9 / 0.11.3 | Cache/prepared identity and artifact digest verification |
| Clap / `tempfile` | 4.6.10 / 3.27.0 | CLI surfaces and test-only temporary storage |
| `libc` | 0.2.192 | Unix audit and sandbox support, standard Rust project template and stack transformer |
| `rustix` | 1.1.7 | Host system calls, native VM fixture and standard Rust project template |
| Rust owned-worker profile | `wit-bindgen` 0.63.0, `rustix` 1.1.6, `libc` 0.2.191 | [Separate offline graph](../component-development/rust-authoring.md#captured-allocation-on-a-logical-worker) for the authenticated executor objects |
| `wasm-tools` | 1.256.0 | WIT parsing, validation, componentization, and interface extraction |
| Buf | 1.75.0 | Protobuf linting and independent descriptor-set generation |
| Python / `jsonschema` | 3.13.17 / 4.26.0 | Repository and Draft 2020-12 schema validation |
| Go / Node / TypeScript / .NET | 1.27.5 / 24.22.3 / 7.1.2 / 8.0.428 | Cross-language interfaces and bounded native clients |
| Eclipse Temurin JDK | 25.0.5.1+2 | Java SDK build and runtime qualification; Java 25 minimum runtime |
| Gradle (optional Java build) | 9.9.3 | Java 25-compatible Gradle path; distribution SHA-256 pinned in `tools/toolchain.toml` |
| Zig / Clang / C target | 0.16.0 / 21.1.0 / `x86_64-linux-gnu` | Pinned C11 header smoke test |

The Rust macro and installed CLI have separate pins in `tools/toolchain.toml`:
`rust.dependencies.wit-bindgen` selects 0.64.1, while
`contracts.wit-bindgen-cli` retains 0.62.0 for the existing generated fixtures.
The [0.63 migration](https://github.com/bytecodealliance/wit-bindgen/releases/tag/v0.63.0)
removes the Rust macro's `async` option. Maintained runtime WIT already declares
asynchronous functions; synchronous Core ABI adapters use `sync` overrides.
Retained generated-source comments and ABI fixture identities describe their
actual CLI generation and are not relabeled by a Rust crate update.

Workspace dependencies are exact requirements and workspace crates consume them with `workspace = true`. Cargo ignores SemVer build metadata in requirements, so TOML is pinned as `=1.2.3`; the resolved package may display `1.2.3+spec-1.1.0` in `Cargo.lock`.

Wasmtime is selected from `crates/vendor/wasmtime`, with original archive/file
identities and a separate LSF patch manifest. The workspace also patches bytes
for retained original-owner accounting. The standalone native VM fixture selects the same bytes source explicitly,
because independent Cargo workspaces do not inherit the root patch table.
The outbound-stream rustls package is a
separate selected dependency with its own parser derivation; its presence does
not enable host TLS. See [the engine boundary](../runtime/wasmtime.md) and
[stream qualification](../runtime/outbound-stream-qualification.md). Preserve
the exact source cohort and locks when reproducing a build; an upstream package
with the same version label is not interchangeable.

SHA-256 output arrays are formatted through the shared `HexDigest` byte formatter.
The `sha2` 0.11 update preserves the existing lowercase, zero-padded digest text
used by package identities, persisted records, audit receipts and cache keys.

## Shell completion tests

The Linux CLI completion suite executes generated scripts in Bash and Fish.
Install both shells before `cargo test -p latent --test completions`; on the
Ubuntu CI image, Fish is installed with `apt-get install fish`. The regression
also passes with Fish 3.6.0. No interactive shell profile is loaded or changed.
Generating Zsh or PowerShell output alone does not qualify its execution.

## Java 25 SDK baseline and migration

The Java SDK now targets Java 25, including generated protocol classes, tests
and packaged SDK classes. Java 21 cannot load the new SDK JAR. Consumers must
upgrade their application build/runtime to Java 25 before adopting it; changing
only the CI launcher while retaining `--release 21` is not this migration.
The minimum class-file runtime is Java 25, while repository qualification uses
the exact Temurin patch/build above. This does not qualify every later JDK,
Android or a Java guest runtime, and does not change the public SDK or wire API.

Set `JAVA_HOME` to that Temurin installation and put its `bin` first on `PATH`.
The standalone helper chooses `JAVA_HOME`, or resolves `java` from `PATH` when
it is unset, then uses that one installation's `javac`, `java` and `jar`.
A wrong explicit installation fails rather than falling back. Both the compiler's
own runtime and the runtime launcher must match the exact vendor and build;
only the Temurin `-LTS` suffix is normalized. Every probe retains its 30-second
limit. Gradle disables automatic discovery/downloads and uses `JAVA_HOME` with
the same exact identity check and explicitly selected execution launcher.

`tools/toolchain.toml` distinguishes runtime `25.0.5.1+2` from the exact
`actions/setup-java` selector `25.0.5+100000002.0.LTS`. Adoptium publishes this distribution identifier in the release metadata.
Do not substitute a floating major, omit the build metadata, or pass the
four-component runtime string as a SemVer selector. See the
[Temurin release](https://github.com/adoptium/temurin25-binaries/releases/tag/jdk-25.0.5.1%2B2)
and [Gradle compatibility matrix](https://docs.gradle.org/current/userguide/compatibility.html).
Gradle 9.9.3 is the pinned CI version; Java 25 requires Gradle 9.1.0 or newer.
CI verifies the distribution against the committed SHA-256 before extraction.

From the repository root, with the selected JDK and Python available:

```sh
python3 sdk/java-client/tools/java_toolchain.py check
python3 -m unittest tools.tests.test_check_tool_versions tools.tests.test_java_toolchain
python3 sdk/java-client/tools/generate_bridge.py --check
python3 sdk/java-client/tools/build.py test
python3 sdk/java-client/tools/build.py build
python3 sdk/java-client/tools/java_toolchain.py classes sdk/java-client/build/latent-java-client.jar
# Optional separate build path; JAVA_HOME must identify the selected Temurin JDK.
gradle --no-daemon -p sdk/java-client clean check
```

Standalone builds do not require Gradle or Maven. Both paths verify every SDK
class header as major 69, minor 0, rejecting empty outputs, Java 21 classes and
preview bytecode. Existing locked dependencies and generators are unchanged.
The small Python tests use mocked probes and synthetic class headers; they are
not evidence of Java compilation or a real-node transport run.

The existing SDK CI job executes Gradle and standalone semantic/transport/JAR
checks on `ubuntu-24.04` and retains `java-sdk-qualification-<source-sha>` with
source/JDK/Gradle/OS identities, logs, class-file checks and the standalone JAR
digest. The existing repository-contract job runs the Java participant in the
[separate-node provider workflow](../testing/sdk-provider-workflow.md), retaining
its receipts in the existing `phase-1-bounded-conformance-<source-sha>` artifact.
Use successful results from the same reviewed source revision; configuration
alone is not a qualification pass. Historical Java 21 release documentation and
retained Windows tests compiled with `--release 21` remain historical evidence,
not Java 25-targeted Windows qualification. No milestone or phase gate is added.

## Reproducibility boundary

CI uses `ubuntu-24.04`, not a floating runner label. Rust, contract tools, and language compilers are installed at the exact versions above. `tools/check_tool_versions.py` validates installed SDK compilers. Each SDK version probe has a 30-second timeout so a non-responsive local tool fails validation instead of blocking indefinitely. TypeScript is pinned in both `package.json` and `package-lock.json` and installed with `npm ci`.

Rust Protobuf generation uses `protoc-bin-vendored`; the build does not depend on a runner or workstation `protoc`. The exhaustive `api/proto/latent-api.protos` manifest and foundation validator prevent undeclared input drift. Generated RPC and WIT source is written only to Cargo `OUT_DIR` and is recreated from authoritative inputs on each clean build.

The echo build removes ambient Rust flags and target-directory overrides from child Cargo processes, disables incremental compilation, fixes release settings, uses the committed lockfile, builds a `wasm32-unknown-unknown` core, wraps it with the pinned `wasm-tools`, validates the result, and rejects interface drift. `make echo-capsule-reproducibility` performs two isolated clean builds and compares complete component bytes.

Compare component bytes on the same host and checkout with the same pinned tools. Cross-platform byte identity is outside this check.

## Clean-checkout validation

The supported reference environment is Linux or WSL. Install the selected toolchains, create the Python environment, then run:

```bash
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install --requirement tools/requirements.lock
make validate WORKSPACE_ROOT=target/make/toolchain-review
```

Use a clean tracked checkout and a fresh owned root under `target/`.
`make validate` runs source/documentation/CI contracts, shared Rust build/lint/helper
checks, contract fixtures and client SDKs. It prepares the fixed native stream
component with the pinned `wasm-tools`, builds the workspace and AOT inputs,
then compares discovery with workspace, doctest and signing results. A missing or stale `Cargo.lock`
fails locked commands. The [Make command guide](make-commands.md) describes focused
targets and the separate website validation path; this is not every CI or release gate.

See [CI ownership](../testing/ci-lanes.md), [offline validation](../testing/offline-trust.md) and the [operator walkthrough](standalone-quickstart.md#bounded-operator-workflow) for the corresponding checks.

The MSRV check is reproducible with:

```bash
rustup toolchain install 1.95.0 --profile minimal
cargo +1.95.0 check --workspace --all-targets --all-features --locked
```

Install the remaining contract tools at their selected versions, for example `cargo install wasm-tools --version 1.256.0 --locked` and Buf 1.75.0. The shared component encoder is pinned to 1.256.0. Beginning with 1.257.0 its private fixup layout changes, so newer releases cannot reproduce the authenticated thread-routing graph. The Rust toolchain file installs `rustfmt`, Clippy, `wasm32-wasip2`, and `wasm32-unknown-unknown`.

## Linux and evidence boundary

On Linux or WSL run `make validate`.

## Generated-output policy

The [Wasmtime security record](wasmtime-security-update.md) separates the current
pin from dated advisory scans and records native-loader/runtime upgrade requirements.

Handwritten Rust, WIT, Protobuf, JSON Schema, examples, and SDK sources remain authoritative. Generated build products normally live in Cargo `OUT_DIR`, `target/contracts/`, `target/capsules/`, and SDK compiler directories. The type-only codec fixture described below is an explicit checked-in exception:

- `crates/latent-rpc/build.rs` generates all Protobuf messages, clients, servers, and the embedded descriptor set;
- `crates/latent-component-bindings/build.rs` stages the aggregate runtime and echo WIT worlds and emits shared host/guest binding invocations;
- the maintained echo, containment, generic, and capabilities fixtures generate canonical ABI exports in their final guest crates from authoritative WIT;
- `tools/build_echo_capsule.py` emits the validated component, extracted interface, computed digest, generated manifest, typed `contracts.json`, `deployment.json`, `input.json`, and build receipt;
- `tools/stage_runtime_wit.py`, `wasm-tools`, and Buf emit validation artifacts under `target/contracts/`.

Executable capsule binaries and generated transport source are not checked in. The small `crates/latent-wasmtime/src/values/types.wasm` fixture contains Component Model type declarations for codec unit tests and is regenerated from adjacent `types.wat`. `tools/validate_contracts.sh` parses that source using pinned `wasm-tools`, compares the generated bytes with the checked-in fixture, and validates the result. This fixture check does not extend the historical echo reproducibility claim to other hosts or toolchains. The foundation validator continues to check authority boundaries, generation ownership, exhaustive Protobuf inputs, and the absence of superseded duplicate build scripts.

## Allocation boundary

Build and validation code starts compiler/validator subprocesses only when a command explicitly runs. Linking generated bindings creates no engine, store, listener, socket, process, service thread, execution cell, or service-owned async runtime. `latent-testkit::block_on` polls on the calling thread; `AsyncTestRuntime` is explicitly constructed for tests and uses Tokio's current-thread scheduler without a worker pool.

## Guest contract tools

The full contract gate also builds the Rust guest SDK examples and the C
canonical ABI fixture. Install the pinned `wit-bindgen` 0.62.0 CLI and Zig
0.16.0 alongside the existing Rust, Python and wasm-tools pins. On Linux x86_64,
`python3 tools/install_guest_bindgen.py "$HOME/.local/lsf-guest-tools"` installs
the SHA-verified upstream generator into a new directory; add that directory
to `PATH`. CI uses this same verifier and the existing pinned Zig setup action.
The installer refuses to overwrite an existing executable.

Generated source, components and observations stay under the selected target
root. See the [guest SDK workflow](../component-development/guest-sdk.md) for
build, signed admission and actual Rust/C runtime checks.
