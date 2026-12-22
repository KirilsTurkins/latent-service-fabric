# Rust compiler and runtime profile

Use `lsf new hello --lang rust` for [a small application](../start/application-development.md).
Edit the Rust library and Cargo project. For a second example,
[implement a typed quotation service](../learn/application-recipes.mdx).
The commands below explain [expanded projects](creating-a-capsule.md)
and the compiler profile behind the packaged tools.

## Run the tutorial unit tests offline

Only run trusted Rust code on your host. For a greeting, word-count or
shipping project from `dev init`, use the matching installed Rust toolkit in
Linux x86-64 or a Linux shell inside WSL. Set `RUST_TOOLS` to the installation
directory and `RUST_PROJECT` to the directory with `latent.project.json`.

```sh
rust_sdk() { "$RUST_TOOLS/sdk/bin/python" -I -B "$RUST_TOOLS/recipe/tools/rust_capsule.py" "$@"; }
rust_sdk host-test "$RUST_PROJECT"
# In the shipping starter, select one test by name.
rust_sdk host-test "$RUST_PROJECT" --filter quotes_standard
```

This runs `cargo test --offline --locked --lib` in a temporary project copy
using the installed Cargo, compiler, host linker and starter registry.
It prints the Rust test output and returns Cargo's exit code. For example,
changing the first expected shipping quote from 650 to 651 reports the
assertion in `src/lib.rs` and exits with 101. Restore 650 and rerun the test.
Source paths are relative to `app/`. Host tests can access your machine and
are never run automatically by build, watch or deployment. Test the packaged
component and the running node separately. Projects with captured third-party
dependencies are outside the starter command's scope.

This reference is for compiler integration, custom package signing and direct
node admission. The complete source recipe is retained here for developers who
need to work below the packaged workflow.


Create an independent Cargo project, edit its typed contract, and run its signed
package on a local node. Your application lives outside the LSF checkout and
uses a pinned copy of the maintained guest SDK.

For application dependencies, exact lock review and the maintained test/watch
commands, see [Rust application library inputs](rust-library-authoring.md).

The ordinary recipe below keeps its selected stateless profile. Explicit
[standard-runtime builds](../../sdk/rust-standard-runtime/README.md) and the
[WASI HTTP runtime](../testing/rust-wasi-http-runtime.md) have separate inputs,
selection and source-bound finite evidence. The [runtime matrix](runtime-capabilities.md)
distinguishes those paths from the remaining general thread/executor/reactor
work. Adding a Cargo dependency does not select a runtime or install authority.

Use Linux, Python 3.13.17, Rust 1.97.1, wasm-tools 1.256.0 and wit-bindgen-cli
0.62.0. The maintained Rust macro dependency is independently pinned to 0.64.1;
the CLI pin preserves the existing generated-source profiles. Follow the [toolchain setup](../development/toolchain.md), install
`tools/requirements.lock` in your Python environment, and run these commands
from the LSF repository root. The build tools are compiled once:

```sh
rustup target add wasm32-unknown-unknown
python3 tools/install_guest_bindgen.py "$PWD/target/guest-tools"
export PATH="$PWD/target/guest-tools:$PATH"
cargo build --locked -p latent -p latentd --bins \
  -p latent-packaging --example package --example capsule_contracts \
  -p latent-policy --example capsule_authoring
```

The binding installer needs a fresh output path. If it is already installed,
keep that directory on `PATH`. Run the following Bash blocks in one terminal.

## 1. Create a project

```bash
set -euo pipefail
umask 077
LSF_CHECKOUT=$PWD
BIN="${CARGO_TARGET_DIR:-$PWD/target}/debug"
export LSF_RUST_PROJECTS="${LSF_RUST_PROJECTS:-$(mktemp -d "${TMPDIR:-/tmp}/lsf-rust-projects.XXXXXXXX")}"
python3 tools/rust_capsule.py new "$LSF_RUST_PROJECTS/my-greeting" --template greeting
```

