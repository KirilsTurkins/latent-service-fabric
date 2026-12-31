# Exact CI suites and host correctness

The catalogue is `tools/ci/suites.json` plus bounded suite fragments under
`tools/ci/suites.d/`. It declares target identities, recipes, prerequisites,
explicit ignores and narrowly required qualification cases. Ordinary case names
come from the prepared executable. `tools/test.py list` and `plan` are offline
metadata views; they do not guess undiscovered cases or imply execution.

Website validation is required in every profile, including host correctness.
The result aggregator independently checks the complete expected job set.
The [command contract guide](ci-command-contracts.md) explains how to
review changes to required jobs and ordered steps. Run
`python3 tools/ci_coverage.py` to validate the workflows and see the current
number of required commands and delegated scripts. CI also discovers each
Python module and checks the cases it executed.

## Coverage by profile

| Boundary | Coverage | Execution owner |
| --- | --- | --- |
| Host correctness | Bounded value, admission, scheduling, routing, metadata and interface tests; selected reverse dependents | `tools/ci_fast.py`, required `fast` job |
| Runtime contracts | The entire existing ordinary workspace invocation, containment, trust, RPC and component contracts | Existing `rust` and `contracts` jobs, with exact artifact discovery |
| Product integration | Real provider services, browser isolation, Angular build/admission and live hydration, OCI and SDK integration | Existing provider/browser runners and their existing CI jobs |
| Physical/full qualification | Bounded resource measurements plus explicitly dispatched large catalog, native and measurement campaigns | Existing resource, native and qualification workflows and event conditions |

Fast feedback is **additional** for runtime-sensitive changes. Passing it does
not satisfy a selected runtime, provider, browser, security, SDK or resource job.
Full remains the fallback for unknown inputs, incomplete history, mixed inputs,
changed manifests/features/build recipes, deleted paths and shared infrastructure.
The 100,000-release catalog campaign remains explicitly dispatched; the bounded
resource gate remains required in the full profile. Release/security workflows
retain their original triggers and commands. Branch protection is not changed.

Only source changes whose *entire reverse-dependent closure* fits the current
`narrowPackages` allowlist can select the host-only profile. The larger
`fastPackages` set supplies candidate feedback for full changes too; it is not a
host-only permission list. Current state/core edits require full validation,
while an isolated workflows edit can remain narrow. The actual manifests decide,
not the package's historical interface role. Empty test targets must be explicitly
compile-only; they cannot become successful zero-test execution. Provider-only
changes are not implicitly host-only.

## Exact selection and discovery

Every workspace/all-targets/all-features test artifact has a stable ID, manifest,
target kind/name/source, platform, recipe, prerequisites, timeout and resource
class. Ordinary libtest cases are discovered from that prepared executable.
Empty required suites, unexpected ignore changes, missing explicit obligations,
missing targets and ambiguous artifacts fail. Compile-only targets remain
explicit. Named selected ignored cases and fixture-backed obligations retain
their existing owners. Adding or renaming an ordinary test needs no catalogue
case-name or count edit.

The [artifact reader](../../tools/ci_rust_artifacts.py) and shared discovery owner
validate exact Cargo package/target/source, executable and runtime-library
identities. Security selections consume the same primitives while retaining
their own case matrix. Do not introduce a competing selector or replace a real
security/runtime case with an inventory-only success.

The two `harness = false` AOT executables have distinct contracts. The supervisor
implements the registered **custom-list** protocol with exact custom case names
and completion records. The sandbox declares listing **unsupported** and uses
its separate production sandbox success marker. Neither is treated as ordinary
libtest or a successful zero-test target. Full Cargo execution and the prepared
AOT runner retain their exact listing/completion checks; see
[prepared AOT inputs](../development/aot-test-inputs.md).

The admission and scheduler compile-fail doctests remain a separate required
invocation. The signing suite still runs separately with
`ed25519-dalek/legacy_compatibility`. Each package or harness is listed and
its current discovered cases are compared with execution. Five named signing
security controls remain explicit obligations; additional ordinary cases need
no count update. Neither invocation is assumed to run under `--all-targets`.

### Ordinary test additions and merge review

