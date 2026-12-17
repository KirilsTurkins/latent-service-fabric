# CI Cargo recipes and dependency-cache experiment

## Status and decision

Use the baseline dependency cache and ordinary dev/test profiles by default.
The [CI workflow](../../.github/workflows/ci.yml) selects Rust 1.97.1 and tests
the minimum supported version, Rust 1.95.0, separately. All build, check and
test commands remain required for the selected profile.

The [six-sample comparison](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/37206419966)
found no consistent warm-job advantage for the alternative cache. It occupied
43.9% more space and had a higher observed maximum child RSS. Both the
recipe key and the correctness profile remain opt-in.

The ordinary CI workflow invokes reviewed recipes instead of duplicating Cargo
argument lists in shell blocks. Existing job selection, required checks,
renderer conditionals, qualification steps, artifact consumers, release builds,
and the unconditional `CI result` remain in place. The opt-in cache changes only
the Rust correctness matrix's cache identity. The required execution lanes are
described in [CI lanes](ci-lanes.md); each runtime variant retains its own complete
fresh Cargo producer without transferring native inventories between jobs.
Integration with the current shared suite inventory retains exact workspace
discovery, separate execution logs for ordinary tests, doctests and signing
compatibility, and authenticated AOT preparation before execution. All recipe
commands and delegated owners are registered in `tools/ci/contracts/`.

## Coverage map

`python3 tools/ci_cargo.py plan RECIPE` emits command arguments and the package,
feature, target, profile, declared toolchain, and coverage reason for each
invocation. This is configuration metadata, not an execution receipt. Host
means the selected compiler's host target; the cache candidate observes its
actual `rustc -vV` output rather than assuming an architecture.

| Recipe | Package/feature/target selection | Profile and retained purpose |
| --- | --- | --- |
| `format` | All workspace sources | Pinned rustfmt; no build profile |
| `workspace-check` | Workspace, all features, all targets, locked | Dev; feature-unified workspace checking |
| `bindings` | RPC with all features/all targets; independently selected default-feature component bindings on host and wasm32-wasip2; toolchain smoke and echo example on wasm32-wasip2 | Dev; all five independent host/guest checks |
| `production` | `latent`/`latentd` with all features but without `--all-targets`; independently selected `latent-wasmtime` AOT binary | Dev; production dependency graphs, not workspace dev-dependency unification |
| `clippy` | Workspace all features/all targets, then the existing strict four-package selection | Dev; preserve both lint policies and fail-fast ordering |
| `prepare` | Workspace/all-targets/all-features build, then the same test selection with `--no-run` and Cargo JSON output | Dev build and test build; normal binaries and exact harness inventory |
| `test` | Workspace/all-targets/all-features; admission/scheduler default-feature doctests; signing library with `ed25519-dalek/legacy_compatibility` and `crypto::tests` | Test; retain ordinary/custom harness execution, doctests and signing negative controls |
| `msrv` | Independently selected MSRV workspace/all-targets/all-features check | Dev; compiler version comes from `workspace.package.rust-version` |

All compilation/test invocations retain `--locked`. Default vectors are tested
against the pre-change workflow, including positional filters and the Clippy
`-- -D warnings` boundary. `--timings` may be added explicitly for Cargo's own
build observations; it does not turn a plan into a successful test result.

CI invokes the `workspace-tests`, `doctests` and `signing-compatibility` leaves
of `test` separately so the shared discovery validator checks each retained
execution log. These leaves reference the same command definitions as `test`;
they do not introduce separate test selections. Shell pipeline failures remain
fatal through `pipefail`.

The broad build before test preparation remains deliberate. A successful
`cargo test --no-run` alone is not evidence that it covers all build-mode units,
production feature resolution, examples, or profile-sensitive build scripts.
Cargo unit/fingerprint/timing observations must establish equivalence before
removing it or the separate checks.

Catalog acceptance, contract/SDK validators, scripted provider/renderer
preparation, WASM release builds, calibration and historical evidence collectors
keep their existing independent commands. The recipe helper never recursively
calls a repository validator and does not undo the duplicate-validation removal
from issue #183.

