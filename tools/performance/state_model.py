"""Independent counter model. Timing never substitutes for a durable outcome."""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
import re

from .counter import STATE
from .plan import fingerprint
from .windows import distribution, Offer, window


def trace(mode, count):
    if mode not in ("commands", "mixed", "hot", "read-only") or not 1 <= count <= STATE["mix_window"]:
        raise ValueError("unplanned counter trace")
    events = {(True, i): ("update", i) for i in range(STATE["warmup"])}
    for index in range(count):
        turn, slot = divmod(index, 4)
        ordinal = turn + 5 * slot if mode == "mixed" else index
        query = mode == "read-only" or (mode == "mixed" and slot != 0)
        entity = 0 if mode == "hot" else (STATE["seed"] + 7 * ordinal) % STATE["entities"]
        events[False, index] = ("query" if query else "update", entity)
    return events


def match(rows, expected):
    remaining = dict(expected)
    for row in rows:
        key = row["warmup"], row["index"]
        if remaining.pop(key, None) != (row["kind"], row["entity"]):
            raise ValueError("changed or repeated counter request")
        if "Ok" not in row["result"] and row["warmup"]:
            raise ValueError("counter setup or recovery failed")
    if remaining:
        raise ValueError("missing counter requests")


def key(row):
    return row["warmup"], row["index"]


def duration(row):
    return row["finished_ns"] - row["intended_ns"]


def measure(rows, mode, count, rate):
    match(rows, trace(mode, count))
    timed = [row for row in rows if not row["warmup"]]
    objective = STATE["commit_objective_us"] if mode in ("commands", "hot") else STATE["query_objective_us"]
    arrivals = [Offer(row["index"], row["intended_ns"], row["dispatch_ns"], row["finished_ns"],
                      row["intended_ns"] + STATE["deadline_ms"] * 1_000_000, row["result"].get("Err", "success"))
                for row in timed]
    summary = window(arrivals, count, rate, objective)
    summary["by_operation"] = {}
    for kind in ("query", "update"):
        sample = [r for r in timed if r["kind"] == kind]
        if sample:
            good = [duration(r) for r in sample if "Ok" in r["result"]]
            summary["by_operation"][kind] = {
                "offers": len(sample), "all_offers_us": distribution(good, len(sample)),
                "outcomes": dict(Counter(r["result"].get("Err", "success") for r in sample))}
    # Explicit conflict before publication can be reconciled as absence.
    # An ambiguous write or invalid result cannot support a capacity claim.
    if set(summary["outcomes"]) - {"success", "conflict"}:
        summary["stable"] = False
        summary["limits"].append("incomplete-history")
    return summary


def check_history(summary, rows, namespace):
    if summary["stable"] or summary["useful"] == summary["offers"]:
        writes = sum(r["kind"] == "update" and "Ok" in r["result"] for r in rows)
        # A conflicting command can leave an aborted attempt in the journal.
        # This is not an absent command. Never count that window as a boundary.
        if summary["outcomes"].get("conflict") and namespace["commandCount"] > writes:
            summary["stable"] = False
            summary["limits"].append("retained-conflict")
        else:
            reconcile(rows, namespace)


def rejected_operations(rows):
    """Only fixed client classes and counts may enter a failed run's log."""
    known = ("capacity", "cancelled", "timeout", "denied", "invalid", "absent",
             "precondition", "unavailable", "rpc-failed")
    failures = Counter()
    for row in rows:
        result = row["result"]
        if "Ok" in result or result == {"Err": "conflict"}:
            continue
        reason = result.get("Err")
        operation = row["kind"] if row["kind"] in ("update", "query") else "other"
        failures[operation, reason if reason in known else "other"] += 1
    return ", ".join(f"{kind} {reason} ×{count}" for (kind, reason), count in sorted(failures.items()))


