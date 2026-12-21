# Security baseline

The [security workflow](../../.github/workflows/security-baseline.yml) runs
the [RustSec worker](../../.github/workflows/security-rustsec.yml), SDK inventory,
redacted secret checks, source and workflow rules, expiry checks and canaries.
Follow the [monitoring runbook](../operations/maintained-security-monitoring.md)
to check registration, branch protection and completed scans for each branch.

## Events and scope

| Event or changed surface | Selected checks |
| --- | --- |
| Any PR into, or push to, `development` or `release` | Complete Git change selection, exception expiry, changed-present text secret scan, aggregate |
| Only Markdown/SVG, including this runbook | Secret check only; no Rust, Python SDK or other SDK build/install |
| Cargo manifests/lock, toolchain, Cargo config, platform WIT, Wasmtime host/surface or component bindings | RustSec |
| Any supported or newly discovered dependency manifest/lock | SDK inventory and OSV; Cargo changes also select RustSec |
| Source files, workflows, local actions or Dependabot config | Applicable source/workflow static rules; workflow changes also select canaries |
| Scanner controls, policies, fixtures/tests or central `tools/toolchain.toml` | All checks |
| Weekly Monday 04:23 UTC, or manual dispatch | All checks against **both `development` and `release`**, regardless of lockfile changes |

[Scope selection](../../tools/security_scope.py) uses Git object identities and the
complete diff, not a truncated GitHub changed-files page. Empty/unknown change
sets do not select a cheap success. The separate `Security baseline result`
requires successful scope and secrets, success for every selected job and an
actual skip for every unselected job. Failures, cancellations and unexpected
skips cannot pass it. Existing `CI result`, documentation/SVG profiles and cache
ownership are unchanged. The only ordinary `ci.yml` edits disable persisted
credentials on its eight checkout steps; four manual workflows receive the same
fix rather than suppressing existing workflow findings.

