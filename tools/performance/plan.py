"""Pin the workload, not machine-specific locations, keys or output paths."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools.optimization_runner import plans

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "benchmarks/performance/standalone-v1.json"
PLAN = json.loads(FILE.read_bytes())
LOAD = PLAN["load"]
WARM = tuple(LOAD["warm_objective_us"])
REFERENCE = PLAN["reference"]["commit"]
RATES = {"useful_per_second", "unique_commits_per_second"}
GUESTS = tuple(PLAN["guests"])
HOSTS = tuple(PLAN["developer_hosts"])
HTTP = {"method": "POST", "host": "web.example.test", "path": "/api/greeting",
        "body": '{"name":"Browser"}', "expected": '{"greeting":"Hello Browser"}',
        "content_type": "application/json", "cache_control": "no-store"}
CONTROL = {row["id"]: row["client_plan"] for row in plans.cases("full")}
RPC = {"echo": CONTROL["warm-echo"], "transform": CONTROL["transform"]}


def fingerprint(data) -> str:
    encoded = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def file_id(path: Path) -> str:
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def signature() -> str:
    return fingerprint({"plan": PLAN, "rpc": RPC, "http": HTTP})


def groups() -> dict[tuple[str, str], tuple[str, ...]]:
    required = {("linux", "warm_p99_us"): WARM, ("linux", "useful_per_second"): WARM,
                ("linux", "first_response_us"): tuple(PLAN["portable_guests"]),
                ("linux", "unique_commits_per_second"): ("counter",),
                ("linux", "fresh_query_p99_us"): ("mixed",)}
    for host in HOSTS:
        for metric in ("unchanged_ms", "edit_ms"):
            required[host, metric] = GUESTS
    return required


def fixed_rate(reference_capacity: float) -> int:
    if not LOAD["minimum_rate"] <= reference_capacity <= LOAD["max_rate"]:
        raise ValueError("outside the supported rate search")
    return int(reference_capacity * LOAD["fixed_load_fraction"])


def assignment(pair: int) -> tuple[str, str]:
    if not 0 <= pair < 100:
        raise ValueError("pair index out of bounds")
    return ("candidate", "reference") if pair % 2 else ("reference", "candidate")


def manifest() -> dict:
    return {"plan": PLAN, "identity": signature(), "http": HTTP, "rpc": {
        name: {"function": entry["function"], "payload_sha256": fingerprint(entry["payload"]),
               "contract": entry["contract"], "budget_millis": entry["budget_millis"]}
        for name, entry in RPC.items()},
        "groups": [{"host": host, "metric": metric, "cases": names}
                   for (host, metric), names in groups().items()]}
