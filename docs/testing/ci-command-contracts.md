# Ownership-local CI command contracts

Current workflow contracts retain required job identities, while ordinary test
cases are discovered from their prepared executable or Python module.
`tools/ci_coverage.py` reads reviewed expectations from `tools/ci/contracts/` and
compares them with the source under test. It never writes expected records.
`tools/ci/suites.json` remains the single Rust suite/selection catalogue.

## What is reviewed, and where

Every semantic fragment declares `latent.ci.contracts.v1`, its kind and a review reason.
The reader discovers fragments in deterministic path order without a global
fragment index or aggregate checksum. Workflow filenames retain their `.yml` or
`.yaml` extension so equal stems cannot collide.

| Fragment | Review boundary |
| --- | --- |
| `workflows/ci.yml/workflow.json` | Workflow-wide policy and required job identities |
| `workflows/ci.yml/jobs/rust.json` | Complete ordered current job/step definitions |
| Delegated scripts and test controllers | Protected code-owner review; source digests are generated diagnostics |
| Python modules | Current discovery and recorded execution, with targeted suppression controls |

The workflow model retains every parsed field, including unfamiliar fields. It
protects triggers/filters, `needs`, conditions, runners, matrices, permissions,
environments, defaults, shell and directory inheritance, tolerated failures,
timeouts, concurrency, ordered prerequisites, action inputs, reusable-workflow
inputs/secrets, and aggregation. Unknown fields cannot disappear during
comparison. JSON unknown envelope fields, duplicate identities, duplicate/merge
YAML keys, aliases/tags, unsafe paths, symlinks and unsupported schemas fail closed.

Review delegated scripts and test changes in their source files. CI checks the
script paths, computes digests from the tested revision and discovers the
current Python cases. An empty module, duplicate cases, missing execution,
failures, unauthorized skips or unexpected successes fail validation.
The suite inventory lists explicitly required qualifications.

Step lists are never sorted. Use an explicit step `id` for new commands. Existing
name-based run identities remain supported. An existing explicit ID takes
precedence over a display name. A renamed command needs review of its current
replacement; a pin update is not permission to rename it.

## Action revisions are not command fingerprints

The structural contract retains the action repository/path and the full
invocation, but not the immutable revision. The actual revision stays in the
workflow and is independently checked by the existing
[action-pin policy](../development/workflow-action-pins.md). That policy still
requires immutable references, readable version comments, safe local paths and
maintainer review of upstream source changes.

Updating only the reviewed immutable revision of the same action (or its
version comment/YAML presentation) needs **no command-contract edit**. Replacing
the action repository/path, changing inputs, adding permissions or moving a
prerequisite is a structural change and fails until its contract is reviewed.
A different immutable SHA is different executable upstream code; structural
identity is not behavioral equivalence, approval, or evidence that upstream is
safe. Workflow/shared-tooling changes retain conservative full CI selection.
There is no auto-approval, auto-merge or privileged PR execution path.

## Scoped contributor commands

Install the existing pinned `tools/requirements.lock` dependencies. From the
repository root, validate without changing any tracked file:

```sh
python3 tools/validate_workflow_actions.py
python3 -m unittest tools.tests.test_ci_coverage tools.tests.test_ci_contracts
python3 tools/ci_coverage.py
```

For an intentional existing job change, prepare one **untracked proposal**:

```sh
python3 tools/ci_contracts.py propose job .github/workflows/ci.yml --job rust \
  --reason 'Retain existing runtime coverage and add the reviewed prerequisite'
```

Review the proposed workflow or job fragment under `target/ci/proposals/`
against its corresponding current record. Script edits and ordinary test
additions do not require a fingerprint or case-list proposal. Run the tests
that exercise the changed behavior and request the required owner review for
protected controllers. Source-observation receipts do not approve changes.

## Reading the CI inventory

The validator writes `target/ci/observed-inventory.json`, including on validation
failure when source/Git inspection is possible. The documentation lane runs it
before the broader tooling tests and uploads that receipt with `always()` under
`ci-contracts-<event-sha>`. The artifact label is not the source identity: the
receipt's `testedCommit` comes from the **actual checked-out Git HEAD**, including
GitHub's tested PR merge commit when applicable. A dirty-worktree flag and the
actual relevant source paths/digests distinguish local modifications.

Receipts contain schema version, observed workflow policy/job digests, command
digests, observed Python case identities, and script/source fingerprints. They do not copy the process environment, raw workflow `env` values,
run scripts, secret values or exception text. Malformed source retains the safe
available path hashes and observation-error categories rather than erasing the
failure. Receipt destinations must be untracked and under `target/ci/`; source
contracts and symlinked destinations cannot be overwritten.

`validationStatus: passed` means contract validation passed, **not** that the
commands or tests executed successfully. Existing execution/discovery logs and
result aggregation remain authoritative. Missing outputs, failed/cancelled jobs,
unexpected skips and incomplete job sets still fail `CI result` through the
existing `ci_result.py` owner. An unconditional complete result topology and its
untolerated invocation are additionally checked independently of the snapshot.

A structural mismatch names its workflow/job. Review script and test changes
in their actual source, and inspect discovery and execution results. Receipts are diagnostics, not replacement
expectations. Never copy an observed aggregate back into reviewed inputs.

## Protected controller review

[CODEOWNERS](../../.github/CODEOWNERS) identifies reviewers for workflows,
contracts, test controllers and policy tests. Check the target branch's
current review settings and the results for the tested commit. A source
digest establishes file identity. Review the behavior of each changed
controller independently.

Python suppression checks compare the current test sources with the
GitHub-provided event base without executing a second base-branch test build.
The Python runner records discovered, executed, skipped and failed identities
against the tested source and recipe. Existing platform exceptions are checked
against their baseline source. Direct new skip or discovery controls fail closed;
review must also examine indirect helper and environment changes. A missing comparison commit is a failure, not an approval.

## Reviewing and rebasing workflow changes

Rebase on the target branch before changing a workflow. Review each
modified job against its current contract. Keep independent changes in
their own workflow and job files. If two changes affect one job, check
the combined steps, conditions and prerequisites before updating its
contract.

| Check | Current owner |
| --- | --- |
| Profile selection, unconditional aggregate and missing/failing job refusal | `ci.yml` profile/result jobs, `ci_profile.py`, `ci_result.py` and their tests |
| Docs, repository contracts and SDK checks | Current `ci.yml` docs/contracts/sdks job contracts and their maintained validators |
| Rust, doctests, signing compatibility and MSRV | Current `ci.yml` rust/msrv contracts, `ci_cargo.py` recipes and suite discovery |
| OCI/provider and browser execution | Current `ci.yml` OCI and Rust lane contracts, provider/renderer owners and execution receipts |
| Resource/catalog and phase measurements | Current catalog and phase measurement workflow contracts and their resource owners |
| Native release, candidate, VM, attestation and publication | Current native-runtime and native-runtime-release workflow contracts and release gate tests |
| Security scope, secrets, static analysis, dependency audits and fail-closed canaries | Current security-baseline/security-rustsec workflow contracts and security tests |