def reconcile(rows, namespace):
    """Match the ordered history, including reads concurrent with an in-flight write."""
    failures = rejected_operations(rows)
    if failures:
        raise ValueError(f"unreconciled result ({failures})")
    rows = [r for r in rows if "Ok" in r["result"]]
    writes = {key(r): r["result"]["Ok"] for r in rows if r["kind"] == "update"}
    versions = [[] for _ in range(STATE["entities"])]
    latest = 1 + 2 * len(writes)
    if (namespace["generation"] != latest or namespace["commandCount"] != len(writes)
            or namespace["pendingEffectCount"] or namespace["status"] != "NAMESPACE_STATUS_ACTIVE"):
        raise ValueError("durable generation, command count or outbox does not match trace")
    for field in ("version", "identity"):
        if len({r[field] for r in writes.values()}) != len(writes):
            raise ValueError("duplicate receipt or version")
    for row in sorted(rows, key=lambda r: r["result"]["Ok"]["version"]):
        result = row["result"]["Ok"]
        version = result["version"]
        current = versions[row["entity"]]
        if result["replayed"] or not 1 < version <= latest:
            raise ValueError("unexpected replay or version")
        if row["kind"] == "update":
            if not re.fullmatch("sha256:[0-9a-f]{64}", result["identity"]) or row["minimum"]:
                raise ValueError("wrong commit identity")
            current.append(version)
    for row in rows:
        result = row["result"]["Ok"]
        if row["kind"] == "query" and (
                result["identity"] is not None or not 1 < row["minimum"] <= result["version"]):
            raise ValueError("freshness violation")
        if result["value"] != bisect_right(versions[row["entity"]], result["version"]):
            raise ValueError("counter value differs at returned version")
    if max(r["version"] for r in writes.values()) != latest:
        raise ValueError("missing last commit")
    return writes, list(map(len, versions))


def contention(observed, count, namespace):
    """Distinguish a live duplicate, overload, explicit retry and replayed abort."""
    concurrent = observed["simultaneous"]
    original, duplicate, different, changed, other = observed["settled"]
    result = original["result"]["Ok"]
    replayed = {"Ok": {**result, "replayed": True}}
    if (result["value"] != 1 or result["version"] != 3 or result["replayed"]
            or not re.fullmatch("sha256:[0-9a-f]{64}", result["identity"])
            or duplicate["result"] != replayed or different["result"] != {"Err": "conflict"}):
        raise ValueError("wrong settled contention outcome")
    if (namespace["generation"] != 7 or namespace["commandCount"] != 2 or namespace["pendingEffectCount"]
            or namespace["status"] != "NAMESPACE_STATUS_ACTIVE"):
        raise ValueError("expected one commit and one aborted command with two attempts")
    for row, expected in ((changed, 1), (other, 0)):
        if row["result"]["Ok"]["value"] != expected or row["result"]["Ok"]["version"] != 7:
            raise ValueError("retry changed durable application data")
    updates = [row for row in concurrent if (row["kind"], row["entity"]) == ("update", 0)]
    query, = (row for row in concurrent if (row["kind"], row["entity"]) == ("query", 1))
    if (len(updates) != count or len(concurrent) != count + 1
            or sum(r["result"] == original["result"] for r in updates) != 1):
        raise ValueError("contended mutation must settle exactly once")
    counts = Counter()
    for row in updates:
        reply = row["result"]
        if reply == original["result"]:
            counts["original"] += 1
        elif reply == replayed:
            counts["replayed"] += 1
        elif reply in ({"Err": "capacity"}, {"Err": "unavailable"}):
            counts[reply["Err"]] += 1
        else:
            raise ValueError("duplicate identity or disposition mismatch")
    after = observed["post_burst"]
    if ((after["kind"], after["entity"]) != ("query", 1) or after["result"]["Ok"]["value"] != 0
            or after["result"]["Ok"]["version"] != 3):
        raise ValueError("unrelated entity did not recover after the burst")
    probe = query["result"]
    if "Ok" in probe:
        if probe["Ok"]["value"] != 0:
            raise ValueError("unrelated entity changed")
    elif probe not in ({"Err": "capacity"}, {"Err": "unavailable"}):
        raise ValueError("unexpected concurrent query failure")
    return {"duplicates": dict(counts), "update_us": [duration(row) / 1000 for row in updates],
            "other_outcome": probe.get("Err", "success"),
            "other_first_success_us": (query if "Ok" in probe else after)["finished_ns"] / 1000,
            "other_post_burst_us": duration(after) / 1000,
            "lookup_us": duration(original) / 1000, "settled_replay_us": duration(duplicate) / 1000,
            **{name + "_us": observed[name + "_ns"] / 1000 for name in ("abort", "retry", "replay")}}


