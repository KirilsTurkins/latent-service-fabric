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
