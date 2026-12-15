"""Bounded observations for the native echo and counter workload."""
from __future__ import annotations

import math
from pathlib import Path
import time

from tools.phase2_operator_process import require
from tools.phase3_resource_profile import integer, quiescent

WARMUP = 5
ROUNDS = 30


def timed(operation, *args):
    began = time.monotonic_ns()
    result = operation(*args)
    return time.monotonic_ns() - began, result


def distribution(nanos):
    require(len(nanos) == ROUNDS and all(type(t) is int and t > 0 for t in nanos), "completed-workload-rounds")
    samples = sorted(nanos)
    return {"completed": len(samples), "serialCallsPerSecond": round(len(samples) * 1e9 / sum(samples), 3),
            "ns": {f"p{p}": samples[math.ceil(p * len(samples) / 100) - 1] for p in (50, 95, 99)},
            "inCallNs": sum(samples)}


def io(pid):
    with Path(f"/proc/{pid}/io").open("rb") as stream:
        raw = stream.read(4097)
    require(len(raw) <= 4096, "bounded-process-io")
    record = dict(row.split(": ", 1) for row in raw.decode("ascii").splitlines())
    return {key: integer(record[key]) for key in ("read_bytes", "write_bytes", "rchar", "wchar")}


def changes(before, after):
    require(before.keys() == after.keys() and before and all(after[k] >= v for k, v in before.items()),
            "monotonic-process-io")
    return {k: after[k] - v for k, v in before.items()}


def store_size(path):
    entry = path.stat()
    require(path.is_file() and not path.is_symlink() and 0 < entry.st_size <= 268435456,
            "counter-database-file")
    blocks = getattr(entry, "st_blocks", None)
    require(type(blocks) is int and blocks >= 0, "counter-database-blocks")
    return {"fileBytes": entry.st_size, "allocatedBytes": blocks * 512}


def idle(client, probe, node_id):
    for attempt in range(12):
        data = client.call("node", "get", node_id)["data"]["inventory"]
        topology = data["topology"]
        require(topology["available"] and topology["complete"] and topology["entries"], "observed-topology")
        require(all(integer(row["configuredCount"]) == integer(row["activeCount"]) == 0
                    for row in topology["entries"] if row["ownership"] == "service-resident"),
                "service-resident-owners")
        if (quiescent({"inventory": data, "capabilities": None})
                and all(integer(v) == 0 for v in data["quotas"]["usage"].values())
                and all(integer(row["activeCount"]) == 0 for row in topology["entries"]
                        if row["ownership"] == "activation-scoped")):
            observation = probe.sample()
            os_row = observation["metrics"]
            if observation["treeComplete"] and os_row["tcpConnections"] == 0:
                require(os_row["processes"] == os_row["listeners"] == 1 and os_row["udpSockets"] == 0,
                        "unexpected-idle-process-or-listener")
                return {"os": os_row, "cache": data["cacheSummary"], "cellCapacity": data["cellCapacity"],
                        "activeQuota": data["quotas"]["usage"], "samplesToSettle": attempt + 1}
        time.sleep(0.05)
    raise ValueError("unretired-counter-owners")


def calls(row, expected):
    def counts(at):
        observed = row[at]["cellCapacity"]
        return {key: sum(integer(item[key]) for item in observed)
                for key in ("granted", "totalWaitMicros", "rejected", "cancellations", "expired")}

    delta = changes(counts("startIdle"), counts("endIdle"))
    require(delta["granted"] == expected and delta["rejected"] == delta["cancellations"] == delta["expired"] == 0,
            "counter-execution-count")
    return delta


def comparison(boots):
    stateless, enabled = [row for row in boots if row["stage"] in ("stateless", "state-enabled")]
    require(stateless["stage"] == "stateless" and enabled["stage"] == "state-enabled"
            and stateless["node"] == enabled["node"] and stateless["clean"] and enabled["clean"]
            and stateless["reaped"] and enabled["reaped"], "matched-process-profile")
    count = WARMUP + ROUNDS
    for row in (stateless, enabled):
        row["cells"] = calls(row, count)
        require(row["echo"]["completed"] == ROUNDS, "matched-echo-count")
    before, after = stateless["endIdle"]["os"], enabled["endIdle"]["os"]
    fields = ("processes", "threads", "handles", "listeners", "tcpConnections", "rssBytes", "highWaterRssBytes")
    return {"afterWarmCalls": {k: integer(after[k]) - integer(before[k]) for k in fields},
            "echoDeltaNs": {key: enabled["echo"]["ns"][key] - stateless["echo"]["ns"][key]
                            for key in ("p50", "p95", "p99")}}
