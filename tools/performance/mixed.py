"""Sustained hot RPC, quiet web and durable competitors in one Linux cgroup."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import copy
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


def memory_bytes(stat):
    """Keep byte counters distinct from cumulative memory events."""
    fields = ("anon", "file", "kernel", "kernel_stack", "pagetables", "sock", "shmem",
              "file_mapped", "file_dirty", "file_writeback", "slab_reclaimable", "slab_unreclaimable")
    counters = dict(row.split() for row in stat.splitlines())
    sizes = {name: int(counters[name]) for name in fields if name in counters}
    require("file" in sizes and "anon" in sizes and all(n >= 0 for n in sizes.values()),
            "invalid cgroup memory counters")
    return sizes


def snapshot(host, serial, *, drained=False):
    observed = harness.cli(host.control, host.config, ["node", "get", "optimization-node"],
                           host.path / f"inspect-{serial}.json")["data"]["inventory"]
    memory = memory_bytes((host.group / "memory.stat").read_text())
    return {"owners": campaign.check_quiet(observed) if drained else None,
            "process": process(host.owner), "cells": observed["cellCapacity"], "cache": observed["cacheSummary"],
            "usage": observed["quotas"]["usage"], "file_bytes": memory["file"], "memory_bytes": memory,
            "charged": int((host.group / "memory.current").read_text())}


def samples(result):
    require("result-mismatch" not in result["limits"], "invalid reply")
    return {name: result[name] for name in (
        "offers", "useful", "goodput", "all_offers_us", "complete_success_us", "outcomes", "drain_ns",
        "limits", "sender_lag_us", "in_flight", "elapsed_ns", "stable", "past_deadline",
        "deadline_overshoot_us")}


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


def summarize(intervals):
    """Treat a missing tail as worse than any completed one. Preserve all partial recoveries."""
    def severity(row):
        web = row["web"]
        tail = web["all_offers_us"]["p99"]
        return tail is None, tail or 0, web["offers"] - web["useful"]

    quiet = max(intervals, key=severity)
    recovered = []
    for row in intervals:
        if row["phase"] != "recover":
            continue
        ready = all(row[key]["stable"] for key in ("web", "hot"))
        recovered.append({
            "cycle": row["cycle"], "stable": ready,
            "fully_served": all(row[key]["useful"] == row[key]["offers"] for key in ("web", "hot")),
            "through_end_of_recovery_ns": row["since_overload_ns"],
            "hot_per_second": row["hot"]["goodput"], "web_per_second": row["web"]["goodput"]})
    return {"quiet_worst": {"cycle": quiet["cycle"], "phase": quiet["phase"], **quiet["web"]},
            "recoveries": recovered,
            "missed": {key: sum(row[key]["offers"] - row[key]["useful"] for row in intervals)
                       for key in ("hot", "web")}}


def pressure(args, host, placement, fixture, seed, case, *, offset=0):
    rate = 24
    count = 288 if args.smoke else 1536
    steps = (args.node / "latentd", args.node / "latent", fixture)
    with installed.serve(*steps, **placement) as writer:
        counter.prepare(writer)
        empty = state.inspect(writer)
        require((empty["generation"], empty["commandCount"], empty["pendingEffectCount"]) == (1, 0, 0),
                "state pressure requires a new namespace")
        result = {"idle": snapshot(host, "before"), "state_process": process(writer.owner),
                  "intervals": [], "after_cycle": []}
        monitor = copy(host)
        monitor.owner = Monitor(host.owner)
        with (slow_streams.competition(args.stream_driver, host, placement["cpus"], args.smoke) as streams,
              ThreadPoolExecutor(max_workers=3) as pool):
            future = pool.submit(state.send, writer, args.driver / "optimization-state", "mixed", count, rate)
            for cycle in range(2 if args.smoke else 3):
                order = random.Random(seed + cycle).sample(range(2, args.peers + 1), 4)
                for step in CYCLE:
                    if step[0] == "overload":
                        # Include drain and both client launch costs in the conservative bound.
                        offered_end = time.monotonic_ns() + 1_000_000_000 * (1 if args.smoke else step[1])
                    row = interval(monitor, pool, args.driver / "optimization-client", case, step,
                                   offset + len(result["intervals"]) + 1, order, args.smoke)
                    row["cycle"] = cycle
                    if step[0] == "recover":
                        row["since_overload_ns"] = time.monotonic_ns() - offered_end
                    result["intervals"].append(row)
                    print(cycle, step[0], row["hot"]["useful"], row["web"]["useful"],
                          row["web"]["all_offers_us"]["p99"], flush=True)
                result["after_cycle"].append({
                    "cycle": cycle, "namespace": state.inspect(writer),
                    "state_process": process(writer.owner), "services": snapshot(host, f"cycle-{cycle}", drained=True)})
            rows = future.result()
        result["competing_streams"] = streams
        result.update(summarize(result["intervals"]))
        summary = state_model.measure(rows, "mixed", count, rate)
        ending = state.inspect(writer)
        print("durable offers", summary["offers"], "useful", summary["useful"],
              "retained commands", ending["commandCount"], "pending effects", ending["pendingEffectCount"],
              "limits", summary["limits"], flush=True)
        state_model.check_history(summary, rows, ending)
        require(not ending["pendingEffectCount"], "unexpected durable effects")
        result.update(durable=samples(summary), by_operation=summary["by_operation"], namespace=ending)
    time.sleep(6)
    with installed.serve(*steps, **placement) as writer:
        counter.prepare(writer)
        audit = state.send(writer, args.driver / "optimization-state", "mixed", count, rate, audit=True)
        result["recovery"] = state_model.verify(rows, ending, audit, state.inspect(writer))
    return result


def sustained(args, host, placement, path, seed, case, engine):
    """Keep the service process live. Restart and audit an independent counter each round."""
    results = []
    rounds = (2 if args.smoke else 4) if args.soak else 1
    cycles = 2 if args.smoke else 3
    started = time.monotonic_ns()
    for index in range(rounds):
        segment = path / f"round-{index}"
        segment.mkdir(mode=0o700)
        state_path = segment / "state"
        state_path.mkdir(mode=0o700)
        fixture = installed.clone(args.source, state_path, state=True)
        product.select(fixture, engine)
        current = copy(host)
        current.path = segment
        result = pressure(args, current, placement, fixture, seed + index * cycles, case,
                          offset=index * cycles * len(CYCLE))
        result["owners"] = campaign.verify_quiet(current)
        result["through_round_ns"] = time.monotonic_ns() - started
        results.append(result)
    report = results[0]
    report["additional_rounds"] = results[1:]
    return report


def compare(args):
    machine_id, cpus, client = campaign.environment(args.output.parent, True)
    seed, case = CASES[args.schedule]
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        path = Path(temp)
        (path / "services").mkdir(mode=0o700)
        dormant = (8 if args.smoke else 1000) if args.dense else 0
        engine = product.configuration(vars(args))
        with server(args.node, args.capsules, path / "services", web=True, peers=args.peers, dormant=dormant,
                    binaries=args.node, options=engine, cpus=cpus, enforce=True) as host, machine.affinity(client):
            start = snapshot(host, "start")
            first = rpc(host, args.driver / "optimization-client", case, 0, 2, warmup=1, peer=1)
            require(first["useful"] == 2, "initial hot request failed")
            layout = dict(enforce=True, cpus=cpus, client_cpus=client, shared_group=host.group)
            report = sustained(args, host, layout, path, seed, case, engine)
            report["population"] = host.population
            report["soak"] = args.soak
            report["ready_ns"] = host.ready_ns
            again = rpc(host, args.driver / "optimization-client", case, 0, 4, warmup=1, peer=1)
            web = http_load.post(host, 80, 8, warmup=2)
            require(again["useful"] == 4 and web["useful"] == 8, "could not serve follow-ups")
            report.update(start=start, finish=snapshot(host, "end"), owners=campaign.verify_quiet(host),
                          follow_up={"hot": samples(again), "web": samples(web)})
    return {**report, "peers": args.peers, "schedule": args.schedule, "seed": seed, "smoke": args.smoke,
            "host": machine_id, "cpus": cpus, "client_cpus": client, "control": file_id(args.node / "latent"),
            "node": file_id(args.node / "latentd"), "engine": args.engine, "clean": True}


def run(args):
    require(not args.candidate_first or args.reference, "--candidate-first requires --reference")
    inputs = {"rpc": file_id(args.capsules / "optimization/optimization-capsule.wasm"),
              "http": file_id(args.capsules / "web-contract/component.wasm"),
              "clients": {name: file_id(args.driver / name) for name in ("optimization-client", "optimization-state")}}
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        candidate = copy(args)
        if args.installation:
            candidate.source, fixture = counter.new_source(Path(temp), args.installation)
            inputs.update(fixture)
        else:
            inputs["component"] = installed.read(candidate.source / "last-deployment.json")["componentDigest"]
        if args.reference is None:
            return {**compare(candidate), "inputs": inputs}
        reference = copy(candidate)
        reference.node, reference.engine = args.reference, "default"
        order = ["reference", "candidate"]
        if args.candidate_first:
            order.reverse()
        runs = {name: compare(reference if name == "reference" else candidate) for name in order}
        for key in ("host", "cpus", "client_cpus", "seed", "schedule", "peers", "smoke", "population", "soak"):
            require(runs["reference"][key] == runs["candidate"][key], f"mixed workload changed {key}")
        return {"schema": "lsf.performance.mixed.v1", "order": order, "inputs": inputs, **runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    fixture = parser.add_mutually_exclusive_group(required=True)
    fixture.add_argument("--source", type=Path, help="stopped disposable signed counter")
    fixture.add_argument("--installation", type=Path, help="runtime/current of an installed developer kit")
    parser.add_argument("--reference", type=Path, help="pair against this directory with latent and latentd")
    parser.add_argument("--candidate-first", action="store_true")
    for name in ("node", "capsules", "driver", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--dense", action="store_true", help="add 1,000 dormant services (eight in smoke)")
    parser.add_argument("--soak", action="store_true", help="four rounds on one service node (two in smoke)")
    parser.add_argument("--stream-driver", type=Path, help="fixed streaming_http libtest executable")
    parser.add_argument("--engine", choices=("default", "latency"), default="default")
    parser.add_argument("--peers", type=int, choices=(5, 24), required=True)
    parser.add_argument("--schedule", choices=CASES, required=True)
    args = parser.parse_args()
    require(all(p.is_absolute() for p in vars(args).values() if isinstance(p, Path)), "supply absolute paths")
    installed.write(args.output, run(args))


if __name__ == "__main__":
    main()