Add ordinary tests in their owning source. Discovery records the current cases;
full workspace execution is compared with that discovery, including allowed
nested harness output, and a mismatch or failed case fails the job. Review test
source changes normally. Explicit ignored cases, special fixture requirements,
custom harnesses and selected security/resource obligations still require their
small owner declarations and their actual execution. Independent ordinary test
additions do not need a shared case fragment or numeric total.

```sh
python3 -m unittest tools.tests.test_ci_suite_fragments tools.tests.test_ci_suite_inventory tools.tests.test_ci_suite_discovery
```

Synthetic runner fixtures copy the primary catalogue and the `suites.d/`
fragment directory. Validate the source catalogue before copying, preserve its
bytes, and compare the loaded inventory at the destination. The owned-runner
regression detects omitted suite owners and refuses duplicate fragments before
writing a partial fixture. These fixture checks do not
replace the native ownership or signed-runtime campaigns.

## Affected inputs and offline selection

The existing classifier reads workspace manifests directly, including renamed,
workspace-inherited, optional, normal, development, build and platform-specific
path dependencies. It takes reverse dependents before choosing bounded host
packages. The actual build artifact list is checked again for Wasmtime,
Cranelift, renderer and `latent-testkit` dependencies; convenience helpers cannot
quietly enlarge the host-only build into a runtime-fixture build.

WIT, Protobuf, fixtures, scripts, SDK sources, unknown paths and shared build
infrastructure conservatively select full validation. Pure reviewed website/MDX
changes select the website profile; mixing them with product inputs selects full.
Approved prose/SVG changes retain the docs profile. Every profile requires the
website validation job; publication remains a separate operation.
The deterministic fixtures cover Rust-only, provider-only, renderer, docs/MDX,
mixed, deletion/rename, protocol, fixture, manifest and unknown changes.

Selection performs no Cargo invocation, build, installation or network operation.
The CI checkout supplies history; absent or ambiguous ancestry selects full.
NUL-delimited `--no-renames` diffs retain both sides of a rename. Issue #339's
committed/worktree preview can consume the same `classify_paths`/`Decision`
result; this change does not add a preview CLI.

`Decision.outputs()` includes the selected host packages and expected job set.
The unconditional `CI result` recomputes that set and checks every expected
`needs` entry. Failure, cancellation, missing outputs, unknown states and
unexpected skips fail the gate. Only intentionally unselected jobs may report
`skipped`; a missing job is never equivalent to an intentional skip.

## Execution evidence and contributor commands

Run the bounded tooling regression suite on Linux x86_64 without a Rust build.
Python runner/process fixtures can still require Linux ownership, Bash and
filesystem behavior; running Python on Windows does not qualify those paths:

```sh
python3 -m unittest tools.tests.test_ci_profile tools.tests.test_ci_rust_artifacts tools.tests.test_ci_suite_inventory tools.tests.test_ci_suite_discovery tools.tests.test_ci_result tools.tests.test_ci_coverage tools.tests.test_ci_contracts
python3 tools/ci_coverage.py
```

For an explicitly selected host-only workflows change, derive the current
package JSON from the existing classifier. The following execution command
consumes that selection; it is not itself a preview or classifier. It compiles
and executes tests and needs the pinned Linux toolchain:

```sh
packages="$(python3 - <<'PYCODE'
from tools.ci_profile import classify_paths
decision = classify_paths(['crates/latent-workflows/src/lib.rs'])
assert decision.profile == 'fast'
print(decision.outputs()['fast_packages'])
PYCODE
)"
GITHUB_SHA="$(git rev-parse HEAD)" python3 tools/ci_fast.py \
  --packages-json "$packages" --output target/ci-fast
```

Use the pinned toolchain. Receipts include exact executed command arguments,
individual formatting/check/Clippy/build durations, actual compiled package IDs,
all selected test names, ignore states, per-suite execution durations and final
pass/fail state. A build receipt is not reused as test-result evidence. Full CI
retains workspace discovery and ordinary/custom execution logs separately. On a
full change, the fast job additionally executes the genuinely narrow
reverse-dependent regression fixture and retains a separate receipt. That replay
does not waive the full affected CI jobs.
