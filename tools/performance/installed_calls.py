"""Authenticated installed-workspace measurements with one channel per window."""
from __future__ import annotations

import json
from pathlib import Path
import statistics

from . import installed, machine
from .run import harness, rpc_offers
from .windows import window


def window_calls(server, driver: Path, label: str, plan, count, warm=0):
    if not 0 < count <= 10000 or not 0 <= warm <= 100 or not label.replace("-", "").isalnum():
        raise ValueError("unbounded installed call window")
    fixture = server.fixture
    directory = fixture.path / label
    token = installed.read(fixture.path / "operator.json")["profiles"][0]["token"]
    plan = {**plan, "warmup_attempts": warm, "measured_attempts": count, "concurrency": 1,
            "maximum_output_bytes": 8 * 1024**2 + (count + warm) * 16384}
    start = machine.sample(server.owner, server.group)
    _, first = harness.batch({"id": label, "client_plan": plan}, label, "lsf",
                             "http://" + fixture.settings["bind"], server.owner,
                             driver, directory, fixture.path, credential=token)
    usage = machine.delta(start, machine.sample(server.owner, server.group))
    path = directory / "client/attempts.jsonl"
    summary = window(rpc_offers(path, {**plan, "run_id": label}), count, 0, plan["budget_millis"] * 1000)
    return path, summary, {"case": label, "calls": count, "useful_per_second": summary["goodput"], "server": usage,
                           "latency_us": summary["all_offers_us"], "outcomes": summary["outcomes"],
                           "first_response_ns": first - server.owner.started_ns if first is not None else None}


def batch(server, driver: Path, label: str, plan, count, warm=0):
    path, summary, receipt = window_calls(server, driver, label, plan, count, warm)
    fixture = server.fixture
    if summary["useful"] != count:
        raise ValueError(f"{label} unexpected outcome {summary['outcomes']}")
    charges = []
    with path.open("rb") as stream:
        for record in stream:
            row = json.loads(record)
            response = row["response"]
            if (response["release_digest"] != fixture.deployed["componentDigest"]
                    or not row["rpc_received"] or row["semantic_match"] is not True):
                raise ValueError("unexpected installed response")
            if row["phase"] == "measured":
                charges.append(response["consumption"])
    inventory = installed.call(server.control, fixture, ["node", "get", fixture.settings["nodeId"]])["inventory"]
    if (int(inventory["quotas"]["usage"]["activeActivations"])
            or any(c["active"] or c["queueDepth"] or c["quarantined"] for c in inventory["cellCapacity"])
            or int(inventory["cacheSummary"]["preparing"])):
        raise ValueError("installed workload still active")
    return {**receipt, "cache": inventory["cacheSummary"],
            "child_calls": sorted({int(row["child_calls"]) for row in charges}),
            "median_fuel": statistics.median(int(row["cpu_fuel"]) for row in charges),
            "peak_memory_bytes": max(int(row["peak_memory_bytes"]) for row in charges),
            "wall_us": sum(int(row["wall_time_micros"]) for row in charges)}
