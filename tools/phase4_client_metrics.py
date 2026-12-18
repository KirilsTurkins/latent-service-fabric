"""Linux client-process costs for the fixed, serialized six-SDK schedule."""
from __future__ import annotations

from tools.java_transaction_qualification.inputs import require


SCHEDULE = ("beforeCommit", "shutdown", "reject", "commit", "delegateCommit", "delegateRejection", "scope", "delegateRevoked",
            "recover", "rejection", "scope", "scope",
            "conflict", "query", "stale", "pending", "management", "settled")
USAGE = {"userMicros", "systemMicros", "maxChildRssKiB", "minorFaults", "majorFaults",
         "voluntarySwitches", "involuntarySwitches"}
TIMES = {"wallMicros", "launchMicros", "retirementMicros"}


def sample(case, result):
    usage = result.child_usage
    require(result.cleaned and result.returncode == 0 and isinstance(usage, dict) and usage.keys() == USAGE,
            "client-usage-needs-retired-process")
    return {"case": case, **usage, "wallMicros": round(1000 * result.elapsed_ms),
            "launchMicros": round(1000 * result.startup_ms),
            "retirementMicros": round(1000 * result.teardown_ms),
            "additionalReaps": result.reaped}


def summarize(rows):
    require(tuple(row["case"] for row in rows) == SCHEDULE, "client-usage-schedule")
    numeric = USAGE | TIMES | {"additionalReaps"}
    for row in rows:
        require(row.keys() == numeric | {"case"}
                and all(type(row[key]) is int and row[key] >= 0 for key in numeric)
                and row["maxChildRssKiB"] > 0 and row["wallMicros"] > 0
                and row["wallMicros"] >= row["retirementMicros"] + row["launchMicros"] - 1,
                "client-usage-counter")
    return {"processes": len(rows), "peakChildRssKiB": max(row["maxChildRssKiB"] for row in rows),
            **{name: sum(row[name] for row in rows) for name in sorted(numeric - {"maxChildRssKiB"})}}