def lost_reply(lost, before, recovered, after):
    """Injected loss, restart, replay, key misuse and two identical stale edits."""
    if len(lost) != 1 or lost[0]["result"] != {"Err": "lost-after-commit"} or len(recovered) != 8:
        raise ValueError("missing post-commit response loss")
    original, duplicate, different, stale, repeated, changed, untouched, retained = recovered
    result = original["result"]["Ok"]
    if (result["value"] != 1 or result["version"] != 3 or result["replayed"]
            or not re.fullmatch("sha256:[0-9a-f]{64}", result["identity"])
            or duplicate["result"] != {"Ok": {**result, "replayed": True}}
            or original["result"] != retained["result"]):
        raise ValueError("original identity or replay changed")
    if any(row["result"] != {"Err": "conflict"} for row in (different, stale, repeated)):
        raise ValueError("key misuse or a stale precondition changed disposition")
    if ((before["commandCount"], before["generation"]) != (1, 3)
            or (after["commandCount"], after["generation"]) != (2, 5)
            or before["encodedStateBytes"] != after["encodedStateBytes"]
            or before["pendingEffectCount"] or after["pendingEffectCount"]):
        raise ValueError("lost reply or stale edit created extra work")
    for row, expected in ((changed, 1), (untouched, 0)):
        if (row["result"]["Ok"]["value"] != expected or row["minimum"] != 3
                or row["result"]["Ok"]["version"] != 5):
            raise ValueError("recovery modified a counter")
    return {"original": result["identity"], "lookup_us": duration(original) / 1000,
            "duplicate_us": duration(duplicate) / 1000, "conflicts": 3, "commits": 1,
            "lost_after_commit": 1, "aborted_attempts": 1, "pending_effects": 0}


def verify(rows, namespace, audit, reopened):
    writes, values = reconcile(rows, namespace)
    if reopened != namespace:
        raise ValueError("recovery, duplicate or fresh query changed state")
    records = [r for r in audit if r["kind"] == "lookup"]
    expected = {key(r): ("lookup", r["entity"]) for r in rows if r["kind"] == "update"}
    match(records, expected)
    for row in records:
        original = writes.get(key(row))
        if row["result"] != ({"Ok": original} if original is not None else {"Err": "absent"}):
            raise ValueError("different original result")
    duplicates = [r for r in audit if r["kind"] == "update"]
    match(duplicates, {(True, 0): ("update", 0)})
    if duplicates[0]["result"]["Ok"] != {**writes[True, 0], "replayed": True}:
        raise ValueError("seed duplicate did not replay the same result")
    queries = [r for r in audit if r["kind"] == "query"]
    match(queries, {(False, i): ("query", i) for i in range(len(values))})
    if len(audit) != len(expected) + 1 + len(values):
        raise ValueError("unexpected recovery traffic")
    for row in queries:
        expected = {"identity": None, "replayed": False, "version": namespace["generation"],
                    "value": values[row["entity"]]}
        if row["minimum"] != expected["version"] or row["result"] != {"Ok": expected}:
            raise ValueError("unexpected recovered application state")
    return {"lookups": len(writes), "absent": len(records) - len(writes),
            "lookup_us": distribution([duration(r) for r in records if key(r) in writes]),
            "duplicate_us": duration(duplicates[0]) / 1000, "fresh_checks": len(queries),
            "retained": fingerprint([writes[k] for k in sorted(writes)]), "values": values}
