"""Bounded comparison of a signed native release with an existing installation."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from . import configuration, files
from .common import document, encode, require
from .layout import Layout
from .verify import ANGULAR_CONTRACT, VerifiedRelease, transaction_engine


def inspect_unit(path: Path, permitted: set[str]) -> str | None:
    if not os.path.lexists(path):
        return None
    content = files.read(path, 16384, owners={0, os.geteuid()})
    digest = hashlib.sha256(content).hexdigest()
    require(digest in permitted, "operator-modified-systemd-unit-not-overwritten")
    return digest


def identity(metadata: dict) -> dict:
    return {"version": metadata["version"], "sourceCommit": metadata["sourceCommit"],
            "archiveSha256": metadata["archive"]["sha256"]}


# This is a one-way change of default engine and host ABI. Only the authenticated
# stateless predecessor can take it. A VM rehearsal has its own version and
# publisher, and binds the exact rebuilt archive instead of the published one.
STATELESS_VERSION = "0.1.0-alpha.5"
STATELESS_COMMIT = "f6d8f32177208b60a68f14070f549f927052dd48"
STATELESS_ARCHIVE = "873e597e5b3f4694e2204bf58b05d1be41a624927f02ef25be5ab5899f071725"
FIRST_STATE_VERSION = "0.1.0-beta.0"


def first_state(previous: dict, target: dict) -> bool:
    if previous.get("version") != STATELESS_VERSION or previous.get("sourceCommit") != STATELESS_COMMIT:
        return False
    archive = previous.get("archiveSha256", "")
    if target["version"] == FIRST_STATE_VERSION:
        return archive == STATELESS_ARCHIVE
    rehearsal = f"{FIRST_STATE_VERSION}.vm-pair.{target['sourceCommit'][:16]}.{archive[:16]}"
    return target["version"] == rehearsal and len(archive) == 64


def check_engine(previous: dict, target: dict) -> None:
    old, new = previous["engine"], target["engine"]
    same_dependencies = old["dynamicDependencies"] == new["dynamicDependencies"]
    if first_state(identity(previous), target):
        profile = transaction_engine(new)
        require(same_dependencies and transaction_engine(old) is None and profile is not None
                and "developmentTest" not in previous and "developmentTest" not in target
                and old["wasmtimeVersion"] == "47.0.4" and old["hostAbiProfile"] == "lsf-host-abi-phase3-v4"
                and new["wasmtimeVersion"] == "48.0.11" and new["hostAbiProfile"] == "lsf-host-abi-phase3-v5"
                and profile["store"]["engineVersion"] == "5.0.1",
                "unsupported-first-state-runtime-transition")
        return
    require(same_dependencies and all(new[key] == old[key] for key in ("wasmtimeVersion", "hostAbiProfile")),
            "unsupported-upgrade-or-downgrade-no-files-changed")
    retained = transaction_engine(old)
    if retained is not None:
        require(transaction_engine(new) == retained,
                "retained-transaction-format-change-requires-qualified-upgrade")


def describe(metadata: dict) -> dict:
    engine = metadata["engine"]
    entries = {row["path"]: row["sha256"] for row in metadata["files"]}
    return {**identity(metadata), "wasmtimeVersion": engine["wasmtimeVersion"],
            "angularContractSha256": entries.get(ANGULAR_CONTRACT),
            "hostAbiProfile": engine["hostAbiProfile"], "transactionState": transaction_engine(engine),
            "compilerSha256": engine["compilerSha256"], "licenseSha256": entries["LICENSE"],
            "noticeSha256": entries["NOTICE"], "unitSha256": entries["systemd/lsf.service"]}


def check_renderer(node: dict, installed: dict, candidate: dict) -> None:
    if node.get("rendererProfile") is None or installed["version"] == candidate["version"]:
        return
    require(node["rendererProfile"] == "angular-ssr-component-v1"
            and installed["angularContractSha256"] is not None
            and installed["angularContractSha256"] == candidate["angularContractSha256"],
            "active-renderer-contract-changed-or-unverified-rebuild-and-migrate-web-publications")


def compare(layout: Layout, owner: tuple[int, int], state: dict,
            release: VerifiedRelease, unit: Path) -> dict:
    """Compare protected metadata only. Never open storage, execute a package or stop a service."""
    node = configuration.load(layout, owner)
    configuration.validate_layout(layout, node, state["profile"])
    client = document(files.read(layout.client, 65536, owners={0, os.geteuid()}, private=True), 65536)
    require(client == configuration.client_document(node), "client-config-mismatch-no-automatic-credential-rotation")
    previous = state["releases"][state["currentVersion"]]["metadata"]
    installed = describe(previous)
    candidate = describe(release.metadata)
    check_renderer(node, installed, candidate)
    unit_digest = None
    if layout.system:
        require(installed["unitSha256"] == state["unitSha256"], "recorded-unit-release-mismatch")
        unit_digest = inspect_unit(unit, {state["unitSha256"]} if state["status"] == "installed" else set())
    change = installed["version"] != candidate["version"]
    enabled = node.get("state") is not None
    if first_state(identity(previous), release.metadata):
        require(not enabled and node.get("rendererProfile") is None,
                "first-state-upgrade-requires-stateless-node-without-renderer")
    require(enabled or not os.path.lexists(layout.data / "state"),
            "existing-transaction-storage-requires-state-configuration")
    require(not enabled or candidate["transactionState"] is not None,
            "selected-release-does-not-admit-transaction-state")
    comparison = {
        "schemaVersion": "latent.native-transition.v1",
        "system": layout.system, "status": state["status"], "profile": state["profile"],
        "installed": installed, "target": candidate, "releaseManifestSha256": release.manifest_sha256,
        "publisherIdentitySha256": release.publisher, "upgradeRequired": change,
        "compilerApprovalSha256": configuration.required_compiler(node, release.metadata),
        "stateEnabled": enabled, "retainedCheckRequired": enabled and (change or state["status"] == "removed"),
        "storageChecked": False, "selected": False,
    }
    # Bind this review to one installation and its storage settings. Keep the
    # installation id, paths, local device numbers and credentials off stdout.
    binding = {"transition": comparison, "installation": state["installationId"],
               "roots": state["roots"], "unit": unit_digest, "state": node.get("state"),
               "renderer": node.get("rendererProfile"), "compiler": node.get("isolatedAot", {}).get("compilerDigest")}
    return {**comparison, "sha256": "sha256:" + hashlib.sha256(encode(binding)).hexdigest()}
