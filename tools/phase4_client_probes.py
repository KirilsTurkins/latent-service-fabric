"""Fixed entry points for the six separately built external SDK probes."""
from __future__ import annotations

import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import shutil
import time

from tools.java_transaction_qualification.inputs import require
from tools.owned_test_process import run_owned
from tools.phase4_client_metrics import sample
from tools.run_phase4_client_reply_loss import run as withhold

LANGUAGES = ("rust", "c", "go", "typescript", "java", "dotnet")
# Program suffix, Rust libtest name, Go test name.
CASES = {
    "commit": ("LostResponse", "lost_committed_response_reports_unknown", "LostCommittedResponseAgainstRealNode"),
    "reject": ("LostRejection", "lost_rejection_response_reports_unknown", "LostRejectionAgainstRealNode"),
    "recover": ("LostResponse", "recover_original_commit_after_lost_response", "RecoverLostCommitAgainstRealNode"),
    "rejection": ("LostRejection", "recover_original_rejection_after_lost_response", "RecoverLostRejectionAgainstRealNode"),
    "conflict": ("LostRejection", "changed_input_conflicts_with_original_rejection", "ChangedInputConflictsWithOriginalRejection"),
    "scope": ("Scope", "foreign_caller_cannot_recover_original", "ForeignCallerCannotRecoverOriginal"),
    "query": ("Query", "fresh_query_after_commit", "FreshQueryAfterCommitAgainstRealNode"),
    "stale": ("StaleQuery", "stale_edit_does_not_refresh_expected_version", "StaleEditAgainstRealNode"),
}
for mode in ("pending", "management", "settled"):
    CASES[mode] = ("Management", "original_effects_and_guarded_dispatcher", "OriginalEffectsAndGuardedDispatcher")
MODES = {"commit": "invoke", "reject": "invoke", "recover": "recover", "rejection": "recover"}
EXPECTED = {"recover": "LOST_COMMIT_RECOVERED", "rejection": "LOST_REJECTION_RECOVERED",
            "conflict": "CHANGED_INPUT_CONFLICT", "scope": "SCOPE_REFUSED grpc=7", "query": "FRESH_QUERY_AFTER_COMMIT",
            "pending": "ORIGINAL_EFFECT_PENDING", "management": "GUARDED_PAUSE_RECOVERED",
            "settled": "EFFECT_HISTORY_ACKNOWLEDGED"}


def executable(name):
    value = shutil.which(name)
    require(value is not None, "missing-client-runtime-" + name)
    return Path(value).resolve()


def program(root, language, case):
    suffix, rust, go = CASES[case]
    short = {"LostResponse": "lost_response", "LostRejection": "lost_rejection",
             "Query": "query", "StaleQuery": "stale_query", "Scope": "scope", "Management": "management"}[suffix]
    if language == "rust":
        name = "lost_response" if case == "query" else short
        probe = root / ("rust-" + name)
        return [probe, "--ignored", "--exact", rust, "--nocapture"], probe
    if language == "go":
        probe = root / "go-tests"
        return [probe, "-test.run=^TestPhase4" + go + "$", "-test.v"], probe
    if language == "c":
        probe = root / ("c-" + ("lost_response" if case in ("query", "stale") else short))
        return [probe], probe
    sdk = root / "sdk"
    if language == "dotnet":
        # The existing scope program also owns the external/operator boundary.
        project = "Scope" if suffix == "Management" else suffix
        name = "Latent.Sdk.Phase4Real" + ("LostResponse" if case in ("query", "stale") else project)
        probe = sdk / "dotnet" / name / "bin/Debug/net8.0" / (name + ".dll")
        return [executable("dotnet"), probe], probe
    if language == "java":
        name = "dev.latent.sdk.transport.Phase4Real" + suffix
        paths = root / "java-classpath"
        require(paths.stat().st_size <= 65536, "bounded-java-test-classpath")
        classpath = str(root / "java") + os.pathsep + paths.read_text(encoding="utf-8").strip()
        probe = root / "java" / (name.replace(".", "/") + ".class")
        return [executable("java"), "-ea", "-cp", classpath, name], probe
    require(language == "typescript", "unknown-external-client")
    probe = sdk / "typescript-client/tests/network" / ("phase4-real-" + short.replace("_", "-") + ".test.mjs")
    return [executable("node"), "--test-reporter=spec", probe], probe


def digest(path, seen):
    if path not in seen:
        require(path.is_file() and 0 < path.stat().st_size <= 536870912, "bounded-client-probe")
        with path.open("rb") as source:
            seen[path] = "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()
    return seen[path]


