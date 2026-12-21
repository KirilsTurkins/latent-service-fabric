#!/usr/bin/env python3
"""Validate an explicitly selected release identity and exact native VM receipts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tomllib

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.native_runtime import files, transition, verify
from tools.native_runtime.common import InstallError, document, encode, execute, require

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT = "native-runtime-publish"


def github_environment():
    return {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "GH_HOST": "github.com",
            "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "GH_TOKEN": os.environ["GH_TOKEN"]}


def github(path):
    status, output = execute(["gh", "api", "repos/" + verify.REPOSITORY + "/" + path],
                             environment=github_environment(), timeout=30, maximum=1_048_576, stdout_only=True)
    require(status == 0, "release-gate-github-read-failed")
    return document(output)


def reviewed_ci(run: dict, commit: str) -> None:
    require(run.get("head_sha") == commit and run.get("status") == "completed" and run.get("conclusion") == "success",
            "successful-exact-head-reviewed-ci-required")
    require(run.get("path") == ".github/workflows/ci.yml"
            and run.get("head_repository", {}).get("full_name") == verify.REPOSITORY
            and run.get("event") in {"push", "pull_request", "workflow_dispatch"}, "maintained-own-repository-ci-required")


def select_predecessor(run: dict, compatibility: dict) -> dict:
    require(run.get("path") == verify.RELEASE_WORKFLOW
            and run.get("head_repository", {}).get("full_name") == verify.REPOSITORY
            and run.get("event") == "workflow_dispatch", "predecessor-must-use-exact-release-workflow")
    matches = [item for item in compatibility["upgradeFrom"] if item["sourceCommit"] == run.get("head_sha")]
    require(len(matches) == 1, "one-committed-exact-native-predecessor-required")
    return matches[0]


def require_remote_tag(version: str, commit: str) -> None:
    reference = github("git/ref/tags/" + verify.version(version))["object"]
    for depth in range(3):
        require(verify.SOURCE.fullmatch(reference["sha"]), "invalid-remote-tag-object")
        if reference["type"] == "commit":
            require(reference["sha"] == commit, "remote-release-tag-moved-from-reviewed-commit")
            return
        require(reference["type"] == "tag" and depth < 2, "bounded-commit-or-annotated-tag-required")
        reference = github("git/tags/" + reference["sha"])["object"]
    raise InstallError("remote-release-tag-not-resolved")


def check_first_state(report: dict, manifest: dict, phases: dict, external: bool) -> None:
    """Check retained stateless work and the first store, never claim an old database upgrade."""
    from tools.native_upgrade_candidate import predecessor_ref

    previous = report["predecessor"]
    require(previous in manifest["compatibility"]["upgradeFrom"]
            and "predecessorCounterSha256" not in report and verify.transaction_engine(manifest["engine"]) is not None,
            "first-state-requires-authenticated-stateless-predecessor")
    purpose = report["purpose"]
    auth = report["predecessorAuthentication"]
    policy = verify.publisher_policy(auth["policy"], previous["version"], purpose == "candidate")
    require(policy["purpose"] == purpose and policy["sourceCommit"] == previous["sourceCommit"]
            and (purpose == "release" or policy["sourceRef"] == predecessor_ref(previous))
            and (purpose == "candidate") == verify.upgrade_version(manifest["version"])
            and all(auth.get(key) == report["authentication"][key] for key in ("verifierSha256", "trustedRootSha256"))
            and all(verify.SHA256.fullmatch(auth.get(key, "")) for key in ("checksumsSha256", "attestationSha256")),
            "first-state-predecessor-authentication")
    echo = report.get("predecessorEchoSha256", "")
    pair = phases["upgrade"]["details"]["upgrade"]
    observed = set(phases["upgrade"]["checks"])
    require(verify.SHA256.fullmatch(echo) and pair.get("stateBeforeUpgrade") is False
            and pair.get("onlyApprovedCompilerDigestChanged") is True
            and pair.get("retained", {}).get("componentDigest") == "sha256:" + echo
            and pair["retained"].get("publicationId")
            and {"reviewed-upgrade-installed", "packaged-echo-invocation-after-compatible-upgrade",
                 "packaged-echo-invocation-after-unsupported-downgrade-rejection",
                 "downgrade-refused-release-engine-identity"} <= observed,
            "first-state-requires-retained-echo-and-downgrade-refusal")
    if external:
        require("compiler-refused-before-journal" in observed
                and "retainedUpgrade" not in phases["upgrade"]["details"],
                "first-state-compiler-approval-and-no-retained-store")
    else:
        rootless = phases["rootless"]
        retained = rootless["details"].get("previousEcho", {})
        require(retained.get("componentDigest") == "sha256:" + echo and retained.get("publicationId")
                and {"packaged-echo-invocation-rootless-stateless-upgrade", "downgrade-refused-release-engine-identity"}
                <= set(rootless["checks"]), "first-state-rootless-echo-required")


def counter_upgrades(report: dict, manifest: dict) -> None:
    digest = next((entry["sha256"] for entry in manifest["files"]
                   if entry["path"] == "examples/counter/component.wasm"), None)
    previous = report["predecessor"]
    first = transition.first_state(previous, manifest)
    if digest is None:
        require(not first and "transactionState" not in manifest.get("engine", {}), "packaged-counter-required")
        return
    phases = {item["phase"]: item for item in report["guestResults"]}
    external = report["profile"] == "external-capsule-v1"
    if first:
        check_first_state(report, manifest, phases, external)
    expected_guest = digest if first else report.get("predecessorCounterSha256")
    require(report.get("counterComponentSha256") == digest and isinstance(expected_guest, str)
            and verify.SHA256.fullmatch(expected_guest), "counter-upgrade-guest-identity")
    if external:
        required = {"initial": {"same-version", "original"},
                    "retained": {"reboot", "stopped-backup", "remove-and-reinstall"},
                    "upgrade": {"stateless-downgrade-refusal"}}
        transitions = [("upgrade", "upgrade", False)]
        if not first:
            required["upgrade"].update({"retained-upgrade", "stateful-downgrade-refusal"})
            transitions.append(("upgrade", "retainedUpgrade", True))
    else:
        required = {"rootless": {"rootless-reinstall", "rootless-remove-and-reinstall",
                                 "rootless-first-state" if first else "rootless-retained-upgrade",
                                 "rootless-downgrade-refusal"}}
        transitions = [("rootless", "firstStateUpgrade" if first else "retainedUpgrade", not first)]
    target_phase = "initial" if external else "rootless"
    require("refused-missing-checkpoint-without-initialization" in phases[target_phase].get("checks", []),
            "candidate-missing-checkpoint-control-required")
    for phase, checks in required.items():
        observed = phases[phase].get("checks", [])
        require(all(("retained-counter-commit-rejection-and-minimum-view-" + check) in observed
                    for check in checks), "counter-upgrade-result-and-view-checks")
    for phase, name, stateful in transitions:
        pair = phases[phase].get("details", {}).get(name, {})
        original = pair.get("counter") or {}
        require(pair.get("fromVersion") == previous["version"] and pair.get("fromCommit") == previous["sourceCommit"]
                and pair.get("toVersion") == manifest["version"] and pair.get("toCommit") == manifest["sourceCommit"]
                and pair.get("stateBeforeUpgrade") is stateful and pair.get("unsupportedDowngradeRejected") is True
                and original.get("selected", {}).get("componentDigest") == "sha256:" + expected_guest
                and all(isinstance(original.get(key), str) and re.fullmatch(r"[a-f0-9]{64}", original[key])
                        for key in ("commit", "reject"))
                and original["commit"] != original["reject"] and original.get("minimum"),
                "actual-counter-upgrade-pair-required")


def check_guest_results(report: dict, manifest: dict, *, upgrading: bool) -> None:
    """Check what actually ran before either a candidate or a release VM can pass."""
    prerequisites = report.get("guestPrerequisites")
    auth = report.get("authentication")
    require(isinstance(prerequisites, dict) and isinstance(auth, dict)
            and prerequisites.get("noGuestPackageInstallation") is True
            and prerequisites.get("ghTrustedBeforeBundle") is True
            and prerequisites.get("sshHostKeyPinnedBeforeBoot") is True
            and prerequisites.get("network") == "qemu-user-restrict-hostforward-ssh-only"
            and all(isinstance(auth.get(field), str) and verify.SHA256.fullmatch(auth[field])
                    and prerequisites.get(pin) == auth[field] for field, pin in
                    (("verifierSha256", "ghSha256"), ("trustedRootSha256", "trustedRootSha256"))),
            "clean-native-guest-verification-prerequisites-required")
    for name in ("initialBootId", "rebootedBootId"):
        require(isinstance(report.get(name), str)
                and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", report[name]),
                "vm-boot-identity-required")
    require(report["initialBootId"] != report["rebootedBootId"], "real-vm-reboot-required")
    expected = ["initial", "retained"]
    if upgrading:
        expected.append("upgrade")
    if report["profile"] == "local-experimental-v1":
        expected.append("rootless")
    results = report.get("guestResults")
    require(isinstance(results, list) and len(results) == len(expected), "packaged-native-phase-count")
    for phase, item in zip(expected, results):
        boot = report["initialBootId" if phase == "initial" else "rebootedBootId"]
        require(isinstance(item, dict) and item.get("schemaVersion") == "latent.native-vm-guest.v1"
                and item.get("phase") == phase and item.get("passed") is True
                and item.get("profile") == report["profile"] and item.get("bootId") == boot
                and type(item.get("uid")) is int and (item["uid"] > 0 if phase == "rootless" else item["uid"] == 0)
                and item.get("sourceCommit") == manifest["sourceCommit"]
                and item.get("archiveSha256") == manifest["archive"]["sha256"]
                and "installer-repeats-offline-publisher-verification" in item.get("checks", []),
                "packaged-native-phase-identity-" + phase)
    if upgrading:
        predecessor = report.get("predecessor")
        upgrade = results[2].get("details", {}).get("upgrade", {})
        require(predecessor in manifest["compatibility"]["upgradeFrom"]
                and upgrade.get("fromVersion") == predecessor["version"] and upgrade.get("fromCommit") == predecessor["sourceCommit"]
                and upgrade.get("toVersion") == manifest["version"] and upgrade.get("toCommit") == manifest["sourceCommit"]
                and upgrade.get("unsupportedDowngradeRejected") is True, "actual-declared-version-pair-required")
        counter_upgrades(report, manifest)


def check_completed_vm(report: dict, manifest: dict, profile: str, purpose: str) -> dict:
    require(report.get("schemaVersion") == "latent.native-vm-result.v1" and report.get("profile") == profile
            and report.get("purpose") == purpose and report.get("passed") is True
            and report.get("acceptanceComplete") is True and report.get("gaps") == [], "complete-real-native-vm-receipts-required")
    require(report.get("sourceCommit") == manifest["sourceCommit"] and report.get("harnessSourceCommit") == manifest["sourceCommit"]
            and report.get("version") == manifest["version"]
            and report.get("archiveSha256") == manifest["archive"]["sha256"], "vm-receipt-exact-source-and-artifact-required")
    check_guest_results(report, manifest, upgrading=True)
    policy = verify.publisher_policy(report["authentication"]["policy"], manifest["version"], purpose == "candidate")
    require(policy["purpose"] == purpose and policy["sourceCommit"] == manifest["sourceCommit"],
            "vm-artifact-publisher-identity-required")
    return {"initialBootId": report["initialBootId"], "rebootedBootId": report["rebootedBootId"],
            "predecessor": report["predecessor"], "kernel": report["guestResults"][0]["kernel"],
            "imageSha256": report["image"]["imageSha256"]}


def receipts(root: Path, manifest: dict) -> dict:
    require(not verify.upgrade_version(manifest["version"]), "upgrade-test-artifact-is-not-a-release")
    require("developmentTest" not in manifest, "development-test-artifact-is-not-a-release")
    reports = {}
    for profile in ("local-experimental-v1", "external-capsule-v1"):
        path = root / (profile + ".json")
        report = document(files.read(path, 262144), 262144)
        reports[profile] = {**check_completed_vm(report, manifest, profile, "release"),
                            "receiptSha256": files.digest(path)}
    return reports


def reviewed_toolkit(selection, version, license_text, notice):
    """Check the committed selection before requesting the protected publisher."""
    from tools.dev_workflow import candidate_release
    from tools.prepare_dev_packaged_probe import VERIFIERS

    try:
        require(selection.get("version") == version, "toolkit-version-must-match-release")
        candidate_release.check_selection(selection, selection["policies"],
                                          candidate_release.terms(license_text, notice), VERIFIERS["linux"])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise InstallError("review-qualified-toolkit-selection-and-release-terms") from error


def review_read(path: Path, maximum: int) -> bytes:
    """Read public staged material. The native publisher keeps its Linux descriptor checks."""
    if os.name == "nt":
        from tools.dev_workflow import paths
        from tools.dev_workflow.common import DevError

        try:
            return paths.read(path.parent, path.name, maximum)
        except DevError as exc:
            raise InstallError("unreadable-toolkit-review-input") from exc
    return files.read(path, maximum)


def review_names(directory: Path) -> set[str]:
    if os.name == "nt":
        from tools.dev_workflow import paths

        with paths.directory(directory):
            return set(os.listdir(directory))
    with files.directory(directory) as descriptor:
        return set(os.listdir(descriptor))


def staged_digest(directory: Path, name: str, maximum: int) -> tuple[str, int]:
    if os.name == "nt":
        from tools.dev_workflow import paths
        from tools.dev_workflow.common import DevError

        try:
            checksum, size = paths.digest_file(directory, name, maximum)
            return checksum.removeprefix("sha256:"), size
        except DevError as exc:
            raise InstallError("staged-toolkit-asset-mismatch") from exc
    with files.regular(directory / name, maximum) as descriptor:
        return files.digest_fd(descriptor, maximum)


def approved_toolkit(root: Path, version: str, checksum: str) -> dict:
    """Bind the maintainer's explicit dispatch to the complete tagged selection."""
    raw = review_read(root / "packaging/dev/release-selection.json", 262144)
    require(checksum == "sha256:" + hashlib.sha256(raw).hexdigest(),
            "approved-toolkit-selection-digest-required")
    selection = document(raw, 262144)
    reviewed_toolkit(selection, version, review_read(root / "LICENSE", 65536), review_read(root / "NOTICE", 65536))
    from tools.dev_workflow.candidate_release import has_launcher
    if has_launcher(version):
        from tools.lsf_wheel import requirements
        require(review_read(root / "packaging/dev/lsf-requirements.txt", 4096) == requirements(selection),
                "reviewed-launcher-requirements-changed")
    return selection


