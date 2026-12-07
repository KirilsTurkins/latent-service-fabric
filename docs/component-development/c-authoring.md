# C compiler and runtime profile

For application development, use [Creating a capsule](creating-a-capsule.md).
That shared tutorial has all six language choices and uses `dev init`, `build`,
`deploy` and `test`. You do not need the source-build commands below for it.

This reference is for compiler integration, custom package signing and direct
node admission. The complete source recipe is retained here for developers who
need to work below the packaged workflow.


Create an independent C project, edit its typed contract, and run its signed
package on a local node. Your application lives outside the LSF checkout and
uses a pinned copy of the maintained guest SDK.

New C tool bundles also retain the exact SDK, WIT and template inputs used by
their advanced `recipe/tools/c_capsule.py new` command. Run it with the bundle's
`sdk/bin/python -I -B` outside the checkout. All six creators use the same captured
SDK selection as source authoring, including the transactional schema/profile.
These inputs participate in the existing authenticated tool inventory; changing
the created vendor files still invalidates the SDK lock. This command grants no
runtime authority and does not replace the shared frontend workflow above.
The [installed library qualification](../testing/c-installed-library.md) records
source-candidate compilation and declaration-review checks separately from release
authentication and frontend watch operation.

Use Linux, Python 3.13.17, Zig 0.16.0, Rust 1.97.1 for the host tools,
wasm-tools 1.256.0 and wit-bindgen-cli
0.62.0. Follow the [toolchain setup](../development/toolchain.md), install
`tools/requirements.lock` in your Python environment, and run these commands
from the LSF repository root. The build tools are compiled once:

```sh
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
export LSF_C_PROJECTS="${LSF_C_PROJECTS:-$(mktemp -d "${TMPDIR:-/tmp}/lsf-c-projects.XXXXXXXX")}"
python3 tools/c_capsule.py new "$LSF_C_PROJECTS/my-greeting" --template greeting
```

