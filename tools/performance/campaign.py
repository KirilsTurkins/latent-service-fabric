"""Paired warm, saturation and matched native transport controls."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

from . import machine
from .plan import LOAD, assignment, fixed_rate
from .run import rpc, server
from .windows import capacity


def environment(directory, enforce):
    identity = machine.environment(directory)
    cpus, client = machine.split(identity)
    if enforce and not cpus:
        raise ValueError("scored mode needs eight separate physical cores")
    return identity, cpus, client


def verify_quiet(host):
    from tools import run_optimization_benchmarks as harness
    if host.arm == "native":
        return None
    status = harness.cli(host.control, host.config, ["node", "get", "optimization-node"],
                         host.path / "retirement.json")["data"]["inventory"]
    active = sum(row["active"] + row["queueDepth"] + row["quarantined"] for row in status["cellCapacity"])
    cache = status["cacheSummary"]
    if (active or int(cache["preparing"]) or int(status["quotas"]["usage"]["activeActivations"])
            or not status["health"]["ready"]):
        raise ValueError("work left behind after drain")
    return {"remaining": active, "preparing": int(cache["preparing"])}


def trials(args, inputs, emit):
    """Each arm starts from a freshly provisioned state with a new process."""
    capsules = args.reference / "target/capsules"
    driver = args.driver
    mode = args.mode
    enforce = mode in ("full", "calibrate", "repeat")
    identity, cpus, client = environment(args.output.parent, enforce)
    trials = []
    for case in args.cases:
        for index in range(args.pairs):
            for side in assignment(index) if mode != "calibrate" else ("reference",):
                source = args.reference if side == "reference" else args.candidate
                with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="perf-") as path:
                    with server(source, capsules, Path(path), web=case == "http", cpus=cpus,
                                enforce=enforce) as host, machine.affinity(client):
                        if case == "http":
                            from .http_load import post
                        else:
                            rpc(host, driver, case, 0, 3, warmup=1)
                        row = {"case": case, "pair": index, "side": side, "ready_ns": host.ready_ns}
                        count = LOAD["minimum_offers"] if enforce else 64
                        warmup = LOAD["warmup"] if enforce else 16

                        def probe(rate):
                            if case == "http":
                                sample = post(host, rate, count, warmup=warmup)
                            else:
                                sample = rpc(host, driver, case, rate, count, warmup=warmup)
                            emit(f"{case} {index} {side} {rate} {sample['useful']}/{count} "
                                 f"p99 {sample['all_offers_us']['p99']} us "
                                 f"sender {sample['sender_lag_us']['p99']} us {sample['limits']}")
                            return sample

                        if mode != "calibrate":
                            rate = fixed_rate(args.anchor[case]) if enforce else 250
                            row["fixed"] = probe(rate)
                        if mode in ("full", "calibrate"):
                            row["search"] = capacity(probe, hint=args.hints[case])
                        elif mode == "smoke" and row["fixed"]["useful"] != count:
                            raise ValueError("incorrect smoke response")
                        row["retired"] = verify_quiet(host)
                    row["clean"] = True
                    trials.append(row)
                    inputs.update(host=identity, trials=trials)
                    checkpoint(args.output, inputs)
    return inputs


def checkpoint(path, data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))
    if len(raw) > 16 * 1024**2:
        raise ValueError("campaign summary exceeds 16 MiB")
    scratch = path.with_suffix(".partial")
    with scratch.open("x", encoding="utf-8") as file:
        file.write(raw + "\n")
    scratch.replace(path)
