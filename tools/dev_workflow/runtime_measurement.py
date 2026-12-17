"""Opt-in operator measurements around a signed, disposable node invocation."""
import re
import time

from . import paths, runtime_costs
from .client import successful
from .common import DevError, digest, require


def prepare(cli, selection, signed, phase4):
    require(signed and not phase4 and 1 <= len(selection) <= 16
            and all(isinstance(item, str) for item in selection)
            and len(set(selection)) == len(selection), "runtime-measurement-needs-focused-signed-tests")
    cli.pin_config(digest(paths.read(cli.config.parent, cli.config.name)))


def process_sample(root):
    """Best-effort supervisor sample, independent of the activation broker."""
    from . import service
    try:
        usage = service.request(root, "usage", timeout=5)
        instance = usage["processInstance"]
        keys = ("rssBytes", "peakRssBytes", "threads")
        if (not re.fullmatch("[0-9a-f]{32}", instance)
                or not all(type(usage[k]) is int and 0 < usage[k] < 2**53 for k in keys)):
            return None
        sample = {key: usage[key] for key in keys}
        if "residentPages" in usage:
            pages = usage["residentPages"]
            fields = ("residentBytes", "proportionalBytes", "anonymousBytes", "privateBytes",
                      "sharedBytes", "swapBytes")
            if (not all(type(pages[k]) is int and 0 <= pages[k] < 2**53 for k in fields)
                    or pages["privateBytes"] + pages["sharedBytes"] != pages["residentBytes"]
                    or pages["anonymousBytes"] > pages["residentBytes"]
                    or not 0 < pages["proportionalBytes"] <= pages["residentBytes"]):
                return None
            sample["residentPages"] = {key: pages[key] for key in fields}
        return instance, sample
    except Exception:
        # An observation failure after Invoke must preserve the original result.
        return None


def process_interval(before, after):
    if before is None or after is None:
        return {"status": "unavailable", "reason": "runtime-measurement-process-unavailable"}
    if before[0] != after[0]:
        return {"status": "unavailable", "reason": "runtime-measurement-process-changed"}
    return {"status": "observed", "scope": "node-process", "before": before[1], "after": after[1]}


def boundary(cli, target, revision, *, timeout=5):
    page = successful(cli.call("capability", "list", "--deployment", target["deployment"],
                               "--include-node-usage", "--page-size", "1", timeout=timeout))
    observed = page.get("revision")
    require(isinstance(observed, dict) and page.get("executionPermission") is False
            and observed.get("deploymentId") == target["deployment"]
            and observed.get("componentDigest") == revision["releaseDigest"]
            and observed.get("routeGeneration") == revision["routeGeneration"]
            and observed.get("publicationId") == revision["publicationId"],
            "runtime-measurement-deployment-changed")
    node = page.get("nodeUsage")
    require(isinstance(node, dict) and node.get("scope") == "node" and node.get("unavailable") == []
            and isinstance(node.get("counters"), dict), "runtime-measurement-needs-node-inspection")
    sample = {}
    for key in (*runtime_costs.FIELDS, *runtime_costs.MEMORY, "broker_sessions"):
        value = node["counters"].get(key)
        require(isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,19}", value)
                and int(value) < 2**64 - 1, "runtime-measurement-invalid-counter")
        sample[key] = int(value)
    require(sample["broker_session_limit"] == sample["broker_reusable_session_slots"] > 0
            and sample["broker_sessions"] == sample["runtime_roots"] == 0
            and not any(sample["runtime_" + key] for key in runtime_costs.KINDS),
            "runtime-measurement-node-busy")
    require(sample["broker_memory_registered"] >= sample["broker_memory_released"],
            "runtime-measurement-invalid-counter")
    require(sample["broker_memory_registered"] == sample["broker_memory_released"],
            "runtime-measurement-pending-release")
    return sample


def finish(cli, target, revision, before):
    # A missing second observation cannot erase a result or authorize replay.
    # Return only interval costs. Node totals may include unrelated tenants.
    try:
        start = time.monotonic()
        deadline = start + 5
        samples = 0
        while True:
            remaining = deadline - time.monotonic()
            require(remaining > 0, "runtime-measurement-pending-release")
            try:
                samples += 1
                after = boundary(cli, target, revision, timeout=remaining)
                break
            except DevError as exc:
                if exc.code != "runtime-measurement-pending-release":
                    raise
                time.sleep(0.025)
        require(before["broker_session_limit"] == after["broker_session_limit"],
                "runtime-measurement-capacity-changed")
        costs = runtime_costs.retired_cost(before, after, require=require, require_stacks=False)
        # Includes management RPC time. It bounds observation of retirement,
        # not the instant the last native allocation was physically released.
        elapsed = int((time.monotonic() - start) * 1_000_000)
        return {"status": "observed", "scope": "isolated-node-interval", **costs,
                "releaseObservation": {"samples": samples, "elapsedMicros": elapsed}}
    except Exception as exc:
        reason = "runtime-measurement-incomplete-interval"
        if isinstance(exc, DevError) and exc.code in (
                "runtime-measurement-deployment-changed", "runtime-measurement-needs-node-inspection",
                "runtime-measurement-invalid-counter", "runtime-measurement-node-busy",
                "runtime-measurement-capacity-changed", "runtime-measurement-pending-release",
                "sdk-runtime-settled-store-count", "sdk-runtime-native-peak-attribution",
                "guarded-stack-incomplete-retirement", "sdk-runtime-closed-root-accounting"):
            reason = exc.code
        return {"status": "unavailable", "reason": reason}