def toolkit_summary(selection: dict, checksum: str) -> dict:
    records = [row for group in selection["bundles"].values() for row in group["files"]]
    return {"selectionSha256": checksum, "sourceCommit": selection["sourceCommit"],
            "developerRun": selection["developerRun"], "nativeRun": selection["nativeRun"],
            "qualificationRun": selection["qualificationRun"], "assets": len(records),
            "bytes": sum(row["size"] for row in records), "license": selection["license"]}


def toolkit_files(directory: Path, selection: dict) -> dict[Path, dict]:
    """The authenticated selection supplies every expected name and per-file bound."""
    expected = {row["asset"]: {"size": row["size"], "sha256": row["sha256"]}
                for group in selection["bundles"].values() for row in group["files"]}
    require(review_names(directory) == set(expected), "complete-reviewed-toolkit-required")
    for name, row in expected.items():
        require(staged_digest(directory, name, row["size"]) == (row["sha256"], row["size"]),
                "staged-toolkit-asset-mismatch")
    return {directory / name: row for name, row in expected.items()}


def gate(arguments):
    verify.version(arguments.version)
    require(verify.SOURCE.fullmatch(arguments.commit) and re.fullmatch(r"[1-9][0-9]{0,14}", arguments.ci_run), "exact-release-gate-inputs-required")
    require(os.environ.get("GITHUB_REPOSITORY") == verify.REPOSITORY
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_REF") == "refs/tags/" + arguments.version
            and os.environ.get("GITHUB_SHA") == arguments.commit, "release-dispatch-must-use-approved-exact-tag-and-commit")
    status, head = execute(["git", "rev-parse", "HEAD"], cwd=str(ROOT))
    require(status == 0 and head.decode().strip() == arguments.commit, "release-checkout-must-be-exact-reviewed-commit")
    version = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]["version"]
    require(version == arguments.version, "release-version-must-match-reviewed-source")
    require_remote_tag(arguments.version, arguments.commit)
    ci = github("actions/runs/" + arguments.ci_run)
    reviewed_ci(ci, arguments.commit)
    compatibility = document(files.read(ROOT / "packaging/linux/compatibility.json"))
    predecessor = None
    if arguments.predecessor_run:
        require(re.fullmatch(r"[1-9][0-9]{0,14}", arguments.predecessor_run), "invalid-predecessor-run")
        predecessor = select_predecessor(github("actions/runs/" + arguments.predecessor_run), compatibility)
    if arguments.publish:
        require(predecessor is not None, "publication-requires-reviewed-compatible-native-pair")
        selected = approved_toolkit(ROOT, arguments.version, arguments.toolkit_sha256)
        environment = github("environments/" + ENVIRONMENT)
        require(any(rule.get("type") == "required_reviewers" and rule.get("reviewers")
                    for rule in environment.get("protection_rules", [])), "configure-required-reviewer-release-environment-before-publication")
    result = {"schemaVersion": "latent.native-release-decision.v1", "version": arguments.version,
              "sourceCommit": arguments.commit, "reviewedCiRun": arguments.ci_run, "reviewedCiUrl": ci["html_url"],
              "predecessor": predecessor, "predecessorRun": arguments.predecessor_run, "publicationRequested": arguments.publish,
              "publisherPolicy": {"schemaVersion": "latent.native-publisher-policy.v1", "repository": verify.REPOSITORY,
                                  "workflow": verify.RELEASE_WORKFLOW, "sourceRef": "refs/tags/" + arguments.version,
                                  "sourceCommit": arguments.commit, "version": arguments.version, "purpose": "release"}}
    if arguments.publish:
        result["toolkit"] = toolkit_summary(selected, arguments.toolkit_sha256)
    if arguments.receipts is not None:
        require(arguments.release_directory is not None, "release-directory-required-with-vm-receipts")
        manifest = verify.manifest(document(files.read(arguments.release_directory / "release.json")), arguments.version)
        require(manifest["sourceCommit"] == arguments.commit, "release-manifest-must-match-approved-commit")
        result["vmReceipts"] = receipts(arguments.receipts, manifest)
        result["archiveSha256"] = manifest["archive"]["sha256"]
    arguments.output = files.absolute(arguments.output)
    require(arguments.output.is_relative_to(ROOT / "target") and not arguments.output.exists(), "new-owned-release-gate-output-required")
    arguments.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    files.create(arguments.output, encode(result))
    if arguments.github_output:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write("version=" + arguments.version + "\n")
            stream.write("predecessor-version=" + (predecessor["version"] if predecessor else "") + "\n")
            stream.write("predecessor-commit=" + (predecessor["sourceCommit"] if predecessor else "") + "\n")
    return result


