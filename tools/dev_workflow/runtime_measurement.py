"""Opt-in operator measurements around a signed, disposable node invocation."""
import re

from . import paths, runtime_costs
from .client import successful
from .common import digest, require


def prepare(cli, selection, signed, phase4):
    require(signed and not phase4 and 1 <= len(selection) <= 16
            and all(isinstance(item, str) for item in selection)
            and len(set(selection)) == len(selection), "runtime-measurement-needs-focused-signed-tests")
    cli.pin_config(digest(paths.read(cli.config.parent, cli.config.name)))


def boundary(cli, target, revision):
    page = successful(cli.call("capability", "list", "--deployment", target["deployment"],
                               "--include-node-usage", "--page-size", "1", timeout=5))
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
            and sample["broker_memory_registered"] == sample["broker_memory_released"]
            and sample["broker_sessions"] == sample["runtime_roots"] == 0
            and not any(sample["runtime_" + key] for key in runtime_costs.KINDS),
            "runtime-measurement-node-busy")
    return sample


def finish(cli, target, revision, before):
    # A missing second observation cannot erase a result or authorize replay.
    # Return only interval costs. Node totals may include unrelated tenants.
    try:
        after = boundary(cli, target, revision)
        require(before["broker_session_limit"] == after["broker_session_limit"],
                "runtime-measurement-capacity-changed")
        costs = runtime_costs.retired_cost(before, after, require=require, require_stacks=False)
        return {"status": "observed", "scope": "isolated-node-interval", **costs}
    except Exception:
        return {"status": "unavailable", "reason": "runtime-measurement-incomplete-interval"}
