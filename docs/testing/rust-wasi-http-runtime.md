# Selected Rust WASI HTTP runtime

Use this optional backend with the six WASI 0.2.12 interfaces used by
Waki and Golem. Start with the [client selection and required grants](../component-development/rust-authoring.md#selected-ordinary-wasi-http-clients).
A standard greeting has no network access.

## Runtime boundary

The [upstream source inventory](../../sdk/wasi-http-runtime/upstream-source.json)
pins the archive, source files, manifests and licenses for
[wasip2 1.0.4+wasi-0.2.12](https://docs.rs/crate/wasip2/1.0.4+wasi-0.2.12/source/).
The active I/O contract changes eight internal blocking declarations to
async to match the Rust bindings. The selected world exports HTTP, I/O
and monotonic clocks. It imports the typed HTTP provider, activation
runtime and monotonic clock.

The component shares the Pump, Owner, Timer and 64-slot ledger. The Rust
exchange checks EOF, drains an unread body and validates trailers. Keep
the chunk, body and header limits in effect across all calls.

Preserve repeated fields and child lifetimes. Reject non-UTF-8 fields,
reserved credentials and invalid framing at the typed boundary. Request
options support the defaults and `None` setters. Other phase timeouts
return errors. Constructing server responses or reading an unauthenticated
clock resolution traps. This client backend cannot open ambient sockets,
change TLS policy, reconnect or replay a request.

## Prepare and select the adapter

An explicit installation on Linux x86-64 runs one locked, offline Wasm adapter
compile after its SDK compiler dependencies are acquired:

```sh
python3 -B tools/rust_wasi_http_inputs.py --output /absolute/owned/http-runtime
```

The original receipt binds compiler/tool identities, whole producer source,
component/core bytes and the complete actual WIT graph. Producer source excludes
the unexecuted root/composition helpers; a consumer recipe separately binds
those exact current files. The receipt is a builder assertion, with publisher
authentication and signed qualification explicitly false.

An application retains normal captured Cargo dependency review and executable
input approval. Its original source WIT must explicitly import
`latent:http/streaming@0.3.0`, `latent:runtime/activation@0.1.0` and
`latent:clock/monotonic@0.1.0`. The maintained build accepts
`--http-runtime /absolute/owned/http-runtime`. Emitted WASI imports confer no
authority, and no version alias is installed.

This selected profile requires each public entry to declare its blocking effect
explicitly, for example `greet: async func(name: string) -> result<string, string>`.
Ordinary synchronous Rust implementations use the pinned normal generator option
`async: false`; this selects a synchronous Core ABI while retaining the async
function type in the embedded component metadata. It adds no executor, future or
transport to the application or either published client. A selected synchronous
public contract is refused with `rust-http-selected-explicit-async-export-required`.
The default non-HTTP authoring contract and generator selection are unchanged.

Installed Rust tools can explicitly capture that same prepared runtime during
nonpublishing bundle assembly:

```sh
python3 -B tools/build_dev_guest_tools.py --language rust \
  --output "$PWD/target/rust-http-tools" --python-prefix /usr/local \
  --rust-http-runtime /absolute/owned/http-runtime
```

The installer verifies the compiler, wasm-tools, producer receipt and
source inventory. The recipe selects the adapter only when the exact
package, version and world declare all three imports. Ordinary templates
and incomplete declarations use the standard builder.

The forwarding component must preserve each application core image,
public function kind and nominal type. Each call retains its result until
the private drain returns. Supported exports use finite unnamed values.
Named aggregates, resources and unsupported borrowed aggregates receive
a build diagnostic. Reject any remaining WASI or private imports and
undeclared authority before packaging.

## Verify an installed build

Run the [Rust WASI HTTP checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/workflows/rust-wasi-http-runtime.yml)
with `signed_clients` enabled to build the adapter and the five native tools
from the same checkout and exercise both external clients.

To run this locally on Linux x86-64, use a clean checkout, the prepared
adapter above and the workflow's pinned versions of Rust, Python, Zig,
`wasm-tools` and `wit-bindgen`. The isolated compiler needs Bubblewrap
with unprivileged user namespaces. In a shallow checkout, fetch the
comparison tree with
`git fetch --no-tags --depth=1 origin b606b1402961593dd918722a66fe293bfab9b319`.

```sh
work=$(mktemp -d)
cargo fetch --locked --target wasm32-unknown-unknown --target x86_64-unknown-linux-gnu
python3 -B tools/qualify_host_codec_native.py \
  --source-commit "$(git rev-parse HEAD)" --output "$work/native"
python3 -B tools/qualify_rust_wasi_http_runtime.py \
  --native-products "$work/native" --http-runtime /absolute/owned/http-runtime \
  --output "$work/signed"
```

The [signed runtime checks](../../tools/qualify_rust_wasi_http_runtime.py)
exercise separate tenant
authorizations, a missing grant, partial reads, cancellation and an
uncertain POST. Verify that no request is repeated. Observe provider
and process retirement, then make a fresh call from the other tenant.

For the [installed compiler check](../../tools/qualify_rust_wasi_http_installed.py),
also provide the pinned Zig archive and a shared CPython 3.13.17 installation.
Set `ZIG_ARCHIVE` to the archive path and `PYTHON_PREFIX` to the directory
containing `bin` and `lib`. Fetch the whole locked dependency set. The offline
SDK carries packages for every platform in `tools/rust_capsule.lock`,
including those the Linux build skips. The compiler runs in an isolated
namespace without the source checkout or network access.

```sh
cargo fetch --locked
python3 -B tools/qualify_rust_wasi_http_installed.py \
  --native-products "$work/native" --http-runtime /absolute/owned/http-runtime \
  --zig-archive "$ZIG_ARCHIVE" --python-prefix "$PYTHON_PREFIX" \
  --output "$work/installed"
```

The [limits checks](rust-wasi-http-limits.md) isolate memory, task and
timer budgets. The [input checks](rust-wasi-http-inputs.md) cover compiler
and composition inputs. Record the installed component identity and
actual call outcomes separately from either check.
