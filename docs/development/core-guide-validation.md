# Core learning-path validation

Use the [first-node walkthrough](../start/first-node.md) for manual setup. These checks exercise the same interface from a disposable environment.

## First-node runner contract

Run the walkthrough with fresh credentials. Check both successful calls and
a declared error. Exercise invalid inputs, wrong credentials and a read while
the node is stopped. Restart from the same directory, verify the retained
deployment and confirm the test reaped both node processes. Record observations
from readers separately from this automated run.

[run_first_node_guide.py](../../tools/run_first_node_guide.py) accepts explicit
prebuilt CLI/node paths, the echo builder's five generated inputs and a full
caller-supplied build commit. It never compiles, downloads, executes prose,
adopts an installed service, relaxes an existing catalog profile or retries a
mutation. [first_node_guide.py](../../tools/first_node_guide.py) supplies the small
scenario, using the maintained [operator process owner](../../tools/phase2_operator_process.py)
and its cancellation/unreaped-process-group cleanup.

Each run has a 180-second useful-work bound, bounded capture, bounded input and
receipt sizes, private temporary directories and freshly generated file-only
credentials. It copies only the named generated public artifacts, checks component
and deployment identities, validates before startup, waits for authenticated
readiness, invokes under known identities, and checks retained deployment after
restart. Wrong credentials, invalid configuration/capsule, declared error and a
stopped-node read must all exhibit their expected failure classes. Cleanup must
finish before `passed:true`; source inputs and artifact/collector hashes are
rechecked before the temporary tree is removed. An error yields a fixed failure
receipt, not raw child output or a fabricated successful observation.

The source commit remains explicitly **caller-supplied**. Hashes bind the actual
files exercised, but do not prove they were built from the asserted commit.
Retain the clean build's own source/toolchain record alongside the receipt.
Neither synthetic test executables nor a renamed binary establish node identity.

## Reproduce the focused and native checks

From the repository root, under the pinned Python toolchain:

```bash
python3 -m unittest tools.tests.test_first_node_guide tools.tests.test_core_guides
python3 tools/validate_docs.py
git diff --check
```

The Python suite discovers the guide tests automatically. The synthetic
subprocess fixtures check sequencing, bounded ownership, refusal, redaction
and cleanup. The guide tests also check coverage mapping, source snippets
and Bash and Python syntax. Use the real node for RPC and guest behavior.

For **real execution**, build the native binaries and echo inputs as described in
[First node](../start/first-node.md), then invoke the automated companion:

```bash
python3 tools/run_first_node_guide.py \
  --cli "$PWD/target/debug/latent" --node "$PWD/target/debug/latentd" \
  --echo-root "$PWD/target/capsules/echo" \
  --source-commit "$(git rev-parse HEAD)" > target/first-node-guide.json
```

The asserted source commit must describe the supplied build. A later checkout
does not prove that retained binaries came from it. Keep the companion's receipt
separate from the existing [CLI integration tests](../../apps/latent/tests/standalone_cli.rs).
The latter own trap/deadline/cancellation and broader transport tests that the echo
walkthrough does not claim to cover. The current manual update/restore tutorial
uses trusted-local publications; the historical registry, signing and canary
workflows retain their separate owners and execution records.

From `website/`, under the pinned website Node/npm toolchain:

```bash
npm ci --ignore-scripts --no-audit --no-fund
npm run check
npm test
npm run build
npm run build:root
npm run browser:install
npm run test:build
```

These production checks must validate the new Start/first-node/authoring links,
rendered snippet, explicit version/profile notices and both base paths. The site
build only reads reviewed content and never runs the first-node scenario.
The added sidebar regression uses the real source index, not a standalone list
that can drift away from published routes.

## Check an automated first-node receipt

The user walkthrough now contains manual steps. Maintainers can still inspect
the automated companion receipt with this bounded reader:

```bash
python3 - "$RESULTS/receipt.json" <<'PY'
import json, sys
with open(sys.argv[1], "rb") as source:
    raw = source.read(65537)
if len(raw) > 65536:
    raise SystemExit("Receipt is too large")
record = json.loads(raw)
if record.get("schemaVersion") != "latent.first-node-guide.v1" or record.get("passed") is not True:
    raise SystemExit("The first-node walkthrough did not pass")
if (record["successfulInvocations"] != 2 or record["declaredErrors"] != 1
        or not record["retainedDeploymentInvokedAfterRestart"]
        or not record["temporaryOutputsRemoved"]
        or len(record["shutdowns"]) != 2
        or not all(item["clean"] and item["reaped"] for item in record["shutdowns"])):
    raise SystemExit("Missing invocation, recovery or cleanup evidence")
print("Two successful invocations, one declared error, retained restart, two clean stops.")
PY
```