def authenticate_developer_selection(arguments, publisher, policy):
    selection = arguments.release_directory / "developer-selection.json"
    selection_bytes = files.read(selection, 262144)
    require(selection_bytes == files.read(ROOT / "packaging/dev/release-selection.json", 262144),
            "reviewed-developer-selection-changed")
    selected = document(selection_bytes, 262144)
    require(selected.get("schemaVersion") == "latent.developer-release-selection.v1"
            and selected.get("version") == arguments.version
            and selected.get("purpose") == "controlled-development-toolkit",
            "developer-selection-version-and-purpose")
    command = verify.verification_command(str(publisher.verifier), selection,
        arguments.release_directory / "SHA256SUMS.sigstore.json", publisher.roots, policy)
    status, _observed = execute(command, timeout=60, maximum=2_097_152)
    require(status == 0, "developer-selection-attestation-identity-mismatch")
    return selected


PERFORMANCE_VERSION = "0.1.0-beta.2"


def release_title(version: str) -> str:
    if version == PERFORMANCE_VERSION:
        return f"LSF {version} - Faster requests, durable commands and local builds"
    if version == transition.PROJECT_VERSION:
        return f"LSF {version} - Simple setup and small capsule projects"
    if version == transition.FIRST_STATE_VERSION:
        return f"LSF {version} - Transactional state and durable effects"
    return f"LSF {version} - Experimental native Linux runtime"


