# Make commands

Run GNU Make from the repository root with Bash and the selected
[toolchain](toolchain.md) on `PATH`. Bare `make` prints help; it does not compile,
install dependencies or run tests. The Makefile delegates to maintained owners;
[VALIDATION.md](../../VALIDATION.md) determines which checks a change needs.
On Windows, use the supported Linux environment for native profiles. The Python
entry points remain available directly for portable metadata/documentation work.

## Select a check

| Command | Scope |
| --- | --- |
| `make validate-source` | Repository/foundation, docs/SVG/command links, CI command contracts and action pins; no Rust build or executable test discovery. |
| `make check-rust` | Shared CI formatting, locked workspace and independent production/binding checks, both Clippy policies, deterministic helper/race/example checks. |
| `make check-msrv` | The declared MSRV already installed; no automatic compiler installation. |
| `make repository-tests` | Discover and run the complete Python suite with its Linux prerequisites. Check test suppression against `HEAD` or `LSF_PYTHON_POLICY_BASE`. |
| `make contracts` | All maintained contract lanes, including their explicit fixture preparation and Python suite. |
| `make contracts-bindings` | One named contract lane; also available for `python`, `runtime`, `standalone`, `sdk-provider` and `measurements`. |
| `make sdks` | Six external-client SDK validators; guest authoring and live-node acceptance are separate. |
| `make website-check` | Prepared website source and TypeScript checks. |
| `make website-validate` | Prepared website checks, unit tests, both production builds and all five browser suites. |

`make repository-tests` uses the [same Python runner](local-tests.md) as the contracts job. It writes the discovery and execution result to
`target/ci/python-local.json`. Set `LSF_PYTHON_POLICY_BASE` to an available
full commit ID to compare test controls with a different revision.

`make help` lists the individual targets. `make fmt` explicitly modifies Rust
formatting. `make toolchain-check` checks the full pinned SDK toolchain without
installing it. Shared Cargo recipes use the pinned `cargo` found on `PATH`;
the old Make-only `CARGO` override is no longer a second recipe configuration.
`PYTHON` and `NODE` select the frontend executables. Delegated scripts retain
their own pinned-tool checks and use the active environment.

## One registered suite or case

```bash
make test-list FORMAT=json
make test-plan SUITE=latent-core.lib.latent-core FORMAT=json
make test-prepare SUITE=latent-core.lib.latent-core INVENTORY=target/local-tests/core.jsonl
make test-check SUITE=latent-core.lib.latent-core INVENTORY=target/local-tests/core.jsonl
make test-run SUITE=latent-core.lib.latent-core INVENTORY=target/local-tests/core.jsonl
```

Use the same `CASE=exact::case::name` and `INVENTORY=...` for every step when
selecting one case. `test-explain` and `test-plan` inspect metadata only.
`test-check` validates inputs; an omitted inventory can diagnose that preparation
is needed. `test-prepare` explicitly builds registered inputs. `test-run` never
builds, installs or widens a selection. Unsupported owners remain unsupported.
Paths with spaces must be quoted as one Make assignment, for example
`'INVENTORY=target/local-tests/my core.jsonl'`.

For a recorded failure, use `make test-reproduce REPORT=path/to/report.json
INVENTORY=path/to/owned.jsonl`. This forwards the original replay without a
changed-checkout override. The [local runner](local-tests.md) owns diagnostics,
exit categories and advanced controls. GNU Make itself reports a failed recipe;
use the direct CLI when consuming its structured exit codes.

## Broad clean-checkout Linux validation

```bash
make validate WORKSPACE_ROOT=target/make/my-review-run
```

Choose a fresh owned root under `target/` and a clean tracked checkout. The
preflight refuses an existing test-report directory or dirty tracked source
before compilation. While editing, use focused checks appropriate to the owner;
the [AOT input contract](aot-test-inputs.md) still requires a clean tracked source
identity and Linux x86_64. Make never commits, stashes or resets source for you.

After source, Rust, contract and client checks, the aggregate prepares and
tests the workspace. Install the [pinned wasm-tools](toolchain.md#selected-versions)
before preparation. The native stream tests need a WebAssembly component
compiled from the [committed fixture](../../crates/latent-wasmtime/src/host/native-stream-outers.wat).

To run just the workspace steps, keep the same output root throughout.

```bash
make workspace-prepare WORKSPACE_ROOT=target/make/my-review-run
make aot-prepare WORKSPACE_ROOT=target/make/my-review-run
make test WORKSPACE_ROOT=target/make/my-review-run
```

1. `workspace-prepare` checks the compiler version and committed fixture bytes.
   It writes the component and its digests under `WORKSPACE_ROOT/stream/`
   and produces the Cargo inventory in `workspace.jsonl`.
2. `aot-prepare` prepares or verifies the ahead-of-time test inputs. If an
   input changed, use a fresh root. Keep the failed run for diagnosis.
3. `test` verifies the component and AOT inputs without rebuilding them.
   It passes the verified path in `LSF_TEST_STREAM_OUTERS_COMPONENT` and
   preserves Cargo's runtime environment. Discovery and execution use the
   same Git revision. The command stops if the source changes, a test fails
   or observed cases differ from discovery.

Use `make workspace-discover WORKSPACE_ROOT=target/make/my-review-run` to
inspect a prepared inventory independently. The normal test run performs its
own discovery. Look under `WORKSPACE_ROOT/test-results/` for the results.

| File | How to use it |
| --- | --- |
| `discovery.json` | Check the selected source and discovered test harnesses. |
| `workspace-tests.log` and `workspace-execution.json` | Compare actual test results and failed or missing cases with discovery. |
| `doctests-list.log` and `doctests.log` | Compare the doctest listing with the executed examples, including compile-fail cases. |
| `signing-compatibility-list.log` and `signing-compatibility.log` | Check that the selected signing controls all ran. |

Existing test reports are never overwritten. Choose another root to repeat a run.

Make recipes sharing these roots run serially even under `make -j`. This does
not serialize separate Make processes or change bounded concurrency inside a
maintained runner. Do not start competing fixture writers against the same root.
There is no automatic cleanup target that deletes source, caches or evidence.

This aggregate is not the complete CI matrix or native/application/packaged
acceptance. Website checks, security workflows and explicitly selected scale,
profiling, resource and release campaigns retain their own gates.

## Website preparation and execution

```bash
make website-prepare
make website-browser-install
make website-validate
```

Preparation runs `website-test-toolchain`, acquires the reviewed npm bundle
and installs locked dependencies with lifecycle scripts disabled. Only the
bootstrap uses `BOOTSTRAP_NPM` (default `npm`). Validation verifies and runs
the prepared npm. Install the browser explicitly.

Use a clean checkout for full validation. `website-validate` checks source
and types, runs unit tests and builds both the project and root mounts.
It then runs the following browser suites serially. To repeat one, keep
both builds and the browser installed.

| Target | Checks |
| --- | --- |
| `make website-test-build` | Production pages, links and browser journeys |
| `make website-test-discovery` | Search, navigation and task paths |
| `make website-test-versions` | Released snapshots and isolated version switching |
| `make website-test-theme` | Desktop and mobile presentation, theme and accessibility |
| `make website-test-examples` | Language selectors, source-backed examples and setup commands |

Use `make website-coverage` for the guide acceptance checklist without a browser.

[Website development](website.md) owns pinned inputs, clean-source build guards,
browser journeys and the separate human guide review.