Open `my-greeting/src/lib.rs` and `my-greeting/wit/world.wit`. They contain the
complete [greeting example](creating-a-capsule.md#1-a-greeting-capsule), including
its normal Rust function and generated component export. Its contract is:

```wit
greet: func(name: string) -> result<string, string>;
```

The generated project includes `Cargo.lock`, the authoritative WIT, a pinned
SDK under `vendor/lsf`, and `capsule-project.json`. Edit your `src` and `wit`
files and update the selected world in `capsule-project.json` when renaming
the contract. Keep the SDK files unchanged. The build rejects SDK drift,
unversioned dependencies, path escapes and unsupported contract shapes.

The `word-count` and `shipping` templates reuse the complete implementations
in [Creating a capsule](creating-a-capsule.md). Choose another project directory
and replace `greeting` in the creation command with either template name.
`http-status` adds a typed, asynchronous HTTP call; its import still needs an
installed provider and an explicit deployment grant. Creating a project grants
no network access.

Select `transactional-aggregate` for the transaction, fresh-query and deferred-intent recipe. Its [shared authoring guide](transactional-authoring.md) covers the captured profile, schema, binding companion and required node authority. The host owns commitment, and signed transaction execution has its own qualification matrix. The tutorial below retains its existing stateless profile.

## 2. Build and package the project

```bash
python3 tools/rust_capsule.py build "$LSF_RUST_PROJECTS/my-greeting" \
  --output "$LSF_RUST_PROJECTS/greeting-build" \
  --contracts-tool "$BIN/examples/capsule_contracts" \
  --packager "$BIN/examples/package" \
  --repository https://github.com/KirilsTurkins/latent-service-fabric
```

Use your own public repository URL for an application you maintain. That label
does not authenticate its source. The builder captures the actual project
files, checks generated SDK bindings, builds the component, derives contracts
from WIT, and inspects the package. `BUILD-COMPLETE.json` appears only after all
steps succeed. Use a fresh output directory for each new attempt.

The output includes `component.wasm`, `capsule.json`, `contracts.json`,
`wit-lock.json`, `deployment.json`, `package/` and `build-observation.json`.
Full-width WIT integers retain their original types; application errors remain
`result` values. Unsupported WIT types fail explicitly during contract derivation.

## 3. Sign for this local experiment

The following signer creates short-lived publisher and builder keys in memory,
signs this exact build, and writes a policy for a new isolated node. It also
adds an inventory of the package's component and WIT inputs. It does not assert
a complete transitive dependency inventory. The keys never enter the compiler.

```bash
"$BIN/examples/capsule_authoring" demo-sign "$LSF_RUST_PROJECTS/releases" \
  "$LSF_RUST_PROJECTS/greeting-build"
```

This policy lasts for this experiment and accepts only the captured source and
builder recipe. For a maintained deployment, use your organization's publisher,
builder and revocation policies through the [package workflow](packaging.md).
Finish the steps below within 30 minutes of signing; otherwise sign into a new
directory and start a new experiment.

## 4. Start a node with enforced admission

This node listens on an automatically selected loopback port. Its random client
credential stays in private files. It verifies both package signatures and the
builder policy before admitting a release.

Download this step's script, then run it in the same terminal. You can expand
the script to inspect the commands first.

<!-- lsf-download: rust-authoring-1.sh -->

```bash
mkdir "$LSF_RUST_PROJECTS/node" "$LSF_RUST_PROJECTS/results"
python3 - <<'PY'
import json, os, secrets, shutil
from pathlib import Path
root = Path(os.environ["LSF_RUST_PROJECTS"])
shutil.copyfile(root / "releases/policy.json", root / "node/policy.json")
token = secrets.token_urlsafe(32)
node = {
    "formatVersion": 1, "nodeId": "rust-learning-node", "dataDirectory": "data",
    "bind": "127.0.0.1:0", "securityProfile": "local-experimental-v1",
    "supplyChain": {"mode": "enforced", "policyFile": "policy.json", "clockLeaseSeconds": 5},
    "execution": {"maximumWallTimeMillis": 5000},
    "credentials": [{"token": token, "subject": "rust-learner", "tenant": "examples", "role": "operator"}],
}
with (root / "node/node.json").open("x") as output:
    json.dump(node, output)
PY
"$BIN/latentd" check-config --config "$LSF_RUST_PROJECTS/node/node.json"
"$BIN/latentd" serve --config "$LSF_RUST_PROJECTS/node/node.json" \
  >"$LSF_RUST_PROJECTS/node/status.jsonl" 2>"$LSF_RUST_PROJECTS/node/diagnostics.jsonl" &
RUST_NODE_PID=$!
stop_rust_node() {
    if [[ -n "$RUST_NODE_PID" ]]; then
        local pid=$RUST_NODE_PID result=0
        RUST_NODE_PID=
        kill -TERM "$pid" 2>/dev/null || true
        for ((attempt=0; attempt<100; attempt++)); do
            if ! kill -0 "$pid" 2>/dev/null; then break; fi
            sleep 0.05
        done
        if kill -0 "$pid" 2>/dev/null; then kill -KILL "$pid" 2>/dev/null || true; result=1; fi
        wait "$pid" || result=1
        return "$result"
    fi
}
trap 'stop_rust_node >/dev/null 2>&1 || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 - <<'PY'
import json, os, time
from pathlib import Path
root = Path(os.environ["LSF_RUST_PROJECTS"])
deadline = time.monotonic() + 30
while True:
    lines = (root / "node/status.jsonl").read_text().splitlines()
    if lines:
        endpoint = json.loads(lines[0])["endpoint"]
        break
    if time.monotonic() >= deadline:
        raise SystemExit("Node did not start; inspect node/diagnostics.jsonl")
    time.sleep(0.05)
token = json.loads((root / "node/node.json").read_text())["credentials"][0]["token"]
client = {"formatVersion": 1, "defaultProfile": "local", "profiles": [{
    "name": "local", "endpoint": "http://" + endpoint, "tenant": "examples", "token": token,
    "connectTimeoutMillis": 1000, "rpcTimeoutMillis": 5000,
}]}
with (root / "client.json").open("x") as output:
    json.dump(client, output)
PY
rust_cli() { "$BIN/latent" --config "$LSF_RUST_PROJECTS/client.json" --output json "$@"; }
rust_cli node get rust-learning-node >"$LSF_RUST_PROJECTS/results/node.json"
```

Run `source "$HOME/Downloads/rust-authoring-1.sh"`.

## 5. Publish, deploy and invoke

Publishing returns an exact publication identity. Put that identity into the
generated deployment before applying it:

Download this step's script, then run it in the same terminal. You can expand
the script to inspect the commands first.

<!-- lsf-download: rust-authoring-2.sh -->

```bash
rust_cli release publish-package "$LSF_RUST_PROJECTS/releases/my-greeting/package" \
  --evidence "$LSF_RUST_PROJECTS/releases/my-greeting/evidence/index.json" \
  --operation-id publish-my-greeting --expected-generation 0 \
  >"$LSF_RUST_PROJECTS/results/published.json"
python3 - <<'PY'
import json, os
from pathlib import Path
root = Path(os.environ["LSF_RUST_PROJECTS"])
deployment = json.loads((root / "releases/my-greeting/deployment.json").read_text())
published = json.loads((root / "results/published.json").read_text())
deployment["spec"]["publication"] = published["data"]["operation"]["publication"]["id"]
with (root / "results/deployment.json").open("x") as output:
    json.dump(deployment, output)
PY
rust_cli deployment apply "$LSF_RUST_PROJECTS/results/deployment.json" --expected-generation 0 \
  >"$LSF_RUST_PROJECTS/results/deployed.json"
printf '["Ada"]\n' >"$LSF_RUST_PROJECTS/results/input.json"
rust_cli invoke --service examples/my-greeting --route my-greeting \
  --contract examples:greeting/api@1.0.0 --function greet --activation-id my-greeting-valid \
  --input "$LSF_RUST_PROJECTS/results/input.json" >"$LSF_RUST_PROJECTS/results/answer.json"
rust_answer() {
    python3 - "$1" <<'PY'
import base64, json, sys
data = json.load(open(sys.argv[1]))["data"]
payload = data.get("payload") or data["declaredError"]["payload"]
print(base64.b64decode(payload["data"]).decode())
PY
}
rust_answer "$LSF_RUST_PROJECTS/results/answer.json"
printf '[""]\n' >"$LSF_RUST_PROJECTS/results/empty.json"
rust_cli invoke --service examples/my-greeting --route my-greeting \
  --contract examples:greeting/api@1.0.0 --function greet --activation-id my-greeting-invalid \
  --input "$LSF_RUST_PROJECTS/results/empty.json" >"$LSF_RUST_PROJECTS/results/error.json" || test "$?" -eq 3
rust_answer "$LSF_RUST_PROJECTS/results/error.json"
```

Run `source "$HOME/Downloads/rust-authoring-2.sh"`.

Expected answers are `[{"ok":"Hello, Ada!"}]` and
`[{"err":"Please enter a name."}]`. Exit code 3 is a declared application
error. Connection failures, exhausted budgets and guest traps have different
outcomes. Use a new activation ID for a new request; an uncertain mutation must
be inspected before any retry.

## 6. Clean up and continue

```bash
GENERATION=$(python3 -c 'import json,os; print(json.load(open(os.environ["LSF_RUST_PROJECTS"]+"/results/deployed.json"))["data"]["deployment"]["generation"])')
rust_cli deployment delete my-greeting --expected-generation "$GENERATION"
stop_rust_node
printf 'Saved project and results: %s\n' "$LSF_RUST_PROJECTS"
```

Your source and results remain at that path. Edit the greeting, create a new
build directory, and repeat signing and delivery to try a change. The
[delivery and recovery](../learn/deliver-and-recover-a-capsule.md) guide explains
update and recovery principles using a separate Rust tutorial project and node.
Follow that tutorial's prerequisites and variables when using its commands;
for this project, retain the build, signing and admission path above.

For capabilities, use the [guest SDK reference](guest-sdk.md). It covers buffered
and streaming HTTP, blobs, secrets, events, local calls, randomness and metrics,
including each wrapper's close/drop rules. An imported effect is allowed only
by host policy. Pending calls retain their budget until the host releases them;
dropping a future never proves an external effect did not occur.

If a build fails, inspect `BUILD-FAILED.json` and `logs/` in that attempt's output.
SDK binding drift means the SDK and generator pins disagree; do not edit the lock
to bypass it. A denied publication commonly means the policy expired, the exact
source approval differs, or an evidence file is missing. A denied HTTP call
requires checking the deployment grant, provider binding and allowed destination.


## Selected ordinary WASI HTTP clients

The optional [WASI HTTP runtime](../testing/rust-wasi-http-runtime.md) uses the
same captured developer-project build. Declare all three required HTTP,
activation and monotonic-clock interfaces in the selected world, and declare
its public entries explicitly `async`, for example:

```wit
greet: async func(name: string) -> result<string, string>;
```

A synchronous ordinary Rust implementation uses the pinned generator's
`async: false` option in `wit_bindgen::generate!`. The emitted component retains
the declared async function type; the application body and ordinary published
client calls remain synchronous. This selection installs no executor or host
grant. A synchronous public WIT entry is refused for the selected HTTP profile.
The default pure templates keep their original synchronous contract. Follow the
profile guide for preparation, explicit `--http-runtime` selection and current
qualification limits; generator controls alone do not establish HTTP execution.

## Numeric SMTP with the WASI socket profile

Use `rust-wasi-p2-tcp-v1` for dependencies that open numeric TCP sockets through the Rust
`wasm32-wasip2` standard library. The prepared component supplies the private WASI interfaces.
Authorize `https://latent.dev/build/rust-wasi-socket-capsule/v4` when installing a freshly
prepared numeric socket kit. The provider keeps the original read or write deadline across
bounded readiness observations. Existing v1, v2 and v3 kits use their original builder policies.
The signed application requests the platform stream, nonblocking stream, monotonic clock and
random providers. The runtime takes 16 granted random bytes for its per-instance hash seed.
The operator grants access to the selected destination and permits the socket-profile build predicate
in the protected builder policy.

With Rust 1.97.1 and its `wasm32-wasip2` target installed, use the matching `cargo` and `rustc`,
the repository-pinned `wasm-tools` and the WAC 0.10.1 executable. The last argument below allows
Cargo to retrieve the provider's locked inputs. The provider build itself runs offline.

```bash
python3 tools/rust_capsule.py prepare-wasi-socket "$LSF_RUST_PROJECTS/socket-runtime" \
  --cargo "$(rustup which cargo)" --rustc "$(rustup which rustc)" \
  --wasm-tools "$(command -v wasm-tools)" --composer "$(command -v wac)" \
  --cargo-home "$CARGO_HOME" --fetch
python3 tools/rust_capsule.py new "$LSF_RUST_PROJECTS/mail" --runtime-profile rust-wasi-p2-tcp-v1
```

Declare the dependency and capture its Cargo lock through the ordinary Rust SDK workflow. Build
with the same `--standard-runtime "$LSF_RUST_PROJECTS/socket-runtime"` directory. A project with
captured build scripts or procedural macros also needs its exact executable-input review.

When assembling the Linux Rust developer toolkit with `tools/build_dev_guest_tools.py`,
add `--build-rust-socket-runtimes` to prepare all four providers from one locked fetch.
To package a subset instead, pass `--rust-socket-runtime "$LSF_RUST_PROJECTS/socket-runtime"`
once for each prepared directory. Install the `wasm32-wasip2` target
in the toolkit's Rust 1.97.1 toolchain before assembly. The installed build reads
`runtimeProfile` from the application's `capsule-project.json` and uses the matching
bundled provider. Keep the same profile in the captured dependency lock.
A newly generated TCP project requests one outbound operation. Increase the project
limit when the application opens more connections in the same activation.

The installed toolkit also carries the Rust project generator. From the extracted
toolkit root, create a socket-ready application with its own Cargo and WIT inputs.

```bash
sdk/bin/python -B recipe/tools/rust_capsule.py new "$LSF_RUST_PROJECTS/mail" \
  --runtime-profile rust-wasi-p2-tcp-v1
```

For Cargo build scripts that compile target C code, such as the ring backend used by
rustls, add `--rust-socket-wasi-sdk /path/to/wasi-sdk-29.0-x86_64-linux` at assembly.
The installed recipe expands the pinned compiler and headers in its private build attempt
when the socket project has captured executable inputs. Review the normal Cargo
executable-input request before building that project.

The signed SMTP workload exercises the released lettre 0.11.26 transport with socket2 0.6.5.
It covers message submission, refusal during the envelope, a missing final SMTP reply and a fresh
connection after that loss. Hostname resolution, a guest TLS backend and connection pooling have
separate qualification requirements.

### A named IPv4 endpoint on the rebuilt standard library

For an ordinary Rust dependency that calls `TcpStream::connect((hostname, port))`,
use the rebuilt TCP sysroot and `rust-standard-tcp-named-ipv4-v1`. Its target
is `wasm32-unknown-unknown`. Budget one lookup and one connection. The installed
development provider must enable both companion interfaces and authorize the
same host and port for both operations. See the [one-attempt and address-copy
limits](../../sdk/rust-standard-runtime/README.md#named-ipv4-tcp).

The Linux developer tool builder prepares this sysroot from the same
`--rust-thread-source` archive used for the worker profiles. The installed
compiler selects `sdk/rust-tcp-runtime` for the numeric, nonblocking and named
TCP projects. Project features choose the bridge. The tool checks the original
compiler identity, receipt and libraries before linking. A missing TCP receipt
stops the build.

The same Linux kit includes a separate standard library for each of
`rust-standard-closed-v1`, `rust-standard-logging-v1`,
`rust-standard-entropy-v1` and `rust-standard-logging-entropy-v1`. The
installed build reads the project's `runtimeProfile` and checks that exact
member under `sdk/rust-standard-runtimes`. Choosing a library supplies no
runtime grants. Install and authorize the providers the component imports.
Projects without a runtime selection still use the default compiler target.

### Timer waits without a socket

For code that calls `std::thread::sleep` before connecting or between requests,
select `rust-wasi-p2-tcp-timers-v1` on both `new` and `prepare-wasi-socket`.
The installed Linux bundle already includes the matching provider.

```bash
sdk/bin/python -B recipe/tools/rust_capsule.py new "$LSF_RUST_PROJECTS/timed-mail" \
  --runtime-profile rust-wasi-p2-tcp-timers-v1
```

Authorize `https://latent.dev/build/rust-wasi-socket-timers-capsule/v4`.
In addition to the numeric TCP grants, bind the activation runtime and grant
`wait-for` on `latent:runtime/activation@0.1.0`. Set finite wait and timer limits.
The host waits for the earliest pending timer, then the provider checks the
monotonic clock again. A refused wait traps because WASI poll has no error
result. This profile does not include wall time, guest TLS or worker threads.

For a guest that also needs STARTTLS, select
`rust-wasi-p2-tcp-wall-entropy-timers-v1` for the project and provider. Use the
`https://latent.dev/build/rust-wasi-socket-wall-entropy-timers-capsule/v4`
build predicate, the activation grant above and the wall clock and entropy
grants below. Both [signed lettre clients](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056748923)
waited before contacting the peer. Losing any one of the four required grants
prevented contact.

### Wall clock and system entropy for socket clients

Select `rust-wasi-p2-tcp-wall-entropy-v1` on both the generated project and its
prepared socket provider to use `std::time::SystemTime` and the stock WASIp2
`getrandom` backend. The wall provider supplies Unix milliseconds with one-millisecond
resolution. The random provider supplies the requested bytes or a secure 64-bit word
under the selected operation, per-call and activation limits. WASI exposes infallible
operations here. A refused secure request traps the invocation.

Authorize the `rust-wasi-socket-wall-entropy-capsule/v4` build type for a freshly prepared
wall-clock and entropy provider. Previously prepared v1 and v2 kits use their original builder policies.
Grant the publication the stream, nonblocking stream, monotonic clock, wall clock
and random interfaces. The getrandom 0.4.3 WASIp2 backend obtains each word through
`u64-value`. Code that calls the WASI random byte-list operation also needs `bytes`.
The original numeric socket profile keeps its own provider and signed build type.

Two signed invocations produced wall times within the host observation intervals and
independent random samples. A missing wall-clock or random grant was refused before
guest execution. An eight-byte operation ceiling admitted the stock word requests.
A four-byte ceiling stopped the invocation before it returned a value. All eight
cases finished with zero outbound contacts.

### Required STARTTLS with lettre and rustls

Enable lettre's `smtp-transport` and `rustls-tls` features and configure `Tls::Required`.
The application connects to its granted numeric TCP endpoint. Its TLS parameters carry the
certificate name and trust root. The peer must complete certificate verification before the
client sends the envelope or message.

Build this profile with `tools/rust_capsule.py build` and pass `--wasi-sdk` the unpacked
WASI SDK 29 directory alongside `--standard-runtime`. The build binds the target C compiler,
archiver and headers to the executable-input approval for the captured Cargo graph. This lets
ring compile its C objects for WASIp2 inside the reviewed build environment.

Two independently named Cargo libraries used lettre 0.11.25, rustls 0.23.48 and ring 0.17.14.
Each signed client matched seven native SMTP exchanges, including TLS 1.2 and 1.3, a missing
or refused upgrade, a certificate name mismatch and a missing final reply. After the peer
accepted the message and disconnected, the next invocation delivered over a fresh connection.

The native reference builds offline with the pinned Cargo, rustc and rustdoc after dependency
fetch. Installing rust-src preserves the same socket provider bytes for both profiles.
Each signed node prepares the published component before exercising its existing invocation
deadline and destination grants. The workflow retains compiler diagnostics for both package
identities.

Both socket profiles also run on one execution cell alongside a Rust service with no imports or grants.
After the SMTP peer commits a message and loses its final reply, the other tenant reads embedded
UTF-8 data and traps on a separate call. The original SMTP client then completes a fresh delivery.
After its stream grant is revoked, the other tenant reads its original binary data with fresh
per-invocation state. The STARTTLS run also checks the other tenant immediately after certificate-name
refusal.

## Captured allocation on a logical worker

New Rust projects use the 0.64.1 binding generator. The owned-worker profile
selects 0.63.0 with its own locked encoder because the runtime authenticates
the entire compiler-generated WIT section. It also checks the original
executor and timer objects. The worker bundle pairs `libc` 0.2.191 with
`rustix` 1.1.6 because changing the executor's dependencies can reorder
its data and relocation records. The installer includes both dependency
graphs for offline use. Select the profile when creating
the project so the SDK, Cargo lock and compiler inventory agree.

A local library can use `#![no_std]`, `extern crate alloc` and `Vec` inside
the ordinary thread profile. Declare and review the library through Cargo
before building offline. The normal qualification programme captures a fresh
crate name, moves the source directory, then builds from the accepted bytes.

The signed example uses two default `futures_executor::ThreadPool` instances.
One worker waits on a standard channel. The other sends 41. The first worker
allocates a vector containing 41, 42 and 43, returns their sum and drops the
vector. The host Rust reference returns the same 126. Cold, warm and fresh
signed calls use the original activation budgets.

## Direct Rust async exports

A standalone Rust component can declare an async WIT export and implement it
with an ordinary Rust `async fn`. The pinned `wit_bindgen::generate!` macro
generates the callback for the component model. Local variables can live across
an await. A caller cancels an invocation through its original activation ID.

The maintained target is `wasm32-unknown-unknown`. The owned-thread template
records it in the `target` field of `capsule-project.json`. Older projects can
omit the field. Cargo resolution and compilation both reject an unsupported
target. The build observation records the actual target and component digest.

The signed example reverses Unicode scalar values across two yields. It also
returns a declared error, cancels an observed running call, expires a separate
call at 50 ms and checks fresh state after both interruptions. Both the default
guest profile and the source-built `rust-standard-closed-v1` library pass all
seven invocations on a daemon built with support for logical workers.

An owned standard library prepared with `tools/rust_standard_sysroot_build.py
--threads` includes a single-root member for worlds whose exports are all async
and which have no imports. The ordinary SDK selects it from the resolved WIT.
`rust-single-root-member.json` records the library actually linked, including
its compiler, source and prepared build identities. Each signed activation can
retain ordinary scalar thread-local state across canonical callbacks.

Thread creation, blocking waits and thread-local values that need a destructor
require the worker runtime. If the compiled direct export or a dependency
reaches one of those operations, the SDK records the original core digest and
the `rust-owned-direct-async-requires-worker` refusal before packaging.
The `rust-direct-async-required-operations.json` receipt lists every worker
operation retained in that core, including `thread-spawn` for an ordinary
`std::thread::spawn` call. The signed default
ThreadPool programme uses the worker member and its catalogue.

Compare the selected member and any compiler refusal with the
[direct async checks](../../.github/workflows/rust-direct-async.yml).
For an application with workers, follow the
[worker configuration guide](../testing/rust-owned-thread-source.md).

The worker profile also runs a captured application-owned Cargo library on two
ordinary `futures_executor::ThreadPool` instances. One worker releases a mutex
through `Condvar::wait_timeout_while` and the other acquires it, publishes a
value, and signals the first. A second wait times out and `std::thread::sleep`
uses a monotonic lower bound. The workers observe distinct thread IDs and
independent scalar thread-local values across the waits. Cold, warm and
post-error invocations returned the same result and physically retired.

### Progress while a dependency polls an atomic

The `rust-standard-owned-thread-v1` compiler recognizes small polling
functions in captured Cargo libraries. For example, a dependency can wait
for a sibling to publish a sequence number using ordinary Rust.

```rust
use std::sync::atomic::{AtomicUsize, Ordering};

pub fn wait(counter: &AtomicUsize, sequence: usize) {
    while counter.load(Ordering::Acquire) != sequence {}
}
```

The compiler adds a scheduling opportunity inside the loop after the
comparison. It preserves the load and its ordering. The same rule handles
Boolean loads, contended swaps and failed strong or weak compare-exchanges.
A successful lock acquisition exits without an inserted wait. For a lock
that reads the flag before retrying, both loops can give a sibling a turn.

Check `selection.runtimeAtomicLoops` in the reviewed dependency transformation
for the recipe digest and byte offsets in the original source. Offline builds
replay the transformation from those bytes. See the
[sample polling functions](../../tools/fixtures/rust-thread-waits/condition.rs)
for the supported shapes.

Only complete modules containing the supported imports and functions
qualify. Modules with general loop bodies keep their source. The compiler
also skips nonstandard library roots, procedural macros, build scripts,
shadowed standard library paths and crates with unsafe source. For other
loops, fuel or deadline exhaustion can terminate the activation without
giving another worker a turn. Prefer a channel or condition variable when
a worker can wait for an explicit notification.

### Worker exit and panics

Dropping a `JoinHandle` lets the caller proceed while the activation still
owns the worker. On the signed worker profile a panic aborts the guest.
Code that relies on recovering a panic through `join()` needs unwinding
support outside this profile.

Test panics in the worker body, in a destructor and after the caller
has dropped its handle. Verify the trap and then invoke again under both
the original tenant and another tenant. See the [native worker checks](../testing/rust-owned-thread-native-source.md)
for guarded stack and task ownership.