def performance_notes(metadata: dict, toolkit: dict, source: str) -> str:
    version = metadata["version"]
    repository = f"https://github.com/{verify.REPOSITORY}"
    docs = f"https://kirilsturkins.github.io/latent-service-fabric/docs/{version}"
    return (
        f"# LSF {version}\n\n"
        "This beta focuses on request latency, durable commands and the time between a source edit "
        "and the next checked response. Each invocation still starts with a fresh guest instance.\n\n"
        "## Try the developer tools\n\n"
        f"[Install LSF]({docs}/how-to/install-lsf/) on Linux or Windows with WSL2 using the "
        f"[pinned installer]({source}/packaging/dev/lsf-requirements.txt). Create a project with "
        "`lsf new hello --lang c`, enter `hello` and run `lsf run Ada`. Edit the greeting and run it "
        "again. The foreground workflow reuses verified tool inputs and checks the current project "
        "and access before executing it. Rust, Go, TypeScript, Java and C# are also available.\n\n"
        f"For an existing project, [review the toolkit update]({docs}/how-to/toolkit-maintenance/) "
        "and commit the reviewed `lsf.lock` with the source. The Rust guest bindings now use "
        "wit-bindgen 0.64.1 for standard builds. Specialized worker adapters retain their own pins.\n\n"
        "## Measure your workload\n\n"
        f"The [benchmark guide]({source}/benchmarks/performance/README.md) separates warm requests, "
        "portable first calls, durable writes, fresh queries and installed developer commands. "
        "Use the same load, resources, guest bytes and trust policies on both sides. "
        f"Review the [engine settings]({docs}/reference/standalone-node/) before enabling "
        "`fast-compile`. It can reduce preparation time at the cost of steady-state guest speed.\n\n"
        "## Native upgrade\n\n"
        f"Start from the published {transition.PROJECT_VERSION} archive. Back up the node, "
        f"[verify the archive]({source}/packaging/linux/INSTALL.md) named `{metadata['archive']['name']}` "
        "and check retained deployments and command results after restart. Wasmtime 48.0.12 and "
        "the redb 5.0.1 transaction format on local ext4 are unchanged. Direct downgrade is unsupported.\n\n"
        f"[Full source comparison]({repository}/compare/{transition.PROJECT_VERSION}...{version})\n\n"
        "## Release verification\n\n"
        f"[Packaged developer qualification]({repository}/actions/runs/{toolkit['qualificationRun']}) "
        "covers the selected developer artifacts. "
    )


