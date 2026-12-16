"""Resume confirmed workspace cache removal without adopting a foreign or incomplete slot."""

from __future__ import annotations

import os
from pathlib import Path

from . import build_cache, paths, state, tool_install
from .common import MAX_DOCUMENT, members, require, sha

# Only these controller-selected directories are ever visited. A journal entry
# cannot select another path, raise a limit or authorize an unknown file type.
RECEIPTS = {
    "builds": ("attempt.json",),
    "tools": ("owner.json",),
    "snapshots": ("snapshot-intent.json", "snapshot.json"),
    "captures": ("transfer.json",),
}
LIMITS = {
    "builds": (build_cache.MAX_ATTEMPTS, "build-cache-entry-limit"),
    "tools": (tool_install.MAX_SETS, "guest-tool-cache-entry-limit"),
    "snapshots": (4, "snapshot-retention-inventory-invalid"),
    "captures": (4, "captured-input-retention-inventory-invalid"),
}


def _identity(path: Path) -> list[int]:
    paths.private_root(path)
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def _verify_slot(group: str, slot: Path) -> int:
    if group == "builds":
        require(build_cache.owner(slot)["state"] not in {"running", "uncertain"},
                "build-cleanup-unconfirmed-inspect-owned-workspace")
    elif group == "tools":
        tool_install.owner(slot)
    elif group == "snapshots":
        from .cleanup import snapshot_bound
        return snapshot_bound(slot)
    else:
        from . import assets, captured_inputs
        value = assets.manifest(state.load(slot, "transfer.json"))
        require(value.get("domain") == captured_inputs.DOMAIN and value["identity"] == "sha256:" + slot.name,
                "captured-input-cleanup-owner")
    return 0


def _inventory(path: Path, previous: dict | None) -> tuple[dict, int]:
    group = path.name
    identity = _identity(path)
    if previous is not None:
        members(previous, {"directory", "slots"})
        require(previous["directory"] == identity and isinstance(previous["slots"], dict), "purge-cache-replaced")
    maximum, error = LIMITS[group]
    slots = {}
    bound = 0
    for slot in path.iterdir():
        require(len(slots) < maximum, error)
        directory = _identity(slot)
        prior = None
        if previous is not None:
            prior = members(previous["slots"].get(slot.name), {"directory", "receipt", "sha256"})
            require(prior["directory"] == directory and prior["receipt"] in RECEIPTS[group], "purge-slot-replaced")
            sha(prior["sha256"])
            # A stop between unlinking the last receipt and removing its parent
            # can leave this exact, previously authorized directory empty.
            if not any(slot.iterdir()):
                slots[slot.name] = prior
                continue
        bound += _verify_slot(group, slot)
        name = next((name for name in reversed(RECEIPTS[group]) if (slot / name).exists()), None)
        require(name is not None, "purge-slot-owner-changed")
        current = {"directory": directory, "receipt": name,
                   "sha256": paths.digest_file(slot, name, MAX_DOCUMENT)[0]}
        require(prior is None or prior == current, "purge-slot-owner-changed")
        slots[slot.name] = current
    return {"directory": identity, "slots": slots}, bound


class CachePurge:
    """Hold only under the workspace lock, after checking the exact purge confirmation."""

    def __init__(self, root: Path):
        self.root = root
        self.limits = {"builds": (build_cache.MAX_ENTRIES + 8) * build_cache.MAX_ATTEMPTS,
                       "tools": tool_install.MAX_SETS * tool_install.MAX_ENTRIES, "captures": 64, "snapshots": 4}
        self.recorded = state.purge_pending(root)
        plan = {"workspace": root.name, "directory": _identity(root), "caches": {}}
        if self.recorded:
            saved = members(state.load(root, state.CACHE_PURGE), set(plan), {"retirement"})
            if "retirement" in saved:
                members(saved["retirement"], {"installationId", "caller", "peer", "fixtures"})
            require(saved["workspace"] == root.name and saved["directory"] == plan["directory"]
                    and isinstance(saved["caches"], dict) and saved["caches"].keys() <= RECEIPTS.keys(),
                    "purge-plan-owner")
            plan = saved
        self.plan = plan
        self.remaining = {}
        for group in RECEIPTS:
            path = root / group
            if os.path.lexists(path):
                prior = plan["caches"].get(group)
                require(not self.recorded or isinstance(prior, dict), "purge-unrecorded-cache")
                inventory, extra = _inventory(path, prior)
                self.remaining[group] = inventory
                self.limits[group] += extra
                if not self.recorded:
                    plan["caches"][group] = inventory

    def checkpoint(self, retirement: dict | None = None) -> None:
        """Bind the verified transaction inputs before removing their native configuration."""
        if self.recorded:
            require(state.load(self.root, state.CACHE_PURGE) == self.plan, "purge-plan-changed")
        if retirement is not None and "retirement" not in self.plan:
            self.plan = {**self.plan, "retirement": retirement}
        elif self.recorded:
            return
        state.atomic(self.root, state.CACHE_PURGE, self.plan)
        self.recorded = True

    def remove(self, group: str, *, retirement: dict | None = None) -> None:
        from tools.native_runtime.files import remove_tree
        path = self.root / group
        require(os.path.lexists(path) == (group in self.remaining), "purge-cache-changed")
        if group not in self.remaining:
            return

        def confirm() -> None:
            require(_inventory(path, self.remaining[group])[0] == self.remaining[group], "purge-cache-changed")
            self.checkpoint(retirement)

        remove_tree(path, maximum=self.limits[group], owner_files=RECEIPTS[group], before_remove=confirm)

    def complete(self) -> None:
        require(not any(os.path.lexists(self.root / group) for group in RECEIPTS), "purge-cache-changed")
        if self.recorded:
            require(state.load(self.root, state.CACHE_PURGE) == self.plan, "purge-plan-changed")
        state.atomic(self.root, "lifecycle.json", {"state": "purged", "dataRetained": False, "reaped": True})
        if self.recorded:
            with paths.directory(self.root) as descriptor:
                os.unlink(state.CACHE_PURGE, dir_fd=descriptor)
                os.fsync(descriptor)
