"""Reconstruct paired changes from compact observations. No pooled percentiles."""
from __future__ import annotations

from collections import defaultdict
import math
import re
from statistics import geometric_mean, median

from .plan import LOAD, PLAN, RATES, REFERENCE, assignment, groups, signature

LIMIT = 2**63 - 1
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
UNITS = {name: "1/s" if name in RATES else name.rsplit("_", 1)[-1] for name in PLAN["goals"]}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    require(type(value) in (float, int) and 0 < value <= LIMIT and math.isfinite(value), "invalid observation")
    return value


def estimate(values):
    """Median paired ratio, plus range and sensitivity to any one pair."""
    center = median(values)
    leave_out = [median(values[:i] + values[i + 1:]) for i in range(len(values))]
    return {"ratio": center, "range": [min(values), max(values)],
            "sensitivity": [min(leave_out), max(leave_out)]}


def inspect(row, expected, candidate, controls):
    key = row["host"], row["metric"], row["case"]
    require(key in expected, "unplanned metric or case")
    require(row["unit"] == UNITS[row["metric"]], "different units")
    pair = row["pair"]
    require(type(pair) is int and 0 <= pair < 100 and tuple(row["order"]) == assignment(pair),
            "unbalanced order")
    arms = [row[name] for name in ("reference", "candidate")]
    conditions = ("machine", "workload", "limits", "driver")
    for arm, commit in zip(arms, (REFERENCE, candidate)):
        require(arm["commit"] == commit and arm["plan"] == signature(), "changed source or plan")
        require(arm["profile"] == "release" and arm["valid"] is True, "invalid or instrumented run")
        require(all(DIGEST.fullmatch(arm[field]) for field in (*conditions, "product")), "bad identity")
        require(number(arm["value"]) > number(arm["resolution"]), "below resolution")
        number(arm["cpu_ns_per_result"])
        number(arm["peak_charged_bytes"])
        if row["metric"] in ("warm_p99_us", "useful_per_second"):
            require(type(arm["offers"]) is int and LOAD["minimum_offers"] <= arm["offers"] <= 30000,
                    "undersampled warm tail")
        if row["metric"] in RATES:
            require(arm["status"] == "bracketed", "capacity not bounded on both sides")
    for field in conditions:
        require(arms[0][field] == arms[1][field], f"unmatched {field}")
    family = "developer" if row["metric"] in ("unchanged_ms", "edit_ms") else "node"
    # The standalone campaigns share one driver. Installed commands use
    # their own conductor on both developer hosts.
    driver = ("driver", family)
    require(controls.setdefault(driver, arms[0]["driver"]) == arms[0]["driver"], "changed driver across cases")
    for arm in arms:
        identity = row["host"], family, arm["commit"]
        require(controls.setdefault(identity, arm["product"]) == arm["product"], "changed build")
        # An installed language pair and its repeats share one clean runner.
        # The six signed toolchains ship in independent hosted jobs.
        machine = (row["host"], family, row["case"] if family == "developer" else "standalone")
        require(controls.setdefault(machine, arm["machine"]) == arm["machine"], "host drift")
    match = tuple(arms[0][field] for field in conditions)
    require(controls.setdefault(key, match) == match, "changed case across pairs")
    return key, pair


def calculate(data, *, family=None):
    """A selected family can guide development, but cannot pass the full gate."""
    require(data["schema"] == "lsf.performance.pairs.v1", "unknown comparison")
    candidate = data["candidate"]
    require(SHA.fullmatch(candidate) and candidate != REFERENCE, "missing or swapped candidate")
    selected = groups()
    if family:
        require(set(family) <= set(UNITS), "unknown metric")
        selected = {k: v for k, v in selected.items() if k[1] in family}
    expected = {(host, metric, case) for (host, metric), cases in selected.items() for case in cases}
    require(type(data["pairs"]) is int and LOAD["minimum_pairs"] <= data["pairs"] <= 100, "too few pairs")
    require(len(data["rows"]) == len(expected) * data["pairs"], "incomplete comparison")
    by_case, controls = defaultdict(dict), {}
    for row in data["rows"]:
        key, index = inspect(row, expected, candidate, controls)
        require(index < data["pairs"] and index not in by_case[key], "repeated or unexpected pair")
        by_case[key][index] = row["reference"], row["candidate"]
    require(set(by_case) == expected, "missing case")
    guard, results = PLAN["guard_fraction"], []
    for (host, metric), cases in selected.items():
        higher = metric in RATES
        target = PLAN["goals"][metric]
        rows = {}
        for case in cases:
            pairs = by_case[host, metric, case]
            report = {"reference": median(a["value"] for a, _ in pairs.values()),
                      "candidate": median(b["value"] for _, b in pairs.values())}
            for field in ("value", "cpu_ns_per_result", "peak_charged_bytes"):
                ratios = [pairs[i][1][field] / pairs[i][0][field] for i in range(data["pairs"])]
                report[field] = estimate(ratios)
            rows[case] = report
        ratio = geometric_mean(row["value"]["ratio"] for row in rows.values())
        bounds = [geometric_mean(row["value"]["sensitivity"][i] for row in rows.values()) for i in (0, 1)]
        status = "met"
        if (ratio < target if higher else ratio > target):
            status = "missed"
        elif (bounds[0] < target if higher else bounds[1] > target):
            status = "uncertain"
        for row in rows.values():
            for field in ("value", "cpu_ns_per_result", "peak_charged_bytes"):
                point = row[field]["ratio"]
                low, high = row[field]["sensitivity"]
                reverse = higher and field == "value"
                if (point < 1 - guard if reverse else point > 1 + guard):
                    status = "regression"
                elif status == "met" and (low < 1 - guard if reverse else high > 1 + guard):
                    status = "uncertain"
        results.append({"host": host, "metric": metric, "status": status, "target": target,
                        "ratio": ratio, "sensitivity": bounds, "cases": rows})
    statuses = {row["status"] for row in results}
    decision = ("regression" if "regression" in statuses else "missed" if "missed" in statuses
                else "inconclusive" if "uncertain" in statuses else "partial" if family else "pass")
    return {"decision": decision, "metrics": results, "candidate": candidate, "pairs": data["pairs"]}


def evaluate(data, *, family=None):
    try:
        return calculate(data, family=family)
    except (ValueError, KeyError, TypeError, ArithmeticError, IndexError) as error:
        return {"decision": "inconclusive", "reason": str(error)[:160]}
