# Java compiler and runtime profile

For application Maven/local JARs and their separately reviewed offline closure,
follow [Java application JARs](java-dependencies.md). The source-only workflow
below remains supported.

For ordinary `HttpServer` registration with a compiler-generated web entrypoint,
see the [selected Java server profile](java-httpserver.md). Its member boundary
and source-bound signed ingress/lifecycle evidence are separate from the typed
RPC examples. Broader server and packaged-toolkit acceptance remains open.

For application development, use [Creating a capsule](creating-a-capsule.md).
That shared tutorial has all six language choices and uses `dev init`, `build`,
`deploy` and `test`. You do not need the source-build commands below for it.

This reference is for compiler integration, custom package signing and direct
node admission. The complete source recipe is retained here for developers who
need to work below the packaged workflow.

To expose selected typed operations through shared HTTP ingress, use the
[maintained Java adapter generator](java-http-composition.md). It keeps the
typed domain contract, includes explicit private-operation exclusions and
checks stale source-bound generation before building.


Create an independent Java project, edit its typed contract, and run its signed
package on a local node. Your application lives outside the LSF checkout and
uses a pinned copy of the maintained guest SDK.

The examples allow up to 120 seconds for a cold invocation, including component
compilation. Warm calls still start with fresh guest state. This explicit example
budget does not change node defaults; cancellation and shorter caller deadlines
remain enforced. The opt-in build profile optimizes compiler implementation
libraries while retaining host debug assertions and checked arithmetic.

Use Linux x86-64, Python 3.13.17, Rust 1.97.1 and Temurin JDK
25.0.5.1+2 (the CI distribution identifier is `25.0.5+100000002.0.LTS`).
Set `JAVA_HOME` to that JDK and put its `bin` first on `PATH`.
The maintained TeaVM 0.15.0 C backend compiles Java to a Wasm component;
no JVM is deployed. Install the other pinned compiler tools from the LSF checkout:

```sh
JAVA_TOOLS=$(mktemp -d "${TMPDIR:-/tmp}/lsf-java-tools.XXXXXXXX")
curl --fail --location --max-time 180 \
  https://services.gradle.org/distributions/gradle-9.9.3-bin.zip \
  --output "$JAVA_TOOLS/gradle.zip"
printf '%s  %s\n' 4f2135b741f272acc88c168a52202a0a63fceee0cd61ee753da79694cd2b1e4b "$JAVA_TOOLS/gradle.zip" | sha256sum --check --strict
unzip -q "$JAVA_TOOLS/gradle.zip" -d "$JAVA_TOOLS"
curl --fail --location --max-time 180 \
  https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-29/wasi-sdk-29.0-x86_64-linux.tar.gz \
  --output "$JAVA_TOOLS/wasi-sdk.tar.gz"
printf '%s  %s\n' 87d1d1a2879d139cdc624b968efad3d4a97b8078cdff95e63ac88ecafd1a0171 "$JAVA_TOOLS/wasi-sdk.tar.gz" | sha256sum --check --strict
tar -xzf "$JAVA_TOOLS/wasi-sdk.tar.gz" -C "$JAVA_TOOLS"
export WASI_SDK_PATH="$JAVA_TOOLS/wasi-sdk-29.0-x86_64-linux"
export PATH="$JAVA_TOOLS/gradle-9.9.3/bin:$PATH"
cargo install --locked wit-bindgen-cli --version 0.62.0
cargo install --locked wasm-tools --version 1.256.0
cargo --config .cargo/managed-guest.toml build --locked -p latent -p latentd --bins \
  -p latent-packaging --example package --example capsule_contracts \
  -p latent-policy --example capsule_authoring
```

Keep these exact compiler executables on `PATH`. Run the following six Bash
blocks in one terminal.

## 1. Create a project

```bash
set -euo pipefail
umask 077
LSF_CHECKOUT=$PWD
BIN="${CARGO_TARGET_DIR:-$PWD/target}/debug"
export LSF_JAVA_PROJECTS="${LSF_JAVA_PROJECTS:-$(mktemp -d "${TMPDIR:-/tmp}/lsf-java-projects.XXXXXXXX")}"
python3 tools/java_capsule.py new "$LSF_JAVA_PROJECTS/my-greeting" --template greeting
```