def project_notes(metadata: dict, toolkit: dict, source: str) -> str:
    version = metadata["version"]
    repository = f"https://github.com/{verify.REPOSITORY}"
    docs = f"https://kirilsturkins.github.io/latent-service-fabric/docs/{version}"
    return (
        f"# LSF {version}\n\n"
        "Start an application with `lsf new hello --lang c`, enter the new directory and run "
        "`lsf run Ada`. The same workflow works with Rust, TypeScript, Go, Java and C#/.NET. "
        "Edit the handler and run it again, or use `lsf run --watch`.\n\n"
        "## Start with a small project\n\n"
        f"- [Install the command]({docs}/how-to/install-lsf/) on Linux or Windows with WSL2. "
        f"The [pinned installer]({source}/packaging/dev/lsf-requirements.txt) selects this release's wheel. "
        "Choose a language when you need its compiler. Server, client and application installs stay separate.\n"
        f"- [Share your project]({docs}/how-to/small-application-projects/) with source, tests, `lsf.toml`, "
        "one `lsf.lock` and the language files it needs. LSF restores verified SDKs outside the checkout. "
        "Built-in operations need no WIT file. You can own a contract and check it before publishing.\n"
        f"- [Migrate a beta.0 project]({docs}/how-to/migrate-capsule/) with a preview, "
        f"[review dependencies]({docs}/how-to/application-libraries/) and "
        f"[prepare a disconnected build]({docs}/how-to/toolkit-maintenance/).\n\n"
        "## Build and deliver\n\n"
        f"- [Run a counter]({docs}/how-to/application-state/) without a broker, recover the original "
        "command after a lost reply and add delivery destinations separately.\n"
        f"- [Bind two services]({docs}/how-to/application-workspaces/) through a shared contract, or "
        f"[preview a site and HTTP API]({docs}/how-to/application-web/). "
        "Review access before starting local fixtures.\n"
        f"- [Hand off the tested package]({docs}/how-to/application-delivery/) to a separate signer "
        "and operator. Deployment and rollback both check the selected target.\n\n"
        "## Native upgrade\n\n"
        f"Use `{metadata['archive']['name']}` and the [matching verification files]({source}/packaging/linux/INSTALL.md). "
        "The supported predecessor is the published 0.1.0-beta.0 archive. Back up the node, review the "
        "Wasmtime 48.0.12 and compiler changes, then verify the retained deployments and transaction "
        "outcomes. The transaction store continues to use redb 5.0.1 on local ext4. "
        "A direct downgrade is unsupported.\n\n"
        f"[Full source comparison]({repository}/compare/{transition.FIRST_STATE_VERSION}...{version})\n\n"
        "## Release verification\n\n"
        f"[Packaged developer qualification]({repository}/actions/runs/{toolkit['qualificationRun']}) "
        "covers the selected developer artifacts. "
    )