## Prepared artifacts are not cache evidence

`prepare --inventory PATH` removes an old inventory before building, writes new
Cargo output to a sibling temporary file, and publishes it atomically only after
Cargo exits successfully and the bounded stream has artifacts and a successful
final `build-finished` record. Failures, truncated output, duplicate keys,
post-completion records, source-file destinations and symlink destinations fail
closed. Stream-completion checks do not authenticate any executable.

The existing `tools/ci_rust_artifacts.py` and provider-specific runners remain
responsible for executable ownership, target/profile identity, expected tests
and execution. Their current `$RUNNER_TEMP/lsf-workspace-tests.jsonl` handoff is
unchanged. Neither a restored dependency cache nor this JSON stream is a passing
qualification, signing, resource or test receipt. Cargo still runs on a cache
hit, and command failure stops the recipe. There is no success-on-cache-hit path
or silent retry that can mask a failed test.

## Bounded cache alternatives

There are two dependency-cache variants, using the same pinned
`Swatinem/rust-cache@d1527c8f67ef9af357290475d4af4b0fab8f12e0` action:

| Variant | Selection | Difference |
| --- | --- | --- |
| Baseline | Default for PR, push and manual CI | Existing prefix/key and dependency-only paths |
| Recipe identity | Manual CI input `cargo_dependency_cache=recipe` | Observed build-compatibility digest in the non-fallback prefix and a compatible shared key, without hashing workflow layout |

Current CI selects `cache-targets: true`; its earlier explicit `.fingerprint`,
`build` and `deps` configuration also cached compiled dependencies. Neither
configuration is a compilation-cache absence baseline. The pinned action's save implementation
prunes workspace artifacts while retaining dependency material. The candidate
preserves `cache-workspace-crates: false`, `cache-bin: false`,
`cache-all-crates: false`, `cache-on-failure: false` and the same directory scope.
It does not cache all of `target`, workspace executables, credentials, signing
keys, fixture state, raw captures or positive/derived proof receipts. The action
also manages its ordinary dependency-download cache. The production cache does
not gain a second backend or compiler-cache service. Disposable local archives
used by the manual experiments below never read or write shared caches.

The compatibility digest includes the recipe's package/feature/target/profile
selection, root and nested manifests/locks/build scripts, toolchain declarations,
Cargo configuration (including parent/Cargo-home config, never credentials
files), actual Rust/Cargo and native-tool versions, host target/architecture,
runner image, and hashed build-affecting environment values. Values such as
`RUSTFLAGS`, encoded flags, profile overrides and native compiler flags invalidate
it; arbitrary environment dumps and credential values are not retained. Normal
source changes still let Cargo's own unit fingerprints decide what must rebuild.
Unrelated workflow layout and Markdown changes are not candidate key inputs.

The **entire** compatibility digest is in `prefix-key`, not only `key`:
rust-cache restore-prefix fallback must not drop the profile/toolchain/recipe
compatibility boundary. The candidate fails explicitly for compiler/wrapper,
linker or target-directory overrides that it does not observe, missing input
files, malformed Cargo configuration, unresolved tools and input bounds. It
currently supports the pinned native runner setup, not arbitrary custom SDKs.

Only successful pushes to `development` in the designated writer lanes may
save a production cache. Pull requests and all manual runs are read-only.
A cache identity failure fails the selected candidate step.
A restore miss can rebuild normally. A corrupt restored dependency may be rebuilt
by Cargo or cause a nonzero Cargo result; the latter remains a CI failure. The
real-compiler mechanism trial now observes both outcomes: an invalid fingerprint
rebuilds and a damaged dependency library produces Cargo exit 101. The local
archive control rejects a damaged digest before extracting anything. These are
not GitHub cache-service corruption trials or proof of full-suite equivalence.

## Opt-in correctness profile

`.cargo/ci-correctness.toml` is not automatically read as repository Cargo config
and is not selected by normal CI. It changes only dev/test settings: debug level
1, no incremental compilation, optimization level 0, debug assertions and
overflow checks retained, and two concurrent Cargo build jobs. Cargo jobs bound
compiler/linker processes, not every internal worker thread or total RSS.
There is no release-profile override and no benchmark, calibration or historical
evidence profile change. The helper rejects applying it to the MSRV recipe.

