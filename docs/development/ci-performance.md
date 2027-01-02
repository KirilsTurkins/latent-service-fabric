# CI performance and coverage

The target is a complete required pipeline below ten minutes with warm dependency
caches. Queue delay and cold builds are recorded separately; a short timeout or
an incomplete test run does not establish that target.

Measure elapsed time from workflow creation through the end of `CI result`.
Use the timestamps for individual jobs to identify what held up that result.
Parallel jobs overlap. Keep the separately triggered SDK, security and
publication workflows out of a comparison of the main CI workflow.

| Source | Elapsed CI time | Longest job | Website |
| --- | --- | --- | --- |
| [Beta preparation PR at `d83ad8539584`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/50094659663) | 19m 12s | Rust tests, 16m 17s | 11m 53s |
| [Development merge at `f87e92303dc9`](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/50126623394) | 19m 50s | Python contracts, 15m 50s | 9m 21s |

Both runs passed all 24 jobs on the same source tree. They show how the
longest job can change between runs. Neither establishes the warm-cache
target. Before attributing a change to caching, check the selected profile
and compare cache hits, queue delays and job timestamps.

[Shared dependency caching](ci-caching.md) reduces repeated compilation and
per-PR storage churn. Cargo still checks current sources, feature selections,
targets and toolchain identity. Test inventories, test results, signed packages
and qualification receipts remain fresh outputs of the current run.

Linux compiler jobs use the [shared Bubblewrap setup](../../packaging/dev/prepare-ci-bubblewrap.sh)
on GitHub-hosted Ubuntu runners. It checks the package version and executable
digest, then tries to create the namespaces used by the compiler. If Ubuntu
restricts namespace creation, only the sandbox launcher gets a rule. The job
must pass the probe before compiling. Check the package download, checksum
and probe separately if setup fails. The script is for disposable CI runners.
For local builds, follow the [installation guide](../how-to/install-lsf.md).

Website builds use Docusaurus 3.10.2's stable Faster implementation. Both base
paths, every maintained version, the isolated two-version fixture and all five
browser suites remain required. The [website workflow](../../.github/workflows/docs-site.yml)
runs discovery and build checks together, then version, theme and example
checks together. They use separate servers and browser processes.
Source-path validation still checks
every component for symlinks, final containment, size and case; Linux's exact-case
lookup avoids repeatedly enumerating entire directories for each document/link.
Windows retains explicit casing checks. Plugin factories share the current
configuration's prepared corpus instead of independently rebuilding it. Markdown
syntax parsing uses a bounded process-local cache keyed by exact body bytes and
format; each caller receives a separate mutable tree. File reads, path checks,
front matter, link checks and changed-example checks still run on current inputs.
Neither preparation nor parsed syntax is persisted across website commands.
The site does not display last-update metadata, so eager Git history scans stay
disabled. Windows retains the existing HTML minifier because its native SWC
cache can reject host ACLs; Linux CI uses the accelerated native HTML minifier.

The full Rust job has eight required matrix lanes: checks, workspace tests,
metadata/security qualification,
providers, public renderer, actual Angular, publication workflows and Angular T1.
Each runtime lane runs the unchanged all-target/all-feature Cargo producer on its
own checkout and verifies its fresh inventory. Complete workspace discovery,
ordinary tests, doctests and signing compatibility remain in the tests lane.
Physical qualification owns a separate runner from renderer/provider execution.
Metadata and security qualification also run independently from the ordinary
workspace tests, retaining their complete command vectors and fresh inventory.

The website runs in the official Playwright Noble image, pinned by digest and
matched to its locked browser version. The image supplies system libraries and
fonts, avoiding a repeated network-dependent apt installation. The project still
installs its exact headless browser and executes every build and browser suite.

Repository contracts use seven required variants: the complete Python suite,
bindings, runtime components, standalone workflows, six-language SDK providers,
runtime measurement smoke and optimization smoke. Python owns a checkout without
concurrent native fixture writers. Native variants rebuild their fixtures and
retain the same exact cases; collectors retain their frozen override rejection.
The local `tools/validate_contracts.sh` command still runs all validation by
default, and an unknown lane fails. Both matrices disable fail-fast, so every
selected obligation is attempted and every failure reaches `CI result`.
The profile selector fetches complete Git ancestry and trees with only its
catalogue, Cargo manifests and Rust source blobs. Offline change classification,
mode checks and reverse-dependent selection keep their existing behavior. The
result aggregator checks the same complete job contract from a catalogue-only
checkout, avoiding a second download of irrelevant frozen binary fixtures.
Rust workspace checks, independent production features, Clippy, doctests,
compatibility negatives, provider integrations and physical resource probes
retain their command vectors and profile selection. The two protected result aggregators and
the existing manual scale/resource options retain their required behavior.
