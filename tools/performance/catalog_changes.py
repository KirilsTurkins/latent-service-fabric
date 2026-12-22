"""Observe a signed deployment lifecycle with ordinary service calls in flight."""
from __future__ import annotations

from contextlib import ExitStack
import json
import time

from tools.phase2_operator_canary import checked_pin, invocation, invoke, rollback_target
from tools.phase2_operator_process import Process, read_json, require, write_json
from tools.phase2_operator_scenario import receipt

# A second deployment shares the service with the restored blue release.
# All six states include blue, so every planned call must remain useful.
# Full withdrawal of blue is measured on rollout advance. The deployment
# API itself accepts only positive weights.
CHANGES = (
    ("create", "blue", 1000),
    ("edit", "green", 1000),
    ("weight", "green", 9000),
    ("restore", "blue", 1000),
    ("delete", None, None),
)


def arguments(client, step, name, weight):
    state = client.call("deployment", "get", "shadow", "--operation-snapshot",
                        codes=(6,) if step == "create" else (0,))["data"]
    if name:
        manifest = read_json(client.directory / (name + ".json"))
        manifest["metadata"]["name"] = "shadow"
        manifest["spec"]["route"]["weight"] = weight
        path = client.directory / ("change-" + step + ".json")
        write_json(path, manifest)
        command = ["deployment", "apply", path]
    else:
        command = ["deployment", "delete", "shadow"]
    generation = "0" if step == "create" else state["deployment"]["generation"]
    return command + ["--operation-id", "trace-" + step, "--expected-state-version", state["stateVersion"],
                      "--expected-generation", generation]


def overlap(client, meta, step, command):
    # All clients share the same supervised operator fixture. Their small,
    # bounded replies fit in the individual pipes until the writer returns.
    pending = []
    with ExitStack() as owners:
        for index in range(3):
            activation = f"traffic-{step}-{index}"
            args = invocation(meta, client.directory / "invoke.json", activation)
            argv = [client.executable, "--output", "json", "--config", str(client.config),
                    "--profile", "operator", *map(str, args)]
            process = Process(argv, client.directory, client.environment, client.cancellation, service=client.node)
            owners.callback(process.close)
            pending.append((process, activation))
        started = time.monotonic_ns()
        result = client.call(*command)
        elapsed = time.monotonic_ns() - started
        pins = []
        for process, activation in pending:
            response = process.complete(min(client.deadline, time.monotonic() + 10))
            require(response.returncode == 0, "catalog traffic failure")
            pins.append(checked_pin(json.loads(response.stdout), activation))
    return result, elapsed, pins


def verify(pins, prior, current):
    older, before = prior
    newer, after = current
    require(int(newer) == int(older) + 1 and len(pins) == 4, "incomplete catalog transition")
    for pin in pins:
        generation = pin["routeGeneration"]
        require(generation in (older, newer) and pin["releaseDigest"] in
                (before if generation == older else after), "stale or disabled route")
    require(pins[-1]["routeGeneration"] == newer, "update not visible after acceptance")


def withdrawal(client, meta, digests, prior):
    rollout = "traffic"
    base = client.call("deployment", "get", "blue")["data"]["deployment"]
    start = client.call("rollout", "start", rollout, "--base", "blue",
                        "--expected-base-generation", base["generation"],
                        "--candidate", client.directory / "candidate.json",
                        "--weights", "1000,10000", "--operation-id", "trace-start", "--expected-revision", "0")
    started = receipt(start, "trace-start")
    require(int(started["routeGeneration"]) == int(prior["routeGeneration"]) + 1, "unexpected starting state")
    target = rollback_target(client, rollout, started)
    previous = started
    allowed = set(digests.values())
    samples = []
    receipts = {"trace-start": started}
    for action, step, name, extra in (("advance", "withdraw", "green", ["--next-step", "1"]),
                                      ("rollback", "rollback", "blue", ["--target-generation", target])):
        op = "trace-" + step
        args = ["rollout", action, rollout, "--expected-revision", previous["revision"], "--operation-id", op, *extra]
        result, elapsed, pins = overlap(client, meta, step, args)
        saved = receipt(result, op)
        pins.append(invoke(client, meta, client.directory / "invoke.json", "traffic-after-" + step))
        choices = {digests[name]}
        verify(pins, (previous["routeGeneration"], allowed), (saved["routeGeneration"], choices))
        samples.append(sample(op, elapsed, pins))
        receipts[op] = saved
        previous, allowed = saved, choices
    return previous, samples, receipts


def sample(op, elapsed, pins):
    return {"operation": op, "wall_ns": elapsed, "generations": [p["routeGeneration"] for p in pins],
            "releases": [p["releaseDigest"] for p in pins]}


def trace(client, meta, prior, digests):
    prior, results, receipts = withdrawal(client, meta, digests, prior)
    before = prior["routeGeneration"], {digests["blue"]}
    for step, name, weight in CHANGES:
        op = "trace-" + step
        command = arguments(client, step, name, weight)
        result, elapsed, pins = overlap(client, meta, step, command)
        # Discard the deletion response. Only operation status can establish
        # its outcome. Repeating the exact input must then be a replay.
        if name:
            saved = receipt(result, op)
        else:
            del result
            saved = client.call("deployment", "operation", op)["data"]["receipt"]
            require(saved["action"].endswith("DELETE"), "missing deletion receipt")
            require(client.call(*command)["data"]["operation"]["replayed"], "deletion was re-executed")
        pins.append(invoke(client, meta, client.directory / "invoke.json", "traffic-after-" + step))
        choices = {digests["blue"]}
        if weight:
            choices.add(digests[name])
        after = saved["routeGeneration"], choices
        verify(pins, before, after)
        if name:
            active = client.call("deployment", "get", "shadow")["data"]["deployment"]
            spec = active["manifest"]["spec"]
            require(spec["route"]["weight"] == weight and spec["release"] == digests[name],
                    "wrong managed deployment")
        receipts[op] = saved
        results.append(sample(op, elapsed, pins))
        before = after
    return results, receipts


def recovered(client, receipts):
    for name, saved in receipts.items():
        args = (("rollout", "operation", "traffic", name) if name in {"trace-start", "trace-withdraw", "trace-rollback"}
                else ("deployment", "operation", name))
        require(client.call(*args)["data"]["receipt"] == saved,
                "catalog receipt lost across restart")
    client.call("deployment", "get", "shadow", "--operation-snapshot", codes=(6,))