Current ordinary CI already selects debug level 0 and two Cargo jobs. The
earlier correctness-profile proposal uses debug level 1, so its new service
trial compares that complete candidate against today's debug-0 baseline; it
does not describe level 1 as a further reduction from current CI.

Run it only in a separate correctness-experiment checkout; do not reuse that
checkout's `target/debug` output as ordinary qualification or resource evidence:

```sh
python3 tools/ci_cargo.py plan prepare --configuration ci-correctness
python3 tools/ci_cargo.py run workspace-check --configuration ci-correctness --timings
python3 tools/ci_cargo.py run bindings --configuration ci-correctness --timings
python3 tools/ci_cargo.py run production --configuration ci-correctness --timings
python3 tools/ci_cargo.py run clippy --configuration ci-correctness --timings
python3 tools/ci_cargo.py run prepare --configuration ci-correctness --timings \
  --inventory target/ci-experiment/workspace-tests.jsonl
python3 tools/ci_cargo.py run test --configuration ci-correctness --timings
python3 tools/ci_cargo_cache.py --configuration ci-correctness
```

Use fail-fast shell execution when automating this sequence. These commands are
only its correctness build/test portion, not a replacement for the required
integration suite. The separate profile gets a different cache identity even
though Cargo's on-disk directory is still named `debug`.

## Measurement and promotion requirements