Open `my-greeting/src/main.c` and `my-greeting/wit/world.wit`. They contain the
complete [greeting example](creating-a-capsule.md#1-a-greeting-capsule), including
its normal C function and generated component export. The C template preserves
the same contract and behavior. Its contract is:

```wit
greet: func(name: string) -> result<string, string>;
```

The generated project includes the authoritative WIT, generated-at-build bindings, a pinned
SDK under `vendor/lsf`, and `capsule-project.json`. Edit your `src` and `wit`
files and update the selected world in `capsule-project.json` when renaming
the contract. Keep the SDK files unchanged. The build rejects SDK drift,
path escapes and unsupported contract shapes. Put additional C sources and
headers in `src`; the build compiles the captured `.c` files with no external
library search paths. Includes relative to an application's source file work
normally. Absolute includes are outside this supported captured-source recipe.

For outside-project source libraries, captured public headers/resources and
verified Wasm static archives, follow [Captured C libraries](c-dependencies.md).
Resolve and review their immutable dependency closure before building; the
managed compiler host provides the finite source/archive recipe.

The `word-count` and `shipping` templates provide equivalent C implementations
of [Creating a capsule](creating-a-capsule.md). Choose another project directory
and replace `greeting` in the creation command with either template name.
`http-status` adds a typed, asynchronous HTTP call; its import still needs an
installed provider and an explicit deployment grant. Creating a project grants
no network access.

Select `transactional-aggregate` for the explicit Phase 4 transaction, fresh-query and deferred-intent recipe. Its [shared authoring guide](transactional-authoring.md) covers generated C owners, callback-frame retirement, the captured profile, schema and binding companion. The host owns commitment, and signed transaction execution has its own qualification matrix. The tutorial below retains its existing stateless profile.

## Ordinary libfetch HTTP profile

The opt-in `c-libfetch-http-v1` profile provides the pinned FreeBSD libfetch
frontend over `latent:http/streaming@0.3.0`. Create a fresh project with the
cooperative threading profile:

```sh
python3 tools/c_capsule.py new "$LSF_C_PROJECTS/my-fetch" --template greeting \
  --threading-profile c-context144-sync-cooperative-v1
```

In its `capsule-project.json`, select `"runtimeProfile": "c-libfetch-http-v1"`.
The finite HTTP fixture uses these existing configuration fields:

```json
{
  "runtimeProfile": "c-libfetch-http-v1",
  "threadingProfile": "c-context144-sync-cooperative-v1",
  "limits": {
    "memoryBytes": 33554432,
    "wallTimeLimitMillis": 5000,
    "cpuFuel": 1000000000,
    "logBytes": 0,
    "outboundRequests": 3
  }
}
```

These are fields within the existing project document, not a replacement for
its name, world or compiler settings. Keep the captured SDK unchanged. The
profile derives the HTTP import; admission still requires the actual streaming
provider, its destination restrictions and explicit deployment grants. No
ambient socket authority is installed.

Include `<fetch.h>` and use `fetchGetURL(url, "A")`, then ordinary `fread`,
`ferror` and `fclose` on the returned read-only `FILE *`. The URL parser and
parsed-URL GET entrypoints accept an optional `url_stat`. Content-Length supplies
the size when present. An absent length yields `-1`. Last-Modified supplies
both times in seconds since the Unix epoch. The parser accepts an HTTP date
with GMT or UTC. Missing, repeated or invalid dates yield `0`. Standalone `fetchStat`/`fetchStatURL` use an independently authorized
HEAD and close the response body before returning metadata. They require a
HEAD grant; a GET grant does not imply one. For a constructed URL, the backend
omits a literal fragment from the request target without changing the caller's
URL; query bytes and percent-encoded characters remain intact. The provider
still applies its existing destination and encoded-path restrictions. The
[signed C qualification](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/42399974726)
passed normal HEAD metadata, denial under a GET-only grant with no peer contact,
HTTP 404 and a fresh successful HEAD on source `ee0b60add5af`. This finite
local-node result is not a release-publication or complete C runtime qualification.

For an ordinary GET with a positive `url->offset`, the backend sends a single
open-ended byte `Range`; the HTTP destination must explicitly allow the `range`
request header as well as the GET path. A valid 206 must include a single
well-formed `Content-Range`. A supplied `Content-Length` must agree with it.
For a chunked response the stream checks the decoded bytes against the range.
Truncated or excess data sets `ferror` and preserves the valid prefix for the
caller. The URL reports the actual start and range length, and `url_stat`
reports the complete representation size when known.
The start may be earlier than requested; a known complete size must end at the
last returned byte.
If the server ignores the request and returns 200, the actual offset is zero.
Malformed or inconsistent partial responses and 416 are errors, with no retry.
The signed Stat/Range run exercised a valid 206, an ignored Range returning
200, a denied alternate path, an unsolicited 206 and a response that ended
before the requested offset. It also exercised HEAD 404 with a declared length
of 2^63 bytes and preserved the HTTP error. The peer observed nine requests
and no mutations across the twelve cases. The node retired all measured
physical owners after each case. A separate node refused entry with its HTTP
provider absent.
[Signed results](../testing/evidence/c-libfetch-stat-range-signed-2026-11-23.json)

The signed chunked-response run read the 51 bytes declared by a valid
Content-Range and checked their checksum. A response one byte short and a
response one byte long each exposed the expected prefix and set the C stream
error. The peer saw one request for each case. Across all fifteen
provider-backed cases it saw twelve requests and zero mutations, and the
node retired every measured physical and provider owner. A separate node
refused the call before entry with its HTTP provider absent.
[Signed chunked-range results](../testing/evidence/c-libfetch-chunked-ranges-signed-2026-11-24.json)

`fetchReqHTTP` supports bounded string request bodies for its declared HTTP
methods. The empty flags string and `A` retain their usual behavior. GET and HEAD also accept `i`. HTTP/HTTPS transport
and TLS validation belong to the typed provider; socket and OpenSSL APIs are
not exposed. FTP/file schemes, redirects, list
options, authentication callbacks, proxy configuration and writable FILE streams
refuse explicitly. Independent sharing of one FILE across threads is not qualified.

For a conditional GET or HEAD, set the parsed URL's `ims_time` and pass the
`i` flag. A nonzero timestamp sends one `If-Modified-Since` header in GMT.
The HTTP destination must allow that header for the selected method and path.
A 304 closes the response and reports `FETCH_OK` and `Not Modified`. As in
FreeBSD libfetch, `fetchXGet` returns `NULL` and `fetchStat` returns `-1`
for this outcome. The usual stream is available when the representation changed.

In the signed run, conditional GET and HEAD each received a bodyless 304.
A GET with an older timestamp read the two response bytes `ok`. A GET for a
denied path made zero peer requests. All twenty invocations retired every
measured physical and provider owner.
[Signed conditional results](../testing/evidence/c-libfetch-conditional-signed-2026-12-03.json)

Projects selecting `c-libfetch-relative-redirect-v1` may follow one root-relative
HTTP Location on a bodyless GET or HEAD. The original host, port and scheme
remain the destination. The next request receives its own path authorization
and spends a second request from the invocation budget. The first response
body closes before the next request opens. A failed close preserves its error.
The libfetch caller retains its original URL.

The supported statuses are 301, 302, 307 and 308. The ordinary `A` flag
suppresses 302 and 307. A second redirect, POST redirect, missing Location,
absolute URL or network-path reference returns `FETCH_MOVED` and `ENOTSUP`.
A duplicate Location, backslash or control character returns `FETCH_PROTO`
and `EINVAL`. The two existing libfetch profiles continue to report redirects
as unsupported. The signed programme exercised sixteen calls with twenty-one
primary requests, one POST mutation and zero alternate-origin contacts.
[Signed redirect and accounting results](../testing/evidence/c-libfetch-relative-redirect-2026-12-04.json)

The typed profile accepts credentials from the configured provider. A URL user
or password, a netrc descriptor or an application authentication callback yields
`FETCH_PROTO` and `ENOTSUP` before dispatch. The signed client sent an ordinary
eight-byte `fetchReqHTTP` POST with its media type, one Content-Length and
the provider's Authorization header. The peer committed the body once. Libfetch
reported the 307 redirect to the application and a subsequent GET succeeded.
[Signed requests and owner measurements](../testing/evidence/c-libfetch-protected-request-framing-2026-12-06.json)

Two ordinary `fetchGet` calls can keep separate response streams open in one
invocation. Each needs its own outbound request grant. The caller can read the
second binary body first, then read or close the first `FILE *`. With one
request available, the second open reports `FETCH_MEMORY` and `ENOMEM`, and
the first stream stays readable. Two held bodies used 41,116 broker buffer
bytes in the signed fixture, compared with 20,558 for one held body.
[Signed simultaneous response measurements](../testing/evidence/c-libfetch-concurrent-response-owners-2026-12-07.json)

Two tenants can use the same compiled libfetch component on one execution
cell. Each needs its own publication, runtime grants and typed HTTP provider
binding. The two providers in the signed run used separate credential files
and HTTP origins. After one tenant abandoned a response, the other read its
own two-byte binary payload. A 2 MiB activation failed before contact, and
the other tenant then read its own payload under its original 32 MiB limit.
Both installations passed ten invocations. Each peer accepted only its tenant's
requests, and every invocation finished with zero measured physical owners
and active provider counters.
[Signed two-tenant results](../testing/evidence/c-libfetch-two-tenant-bodies-2026-12-07.json)

`fetchTimeout` selects a request timeout in whole seconds. A timeout after
the peer received the request and before response headers arrived returned
`FETCH_UNKNOWN` and `EIO`. The client made one request and the provider
retained the uncertain outcome. When the peer supplied five body bytes and
held the rest, `fread` returned those five bytes, set the stream error and
reported `FETCH_TIMEOUT` with `ETIMEDOUT`. An earlier activation deadline
terminated the invocation with `deadline-exceeded`. Each case spent one
outbound request. A fresh activation then read metadata successfully.

A signed run used the original libfetch `fetchReqHTTP` entry point to send
three POSTs with `Content-Type: text/plain; charset=utf-8`. The peer observed
the exact value on the echoed POST, the POST that lost its response after
commit, and the POST cancelled after commit. Each POST reached the peer once.
The next activation sent a successful GET with no Content-Type header.
Every activation retired its physical owners and active provider counters.
[Signed POST and cancellation results](../testing/evidence/c-libfetch-post-media-2026-12-02.json)

Both HTTP profiles lower a fatal `exit(int)` request to an activation trap.
C process completion/status, `atexit` callbacks and exit-time stdio flushing
remain unsupported. Original owners remain retained through the activation's
Store cleanup; fatal-exit and exhaustion behavior require separate qualification.

The selected file ABI returns real errors: `open`, `close`, `fstat`, `mmap`,
`munmap`, `realpath` and `getcwd` fail with `ENOTSUP`; `glob` returns `GLOB_NOSYS`
with `ENOSYS`. It provides no directory, descriptor, file contents or successful
empty result. `globfree` retains its real physical deallocation behavior.

For libraries that also need ordinary libc clock/entropy support, select
`"runtimeProfile": "c-libfetch-clock-entropy-v1"` through the same normal project
configuration. The maintained profile automatically selects the HTTP and existing
clock/entropy backends; applications do not copy internal SDK sources. Install
explicit `activation-wall-v1` / `now-unix-millis`,
`activation-monotonic-v1` / `now-nanos`, and `system-random-v1` / `bytes` providers
and grants alongside the HTTP and cooperative-runtime grants. Selecting the
HTTP-only profile still grants no clocks or entropy. No ambient WASI or socket
authority is introduced.

The cooperative C verifier accepts original cores up to 1 MiB, with up to
1,152 original functions and 1,176 after transformation, including imports.
Each core may contain up to 163,840 operators, with at most 8,192 in any
function. Additional functions and branch-table labels consume part of the
same call-graph budget. See the [verification limits](../development/c-thread-preparation.md)
for how these costs fit within the 48 MiB reservation.

The ordinary call can suspend its cooperative logical pthread while another
logical pthread progresses. This does not turn the 32 MiB fixture memory limit
into an independent thread or FILE allowance. The FILE and its cookie use real
guest libc allocation inside the original Store's linear-memory envelope.
Closing the cookie releases its body/cookie owners; libc then frees the FILE.
The original Store backing remains charged until its actual cleanup, and host
HTTP upload, body and chunk owners have separate lifetimes.

The [paired signed programme](../testing/evidence/c-http-pair-signed-2026-10-31.json)
covers two independently maintained clients on the same expanded profile: the
unchanged pinned FreeBSD `fetch.c` frontend through ordinary libfetch APIs, and
25 unchanged libucl materials through its constructor, parser and
transitive URL-include calls. The HTTP/libc backend is LSF-maintained; this is not
the full upstream FreeBSD socket/TLS implementation. Ten signed cases passed:
libfetch normal/404/denied/early-close/sibling and libucl normal/404/denied/file/glob.
All ten retirements were idle and both nodes shut down cleanly and were reaped.
The sibling result is source/peer-bound; native poll-Pending was not observed.

The libucl caller registered a context macro around its ordinary URL include.
The first callback used caller-owned state. The second inspected the parsed HTTP
response, then created and disposed a nested parser while the outer callback
was running. The missing URL, denied URL, file and glob cases each returned
after the first callback. Both rebuilt clients passed all ten signed cases.
[Callback and sibling results](../testing/evidence/c-libucl-callbacks-signed-2026-11-24.json)

The [catalogue-free signed programme](../testing/evidence/c-outside-capture-signed-2026-10-31.json)
adds two identity variants of one developer-owned library, not two additional
independent clients. Both normal builds used a copied SDK source root without
documentation or catalogue data, with the original outside inputs removed after
capture. Ordinary constructor/request/destructor calls and the embedded UTF-8
resource passed both signed runs, followed by idle retirement and clean shutdown.
SDK, compiler-tool and native-binary receipt identities match the paired run;
retained native binary bytes were not independently rehashed. These finite
programmes do not qualify the full #690 HTTP/lifecycle/cancellation/uncertain-POST
matrix or the complete C cost model.

## Plain HTTP with neon

Select `c-stream-nonblocking-stdio-v2` and grant the TCP endpoint used by
the application. The checked build of neon 0.37.1 uses its public
`ne_session_create`, `ne_request_create` and `ne_request_dispatch` calls.
Its configure script links the SDK's socket and resolver objects and selects
18 original source files for plain HTTP on numeric IPv4 endpoints.

Inspect both the result of `ne_request_dispatch` and `ne_get_status`.
A delivered HTTP 404 returns `NE_OK` and exposes the response body. An
HTTP 204 completes with an empty body. Keep a buffer passed to
`ne_set_request_body_buffer` alive through dispatch. For a non-idempotent POST,
clear `NE_REQFLAG_IDEMPOTENT`. If the peer accepts the body and closes before
sending a response, the application receives an error and the external write
may already have happened.

The stock and signed clients read a chunked binary response and sent a binary
POST. Two independently captured applications produced different component
digests. Each released its stream owners after every call, including the lost
response. The qualification records guest fuel and memory, plus node process
samples before, during and after a held response.
[Stock and signed neon results](../testing/evidence/c-neon-standard-http-2026-12-06.json)

For pull-based reads, call `ne_begin_request`, read successive blocks with
`ne_read_response_block`, then call `ne_end_request` after EOF. A signed
client using two-byte buffers retained five bytes when the peer closed before
the declared response length. The next read returned an error. When the client
called `ne_close_connection` after two bytes, the peer observed the close.
Two complete requests on a single `ne_session` used one physical connection
and one outbound connection charge.
[Stock and signed block reads and session reuse](../testing/evidence/c-neon-streamed-responses-2026-12-06.json)

## Paused libcurl response callbacks

The receive callback may return `CURL_WRITEFUNC_PAUSE` to suspend delivery.
When the progress callback calls `curl_easy_pause(handle, CURLPAUSE_CONT)`,
libcurl can invoke the receive callback again before `curl_easy_pause` returns.
Keep its userdata and destination buffer alive through that call. In the signed
and native clients, the callback accepted the same five binary bytes exactly
once after resumption. When it rejected the redelivery, `curl_easy_pause`
returned `CURLE_WRITE_ERROR`. The progress callback then requested cancellation
and `curl_easy_perform` returned `CURLE_ABORTED_BY_CALLBACK`.
[Signed and native callback results](../testing/evidence/c-libcurl-response-callbacks-2026-12-06.json)

### Request body copies and the activation memory limit

Libcurl's `CURLOPT_POSTFIELDS` borrows the caller's buffer until the transfer
finishes or the application replaces it. `CURLOPT_COPYPOSTFIELDS` allocates
its own copy when the option is set. Both buffers draw on the activation's
memory budget before any request reaches the peer.

With a 32 MiB activation limit, libcurl copied a 4 MiB buffer and accepted an
8 MiB borrowed buffer. Replacing either with a four-byte copied POST body sent
one request and returned HTTP 201. Copying that same 8 MiB buffer exhausted the
activation's memory budget before dispatch. The caller received
`resource-exhausted` for `memory-bytes` and the peer received zero requests.
A fresh activation then sent the four-byte body successfully.

On stock Linux with a 32 MiB data limit, the 8 MiB copy succeeded. The 18 MiB
copy returned `CURLE_OUT_OF_MEMORY`, and the same handle then sent a small POST.
On the signed node the 18 MiB case reached the activation memory limit before
dispatch. After each of the 8 MiB and 18 MiB copy failures, an independently
signed pthread application acquired the same single cell and returned its
initial counter. Both calls left zero queued activations and stream owners.
[Stock and signed memory measurements](../testing/evidence/c-libcurl-copy-memory-limits-2026-12-06.json)

### Returning with an accepted HTTP worker

An activation that returns from its C export drains pthreads it already
accepted. A worker can finish its pending HTTP call, run its write callback
with the original userdata and release its easy handle. Place that state
in storage that outlives the returning C frame. A new pthread requested
during drain receives `EAGAIN`.

Two signed nodes ran the same libcurl worker with three caller lifetimes.
The caller that joined the worker allowed a nested pthread to run. When the
caller returned an application success or error immediately, the accepted
worker still read all four response bytes, closed the connection and updated
the original result before delivery. The subsequent independent tenant
received its own initial state on the same cell.
[Signed root outcomes and stock pthread comparison](../testing/evidence/c-libcurl-pending-root-drain-2026-12-06.json)

## 2. Build and package the project

```bash
python3 tools/c_capsule.py build "$LSF_C_PROJECTS/my-greeting" \
  --output "$LSF_C_PROJECTS/greeting-build" \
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
"$BIN/examples/capsule_authoring" demo-sign "$LSF_C_PROJECTS/releases" \
  "$LSF_C_PROJECTS/greeting-build"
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

<!-- lsf-download: c-authoring-1.sh -->

```bash
mkdir "$LSF_C_PROJECTS/node" "$LSF_C_PROJECTS/results"
python3 - <<'PY'
import json, os, secrets, shutil
from pathlib import Path
root = Path(os.environ["LSF_C_PROJECTS"])
shutil.copyfile(root / "releases/policy.json", root / "node/policy.json")
token = secrets.token_urlsafe(32)
node = {
    "formatVersion": 1, "nodeId": "c-learning-node", "dataDirectory": "data",
    "bind": "127.0.0.1:0", "securityProfile": "local-experimental-v1",
    "supplyChain": {"mode": "enforced", "policyFile": "policy.json", "clockLeaseSeconds": 5},
    "execution": {"maximumWallTimeMillis": 5000},
    "credentials": [{"token": token, "subject": "c-learner", "tenant": "examples", "role": "operator"}],
}
with (root / "node/node.json").open("x") as output:
    json.dump(node, output)
PY
"$BIN/latentd" check-config --config "$LSF_C_PROJECTS/node/node.json"
"$BIN/latentd" serve --config "$LSF_C_PROJECTS/node/node.json" \
  >"$LSF_C_PROJECTS/node/status.jsonl" 2>"$LSF_C_PROJECTS/node/diagnostics.jsonl" &
C_NODE_PID=$!
stop_c_node() {
    if [[ -n "$C_NODE_PID" ]]; then
        local pid=$C_NODE_PID result=0
        C_NODE_PID=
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
trap 'stop_c_node >/dev/null 2>&1 || true' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 - <<'PY'
import json, os, time
from pathlib import Path
root = Path(os.environ["LSF_C_PROJECTS"])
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
c_cli() { "$BIN/latent" --config "$LSF_C_PROJECTS/client.json" --output json "$@"; }
c_cli node get c-learning-node >"$LSF_C_PROJECTS/results/node.json"
```

Run `source "$HOME/Downloads/c-authoring-1.sh"`.

## 5. Publish, deploy and invoke

Publishing returns an exact publication identity. Put that identity into the
generated deployment before applying it:

Download this step's script, then run it in the same terminal. You can expand
the script to inspect the commands first.

<!-- lsf-download: c-authoring-2.sh -->

```bash
c_cli release publish-package "$LSF_C_PROJECTS/releases/my-greeting/package" \
  --evidence "$LSF_C_PROJECTS/releases/my-greeting/evidence/index.json" \
  --operation-id publish-my-greeting --expected-generation 0 \
  >"$LSF_C_PROJECTS/results/published.json"
python3 - <<'PY'
import json, os
from pathlib import Path
root = Path(os.environ["LSF_C_PROJECTS"])
deployment = json.loads((root / "releases/my-greeting/deployment.json").read_text())
published = json.loads((root / "results/published.json").read_text())
deployment["spec"]["publication"] = published["data"]["operation"]["publication"]["id"]
with (root / "results/deployment.json").open("x") as output:
    json.dump(deployment, output)
PY
c_cli deployment apply "$LSF_C_PROJECTS/results/deployment.json" --expected-generation 0 \
  >"$LSF_C_PROJECTS/results/deployed.json"
printf '["Ada"]\n' >"$LSF_C_PROJECTS/results/input.json"
c_cli invoke --service examples/my-greeting --route my-greeting \
  --contract examples:greeting/api@1.0.0 --function greet --activation-id my-greeting-valid \
  --input "$LSF_C_PROJECTS/results/input.json" >"$LSF_C_PROJECTS/results/answer.json"
c_answer() {
    python3 - "$1" <<'PY'
import base64, json, sys
data = json.load(open(sys.argv[1]))["data"]
payload = data.get("payload") or data["declaredError"]["payload"]
print(base64.b64decode(payload["data"]).decode())
PY
}
c_answer "$LSF_C_PROJECTS/results/answer.json"
printf '[""]\n' >"$LSF_C_PROJECTS/results/empty.json"
c_cli invoke --service examples/my-greeting --route my-greeting \
  --contract examples:greeting/api@1.0.0 --function greet --activation-id my-greeting-invalid \
  --input "$LSF_C_PROJECTS/results/empty.json" >"$LSF_C_PROJECTS/results/error.json" || test "$?" -eq 3
c_answer "$LSF_C_PROJECTS/results/error.json"
```

Run `source "$HOME/Downloads/c-authoring-2.sh"`.

Expected answers are `[{"ok":"Hello, Ada!"}]` and
`[{"err":"Please enter a name."}]`. Exit code 3 is a declared application
error. Connection failures, exhausted budgets and guest traps have different
outcomes. Use a new activation ID for a new request; an uncertain mutation must
be inspected before any retry.

## 6. Clean up and continue

```bash
GENERATION=$(python3 -c 'import json,os; print(json.load(open(os.environ["LSF_C_PROJECTS"]+"/results/deployed.json"))["data"]["deployment"]["generation"])')
c_cli deployment delete my-greeting --expected-generation "$GENERATION"
stop_c_node
printf 'Saved project and results: %s\n' "$LSF_C_PROJECTS"
```

Your source and results remain at that path. Edit the greeting, create a new
build directory, and repeat signing and delivery to try a change. The
[delivery and recovery](../learn/deliver-and-recover-a-capsule.md) guide explains
update and recovery principles using a separate Rust tutorial project and node.
Follow that tutorial's prerequisites and variables when using its commands;
for this project, retain the build, signing and admission path above.

For capabilities, use the [guest SDK reference](guest-sdk.md). It covers buffered
and streaming HTTP, blobs, secrets, events, local calls, randomness and metrics,
including each wrapper's close/drop rules. The C headers in
`vendor/lsf/sdk/c-guest/include/lsf` provide explicit scopes, buffer owners and
canonical async task frames. An imported effect is allowed only
by host policy. Pending calls retain their budget until the host releases them;
cancelling a subtask never proves an external effect did not occur.

The opt-in [standard clock and entropy profile](c-standard-facilities.md)
describes ordinary libc calls, captured profile selection and its current
qualification boundary.

If a build fails, inspect `BUILD-FAILED.json` and `logs/` in that attempt's output.
SDK binding drift means the SDK and generator pins disagree; do not edit the lock
to bypass it. A denied publication commonly means the policy expired, the exact
source approval differs, or an evidence file is missing. A denied HTTP call
requires checking the deployment grant, provider binding and allowed destination.

Concrete captured C dependency refusals retain a bounded origin and static code
in the compatibility report: unsupported target, native/archive object ABI,
unqualified object/runtime profile, captured C++ source and unobserved build
commands. These are pre-compilation input-validation observations, labelled
`model`; they do not claim guest execution. Unknown compiler failures and guest
process/syscall assumptions remain unresolved rather than inferred from names.
This reporting does not qualify general C++, POSIX, sockets or the full C runtime.
