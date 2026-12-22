"""Sustained hot RPC, quiet web and durable competitors in one Linux cgroup."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import copy
import json
import os
from pathlib import Path
import random
import tempfile
import time

from tools import run_optimization_benchmarks as harness
from . import campaign, counter, http_load, installed, machine, product, slow_streams, state, state_model
from .plan import file_id
from .run import rpc, server
from .score import require
from .tenants import Monitor

# The signed counter runs on its own protected node. Both nodes use the same
# four cores, memory.max and pids.max. The load generators are outside them.
CASES = {"steady": (619, "echo"), "held-out": (4037, "transform")}
CYCLE = (("ramp", 3, 500, 36), ("service", 6, 1250, 60), ("churn", 5, 800, 44),
         ("overload", 2, 7200, 40), ("recover", 4, 420, 42))


def process(owner):
    pid = owner.child.pid
    proc = Path("/proc") / str(pid)
    status = {line.split(":")[0]: line.split()[1] for line in
              (proc / "status").read_text().splitlines() if ":" in line and len(line.split()) >= 2}
    files = list((proc / "fd").iterdir())
    sockets = 0
    for fd in files:
        try:
            sockets += os.readlink(fd).startswith("socket:")
        except FileNotFoundError:
            pass
    return {"rss": 1024 * int(status["VmRSS"]), "virtual": 1024 * int(status["VmSize"]),
            "anonymous": 1024 * int(status["RssAnon"]), "threads": int(status["Threads"]),
            "fds": len(files), "sockets": sockets}


def snapshot(host, serial):
    observed = harness.cli(host.control, host.config, ["node", "get", "optimization-node"],
                           host.path / f"inspect-{serial}.json")["data"]["inventory"]
    memory = dict(row.split() for row in (host.group / "memory.stat").read_text().splitlines())
    return {"process": process(host.owner), "cells": observed["cellCapacity"], "cache": observed["cacheSummary"],
            "usage": observed["quotas"]["usage"], "file_bytes": int(memory["file"]),
            "charged": int((host.group / "memory.current").read_text())}


def samples(result):
    require("result-mismatch" not in result["limits"], "invalid reply")
    return {name: result[name] for name in (
        "offers", "useful", "goodput", "all_offers_us", "complete_success_us", "outcomes", "drain_ns",
        "limits", "sender_lag_us", "in_flight", "elapsed_ns")}


def interval(host, pool, client, case, step, index, spin, quick):
    phase, duration, rate, quiet = step
    if quick:
        duration = 1
    peer = copy(host)
    peer.ordinal = index * 10
    start = time.monotonic_ns()
    before = machine.sample(host.owner, host.group)
    web = pool.submit(http_load.post, host, quiet, duration * quiet, warmup=2)
    hot = pool.submit(rpc, peer, client, case, rate, duration * rate, warmup=0, peer=1,
                      burst=16 if phase == "overload" else 1)
    cold = []
    if phase == "churn":
        other = copy(host)
        other.ordinal = index * 10
        for tenant in spin:
            cold.append(samples(rpc(other, client, "echo", 0, 1, warmup=0, peer=tenant)))
    middle = snapshot(host, index)
    results = {"hot": samples(hot.result()), "web": samples(web.result())}
    require(results["web"]["useful"] > 0, "quiet tenant starved")
    work = machine.delta(before, machine.sample(host.owner, host.group))
    correct = sum(row["useful"] for row in [*results.values(), *cold])
    return {"phase": phase, **results, "cold": cold, "node": middle,
            "elapsed_ns": time.monotonic_ns() - start, "resources": work,
            "group_cpu_ns_per_web_and_rpc_result": work["cpu_ns"] / correct}


def pressure(args, host, placement, fixture, seed, case):
    rate = 24
    count = 288 if args.smoke else 1536
    steps = (args.node / "latentd", args.node / "latent", fixture)
    with installed.serve(*steps, **placement) as writer:
        counter.prepare(writer)
        empty = state.inspect(writer)
        require((empty["generation"], empty["commandCount"], empty["pendingEffectCount"]) == (1, 0, 0),
                "state pressure requires a new namespace")
        result = {"idle": snapshot(host, "before"), "state_process": process(writer.owner), "intervals": []}
        monitor = copy(host)
        monitor.owner = Monitor(host.owner)
        with (slow_streams.competition(args.stream_driver, host, placement["cpus"], args.smoke) as streams,
              ThreadPoolExecutor(max_workers=3) as pool):
            future = pool.submit(state.send, writer, args.driver / "optimization-state", "mixed", count, rate)
            for cycle in range(2 if args.smoke else 3):
                order = random.Random(seed + cycle).sample(range(2, args.peers + 1), 4)
                for step in CYCLE:
                    row = interval(monitor, pool, args.driver / "optimization-client", case, step,
                                   len(result["intervals"]) + 1, order, args.smoke)
                    result["intervals"].append(row)
                    print(cycle, step[0], row["hot"]["useful"], row["web"]["useful"],
                          row["web"]["all_offers_us"]["p99"], flush=True)
            rows = future.result()
        result["competing_streams"] = streams
        summary = state_model.measure(rows, "mixed", count, rate)
        ending = state.inspect(writer)
        state_model.check_history(summary, rows, ending)
        require(not ending["pendingEffectCount"], "unexpected durable effects")
        result.update(durable=samples(summary), by_operation=summary["by_operation"], namespace=ending)
    time.sleep(6)
    with installed.serve(*steps, **placement) as writer:
        counter.prepare(writer)
        audit = state.send(writer, args.driver / "optimization-state", "mixed", count, rate, audit=True)
        result["recovery"] = state_model.verify(rows, ending, audit, state.inspect(writer))
    return result


def compare(args):
    _, cpus, client = campaign.environment(args.output.parent, True)
    seed, case = CASES[args.schedule]
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        path = Path(temp)
        for part in ("services", "state"):
            (path / part).mkdir(mode=0o700)
        fixture = installed.clone(args.source, path / "state", state=True)
        engine = product.configuration(vars(args))
        product.select(fixture, engine)
        with server(args.node, args.capsules, path / "services", web=True, peers=args.peers,
                    binaries=args.node, options=engine, cpus=cpus, enforce=True) as host, machine.affinity(client):
            start = snapshot(host, "start")
            first = rpc(host, args.driver / "optimization-client", case, 0, 2, warmup=1, peer=1)
            require(first["useful"] == 2, "initial hot request failed")
            layout = dict(enforce=True, cpus=cpus, client_cpus=client, shared_group=host.group)
            report = pressure(args, host, layout, fixture, seed, case)
            again = rpc(host, args.driver / "optimization-client", case, 0, 4, warmup=1, peer=1)
            web = http_load.post(host, 80, 8, warmup=2)
            require(again["useful"] == 4 and web["useful"] == 8, "could not serve follow-ups")
            campaign.verify_quiet(host)
            report.update(start=start, finish=snapshot(host, "end"))
    return {**report, "peers": args.peers, "schedule": args.schedule, "seed": seed, "smoke": args.smoke,
            "node": file_id(args.node / "latentd"), "engine": args.engine, "clean": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "node", "capsules", "driver", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--stream-driver", type=Path, help="fixed streaming_http libtest executable")
    parser.add_argument("--engine", choices=("default", "latency"), default="default")
    parser.add_argument("--peers", type=int, choices=(5, 24), required=True)
    parser.add_argument("--schedule", choices=CASES, required=True)
    args = parser.parse_args()
    require(all(p.is_absolute() for p in vars(args).values() if isinstance(p, Path)), "supply absolute paths")
    installed.write(args.output, compare(args))


if __name__ == "__main__":
    main()