Use the shared stage evidence from
[#426](https://github.com/KirilsTurkins/latent-service-fabric/issues/426), the
selected-suite inventory from
[#427](https://github.com/KirilsTurkins/latent-service-fabric/issues/427), and the
prepared-artifact identities/runtime wiring from
[#428](https://github.com/KirilsTurkins/latent-service-fabric/issues/428).
This change does not introduce competing stage-receipt or positive artifact
identity schemas. Coordinate compatible cache reuse and lane layout with
[#431](https://github.com/KirilsTurkins/latent-service-fabric/issues/431).

For each candidate, pin the source revision, runner image/hardware class,
toolchains, selected cases and resource concurrency. Complete one cold and at
least two repeated warm executions of the **same entire declared affected
suite**. Use trusted cache writers for warm trials; repeating a read-only PR
cannot populate an absent cache. Use disposable runner/checkouts for cold trials,
not deletion of shared contributor caches. Record:

- Every stage result, selected-case parity, critical-path elapsed time, job
  elapsed time and summed runner time, including late integration consumers.
- Cache hit/miss/fallback, downloaded/uploaded bytes, restore/transfer/extraction
  and save time, archive size, actual Cargo fresh/compiled units and build/link
  timing, including cache-key observation overhead and uncached guest units.
- Peak memory where available, identifying whether it is sampled job memory,
  process-tree memory or a child-process maximum. A missing measurement is
  unavailable, never zero; distinct peak definitions are not interchangeable.

Retain full Cargo fingerprint/timing diagnostics outside dependency caches and
reference them from the shared evidence. Compare separate process invocations
as separate Cargo unit graphs. Do not infer duplication from duration alone or
sum overlapping process peaks. Account for any cross-lane artifact transfer and
cold compilation rather than moving that cost out of the reported interval.

| Configuration | Cold job / warm 1 / warm 2 | Complete Rust-recipe parity | Decision |
| --- | --- | --- | --- |
| Existing cache / current CI profiles | 1,072 / 668 / 628 s | 21 invocations and 3,184 active case identities in every sample | Retain default |
| Recipe cache / correctness config | 1,027 / 660 / 647 s | Same 21 invocations and 3,184 active case identities | Opt-in only; no demonstrated consistent warm advantage |
| Recipe cache / ordinary profiles | Not independently collected | Not independently measured | Opt-in only; no attribution to cache keys alone |

These are observed whole-job intervals from the completed October 4 service
trial, with one cold and two serial warm samples per measured configuration.
Queue time is excluded. Separate hosted runners and a fixed trial order
limit the comparison. These samples cannot establish a speedup.

No failed, cancelled, incomplete or differently selected run is eligible as a
favorable sample. A cache hit with no successful downstream validation is not a
performance win. Preserve negative and inconclusive observations as well as
improvements. Promote a default or remove an invocation only after that evidence
shows equivalent completed coverage and a net benefit including cache overhead.
The retained mechanism corruption/mismatch trials do not establish the complete
affected-CI/cache-service comparison. Python mocks in the regression tests do
not satisfy those performance criteria either.

## Actual observations and manual replay

The manual-only `Cargo recipe evaluation` workflow installs the repository's
existing pinned Rust/MSRV/Python versions. It has read-only repository
permissions and no cache restore/save action. It is not a required PR build lane
and does not split or duplicate compilation in normal CI.

`tools/ci_cargo_observe.py` runs the existing immutable recipe vectors through
`TestRun` and the shared descendant-process owner. It records source/attempt
identity, Cargo JSON artifact freshness, hashed before/after fingerprint files,
Cargo timing HTML, bounded redacted logs, GNU time wall/CPU time and maximum
child RSS. Fresh/compiled **artifact records are not rustc invocation counts**.
Maximum child RSS is not simultaneous process-tree or job peak memory. Missing
GNU time data remains unavailable, never zero. Diagnostic export failures cannot
replace an already-observed failed Cargo exit status. A failed observer removes
its inventory handoff, and no retained observation is an artifact qualification.

The observer captures Cargo JSON stdout separately from fingerprint/debug stderr.
`cargo.log` retains redacted stdout for the existing test-execution validators;
`cargo-diagnostics.log` retains redacted stderr. Both streams share the same
16 MiB output bound, original deadline, and descendant-process owner. Combining
their file descriptors can splice a debug write into a JSON record and omit a
successfully compiled target from discovery. The AOT supervisor writes its
`LSF_AOT_CASE` records to stderr. Keep both streams for case validation.

The evaluator now supplies both independently captured, redacted streams to
the original exact-case validator, with a newline separating record boundaries.
Artifact inventory still comes exclusively from raw stdout. Missing or
unbounded streams, extra/invalid/duplicate case records and incomplete selections
remain failures. A native owned-process control verifies actual stderr writes,
unchanged stdout inventory, redaction and physical cleanup; these collector
controls are separate from a completed full Rust recipe qualification.

```sh
python3 tools/ci_cargo_observe.py workspace-check --output "$RUNNER_TEMP/cargo-observations"
python3 tools/ci_cargo_probe.py --include-msrv --output "$RUNNER_TEMP/cargo-probe"
```

Output directories must be new; source-tree destinations, traversals and links
are rejected. The raw stream is bounded to 16 MiB, fingerprint observations to
20,000 files/16 MiB, and each JSON line to 1 MiB. These bounds fail explicitly,
not by truncating a successful sample. Evidence stays outside dependency caches.

### Test the archive before a full run

Use the small compiler probe first. Verify cold compilation, warm reuse,
source and feature changes, and rejection of corrupt or incompatible entries.
The probe checks the mechanism. Measure real suite duration separately.

Archive creation snapshots each regular product's bytes. Two hardlinked
local products restore as independent files. Reject archives containing
hardlink or symlink members, unsafe paths, collisions, invalid digests or
entries outside the count and byte limits.

### Actual Rust recipe replay

Enable `run_full_recipes` in the manual workflow to replay both configurations
on separate disposable runners. For a fresh disposable checkout with **no
existing `target` directory**, the equivalent local command is:

```sh
python3 tools/ci_cargo_evaluate.py --disposable-checkout \
  --configuration current --output /absolute/path/outside-the-checkout/cargo-evaluation
```

The runner executes every entry in `RUST_RECIPES`, including deterministic helper
checks, host/guest checks, production packages, both Clippy policies, preparation,
workspace tests, explicit doctests and signing compatibility, cold and twice
warm. It compares exact discovered case identities, recreates and authenticates
AOT inputs after every preparation, and invokes the existing custom/doctest/
signing execution validators. It never equates shared artifact hashes with
redundant coverage. The former target must not exist, diagnostics must live
outside the checkout, and only the target newly owned by this invocation is
reset. Archives are bounded to 16 GiB/100,000 regular files, checked for traversal,
links, duplicates, workspace products and integrity before extraction.

The output includes per-invocation observations, exact case-identity digests,
complete selected-suite wall time, discovery/AOT preparation, local prune/save/
restore costs and bytes. Partial, failed or differently selected samples remain
failed in `evaluation.json`. Local dependency archive timings are **not** GitHub
cache download/upload timings. Downstream renderer/provider qualification,
MSRV, release and calibration jobs are explicitly excluded from this local
recipe measurement and remain in normal CI. Consequently this runner cannot
promote a default on its own or replace the shared #426/#342 end-to-end evidence.

## GitHub cache-service comparison

The separate `Cargo cache service evaluation` workflow runs when its two
workflow files change on a push to `development`. It uses the same pinned
`Swatinem/rust-cache` GitHub backend and dependency-only writer settings as
ordinary CI. Production keys are not read, changed or deleted: the experiment
adds a unique run/attempt prefix to each configuration, producing an actual
cold service miss followed by two fresh-runner exact-hit observations. The
baseline retains its ordinary identity shape; the candidate places its whole
observed build-compatibility digest inside its isolated prefix. No additional
compiler-cache service is installed.

The two candidates are the current cache/profile and the explicit recipe key
with the bounded correctness profile. Their cold jobs may save only after all
reviewed invocations and artifact retention succeed on a development push.
Both warm jobs are read-only and still execute every reviewed Cargo invocation,
including both Clippy configurations, exact discovery, authenticated AOT
handoffs, custom test coverage, doctests and signing compatibility. Ordinary CI
and its independent MSRV check are unchanged. A missing warm entry or a cold
restore is a failed comparison, never a relabeled successful warm sample.

`tools/ci_cargo_service.py collect` reads completed job steps and cache entries
through the read-only GitHub API. It requires all six successful observations
on the same source and attempt, complete invocation coverage, unchanged build
identity within each candidate, identical active-case digests, observed cache
sizes and native maximum-child RSS. Cache-action time includes lookup and
compression/pruning or extraction together with service transfer. The report
keeps separate network and extraction times unset because the action API does
not measure them independently. Maximum child RSS is not simultaneous process
tree memory. Failed attempts and original recipe observations remain separate
artifacts outside the dependency caches.

When reviewing a comparison, use all six successful samples and include
restore, compilation, tests and cache upload costs. The baseline and
candidate warm whole-job means in the linked comparison were 648.0 s and
653.5 s respectively. Two warm samples per configuration on separate
runners are too few to establish a stable speedup. The collector leaves
promotion to the reviewer.

Keep independent MSRV, renderer, provider, release and resource calibration
checks in their own workflows. Those costs fall outside the Cargo comparison.

## Rollback

Select `cargo_dependency_cache=baseline` (or omit the manual input) to return to
the existing cache without changing build/test selection. Stop passing
`--configuration ci-correctness` and use a separate clean ordinary-profile
checkout before collecting qualification evidence. No release setting, product
state or evidence schema requires migration.

When changing a recipe or profile, update the represented inputs or the
cache namespace. Keep the independent checks and avoid restore fallback to
incompatible artifacts. Use an isolated namespace for a cold test so other
jobs can still use their caches.

## Fast regression checks

```sh
python3 -m pip install --requirement tools/requirements.lock
python3 -m unittest tools.tests.test_ci_cargo tools.tests.test_ci_cargo_cache \
  tools.tests.test_ci_cargo_observe tools.tests.test_ci_cargo_evaluate
```

These regression tests require no Rust compiler. Existing foundation validators
use the pinned Python dependencies. They validate argument
and coverage retention, failure and inventory handoff behavior, compatibility
invalidation, secret exclusion, candidate configuration limits and the existing
workflow's writer/scope/default invariants. They also run in the existing docs
job and repository-contract test discovery. Native process tests are required on
CI Linux; an unsupported local environment reports a skip, not passing native
coverage. Real compilation/fault probes live in the manual-only workflow.