def beta_notes(metadata: dict, toolkit: dict, source: str) -> str:
    version = metadata["version"]
    repository = f"https://github.com/{verify.REPOSITORY}"
    docs = f"https://kirilsturkins.github.io/latent-service-fabric/docs/{version}"
    return (
        f"# LSF {version}\n\n"
        "Beta.0 adds host-owned transactions to standalone Linux nodes. A command can update "
        "application state, record its outcome and stage external work in one commit. "
        "Stateless services can keep running without a transaction store.\n\n"
        "## State, queries and delivery\n\n"
        "- Recover a committed result or durable rejection with the original command identity after a lost reply. "
        "Use expected versions for stale edits and independent queries for fresh reads.\n"
        "- Stage JetStream or qualified HTTP delivery. Inspect attempts, pause dispatch, reconcile "
        "uncertain acknowledgements and handle dead letters. Recipients still need a deduplication policy.\n"
        "- Process incoming events and entity commands without keeping guest processes resident. "
        "The Order Draft example demonstrates browser recovery with current caller authorization.\n"
        "- Operate a protected embedded store with quotas, linked retention, checkpoints and "
        "paused recovery after restoring older history. No external database is required.\n\n"
        "## SDKs and tools\n\n"
        "Rust, C, TypeScript, Go, Java and C#/.NET have separate guest templates and external "
        f"transaction clients. Use a fresh input directory for {version}. C and Go source SDKs "
        "follow this tag. No external package registry publication is implied.\n\n"
        f"- [Capture dependencies]({docs}/how-to/add-application-libraries/) for offline builds, "
        "including approved private inputs. The toolkit also prepares local editor projects.\n"
        f"- Check the [runtime capabilities]({docs}/component-development/runtime-capabilities/) "
        "for each language before selecting a library. Threads, timers and standard APIs have "
        "profile-specific limits. The default node keeps development TCP disabled.\n"
        f"- [Inspect a composition]({docs}/how-to/inspect-a-composition/) before sending traffic. "
        "Strict transactions stage durable intents. An immediate library call cannot substitute "
        "for a committed effect.\n\n"
        "## Web delivery and operations\n\n"
        f"- [Static sites]({docs}/component-development/static-sites/) support custom 404 documents "
        "and report remaining capture capacity.\n"
        f"- Allow [cross-origin reads]({docs}/operations/cross-origin-static-assets/) of selected "
        "assets for an approved browser origin and exact signed publication. Same-origin access remains the default.\n"
        f"- [Inspect retained publications]({docs}/operations/publication-retention/) and "
        f"[reclaim eligible payloads]({docs}/operations/publication-deletion/) with an audit trail. "
        "Retirement alone leaves the bytes in storage.\n\n"
        "## Get started\n\n"
        f"- [Changes since alpha.5]({docs}/start/development-changes/)\n"
        f"- [Get the developer tools]({docs}/start/developer-setup/)\n"
        f"- [Create a stateful capsule]({docs}/learn/create-a-stateful-capsule/)\n"
        f"- [Install a client]({docs}/learn/install-a-transaction-client/) and "
        f"[call a stateful capsule]({docs}/learn/call-a-stateful-capsule/)\n"
        f"- [Recover a draft]({docs}/learn/recover-a-draft/) and "
        f"[operate transactions]({docs}/operations/transaction-recovery/)\n\n"
        "## Installation and upgrades\n\n"
        f"For a server, use `{metadata['archive']['name']}` with the "
        f"[matching installer and verification files]({source}/packaging/linux/INSTALL.md). "
        "The supported upgrade starts from the published stateless 0.1.0-alpha.5 archive. "
        "Back up the node, review the engine and compiler change, verify the retained deployment "
        "and enable transaction storage separately. Active renderers require separate migration. "
        "The transaction profile uses Wasmtime 48.0.11, redb 5.0.1 and local ext4. "
        f"[Check the installed counter]({docs}/installation/#check-a-native-counter-after-installation) "
        "to recover a commit and a rejection after restart. Clustering, remote filesystems, general exactly-once "
        "delivery and Windows production hosting remain outside this profile.\n\n"
        f"[Full source comparison]({repository}/compare/{transition.STATELESS_VERSION}...{version})\n\n"
        "## Release verification\n\n"
        f"[Packaged developer qualification]({repository}/actions/runs/{toolkit['qualificationRun']}) "
        "covers the selected developer artifacts. "
    )


