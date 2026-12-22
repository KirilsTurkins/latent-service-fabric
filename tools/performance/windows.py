"""Measure from the intended arrival, including backlogs and missed dispatches."""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from .plan import LOAD

NS = 1_000_000_000


@dataclass(frozen=True, slots=True)
class Offer:
    index: int
    scheduled: int
    dispatch: int | None
    finished: int
    deadline: int
    outcome: str


def quantile(values, q: float, population=None):
    """Nearest rank. Failed offers occupy the slow end of the population."""
    rank = math.ceil((len(values) if population is None else population) * q)
    return sorted(values)[rank - 1] if 0 < rank <= len(values) else None


def distribution(ns, total=None):
    def micros(value):
        return None if value is None else round(value / 1000, 3)
    return {k: micros(quantile(ns, q, total)) for k, q in
            (("p50", .50), ("p95", .95), ("p99", .99), ("max", 1.0))}


def window(attempts, count: int, rate: int, objective_us: int, *, burst=1):
    if not 0 < count <= 30_000 or not 1 <= burst <= LOAD["max_outstanding"]:
        raise ValueError("unbounded trace")
    if not 0 <= rate <= LOAD["max_rate"] or objective_us <= 0:
        raise ValueError("invalid load")
    interval = NS // rate if rate else 0
    outcomes = Counter()
    seen = bytearray(count)
    latency, observed, lag, waiting, overshoot = [], [], [], [], []
    end = 0
    for offer in attempts:
        idx = offer.index
        if not 0 <= idx < count or seen[idx]:
            raise ValueError("unexpected or repeated arrival")
        seen[idx] = 1
        scheduled, dispatch, finished = offer.scheduled, offer.dispatch, offer.finished
        if rate and scheduled != (idx // burst) * burst * interval:
            raise ValueError("shifted schedule")
        if not (0 <= scheduled < offer.deadline and scheduled <= finished <= NS * 3600):
            raise ValueError("invalid offer times")
        if dispatch is not None:
            if not scheduled <= dispatch <= finished:
                raise ValueError("invalid dispatch")
            lag.append(dispatch - scheduled)
            waiting.append((dispatch, finished))
        elif offer.outcome not in {"client-overload", "client-deadline-before-dispatch"}:
            raise ValueError("missing dispatch")
        end = max(end, finished)
        if finished > offer.deadline:
            overshoot.append(finished - offer.deadline)
        outcome = offer.outcome
        if outcome == "success":
            observed.append(finished - scheduled)
            if finished <= offer.deadline:
                latency.append(finished - scheduled)
            else:
                outcome = "late-success"
        outcomes[outcome] += 1
    if not all(seen) or end == 0:
        raise ValueError("missing arrival or empty interval")
    duration = count * interval if rate else end
    elapsed = max(duration, end)
    # Quarter-window snapshots cover queued work at the client and the node.
    backlog = [sum(start <= t < stop for start, stop in waiting)
               for t in (duration * i // 4 for i in range(1, 5))]
    valid = len(latency)
    quantiles = distribution(latency, count)
    sender = distribution(lag)
    failures = []
    if not rate:
        failures.append("closed-loop")
    if outcomes["invalid-response"]:
        failures.append("result-mismatch")
    if valid / count < LOAD["minimum_useful_fraction"]:
        failures.append("insufficient-goodput")
    if quantiles["p99"] is None or quantiles["p99"] > objective_us:
        failures.append("tail")
    if sender["p99"] is None or sender["p99"] > LOAD["max_sender_p99_us"]:
        failures.append("sender-lag")
    if backlog[-1] > backlog[0] + LOAD["max_backlog_growth"] and all(
            a <= b for a, b in zip(backlog, backlog[1:])):
        failures.append("backlog")
    if elapsed - duration > NS * LOAD["max_drain_ms"] // 1000:
        failures.append("drain")
    return {"offers": count, "scheduled_per_second": rate, "outcomes": dict(outcomes),
            "useful": valid, "goodput": valid * NS / elapsed,
            "offered_per_second": count * NS / duration, "elapsed_ns": elapsed,
            "complete_success_us": distribution(observed), "all_offers_us": quantiles,
            "sender_lag_us": sender, "in_flight": backlog,
            "past_deadline": len(overshoot), "deadline_overshoot_us": distribution(overshoot),
            "drain_ns": elapsed - duration, "objective_us": objective_us,
            "stable": not failures, "limits": failures}


def capacity(probe, *, low=None, high=None, hint=None):
    """Expand from the predeclared starting rate, then test both neighbours."""
    left = LOAD["minimum_rate"] if low is None else low
    right = LOAD["max_rate"] if high is None else high
    seed = left if hint is None else hint
    if not 0 < left <= seed < right <= LOAD["max_rate"]:
        raise ValueError("invalid rate search")
    trials = {}

    def test(rate):
        if rate not in trials:
            result = probe(rate)
            if result["scheduled_per_second"] != rate:
                raise ValueError("wrong rate returned")
            if "result-mismatch" in result["limits"]:
                raise ValueError("wrong application response")
            trials[rate] = result
        return trials[rate]["stable"]

    def result(selected, status):
        return {"status": status, "stable_rate": selected, "trials": list(trials.values())}

    if test(seed):
        left = seed
        while True:
            speed = min(right, left + max(1, left // 5))
            if not test(speed):
                right = speed
                break
            left = speed
            if speed == right:
                return result(left, "lower-bound")
    else:
        right = seed
        while right > left:
            speed = max(left, right - max(1, right // 5))
            if test(speed):
                left = speed
                break
            right = speed
        if left == right:
            return result(None, "below-range")
    step = LOAD["rate_step_fraction"]
    while right - left > max(1, left * step):
        mid = (left + right) // 2
        if test(mid):
            left = mid
        else:
            right = mid
    if not test(max(1, left - max(1, int(left * step)))):
        return result(left, "unstable")
    if "sender-lag" in trials[right]["limits"]:
        return result(left, "generator-limited")
    return result(left, "bracketed")