Open `my-greeting/src/dev/latent/app/Capsule.java` and `my-greeting/wit/world.wit`. They contain the
complete [greeting example](creating-a-capsule.md#1-a-greeting-capsule), including
its ordinary Java implementation and generated typed export. The Java template preserves
the same contract and behavior. Its contract is:

```wit
greet: func(name: string) -> result<string, string>;
```

The generated project includes the authoritative WIT, generated-at-build bindings, a pinned
SDK under `vendor/lsf`, and `capsule-project.json`. Edit your `src` and `wit`
files and update the selected world in `capsule-project.json` when renaming
the contract. Keep the SDK files unchanged. The build rejects SDK drift,
path escapes and unsupported contract shapes. Put additional `.java` sources beneath `src`.
Your entry class `dev.latent.app.Capsule` implements the generated
`dev.latent.generated.Bindings.Exports`. The build captures Java source and explicitly
reviewed [application JARs](java-dependencies.md). The compiler's 70-JAR closure
is version-locked and checksum-verified. Application JARs have a separate
captured lock; arbitrary unreviewed JARs, application Gradle scripts and Maven
projects are rejected. Reachable JNI, reflection-based loading and dynamic class
loading still require compatible compiler/runtime support and emitted-component
evidence.

Each Java project captures the SDK's exact `latent:clock@0.1.0` definition in
`wit/deps/clock`, so WIT inspection can resolve the declared monotonic and wall
clock imports before compiler staging. The operator grants those clocks when
deploying the capsule.

The `word-count` and `shipping` templates provide equivalent Java implementations
of [Creating a capsule](creating-a-capsule.md). Choose another project directory
and replace `greeting` in the creation command with either template name.
`http-status` adds a typed, asynchronous HTTP call; its import still needs an
installed provider and an explicit deployment grant. Creating a project grants
no network access.

When authoring an inbound buffered web application, validate the actual response
before returning the generated record with the development SDK's
[`BufferedWebResponseValidator`](../../sdk/java-guest/runtime/dev/latent/guest/BufferedWebResponseValidator.java).
Its fixed local reasons explain reserved host headers and bounded body/header,
redirect, media and cookie rules before live traffic. The
[SDK example](../../sdk/java-guest/README.md#inbound-buffered-web-responses-development)
and [complete ownership table](../security/browser-boundary.md#response-headers)
show the supported contract. Dynamically calculated responses still require
execution and current host validation; a declared safe header list does not
qualify an application or change the shipped `same-origin` referrer policy.

Select `transactional-aggregate` for the explicit Phase 4 transaction, fresh-query and deferred-intent recipe. Its [shared authoring guide](transactional-authoring.md) covers canonical imported owners, `Unsigned64`, try-with-resources and the captured profile, schema and binding companion. The host owns commitment. The signed transaction and HTTP recovery matrix is tracked by #389 and required Java slice #718. The tutorial below retains its existing stateless profile.

The compiler selects the Phase 4 compatibility catalogue only after checking the
captured profile, binding links, schema and exact State and intents WIT. This
recognizes their declared ABI in the report; provider installation, current
grants and signed execution remain separate checks. Ordinary projects retain
the Phase 3 catalogue.

## 2. Build and package the project

```bash
python3 tools/java_capsule.py build "$LSF_JAVA_PROJECTS/my-greeting" \
  --output "$LSF_JAVA_PROJECTS/greeting-build" \
  --wasi-sdk "$WASI_SDK_PATH" \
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

Pass `--runtime-profile teavm-activation-fibers-v1` or
`--runtime-profile teavm-activation-fibers-io-v1` to `java_capsule.py new`.
The SDK records the choice in `capsule-project.json` and creates the activation
WIT imports and async API exports. Source builds, installed builds and watches
read the same setting. An existing project can still supply the profile to
`build`. A conflicting project and command-line selection produces an error.

For an ordinary TCP client, create a project with
`python tools/java_capsule.py new ./mail --template greeting --socket-addresses numeric-ipv4`.
Use `publication-scoped-named-ipv4` when the endpoint grant is tied to a hostname.
Both choices select the fiber I/O runtime. The generated world declares the
stream interface and includes the versioned resolver companion for named endpoints.
The numeric template requests one outbound operation and the named template
requests two. The operator grants the intended destination at deployment.

An existing activation world must declare `latent:runtime/activation@0.1.0` and
`latent:clock/monotonic@0.1.0`. The compiler preserves the application's original
Java classes and stages the SDK's runtime substitutions, continuation handling
and owned dispatch. It records source origins and the selected checkpoint class
index in `source-origins.json` and `runtime-profile.json`; both become signed
build materials after the entire build succeeds. The compatibility check captures
the frozen V5 ABI from the declared WIT surface. Operator provider installation
and grants remain separate requirements.

For this activation profile, the enum reflection guard accepts at most 256 enum
classes, 256 constants per class and 4096 constants in total. The preprocessed
and sealed C input is limited to 16 MiB by default. The opt-in
[managed service profile](java-dependencies.md#managed-service-initialization)
accepts a translation unit up to 96 MiB under the same enum limits.
Builds exceeding these bounds, or using
generated C syntax the guard cannot verify, are refused; other Java compiler
profiles are unaffected. The separate experimental diagnostic compiler variants
are not qualified for this guarded activation build.
For the fiber integer-unboxing path, the compiler also refuses an activation
build if its captured reachable classes include a subclass of TeaVM's substituted
`java.lang.Integer`, or if their inheritance cannot be verified. Other virtual
calls retain their existing progress checks.

When the activation graph reaches TeaVM's `Date` initializer, its bounded native
lowering requires the fully authenticated promoted `lsf-private-scalar-v1` WASI
compiler and the reviewed UTC libc. The separately accepted version-only official
SDK does not qualify for this path. Alternate Date initializer callers, additional
native definitions of the protected time symbols, mismatched generated C or
unverifiable link inputs fail compilation. Each owned link object is limited to
16 MiB and their combined bytes with the copied runtime libraries to 64 MiB; the
existing build deadline and activation limits are unchanged. This restriction is
applied when the initializer is reached, and does not qualify timer execution.

Keep the selected world and exported contracts in the project tenant's namespace.
The isolated example signer uses tenant `examples`. The normal full activation
build and its first signed execution attempt are recorded in
[Java activation fibers](../runtime/java-activation-fibers.md); that invocation
failed and does not establish complete CompletableFuture execution support.

Historical compiler failures, bounded observations and the successful remedy are
recorded in [Java activation fibers](../runtime/java-activation-fibers.md#compiler-diagnostics-and-measured-construction).
They retain their original source, limits and completion boundaries.

`--read-only-cache /path/to/modules-2` selects a verified immutable Gradle
dependency cache. Gradle writes locks and updates to the build's private home.
Choose one cache mode per build. Profile selection does not change invocation
limits or establish complete Java concurrency qualification; the measured
boundaries are described in [Java activation fibers](../runtime/java-activation-fibers.md).

## 3. Sign for this local experiment

The following signer creates short-lived publisher and builder keys in memory,
signs this exact build, and writes a policy for a new isolated node. It also
adds an inventory of the package's component and WIT inputs. It does not assert
a complete transitive dependency inventory. The keys never enter the compiler.

```bash
"$BIN/examples/capsule_authoring" demo-sign "$LSF_JAVA_PROJECTS/releases" \
  "$LSF_JAVA_PROJECTS/greeting-build"
```

This policy lasts for this experiment and accepts only the captured source and
builder recipe. For a maintained deployment, use your organization's publisher,
builder and revocation policies through the [package workflow](packaging.md).
The isolated demo gives both publisher and builder proofs the same finite
1800-second window as their signatures. Re-verification cannot extend an
expired signature; production proof-age limits are not changed by this demo.
Finish the steps below within 30 minutes of signing; otherwise sign into a new
directory and start a new experiment.

## 4. Start a node with enforced admission

This node listens on an automatically selected loopback port. Its random client
credential stays in private files. It verifies both package signatures and the
builder policy before admitting a release.

Download this step's script, then run it in the same terminal. You can expand
the script to inspect the commands first.

<!-- lsf-download: java-authoring-1.sh -->

```bash
mkdir "$LSF_JAVA_PROJECTS/node" "$LSF_JAVA_PROJECTS/results"
python3 - <<'PY'
import json, os, secrets, shutil
from pathlib import Path
root = Path(os.environ["LSF_JAVA_PROJECTS"])
shutil.copyfile(root / "releases/policy.json", root / "node/policy.json")
token = secrets.token_urlsafe(32)
node = {
    "formatVersion": 1, "nodeId": "java-learning-node", "dataDirectory": "data",
    "bind": "127.0.0.1:0", "securityProfile": "local-experimental-v1",
    "supplyChain": {"mode": "enforced", "policyFile": "policy.json", "clockLeaseSeconds": 5},
    "workers": {"runtime": 1, "control": 1},
    "engine": {"javaGuest": True},
    "cells": [{"class": "standard", "capacity": 1, "queueCapacity": 2, "maximumMemoryBytes": 67108864}],
    "execution": {"maximumCpuFuel": 1000000000, "maximumWallTimeMillis": 120000},
    "cache": {"entries": 2, "preparations": 1},
    "budgetProfile": {"mode": "phase3", "maximumOutboundRequests": 0,
                      "maximumBlobReadBytes": 0, "maximumBlobWriteBytes": 0},
    "capabilityPolicies": {"formatVersion": 1, "maximumControlJobs": 2},
    "audit": {"mode": "durable", "records": 1024, "diskBytes": 16777216,
              "queuedOperations": 8, "queryOwners": 2},
    "credentials": [{"token": token, "subject": "java-learner", "tenant": "examples", "role": "operator"}],
}
runtime_imports = {
    "clockMonotonic": "latent:clock/monotonic@0.1.0",
    "clockWall": "latent:clock/wall@0.1.0",
}
node["providers"] = {"formatVersion": 1, "bindings": []}
for name, contract in runtime_imports.items():
    node["providers"][name] = {"identity": {
        "id": name, "tenant": "examples", "service": "runtime-host", "epoch": 1}}
    node["providers"]["bindings"].append({
        "name": name, "tenant": "examples", "consumerService": "examples/my-greeting",
        "providerService": "runtime-host", "contract": contract, "providerBinding": name + "-installed"})
with (root / "node/node.json").open("x") as output:
    json.dump(node, output)
PY
"$BIN/latentd" check-config --config "$LSF_JAVA_PROJECTS/node/node.json"
"$BIN/latentd" serve --config "$LSF_JAVA_PROJECTS/node/node.json" \
  >"$LSF_JAVA_PROJECTS/node/status.jsonl" 2>"$LSF_JAVA_PROJECTS/node/diagnostics.jsonl" &
JAVA_NODE_PID=$!
stop_java_node() {
    if [[ -n "$JAVA_NODE_PID" ]]; then
        local pid=$JAVA_NODE_PID result=0
        JAVA_NODE_PID=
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
trap 'stop_java_node >/dev/null 2>&1 || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 - <<'PY'
import json, os, time
from pathlib import Path
root = Path(os.environ["LSF_JAVA_PROJECTS"])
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
    "connectTimeoutMillis": 1000, "rpcTimeoutMillis": 125000,
}]}
with (root / "client.json").open("x") as output:
    json.dump(client, output)
PY
java_cli() { "$BIN/latent" --config "$LSF_JAVA_PROJECTS/client.json" --output json "$@"; }
java_cli node get java-learning-node >"$LSF_JAVA_PROJECTS/results/node.json"
```

Run `source "$HOME/Downloads/java-authoring-1.sh"`.

## 5. Publish, deploy and invoke

Publishing returns an exact publication identity. This Java runtime needs explicit
monotonic-clock and wall-clock grants even for a greeting. The next
block scopes each grant to this one publication, service, operation and caller.
There is no ambient WASI authority. Omitting a grant produces a platform denial
before the application can return. The guest's 64 MiB memory budget includes the complete fixed 4 MiB exception
reservation and linear memory, including its fixed 4 MiB Java heap and C transport.
Fuel and wall time bound computation and synchronous Java waits on asynchronous
host imports. No guest can create a host thread or its own event loop.

Download this step's script, then run it in the same terminal. You can expand
the script to inspect the commands first.

<!-- lsf-download: java-authoring-2.sh -->

```bash
java_cli release publish-package "$LSF_JAVA_PROJECTS/releases/my-greeting/package" \
  --evidence "$LSF_JAVA_PROJECTS/releases/my-greeting/evidence/index.json" \
  --operation-id publish-my-greeting --expected-generation 0 \
  >"$LSF_JAVA_PROJECTS/results/published.json"
python3 - <<'PY'
import json, os
from pathlib import Path
root = Path(os.environ["LSF_JAVA_PROJECTS"])
deployment = json.loads((root / "releases/my-greeting/deployment.json").read_text())
published = json.loads((root / "results/published.json").read_text())
publication = published["data"]["operation"]["publication"]["id"]
deployment["spec"]["publication"] = publication
deployment["spec"]["grants"] = []
startup = json.loads((root / "node/status.jsonl").read_text().splitlines()[0])
for provider in startup["providers"]:
    name, capability = provider["id"], provider["capability"]
    operation, kind = {
        "clockMonotonic": ("now-nanos", "clock"),
        "clockWall": ("now-unix-millis", "clock"),
    }[name]
    binding = {"formatVersion": 1, "tenant": "examples", "capability": capability,
        "providerProfile": provider["profile"], "configurationDigest": provider["configurationDigest"],
        "configurationEpoch": int(provider["configurationEpoch"]), "restriction": {"operations": [operation]}}
    policy = {"formatVersion": 1, "tenant": "examples", "rules": [{
        "id": "runtime", "effect": "allow", "principals": [{"kind": "administrator", "subject": "java-learner"}],
        "services": ["examples/my-greeting"], "publications": [publication], "capability": capability,
        "operations": [operation], "resources": {"kind": kind},
        "ceiling": {"operations": 4096, "inputBytes": 0, "outputBytes": 32768, "wallTimeMillis": 5000}}]}
    for suffix, document in (("binding", binding), ("policy", policy)):
        with (root / "results" / (name + "-" + suffix + ".json")).open("x") as output:
            json.dump(document, output)
    deployment["spec"]["grants"].append({"capability": capability, "policy": name + "-allow"})
with (root / "results/deployment.json").open("x") as output:
    json.dump(deployment, output)
PY
for name in clockMonotonic clockWall; do
    java_cli policy --kind provider-binding apply --id "$name-installed" \
      --file "$LSF_JAVA_PROJECTS/results/$name-binding.json" \
      --operation-id "install-$name" --expected-generation 0
    java_cli policy apply --id "$name-allow" --file "$LSF_JAVA_PROJECTS/results/$name-policy.json" \
      --operation-id "grant-$name" --expected-generation 0
done
java_cli deployment apply "$LSF_JAVA_PROJECTS/results/deployment.json" --expected-generation 0 \
  >"$LSF_JAVA_PROJECTS/results/deployed.json"
printf '["Ada"]\n' >"$LSF_JAVA_PROJECTS/results/input.json"
java_cli invoke --memory-bytes 67108864 --cpu-fuel 1000000000 --wall-time-ms 120000 \
  --service examples/my-greeting --route my-greeting \
  --contract examples:greeting/api@1.0.0 --function greet --activation-id my-greeting-valid \
  --input "$LSF_JAVA_PROJECTS/results/input.json" >"$LSF_JAVA_PROJECTS/results/answer.json"
java_answer() {
    python3 - "$1" <<'PY'
import base64, json, sys
data = json.load(open(sys.argv[1]))["data"]
payload = data.get("payload") or data["declaredError"]["payload"]
print(base64.b64decode(payload["data"]).decode())
PY
}
java_answer "$LSF_JAVA_PROJECTS/results/answer.json"
printf '[""]\n' >"$LSF_JAVA_PROJECTS/results/empty.json"
java_cli invoke --memory-bytes 67108864 --cpu-fuel 1000000000 --wall-time-ms 120000 \
  --service examples/my-greeting --route my-greeting \
  --contract examples:greeting/api@1.0.0 --function greet --activation-id my-greeting-invalid \
  --input "$LSF_JAVA_PROJECTS/results/empty.json" >"$LSF_JAVA_PROJECTS/results/error.json" || test "$?" -eq 3
java_answer "$LSF_JAVA_PROJECTS/results/error.json"
```

Run `source "$HOME/Downloads/java-authoring-2.sh"`.

Expected answers are `[{"ok":"Hello, Ada!"}]` and
`[{"err":"Please enter a name."}]`. Exit code 3 is a declared application
error. Connection failures, exhausted budgets and guest traps have different
outcomes. Use a new activation ID for a new request; an uncertain mutation must
be inspected before any retry.

## 6. Clean up and continue

Observe the completed calls' audit work before the single deletion. This
read-only check waits at most five seconds and makes at most 32 inspections;
unavailable counters, a closed or recovering journal, or an expired deadline
stop cleanup. An idle observation does not reserve capacity. The deletion still
checks the current generation, policy and capacity, and is never retried here.

```bash
python3 tools/wait_capsule_audit_idle.py --cli "$BIN/latent" \
  --config "$LSF_JAVA_PROJECTS/client.json" --deployment my-greeting \
  >"$LSF_JAVA_PROJECTS/results/audit-idle.json"
GENERATION=$(python3 -c 'import json,os; print(json.load(open(os.environ["LSF_JAVA_PROJECTS"]+"/results/deployed.json"))["data"]["deployment"]["generation"])')
java_cli deployment delete my-greeting --expected-generation "$GENERATION"
stop_java_node
printf 'Saved project and results: %s\n' "$LSF_JAVA_PROJECTS"
```

Your source and results remain at that path. Edit the greeting, create a new
build directory, and repeat signing and delivery to try a change. The
[delivery and recovery](../learn/deliver-and-recover-a-capsule.md) guide explains
update and recovery principles using a separate Rust tutorial project and node.
Follow that tutorial's prerequisites and variables when using its commands;
for this project, retain the build, signing and admission path above.

For capabilities, use the [guest SDK reference](guest-sdk.md). It covers buffered
and streaming HTTP, blobs, secrets, events, local calls, randomness and metrics,
including each wrapper's close/drop rules. The [Java guest SDK](../../sdk/java-guest/README.md) supplies generated typed `Bindings` interfaces from authoritative WIT.
Use try-with-resources for imported resources, `Handle` for opaque blob handles,
and `SensitiveBytes` for adopted secret buffers. Consuming operations invalidate
the owner before dispatch, and close is idempotent. There is no finalizer-driven
release or automatic retry. Aliases share one consumed/borrowed state. An imported effect is allowed only
by host policy. Pending calls retain their budget until the host releases them;
cancelling a subtask never proves an external effect did not occur.

If a build fails, inspect `BUILD-FAILED.json`, `compiler-logs/` and `logs/` in that attempt's output.
SDK binding drift means the SDK and generator pins disagree; do not edit the lock
to bypass it. A denied publication commonly means the policy expired, the exact
source approval differs, or an evidence file is missing. A denied HTTP call
requires checking the deployment grant, provider binding and allowed destination.
<!-- Immutable resource compiler and bounded signed application qualification. -->

Captured JAR lookup bytes and declared `capsule-resources.json` bytes select the
SDK's `java-immutable-classloader-v2` compiler port. Standard
`ClassLoader.getResourceAsStream(String)` and `Class.getResourceAsStream` open
the captured bytes. Class-relative names, leading slashes and array classes
follow the class library's lookup rules. A missing stream lookup returns
`null`. A null name raises `NullPointerException`.

Use `ClassLoader.getSystemResources(name)` or call `getResources(name)` on the
application's system class loader to enumerate captured entries. Names are case
sensitive. A present name yields one URL and a missing name yields an empty
enumeration. Each `openStream()` or `openConnection().getInputStream()` reads
the original bytes from the beginning. The URL handler reads the captured
entry from guest memory. Enumerating an inherited lookup on a different
loader raises `UnsupportedOperationException`. A custom loader can override
the method.

JAR manifests, `META-INF/INDEX.LIST`, module descriptors, signatures and legal
metadata retain their own JAR identity. The
[JAR index](https://docs.oracle.com/en/java/javase/17/docs/specs/jar/jar.html#jar-index)
is a class-loading hint; it does not replace the captured native dependency
graph. Each original and selected JAR retains its exact index bytes, while the
merged immutable-resource namespace excludes those indexes. Ordinary duplicate
classes and resources still fail. Resolve and review again if an older capture
treated an index as an application resource; the changed selection fails closed.

Each successful open owns a fresh byte array and `ByteArrayInputStream`.
Resources use the existing guest heap and fuel budgets. Capture bounds do not
guarantee that opening a large resource fits a particular invocation's heap.
The original class-library JAR, SDK transformation source, generated literal
sources and resource digests are bound to compiler evidence. Existing projects
keep their immutable SDK locks; selecting a new SDK port requires a reviewed
SDK snapshot rather than modifying an old vendored lock.

[The immutable-resource qualification history](../testing/java-library-ingestion.md#historical-immutable-resource-qualification)
retains the class-library model, original two-library result, source identities
and finite signed-node observations. It does not replace the remaining complete
runtime and hostile-input requirements.

A private Maven feed uses the environment pair
`LSF_REGISTRY_<REPOSITORY_ID>_USERNAME` and
`LSF_REGISTRY_<REPOSITORY_ID>_PASSWORD` only during explicit resolution. Uppercase
the declared repository ID and replace hyphens with underscores. Both values
must be present together; embedded URL credentials are rejected. The resolver
passes credentials only to its acquisition task and keeps them out of its
declarations, receipts and compiler input.

For a feed with a private certificate issuer, add the repository using
`--repository-ca registry/public-ca.pem`. This names a project-owned public PEM
certificate, relative to the application directory. The resolver imports it
into a fresh private copy of the pinned JDK truststore and captures both the
certificate and trust derivation identities. It leaves the JDK and machine
trust settings unchanged. A changed certificate invalidates the reviewed native
inputs; resolve and review again. Private keys and uncaptured or transient paths
are rejected, and the private truststore is destroyed with the resolution stage.

[The measured private Maven fixture](../testing/evidence/java-private-maven-capture-2026-10-02.json)
used the maintained CLI with a real authenticated HTTPS repository, the pinned
JDK and Gradle, and a newly selected private JAR. All seven controls passed:
wrong or missing credentials, an incomplete pair and an untrusted CA fail;
offline verification succeeds after the peer stops; changed certificate or JAR
bytes fail and restoring the original bytes restores the captured identity.
The fixture preserved SDK and JDK inputs and found no credential or private TLS
key in the captured project. This capture proof does not qualify installed
frontend test/watch or annotation-processor execution.

Contributors can repeat the selected pure-library, resource and declared-error
boundary with the separate [native dependency control](../testing/java-library-ingestion.md).
It captures two public direct libraries, their transitive closure and two
independent local JARs before a network-disabled compile and signed node run.

The [15 October native control](../testing/evidence/java-dependency-ingestion-2026-10-15.json)
records a fresh network-disabled build and enforced ordinary-node execution of
that exact library graph, resource and declared-error recovery. The independent
approved annotation-processor control also passed actual source-ownership
negatives, host containment and three signed-node calls with clean shutdown.
Both controls retain their actual source, component and native-product identities;
the remaining installed/private and failure-lifecycle gates stay explicit.


## Source-pinned compiler profile and measured component construction

The Java SDK builder can seal the authenticated `lsf-private-scalar-v1`
compiler and sysroot into the existing `sdk/managed.zip` distribution, together
with its canonical inventory, source-bound qualification receipts and notices.
The existing installer expands regular files; normal Java compiler admission
checks the complete installed inventory and source-owned profile. Explicit
original WASI-SDK29 remains supported, and the independent historical
feasibility helper keeps its original explicit SDK. This uses the existing SDK
builder and installer; it does not publish a release or add an application
compiler-selection option.

[Compiler evidence](../testing/evidence/java-private-scalar-compiler-2026-10-25.json)
binds the authenticated compiler, unchanged generated C and successful component
construction. [The detailed record](../runtime/java-activation-fibers.md#compiler-diagnostics-and-measured-construction)
keeps measured sizes, original failures, distribution checks and qualification limits.

Prepared compiler inputs use the existing untrusted compiler archive cache,
under `LSF_DEV_COMPILER_CACHE/java-prepared/<sha256>.archive`. Successful
acquisition retains only the exact source-pinned producer archive and public
compiler receipt. Every cache hit rechecks both complete sizes and digests;
cache contents do not provide new provenance or compiler authority. A complete
verified hit works without an origin token after the original Actions
artifacts expire. CI restores and saves this finite pair with a key bound to
the checked-in profile.

Actions cache can be evicted and is branch-scoped; it is not an evergreen
archive or release. A cold build after origin expiry must restore those exact
entries or supply the existing builder-only `LSF_DEV_JAVA_COMPILER_INPUT`
directory containing `producer.zip` and `public-compiler.json`. Both files must
match the checked-in identities. Missing or altered inputs fail closed;
there is no alternate compiler, permissive version gate or automatic rebuild.
The source control exercised archived-input seeding, a real filesystem cache
hit with expired source dates, tamper refusal, a tokenless cold miss and an
otherwise matching expired origin refusal. No compiler or product check was
repeated for this cache-only source change.


## Retained public fibers through the normal signed node

[The 26 October runtime receipt](../testing/evidence/java-retained-fibers-runtime-2026-10-26.json)
records all twelve original signed calls on a source-matched v11 host without
Java/component recompilation. [The detailed runtime record](../runtime/java-activation-fibers.md#retained-public-fibers-through-the-normal-signed-node)
retains the actual IDs, Store progress, cleanup samples, limits and remaining #741 gaps.

## Published worker libraries through the normal signed node

[The worker-library receipt](../testing/evidence/java-published-workers-runtime-2026-10-26.json)
records twelve signed calls using ordinary Commons Lang3 3.14.0 and Hutool Core
5.8.40 factories, one normally compiled component and a source-matched v12 host.
All returned `42`, created fresh Stores and reached zero in the seven reported idle
counters. Original Maven archives and deterministic selected JARs are separately
bound. No application executor was injected; fixture callbacks use the existing
declared activation wait and private JDK wait reference.

The receipt also preserves 36 earlier thread/I/O/JDK-timer calls as separate v11
evidence from the failed normal authoring run. Neither those observations nor the
new twelve are retagged as later native cohorts. Full Java-profile and cost-model
qualification and whole #741 closure remain open.

## Concurrent socket reads and writes

The signed socket workload uses a Java monitor to signal that the reader thread
has started. The peer holds its reply until a sibling thread writes on the same
socket and the runtime reports a pending read. On three fresh nodes the sibling
wrote byte 46, the waiting reader received byte 47, and each invocation charged
one connection. The [signed socket runs](../testing/evidence/java-socket-monitor-rendezvous-2026-12-05.json)
record the peer events, consumption, and counters after cleanup.

A sibling can call `Socket.close()` while a read or write is blocked. Grant
`shutdown` and `close` on the same endpoint. The SDK marks the Java socket
closed, requests shutdown, and waits for the pending operation to return before
consuming its connection handle. An interrupted write can leave a prefix at
the peer. Angus Mail exercises this path through its own scheduled write timeout.
[Stock JDK and signed socket results](../testing/evidence/java-angus-pending-socket-close-2026-12-06.json)

## Use the default TCP socket factory

Libraries can call `javax.net.SocketFactory.getDefault()` under the Java TCP
socket profile. All five `createSocket` overloads use the projectâ€™s outbound
stream capability. With the no-argument overload, call `connect` when the
remote endpoint is known. When an overload takes a local endpoint, use port
zero and a null or wildcard address so that the provider can select it.

A host string uses the selected profileâ€™s endpoint rules. An `InetAddress`
created from caller-supplied bytes uses the numeric grant for those bytes.
An optional label survives `InetSocketAddress.getHostString()`. To use a
hostname grant, pass the actual hostname to the hostname-enabled profile.

The provider owns the local endpoint and kernel buffers. An explicit bind or
positive send/receive buffer-size request raises `SocketException`, and an
invalid size raises `IllegalArgumentException`. Libraries may inspect the
default `ServerSocketFactory`. Creating a listening socket raises
`SocketException` before the provider opens a connection.

On both stock JDK 25 and the signed numeric component, each overload sent
byte 42, closed the output side, and read byte 43 followed by EOF. Each signed
exchange charged one outbound request. The hostname-only grant denied the
same caller-supplied address before peer contact.
[Signed and stock factory results](../testing/evidence/java-default-socket-factory-2026-12-06.json)

A signed Angus Mail client and an independently signed JAR resource service
also ran on a node with one execution cell. After the peer read the request and
closed before replying, the other tenant could read its own UTF-8 resource.
The same service ran after a sibling closed a pending read and after Angus
timed out a pending write. Fresh mail exchanges succeeded after the resource
service trapped. Each service needed its own grants. The resource service
used only its two clock grants and made zero network contacts in seven calls.
[Java single-cell recovery results](../testing/evidence/java-angus-foreign-resource-recovery-2026-12-06.json)

### A direct read and a scheduled read on the same cell

The signed Java workload retains a 32 KiB array while it waits on an ordinary
socket, either on its calling thread or in a task submitted through
`Executors.newSingleThreadScheduledExecutor()`. The peer releases the read
after the node observes one pending read and one live connection. Both calls
returned the stock JDK checksum of 4,177,920. Two local calls measured the
same computation without opening a connection.

The direct read used 22,834,493 fuel and the scheduled read used 23,629,837.
Both reported a guest peak of 15,131,114 bytes. The process samples cover the
entire single-cell node before the call, while the read was pending, and after
completion. The timing and memory values describe this run.
[Per-call measurements and inputs](../testing/evidence/java-scheduler-socket-cost-2026-12-06.json)

The Java socket check reads each retained audit record from a fixed journal
snapshot. A scheduled Angus Mail call returned the same eight stream events
with 128-record and single-record pages. Both scans covered all 332 retained
records. The single-record query took 89 pages.
[Signed audit comparison](../testing/evidence/java-socket-audit-retention-2026-12-06.json)

## Completed logical threads

After a healthy worker finishes on the TeaVM activation profile, the runtime releases
its thread registry entry once host settlement, pool cleanup and join notification
have all completed. A caller that retains the Thread can still join it again.
Starting it again throws `IllegalThreadStateException`. A failed or uncertain
settlement keeps its original owner through cleanup.

The signed Java application joined one worker twice and observed both the worker
and its 64 KiB payload through weak references. While the join callback was still
on the stack, both remained reachable. On a later timer turn the collector cleared
both references on each of two tenants. The original component retained both
objects at that same point. Both builds rejected restart and a fresh invocation
on each tenant saw no previous worker state. The [signed observations and per-call costs](../testing/evidence/java-completed-thread-gc-2026-12-04.json)
include both components, the ordinary JDK reference and the original guest limits.

## Ordinary scheduled executors and published timers

[The scheduled-library receipt](../testing/evidence/java-scheduled-libraries-runtime-2026-10-26.json)
records sixteen signed calls on a source-matched v14 host: twelve unchanged
Commons TimedSemaphore default-factory calls and four pending default
CompletableFuture/shutdown-rejection calls. All returned `42`, created fresh
Stores and retired the seven reported idle counters. Actual JDK/source/model
controls passed. The exercised scheduling paths passed; broader scheduler
APIs, GC, full cost/profile qualification and whole #741 remain open.

### Buffer lifetime across a scheduled mail task

A scheduled callback can retain an application buffer while it waits on an
ordinary Angus Mail socket. The stock JDK 25 and the signed TeaVM component
both retained a 256 KiB array through a collection while the task was queued.
After the peer released the read, the callback verified all 262,144 bytes.
Once the future completed and the executor shut down, another collection
cleared the weak reference to the array. Each collection also cleared its
own independent weak reference.

The node observed one pending read, one granted connection and four committed
stream operations. Its activation memory meter peaked at 14,776,854 bytes.
Broker, I/O and connection counters returned to zero. The measured process
memory, compiler heap setting and peer events are recorded alongside the
stock result. [Scheduled buffer measurements](../testing/evidence/java-scheduled-mail-buffer-lifetime-2026-12-06.json)

The installed test runs collection and its subsequent SMTP call on a fresh node with the same 4,096-record journal and 8 MiB metadata budget. Both the collection and the fresh call must commit a connect, write, read and close. A separately signed tenant also runs after collection and after revocation. [Mail journal measurements](../testing/evidence/java-signed-mail-collection-journals-2026-12-07.json)