GitHub activates schedules from the default branch, currently `release`.
The separately approved [activation PR #461](https://github.com/KirilsTurkins/latent-service-fabric/pull/461)
merged on 2026-09-21. The default-branch coordinator pins scanner controls to
`e852442ab2801388e06d420ca6c389031c8bdd14`, independently of each scanned source.
An actual scheduled run and a later manual run passed all checks against both
maintained refs. Their exact source and advisory-database identities are retained
in the evidence ledger. Subsequent dependency or control changes still require
their own selected checks; an earlier green scan does not cover a later commit.

## Reviewed tools and rules

Official upstream release tags and commits were checked live on 2026-09-19.
[The tool lock](../../.github/security/tools.json) records the complete release
identity plus separate SHA-256 digests for each Linux/Windows x64 archive and
extracted binary. [Installation](../../tools/security_install.py) verifies both
digests before execution, then the exact version. It uses prebuilt binaries, not
`cargo install`, an unpinned installer or PR-controlled package scripts.

| Tool | Reviewed release | Full upstream commit |
| --- | --- | --- |
| cargo-audit | [0.22.2](https://github.com/rustsec/rustsec/releases/tag/cargo-audit%2Fv0.22.2) | `281452c35cf0870969042374110f099a411bc185` |
| Gitleaks | [8.30.1](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1) | `83d9cd684c87d95d656c1458ef04895a7f1cbd8e` |
| zizmor | [1.30.1](https://github.com/zizmorcore/zizmor/releases/tag/v1.30.1) | `99a054ed9283c90abdd2d5b9fb5101d27dde9783` |

External actions keep the [#281 immutable action policy](workflow-action-pins.md):
checkout `3d3c42e5aac5ba805825da76410c181273ba90b1` and setup-python
`6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`. Only static/canary jobs install the
reviewed PyYAML 6.0.5 CPython 3.13 wheel from the
[hash-locked requirements](../../.github/security/requirements.txt), with binary
wheels, `--no-deps` and `--require-hashes`. Docs-only scanning needs no Python
package installation. Tool updates require a new upstream identity/digest review
and canary run, not merely a newer version string.

Gitleaks extends the pinned release's built-in rules with one harmless synthetic
canary rule. zizmor uses its pinned `regular` rules offline, with no discovered
config, ignores or inline suppressions. The existing workflow action-pin
validator also runs. [Nine local source rules](../../.github/security/source-rules.json)
cover conspicuous TLS-verification bypasses in Rust, Python, JavaScript/TypeScript,
Go, Java and C#, Python dynamic execution, C unbounded input and shell download
pipes under `apps`, `crates`, `sdk`, `tools`, `examples` and `tests`.
These are narrow lexical checks, not interprocedural/taint analysis. Aliases,
semantic authorization mistakes and runtime resource ownership require review
and integrated tests; absence of these patterns does not certify source safety.

## Dependency inventory and fresh data

[The inventory](../../.github/security/inventory.json) is checked against discovered
manifests without running package managers, builds, setup scripts or SDK code.

| Surface | Advisory coverage and boundary |
| --- | --- |
| Root workspace and reviewed isolated native-VM fixture | RustSec scans every tracked `Cargo.lock`, with separate lock hashes and findings; every workspace member and isolated fixture must appear in its lock |
| TypeScript SDK, renderer example and isolated documentation website npm manifests/locks | OSV for every resolved direct/transitive/dev entry; registry.npmjs.org HTTPS inputs and the exact independently verified source derivations described below |
| `tools/requirements.lock`, source scanner requirements, and caller scanner requirements | OSV exact PyPI versions; unresolved ranges/options fail |
| Go client and generator modules | OSV for the complete recorded `go list -m -json all` graph and its exact Go standard-library version; normalized manifest/sum hashes, per-module checksums and generator bindings must agree |
| Java client and generators | OSV Maven coordinates for every pinned runtime/generator archive, including supported platforms; the reviewed Gradle manifest hash binds the data-only graph to its build logic |
| .NET projects | Registered transport projects require resolved NuGet locks, exact direct versions, complete transitive edges and content hashes; only reviewed exact legacy project hashes establish no-external-package status |
| Native C transport | OSV source-commit queries for pinned nghttp2, its bundled sfparse runtime, nanopb and protoc, plus exact PyPI generator/test versions; release archives also require digests and canonical upstream URLs. Upstream native advisory review remains necessary |
| C guest and operating-system libraries | No independent package-manager graph; platform C library, external toolchain and generated ABI review remain separate |

Missing locks, empty resolved graphs, manifest/lock drift, unreviewed Git/private
package sources and new unsupported manifests fail closed. Benchmark `setup.py` modules
are explicitly hashed as non-distribution helpers and are never executed.
The renderer example, website and source security directory may be entirely absent on an
older maintained ref; that is recorded as `not-shipped-at-source-revision`.
If any file in one of those directories exists, its expected manifest/lock is mandatory.
The **caller** scanner requirements are always queried, even if the scanned
branch predates the baseline. New SDK dependencies need a resolved-graph parser,
explicit inventory registration and fixtures before approval. Old Go/Gradle
manifests are accepted only at their exact reviewed no-dependency hashes and only
without a new lock. The legacy C interface allowance binds every C-tree path and
normalized file digest to one of two reviewed historical trees; adding transport
code cannot silently preserve that allowance. NuGet source configuration files
and custom `dependencies.lock.json` files participate in manifest discovery.

The [website toolchain](website.md) builds a deterministic
`npm-12.2.3-lsf-bundle-v10` distribution. The
[repair policy](../../.github/security/npm-source-repairs.json)
identifies the exact input files for the npm bundle, the website
and the framework examples. The [independent verifier](../../tools/security_npm_sources.py)
downloads authenticated archives as data, checks complete file bytes
before and after each source change, reconstructs the distributions
and checks all three locks. It executes neither the builder nor the
downloaded packages.

The installer omits `init-package-json` and `promzard` from the archive and
the dependency graph. Its `init` command fails before creating a project.
Preparation and independent reconstruction reject any nested copy of
either dependency. The installed package test checks that the lock and
the extracted tree agree.

The upstream glob and minimatch packages take part in normal advisory
scanning. Changes to the npm consumers preserve workspace selection and
adapt the tar stream API. They confer no advisory exemptions. Each
replacement has a fixed version, dependency graph and installation
path. Reject nested copies and unexpected archive members. Preserve
the nested yallist 4 dependency used by minipass-pipeline when
removing the obsolete root copy.

The [source manifest](../../website/toolchain/source.json) records the
exact versions, including undici and ip-address. Use the
[installation sequence](website.md#toolchain-and-installation) to
prepare the bundle and check the installed modules before using npm.

The cache repair retains legitimate public freshness and permitted stale reuse,
while preventing security-zeroed private, non-storable, cookie-bearing or
proxy-revalidated responses from becoming reusable through `max-stale`. The
braces repair bounds parser nesting and each of compile, expand and stringify
before recursive traversal, including supplied ASTs. Names, upstream versions,
dependency graphs, licenses and all unchanged file bytes remain intact.

OSV still receives every original package/version identity. Reports retain the
raw advisory observation hashes, total OSV finding count and exact
`source_remediated_findings`. Only the verified fixed braces distribution resolves
[GHSA-vfj7-8cjw-p6xm](https://github.com/advisories/GHSA-vfj7-8cjw-p6xm) at its
reviewed OSV modification timestamp. A changed revision, a new advisory, an
unverified lock or any source/repair/distribution drift remains blocking. This
resolution is proof of changed source bytes; no advisory exception or scanner
ignore is added. It does not assert that upstream braces 3.0.3 is fixed.

[The SDK readers](../../tools/security_sdk_graphs.py) execute no Go, Gradle,
MSBuild, C compiler, Python package or project code. Ordinary SDK CI must separately
regenerate/check the complete Go graph and perform locked package preparation;
the scanner does not assert that a hand-edited graph is a build result. Maven
build-logic changes require a new exact reviewed hash. NuGet conditional imports,
unresolved versions and additional dependency-loading directives fail rather than
being evaluated. Operating-system packages, JDK/.NET runtime distributions and
dynamically acquired provider artifacts are not covered by a zero-package record.
The Go standard-library query is version-specific advisory matching, not a
toolchain archive-authenticity or compiler-safety claim.

Every RustSec job freshly clones [`RustSec/advisory-db`](https://github.com/RustSec/advisory-db)
`main`, independently resolves remote `main`, and requires identical full commits.
This baseline adds a **14-day maximum commit age** and a five-minute future-clock
tolerance to the original identity-only slice. Even a quiet database exceeding
that bound blocks the scan; an operator must investigate, not silently extend it
or reuse cached data. The runner directly invokes `cargo-audit audit --db ...
--no-fetch --no-yanked --deny warnings --file ... --json` on a bounded staged lock.
It records the independently verified Git commit, timestamp and lock SHA-256,
requires a nonempty advisory database and rechecks unchanged DB HEAD/worktree.
With `--no-fetch`, cargo-audit can emit null DB commit metadata; the receipt does
not misrepresent that as a tool-reported commit. Yanked-crate network checks are
not covered; advisory and warning results are.

Non-Rust graphs query the official [OSV batch endpoint](https://google.github.io/osv.dev/post-v1-querybatch/)
with package ecosystem/name/version or an exact reviewed native-source commit,
not repository files or credentials. Commit-query results retain the repository
identity in local findings; an empty response is not proof that every upstream
native advisory is represented by OSV. Native dependency upgrades still require
the SDK maintainer's upstream advisory and archive-to-source identity review.
The nghttp2 graph must include exactly its reviewed sfparse source and both
bundled file hashes. Removing that runtime dependency, adding an unknown bundle
or changing its source/file shape fails the scan. The ordinary C preparation
step separately checks those hashes against the authenticated release archive.
Responses require a current HTTP Date (within one hour), exactly one result per
query and no incomplete pagination, errors or unknown result fields. Transport,
schema and freshness failures are not converted into an empty success. An empty
result for one explicit package means only that the service reported no match at
that observation time. OSV exposes no immutable database commit here: receipts
record endpoint, UTC observation, HTTP Date and request/response SHA-256 instead.
This verifies response freshness, not the completeness of upstream ingestion.

## Secret coverage and private handling

PR/push checks scan changed files still present at the selected revision,
including Markdown and SVG. Scheduled/manual checks scan the complete current
tracked text snapshot. Local runs also include non-ignored untracked files and
mark dirty source/control worktrees in their receipts; those are not exact-head
CI evidence. Text is copied as opaque `.txt` files so filename/path exclusions
cannot silently skip SVGs and deep Windows benchmark paths stay bounded.
Findings map back to the original relative path and location.

The wrapper always uses full redaction and ignores neither `.gitleaksignore`,
source baselines nor `gitleaks:allow` comments. Matches, snippets, credential values
and native scanner stderr are never printed or uploaded. Public output contains
only finding IDs, paths, package versions where applicable, positions and
content-bound fingerprints, capped at 50 findings with the full count. There is
no security artifact-upload job. Temporary staged files are removed at job end;
do not retain native scanner reports in issues, public artifacts or commits.

Binary/archive assets are counted but not scanned; known text extensions with
NUL bytes and undecodable text fail rather than silently disappearing. Archives
are not unpacked, and decoding depth is limited to two. This job is a snapshot
check, **not Git history scanning or proof that deleted/intermediate-commit
secrets were absent**. Enabled GitHub secret scanning and push protection provide
the repository service layer for their supported patterns. Non-provider patterns
and live validity checking remain disabled; no credential is exercised for triage.

If those GitHub services become unavailable, the replacement must include a
maintainer-operated full-history scan and a verified server-side/pre-receive or
private promotion gate that rejects synthetic protected pushes before publication,
with private alerts, owner response and retained redacted evidence. Local pre-push
hooks and PR snapshot checks alone are **not equivalent**. Service loss is an
open acceptance/promotion blocker until that equivalent is deployed and tested.

## Trust boundary and execution bounds

The coordinator and reusable worker use only `contents: read`, no inherited
secrets, no write permissions, no `pull_request_target`, no automatic updates or
merges, and no shared caches. Checkout credentials are not persisted. Controls
and input occupy separate checkouts; source `.cargo` settings, scripts and scanner
configs are never executed. Scanner child environments remove authentication and
tool-configuration variables and use temporary HOME/CARGO_HOME with Git prompts
disabled. PR changes to the **control code itself** remain untrusted code running
on a disposable read-only runner: code review and required checks, not directory
separation alone, defend that boundary. Never pass the operator admin token to CI.

Jobs have outer deadlines of two to eight minutes. Inner bounds include 120-second
tool downloads (96 MiB), a 90-second DB clone, 30-second remote lookup,
180-second audit, 120-second native secret/static scans and a four-minute OSV
batch loop. Inputs have a 20,000-path cap; ordinary files/locks are capped at
8 MiB, text-secret inputs at 16 MiB/file and 384 MiB total, scanner output at
8 MiB, and OSV queries at 5,000 packages in batches of 100. Linked/reparse inputs,
duplicate JSON fields and size/deadline breaches fail with fixed diagnostics.
Linux CI kills scanner process groups on timeout; local Windows checks bound the
direct scanner process, not arbitrary hostile descendant trees. No source
packages are built or launched to perform these scans.

## Ownership, updates and exact exceptions

`@KirilsTurkins` owns security triage and routes dependency findings to the
affected SDK/example/runtime maintainer. [CODEOWNERS](../../.github/CODEOWNERS)
routes control, policy, fixture and runbook changes for review; it is not itself
proof that branch protection enforces a review.

1. Treat suspected live credentials privately under the [security policy](../../SECURITY.md)
   and the enabled private vulnerability-reporting channel. Notify the credential
   owner for revocation/rotation; do not paste values, probe validity or use a
   public finding as evidence of compromise.
2. For advisories, record exact package/version/lock and advisory ID, confirm the
   dependency chain and reachable operation, and review the upstream patch and
   lock diff. Follow [#279](https://github.com/KirilsTurkins/latent-service-fabric/issues/279)
   for advisory-specific triage. A version match alone is not an LSF exploit.
3. Scanner outages, missing data and unknown inventory are failures owned by the
   security maintainer, not permission to waive an analysis or reduce its scope.
4. Submit updates and any temporary exception as reviewed PRs with fresh canaries
   and exact-head checks. No automation approves or merges dependency/workflow code.

[Dependabot configuration](../../.github/dependabot.yml) proposes weekly updates
only to `development`, capped at three open version PRs per entry. Every entry
explicitly names that target. The seven-day cooldown applies to version updates.

The Cargo group covers `wasm-encoder`, `wasmparser` and `wit-parser`. The
encoder accepts Rust types from the matching parser. When reviewing an update,
check the [toolchain pins](toolchain.md), the [Rust transform](../../sdk/rust-standard-runtime/stack-transform/README.md)
and the [native fixture lockfile](../../tools/native-fixture/Cargo.lock) together.
The npm group keeps the renderer’s Angular peer dependencies together.

GitHub security updates always target the default branch; `target-branch` cannot
redirect them. Automatic security PRs are therefore disabled while the default
branch is `release`. Vulnerability alerts and the security baseline's advisory
scans remain enabled. `python tools/security_settings.py --enable` preserves this
policy; it enables automatic security PRs only if the default branch itself is
`development`. These semantics follow the official
[Dependabot options reference](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference).
The nonstandard `tools/requirements.lock` and scanner binary pins retain a manual,
owned update process; OSV still checks their declared package graphs. Dependabot
configuration must also reach the default branch before its scheduling is active.

[Exceptions](../../.github/security/exceptions.json) require exact scanner, finding
ID, package **and version** for advisories, relative path, fingerprint, owner,
reachability/false-positive rationale, review issue/PR, created date and expiry.
Source/secret fingerprints bind the complete normalized file content and exact
line/column; advisory fingerprints bind the finding, package/version and lock
path. No wildcards, broad rule/path ignores, unowned entries or indefinite waivers
are accepted. Expiry is exclusive at UTC midnight, with a maximum 30-day lifetime;
expired or future entries fail every invocation, including docs-only scope checks.
An expired unused entry must still be removed or explicitly re-reviewed.

Use the [exception registry](../../.github/security/exceptions.json) to check
the rule, source identity, owner and expiry for each exception. Reproduce the
finding with the pinned scanner before renewing a record. If the file,
location or content changes, triage the new finding independently. Do not
copy raw matches into a review or a public log.

## Settings and operator commands

Check current settings before relying on alerts or push protection.
Read-only inventory uses an authenticated operator with repository-admin visibility:

```powershell
python tools/security_settings.py
```

`--enable` is the explicit, idempotent operator setting-change mode. API access
failures and disabled services are not success. The script never changes branch
protections, enables auto-merge, creates workflow credentials, probes a secret or
runs from CI. Re-run it at promotion and after service/permission changes.

In an isolated Python 3.13 environment, use a new ignored destination for scanner
installation. Each later scan re-verifies the installed binary and receipt:

```powershell
python -m pip install --only-binary=:all: --no-deps --require-hashes -r .github/security/requirements.txt
python tools/security_install.py --tool cargo-audit --destination target/security-tools
python tools/security_install.py --tool gitleaks --destination target/security-tools
python tools/security_install.py --tool zizmor --destination target/security-tools
python -m unittest discover -s tools/tests -p 'test_security*.py'
python tools/security_selftest.py --tools target/security-tools --scratch target/security-canaries
python tools/security_scan.py rustsec --repo . --tools target/security-tools --scratch target/security-runs
python tools/security_scan.py dependencies --repo . --tools target/security-tools --scratch target/security-runs
python tools/security_scan.py secrets --repo . --tools target/security-tools --scratch target/security-runs
python tools/security_scan.py static --repo . --tools target/security-tools --scratch target/security-runs
```

Do not overwrite an installed tool destination to hide a digest mismatch. Review
the failure and use a fresh destination for a reviewed update. For changed-file
secret scanning, supply `--base` with the full base commit; omitting it scans the
snapshot. `security_scan.py` exits 0 for no unexcepted findings, 1 for findings,
and 2 for unavailable/invalid data. The [fixture guide](../../tools/security_fixtures/README.md)
describes harmless pass/fail coverage, including why canary success means expected
bad fixtures were rejected rather than that vulnerable input was accepted.

## Updating a shared TLS dependency

Review the resolved versions in `Cargo.lock` for the node and its HTTP and
OCI clients. Rebuild the affected binaries and test certificate validation,
handshake failure and cancellation. Run the advisory check with the updated
lockfile. A passing dependency scan alone cannot establish runtime isolation
or correct capability authorization.
