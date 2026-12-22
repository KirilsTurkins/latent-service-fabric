"""Keep searches replayable without retaining response bodies or per-RPC log files."""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from .plan import LOAD, REFERENCE, WARM, assignment, fingerprint, fixed_rate, signature
from .score import UNITS, require


def stable(row, case, rate):
    threshold = LOAD["warm_objective_us"][case]
    count = row["offers"]
    outcomes = row["outcomes"]
    require(row["case"] == case and row["scheduled_per_second"] == rate and row["burst"] == 1
            and row["objective_us"] == threshold and row["warmup"] == LOAD["warmup"]
            and count == LOAD["minimum_offers"], "wrong case or load")
    require(all(type(n) is int and n >= 0 for n in outcomes.values()) and sum(outcomes.values()) == count
            and not outcomes.get("invalid-response") and row["useful"] == outcomes.get("success", 0),
            "inconsistent outcome inventory")
    if case == "http":
        require(row["unique_activations"] == row["useful"] + outcomes.get("late-success", 0),
                "cached HTTP reply")
    backlog = row["in_flight"]
    require(len(backlog) == 4 and all(0 <= n <= LOAD["max_outstanding"] for n in backlog),
            "invalid backlog")
    p99 = row["all_offers_us"]["p99"]
    sender = row["sender_lag_us"]["p99"]
    require(row["elapsed_ns"] == (10**9 // rate) * count + row["drain_ns"]
            and row["goodput"] == row["useful"] * 10**9 / row["elapsed_ns"], "wrong rate denominator")
    passed = (row["useful"] / count >= LOAD["minimum_useful_fraction"] and p99 is not None
              and 0 < p99 <= threshold and sender is not None and 0 <= sender <= LOAD["max_sender_p99_us"]
              and 0 <= row["drain_ns"] <= LOAD["max_drain_ms"] * 10**6
              and not (backlog[-1] > backlog[0] + LOAD["max_backlog_growth"]
                       and all(a <= b for a, b in zip(backlog, backlog[1:]))))
    require(passed == row["stable"], "inconsistent window decision")
    return passed


def boundary(row):
    search, case = row["search"], row["case"]
    rate = search["stable_rate"]
    require(search["status"] == "bracketed" and 1 <= rate < LOAD["max_rate"], "no capacity boundary")
    trials = {item["scheduled_per_second"]: item for item in search["trials"]}
    require(len(trials) == len(search["trials"]), "duplicate rate")
    tested = {r: stable(trial, case, r) for r, trial in trials.items()}
    difference = max(1, int(rate * LOAD["rate_step_fraction"]))
    require(tested[rate] and tested[rate - difference] and not any(ok for r, ok in tested.items() if r > rate),
            "unstable rate")
    next_rate = min(r for r in tested if r > rate)
    require(next_rate - rate <= difference and trials[next_rate]["sender_lag_us"]["p99"] <= LOAD["max_sender_p99_us"],
            "invalid upper neighbour or saturated sender")
    return trials[rate]


def calibration(data):
    require(data["mode"] == "calibrate" and data["plan"] == signature() and data["complete"]
            and data["reference"]["commit"] == REFERENCE, "invalid reference calibration")
    rates = defaultdict(list)
    for row in data["trials"]:
        case = row["case"]
        require(row["side"] == "reference" and row["clean"] and row["retired"]["remaining"] == 0,
                "reference only")
        if row["search"]["status"] == "bracketed":
            rates[case].append(boundary(row)["scheduled_per_second"])
    require(set(rates) == set(WARM) and all(len(v) >= 3 for v in rates.values()), "need three stable boundaries")
    return {k: int(median(v)) for k, v in rates.items()}


def observations(data):
    require(data["mode"] == "full" and data["complete"] and data["plan"] == signature(),
            "need a complete full run")
    control = data["calibration"]
    for field in ("host", "reference", "driver", "plan"):
        require(control[field] == data[field], "stale reference or environment")
    rates = calibration(control)
    groups = defaultdict(dict)
    for row in data["trials"]:
        case = row["case"]
        fixed = row["fixed"]
        rate = fixed_rate(rates[case])
        require(stable(fixed, case, rate) and row["clean"] and row["retired"]["remaining"] == 0,
                "invalid fixed load or incomplete cleanup")
        maximum = boundary(row)
        side = row["side"]
        for metric, sample, value in (("warm_p99_us", fixed, fixed["all_offers_us"]["p99"]),
                                       ("useful_per_second", maximum, maximum["goodput"])):
            arms = groups[case, metric, row["pair"]]
            require(side == assignment(row["pair"])[len(arms)], "wrong order")
            product = data[side]
            arms[side] = {"value": value, "profile": product["profile"], "commit": product["commit"],
                          "plan": data["plan"], "machine": fingerprint(data["host"]),
                          "workload": fingerprint([case, rate, control["reference"]["files"]]),
                          "limits": fingerprint([LOAD, data["plan"]]), "product": fingerprint(product),
                          "driver": fingerprint(data["driver"]), "resolution": .001, "valid": True,
                          "offers": sample["offers"], "status": row["search"]["status"],
                          "window": {"useful": sample["useful"], "offers": sample["offers"],
                                     "us": sample["all_offers_us"]},
                          "cpu_ns_per_result": fixed["server"]["cpu_ns"] / fixed["useful"],
                          "peak_charged_bytes": fixed["server"]["peak_charged_bytes"]}
    return [{"case": case, "host": "linux", "metric": metric, "unit": UNITS[metric], "pair": index,
             "order": list(assignment(index)), **sides} for (case, metric, index), sides in groups.items()]
