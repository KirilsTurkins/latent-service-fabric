"""Preserve private transaction ownership while the native node is being removed."""
from __future__ import annotations

import os
from pathlib import Path

from . import aggregate_peer, paths
from .common import digest, members, require

CALLER = "transaction-caller.json"


def _caller(root: Path) -> dict:
    from tools.native_runtime import files

    path = root / CALLER
    metadata = path.lstat()
    raw = files.read(path, 8192, private=True, owners={0, os.geteuid()})
    return {"device": metadata.st_dev, "inode": metadata.st_ino, "sha256": digest(raw)}


def _verify_caller(root: Path, installed, prior):
    exists = os.path.lexists(root / CALLER)
    expected = prior["caller"] if prior else None
    if not exists:
        require(expected is None or installed and installed["status"] == "purged",
                "transaction-application-client-missing")
        return None
    require(installed and (prior is not None or installed["status"] == "installed"),
            "transaction-purge-ownership-proof-required")
    current = _caller(root)
    require(prior is None or current == expected, "transaction-application-client-changed")
    # Validate the credential against the installed node until native removal
    # begins. Afterwards its configuration can disappear at any instruction.
    if installed["status"] == "installed":
        from .helper import client
        from .transaction_profile import application_client

        selected, _ = application_client(root, client(root)[0])
        require(selected.config == root / CALLER and selected.expected_config_digest == current["sha256"],
                "transaction-application-client-owner")
    return current


def _check_fixtures(current: dict, original: dict) -> None:
    require(isinstance(original, dict), "purge-fixture-inventory")
    for name, value in current.items():
        require(name in original, "purge-unrecorded-fixture")
        saved = members(original[name], {"device", "inode", "files"})
        require(saved["device"] == value["device"] and saved["inode"] == value["inode"]
                and isinstance(saved["files"], dict) and value["files"].items() <= saved["files"].items(),
                "test-fixture-purge-input-changed")


def plan(root: Path, installed: dict | None, fixtures: dict, previous: dict | None) -> dict:
    """Only still-present members of the original selection can be removed."""
    identity = installed["installationId"] if installed else None
    require(previous is None or previous["installationId"] == identity, "purge-installation-changed")
    caller = _verify_caller(root, installed, previous)
    peer = previous["peer"] if previous else None
    if previous:
        _check_fixtures(fixtures, previous["fixtures"])
        if peer is not None:
            members(peer, {"owner", "entries"})
    remaining = aggregate_peer.purge_plan(root, peer)
    require(not previous or peer is not None or remaining is None, "purge-unrecorded-aggregate-peer")
    return {"installationId": identity, "caller": caller, "fixtures": fixtures, "peer": remaining}


def remove_caller(root: Path, selected: dict) -> None:
    if selected["caller"] is None:
        require(not os.path.lexists(root / CALLER), "transaction-application-client-changed")
        return
    require(_caller(root) == selected["caller"], "transaction-application-client-changed")
    with paths.directory(root) as directory:
        os.unlink(CALLER, dir_fd=directory)
        os.fsync(directory)