def attributed_files(root, language, artifacts, seen):
    # Static builds carry the SDK in the test binary. For managed runtimes
    # include the separately loaded SDK code and remaining compiled probes.
    if language == "typescript":
        paths = (root / "sdk/typescript-client/dist").rglob("*.js")
    elif language == "java":
        classes = root / "sdk/java-client/build/classes"
        classpath = (root / "java-classpath").read_text(encoding="utf-8").strip().split(os.pathsep)
        require(Path(classpath[0]).resolve() == classes.resolve(), "client-java-product-root")
        paths = chain((classes / "dev/latent/sdk").rglob("*.class"), (root / "java").rglob("*.class"),
                      (root / "java-classpath",))
    elif language == "dotnet":
        paths = (probe.with_name(name) for probe in artifacts for name in ("Latent.Sdk.Transport.dll", "Latent.Sdk.dll"))
    else:
        return None
    products = {}
    for path in paths:
        require(len(products) < 8192, "too-many-client-products")
        products[path.relative_to(root).as_posix()] = digest(path, seen)
    require(products, "missing-client-products")
    identity = hashlib.sha256(json.dumps(products, sort_keys=True, separators=(",", ":")).encode())
    return {"count": len(products), "digest": "sha256:" + identity.hexdigest()}


def probes(root):
    require(root.is_absolute() and root.is_dir(), "absolute-client-products")
    identities = {}
    seen = {}
    for language in LANGUAGES:
        entries = {}
        artifacts = set()
        for case in CASES:
            command, artifact = program(root, language, case)
            artifacts.add(artifact)
            entries[case] = digest(artifact, seen)
            if command[0] != artifact:
                entries["runtime"] = digest(command[0], seen)
        products = attributed_files(root, language, artifacts, seen)
        if products is not None:
            entries["products"] = products
        identities[language] = entries
    return identities


def invoke(root, client, language, case, variables, *, costs=None, hold_key=None):
    shutdown = hold_key == language + "-sdk-shutdown"
    require(hold_key is None or case == "commit" and (shutdown or hold_key == language + "-sdk-before-commit"),
            "unexpected-held-command")

    def retired(result):
        if costs is not None:
            name = "shutdown" if shutdown else "beforeCommit" if hold_key else case
            if case == "scope" and "SCOPE_SELECTOR" in variables:
                name = ("delegateRevoked" if "ORIGINAL_ID" not in variables else
                        "delegateCommit" if "ORIGINAL_RECEIPT" in variables else "delegateRejection")
            costs[language].append(sample(name, result))

    command, _ = program(root, language, case)
    argv = [str(part) for part in command]
    mode = "cancel" if language == "c" and case == "reject" else MODES.get(case, case)
    env = {"HOME": str(client.directory), "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin",
           "DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1", "LSF_401_LIVE": "1", "LSF_401_MODE": mode}
    env.update({"LSF_401_" + k: v for k, v in variables.items()})
    require(time.monotonic() + 30 < client.deadline, "client-campaign-deadline")
    if case in ("commit", "reject"):
        dropped = language == "rust" and case == "reject"
        if shutdown:
            marker = "SHUTDOWN_COMMIT_UNKNOWN"
        else:
            env["LSF_401_DROP_AFTER_DISPATCH" if dropped else "LSF_401_CANCEL_AFTER_DISPATCH"] = "1"
            marker = "DROPPED_DISPATCH_UNKNOWN" if dropped else (
                "CANCELLED_DISPATCH_UNKNOWN" if case == "reject" else "CANCELLED_COMMIT_UNKNOWN")
            if hold_key is not None:
                env["LSF_401_BEFORE_COMMIT"] = "1"
        unknown = withhold(variables["ENDPOINT"], argv, 30, environment=env, directory=client.directory,
                           required_marker=marker, on_retired=retired, hold_key=hold_key, shutdown=shutdown)
        require(unknown == ("LOST_RESPONSE_UNKNOWN" if case == "commit" else "LOST_REJECTION_UNKNOWN"),
                "client-exact-unknown-outcome")
        return marker
    expected = EXPECTED.get(case) or (("" if language == "rust" else language.upper() + "_") + "STALE_EDIT_ABORTED")
    if case == "scope" and "ORIGINAL_ID" in variables:
        require("SCOPE_SELECTOR" in variables, "missing-delegation-selector")
        expected = "DELEGATED_RESULT_RECOVERED"
    result = run_owned(argv, cwd=client.directory, env=env, timeout=30)
    require(result.returncode == 0 and result.cleaned and result.output.splitlines().count(expected.encode()) == 1,
            "external-client-" + language + "-" + case + "-receipt")
    if case == "stale":
        marker = expected.replace("STALE_EDIT_ABORTED", "FENCED_RETRY_ABORTED").encode()
        require(result.output.splitlines().count(marker) == int("RETRY_ID" in variables),
                "external-client-" + language + "-explicit-retry")
    retired(result)
    return expected