def release_notes(metadata, reviewed_ci_url, toolkit=None):
    """Describe only the verified archive at the reviewed source commit."""
    from tools.dev_workflow import candidate_release

    entries = {item["path"]: item["sha256"] for item in metadata["files"]}
    for name in ("LICENSE", "NOTICE"):
        content = review_read(ROOT / name, 65536)
        require(entries.get(name) == hashlib.sha256(content).hexdigest(), "release-license-or-notice-mismatch")
    require(entries["LICENSE"] == candidate_release.ELASTIC_2_0, "release-license-or-notice-mismatch")
    commit = metadata["sourceCommit"]
    source = f"https://github.com/{verify.REPOSITORY}/blob/{commit}"
    toolkit_notes = ""
    if toolkit is not None:
        toolkit_notes = (
            "## Verified developer toolkit\n\n"
            f"Developer source `{toolkit['sourceCommit']}`. The [selection]({source}/packaging/dev/release-selection.json) "
            f"has digest `{toolkit['selectionSha256']}` and covers {toolkit['assets']} original files. "
            "They include both compiler profiles for C, .NET, Go, Java, Rust and TypeScript, separate client SDKs, "
            "Linux and Windows frontends, the WSL image and a disposable test node. "
            "Only the ordinary native archive is for server installation.\n\n"
            f"Follow the [independent verification instructions]({source}/docs/how-to/verify-candidate.md"
            "#download-a-release-with-a-signed-toolkit) before running the starter. "
            "The original candidate signatures and their test scope still apply.\n"
        )
    notes = {transition.FIRST_STATE_VERSION: beta_notes, transition.PROJECT_VERSION: project_notes,
             PERFORMANCE_VERSION: performance_notes}
    intro = (notes[metadata["version"]](metadata, toolkit, source)
             if toolkit is not None and metadata["version"] in notes else f"# LSF {metadata['version']}\n\n")
    return (
        f"{intro}The exact release commit is `{commit}`.\n\n"
        f"Original LSF work in this release uses the [Elastic License 2.0 (ELv2)]({source}/LICENSE) "
        f"(`Elastic-2.0`). See [NOTICE]({source}/NOTICE) for third-party terms. "
        "Earlier releases retain their own licenses.\n\n"
        "Ubuntu 24.04 x86_64 only. No production or hostile-multitenancy certification. "
        "Verify SHA256SUMS using an independently trusted GitHub CLI, provisioned Sigstore roots "
        "and the exact repository/release-workflow/tag/source identity before executing lsf-install.pyz. "
        "The archive includes LICENSE, NOTICE, INSTALL.md, SPDX SBOM, build provenance and all three native executables.\n\n"
        f"[Exact-source CI]({reviewed_ci_url}) passed. Both packaged-artifact VM profiles, real reboot, "
        "retained deployments, rootless evaluation and the declared native upgrade pair are bound "
        "in native-release-acceptance.json and the independently verifiable VM receipts. "
        "Capsule admission authority is separate from runtime publisher authentication.\n\n"
        f"{toolkit_notes}"
    ).encode()


