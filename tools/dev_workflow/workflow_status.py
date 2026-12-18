"""Bounded last-confirmed identities, separate from live node readiness."""
from pathlib import Path
import re
import time

from . import build_control, paths, state
from .common import DevError, digest, require


RESOURCES = ("tasks", "executors", "queued_work", "waits", "timers", "results", "native_owners")
EVENTS = ("draining", "cancelling", "stale_wake", "retire_blocked", "retired")


def runtime_usage(root: Path, cli, *, wait_idle=False) -> dict:
    """Keep the original client and deployment pinned without locking out a retiring call."""
    require((root / "last-deployment.json").exists(), "runtime-status-deployment-required")
    target = state.load(root, "last-deployment.json")
    def config():
        return digest(paths.read(cli.config.parent, cli.config.name))
    expected = config()
    cli.pin_config(expected)
    for attempt in range(1, 17):
        sample = _runtime_sample(root, cli, target, config, expected)
        if not wait_idle:
            return sample
        if _idle(sample):
            return {**sample, "outcome": "tenant-sessions-idle", "observations": attempt}
        if attempt < 16:
            time.sleep(0.25)
    raise DevError("runtime-status-tenant-still-busy")


def _idle(sample):
    require(sample["outstandingLedgers"] is not None, "runtime-status-tenant-ledgers-unavailable")
    if sample["outstandingLedgers"] != "0":
        return False
    if any(sample[key] != "0" for key in ("sessions", "occupiedSessionSlots", "roots",
                                           "liveChildren", "delegatedBytes", "retiredWithResources")):
        return False
    require(sample["memory"] is not None, "runtime-status-memory-unavailable")
    return (all(value == "0" for value in sample["memory"].values())
            and all(item["held"] == "0" for item in sample["resources"].values()))


def _runtime_sample(root, cli, target, config, expected):
    from .client import successful
    page = successful(cli.call("capability", "list", "--deployment", target["deployment"],
                               "--page-size", "1", timeout=5))
    require(config() == expected and state.load(root, "last-deployment.json") == target,
            "runtime-status-workspace-changed")
    revision = page.get("revision")
    require(isinstance(revision, dict) and all(isinstance(target.get(field), str) and target[field]
            and revision.get(key) == target[field] for key, field in (
                ("deploymentId", "deployment"), ("publicationId", "publication"),
                ("componentDigest", "componentDigest"), ("routeGeneration", "generation"))),
            "runtime-status-deployment-changed")
    usage = page.get("tenantUsage")
    require(page.get("executionPermission") is False and page.get("nodeUsage") is None
            and isinstance(usage, dict) and usage.get("scope") == "tenant"
            and usage.get("unavailable") == [] and isinstance(usage.get("counters"), dict),
            "runtime-status-tenant-unavailable")
    return runtime_counters(usage["counters"])


def runtime_counters(counters):
    """The management CLI checks the counter relationships. Keep u64s lossless in JSON."""
    def count(key):
        value = counters.get(key)
        require(isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,19}", value)
                and int(value) < 2**64, "runtime-status-counter-unavailable")
        return value

    def optional(key):
        return count(key) if key in counters else None

    result = {"scope": "tenant", "executionPermission": False,
              "outstandingLedgers": optional("outstanding_ledgers"),
              "sessions": count("sessions"), "occupiedSessionSlots": count("occupied_session_slots"),
              "sessionLimit": count("session_limit"), "roots": count("runtime_roots"),
              "retiredWithResources": count("retired_sessions_with_resources"),
              "liveChildren": count("live_children"), "delegatedBytes": count("delegated_memory_bytes"),
              "events": {name: optional(f"session_{name}_roots") for name in EVENTS},
              "resources": {}, "memory": None}
    for kind in RESOURCES:
        prefix = "runtime_" + kind
        result["resources"][kind] = {
            "held": count(prefix), "maxRootPeak": count(prefix + "_max_root_peak"),
            "limitSum": optional(prefix + "_limit_sum"), "fullRoots": optional(prefix + "_full_roots"),
            "refusedRoots": optional(prefix + "_refused_roots")}
    if optional("session_memory_available") == "1":
        result["memory"] = {"reservedNativeBytes": count("session_native_reserved_bytes"),
                            "confirmedNativeBytes": count("session_native_confirmed_bytes"),
                            "runtimePeakSumBytes": count("session_runtime_peak_sum_bytes"),
                            "pendingGrowthBytes": count("session_pending_growth_bytes")}
    return result


def observe(root: Path) -> dict:
    def optional(name):
        return state.load(root, name) if (root / name).exists() else None
    project = optional("project.json")
    accepted = optional("last-build.json")
    operations = optional("operations.json")
    pending = operations.get("pending") if operations else None
    receipt = accepted["receipt"] if accepted else {}
    result = {"selectedSource": project["snapshot"] if project else None,
        "lastAcceptedBuild": {name: receipt.get(name) for name in ("source", "recipe", "attempt", "buildKey")} if accepted else None,
        "lastConfirmedPublication": optional("last-publication.json"),
        "lastConfirmedDeployment": optional("last-deployment.json"),
        "pendingOperation": {name: pending[name] for name in ("id", "kind", "node", "tenant", "requestDigest", "intent")} if pending else None,
        "buildProcess": build_control.status(root)}
    if state.purge_pending(root):
        result["purgePending"] = True
    keys = [row["id"] for row in (operations or {}).get("history", [])
            if row["kind"] == "transaction-command" and "transaction" in row]
    if keys:
        result["recentTransactionKeys"] = keys
    from .local_service_fixture import CHILD
    if (root / "local-service-build.json").exists() or (root / CHILD / "project.json").exists():
        child = root / CHILD
        # One fixed child only; do not recurse through arbitrary fixture state.
        operations = state.load(child, "operations.json") if (child / "operations.json").exists() else {}
        pending = operations.get("pending")
        result["localService"] = {"pendingOperation": {key: pending[key] for key in
            ("id", "kind", "node", "tenant", "requestDigest", "intent")} if pending else None,
            "lastConfirmedDeployment": state.load(child, "last-deployment.json") if (child / "last-deployment.json").exists() else None,
            "buildProcess": build_control.status(child)}
    return result