def published_assets(remote: dict, version: str, expected: dict) -> None:
    assets = remote.get("assets")
    require(remote.get("tag_name") == version and remote.get("draft") is False
            and remote.get("prerelease") is True and isinstance(assets, list)
            and len(assets) == len(expected) and {row["name"] for row in assets} == set(expected),
            "published-release-inspection-required")
    for asset in assets:
        record = expected[asset["name"]]
        require(asset.get("state") == "uploaded" and type(asset.get("size")) is int
                and asset["size"] == record["size"] and asset.get("digest") == "sha256:" + record["sha256"],
                "published-asset-digest-inspection-required")


def publish_assets(arguments):
    require(arguments.receipts is not None and arguments.release_directory is not None
            and arguments.acceptance_bundle is not None, "publication-requires-complete-receipts-and-attestation")
    arguments.publish = True
    decision = gate(arguments)
    acceptance = ROOT / "target/native-release-acceptance.json"
    accepted = document(files.read(acceptance, 262144), 262144)
    require(accepted == decision, "reviewed-acceptance-record-changed-before-publication")
    trust = Path(os.environ["NATIVE_TRUST"])
    publisher = verify.PublisherTrust(trust / "publisher-policy.json", trust / "trusted_root.jsonl",
                                      Path(shutil.which("gh")).resolve())
    with verify.release(arguments.release_directory, arguments.version, publisher) as release:
        require(release.metadata["sourceCommit"] == arguments.commit, "publication-artifact-source-mismatch")
        archive = release.metadata["archive"]["name"]
        command = verify.verification_command(str(publisher.verifier), acceptance, arguments.acceptance_bundle,
                                               publisher.roots, decision["publisherPolicy"])
        status, _observed = execute(command, timeout=60, maximum=2_097_152)
        require(status == 0, "acceptance-attestation-identity-mismatch")
        selected = authenticate_developer_selection(arguments, publisher, decision["publisherPolicy"])
        content = release_notes(release.metadata, decision["reviewedCiUrl"], decision["toolkit"])
    staged = toolkit_files(ROOT / "target/native-toolkit", selected)
    notes = ROOT / "target/native-release-notes.md"
    require(not notes.exists(), "new-owned-release-notes-required")
    files.create(notes, content)
    bundle = ROOT / "target/VM-EVIDENCE.sigstore.json"
    files.create(bundle, files.read(arguments.acceptance_bundle, 1_048_576))
    assets = [arguments.release_directory / name for name in
              (archive, "release.json", "lsf-install.pyz", "SHA256SUMS", "SHA256SUMS.sigstore.json", "developer-selection.json")]
    assets += [acceptance, bundle] + [arguments.receipts / (profile + ".json")
                                     for profile in ("local-experimental-v1", "external-capsule-v1")]
    assets += [ROOT / "LICENSE", ROOT / "NOTICE"]
    expected = {asset.name: {"size": asset.stat().st_size, "sha256": files.digest(asset)} for asset in assets}
    assets.extend(staged)
    expected.update({path.name: row for path, row in staged.items()})
    require(len(expected) == len(assets), "duplicate-toolkit-or-native-asset")
    require_remote_tag(arguments.version, arguments.commit)
    decision["publicationAttempted"] = True
    decision["publicationOutcome"] = "uncertain-inspect-remote-release-before-any-retry"
    files.replace(arguments.output, encode(decision))
    status, output = execute(["gh", "release", "create", arguments.version, "--repo", verify.REPOSITORY,
                              "--verify-tag", "--prerelease", "--title", release_title(arguments.version),
                              "--notes-file", str(notes), *map(str, assets)],
                             environment=github_environment(), timeout=1800, maximum=65536, stdout_only=True)
    require(status == 0, "publication-outcome-uncertain-inspect-remote-release-do-not-retry")
    remote = github("releases/tags/" + arguments.version)
    published_assets(remote, arguments.version, expected)
    require_remote_tag(arguments.version, arguments.commit)
    decision.update({"publicationOutcome": "created-and-asset-digests-verified", "releaseUrl": remote["html_url"], "assets": expected})
    files.replace(arguments.output, encode(decision))
    return decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("version", "commit", "ci-run"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--predecessor-run", default="")
    parser.add_argument("--toolkit-sha256", default="")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--publish-assets", action="store_true")
    parser.add_argument("--acceptance-bundle", type=Path)
    parser.add_argument("--github-output", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--receipts", type=Path)
    parser.add_argument("--release-directory", type=Path)
    arguments = parser.parse_args()
    try:
        result = publish_assets(arguments) if arguments.publish_assets else gate(arguments)
    except (InstallError, OSError, KeyError, TypeError, ValueError) as error:
        print(json.dumps({"releaseGatePassed": False, "diagnostic": str(error) if isinstance(error, InstallError)
                          else "exact-source-ci-identity-predecessor-or-vm-release-gate-rejected"}), file=sys.stderr)
        return 1
    print(json.dumps({"releaseGatePassed": True, "version": result["version"], "sourceCommit": result["sourceCommit"],
                      "publicationRequested": result["publicationRequested"], "vmAcceptanceChecked": "vmReceipts" in result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
