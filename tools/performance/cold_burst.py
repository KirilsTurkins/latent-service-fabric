"""Race cold keys on one compiler while another tenant serves a fixed trace."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import subprocess
import time

from . import campaign, installed, machine, product
from .mixed import samples, snapshot
from .plan import file_id
from .run import TOKEN, rpc, server
from .score import require
from .tenants import identity

BURST = 8


def insertions(before, after):
    """Miss counts include waiters. Count completed cache admissions instead."""
    for cache in (before, after):
        require(cache["available"] and int(cache["maximumConcurrentPreparations"]) == 1
                and int(cache["maximumEntries"]) == 4 and int(cache["preparing"]) == 0
                and int(cache["invalidations"]) == 0, "unexpected cache state")
    added = sum(int(after[k]) - int(before[k]) for k in ("entries", "evictions"))
    require(0 <= added <= int(after["misses"]) - int(before["misses"]), "unaccounted cache entries")
    return added


def send(host, driver, distinct, serial):
    peers = [identity(i + 1 if distinct else 1)[1] for i in range(BURST)]
    message = dict(address=host.address.removeprefix("http://"), primary=TOKEN, alternate=peers[0],
                   burst=dict(tokens=peers, distinct=distinct, serial=serial))
    probe = subprocess.run([driver.with_name("optimization-transport")], input=json.dumps(message).encode(),
                           stdout=subprocess.PIPE, timeout=20, check=True)
    require(len(probe.stdout) <= 8192, "oversized burst response")
    data = json.loads(probe.stdout)
    rows = data["calls"]
    label = "serial" if serial else "burst"
    ids = {f"cold-{label}-{i}" for i in range(BURST)}
    require(len(rows) == BURST and {row["id"] for row in rows} == ids, "incomplete cold response")
    require(all(0 <= row["dispatch"] < row["end"] <= data["elapsed_ns"] for row in rows), "invalid timing")
    data["useful"] = sum(row["outcome"] == "success" for row in rows)
    return data


def competitors(host, driver, distinct):
    with ThreadPoolExecutor(max_workers=1) as pool:
        quiet = pool.submit(rpc, host, driver, "echo", 120, 240, warmup=0)
        time.sleep(0.35)
        require(not quiet.done(), "warm traffic stopped early")
        burst = send(host, driver, distinct, False)
        require(not quiet.done(), "cold burst exceeded quiet window")
        ordinary = samples(quiet.result(timeout=10))
    require(ordinary["useful"] and burst["useful"], "tenant starved")
    return dict(quiet=ordinary, burst=burst)


def exercise(host, driver, distinct):
    prepared = rpc(host, driver, "echo", 0, 2, warmup=0)
    require(prepared["useful"] == 2, "cannot warm quiet tenant")
    before = snapshot(host, "start")
    require(int(before["cache"]["entries"]) == 1, "unexpected prefetch")
    start = machine.sample(host.owner, host.group)
    row = competitors(host, driver, distinct)
    row["usage"] = machine.delta(start, machine.sample(host.owner, host.group))
    after = snapshot(host, "post")
    require(not int(after["usage"]["activeActivations"]), "burst still running")
    added = insertions(before["cache"], after["cache"])
    require(added > 0 and (distinct or added == 1), "unexpected cold compilation count")
    # Repeat the same number of useful calls without the burst. A rejection
    # in the first trace is still a rejection even if its key succeeds here.
    sequential = send(host, driver, distinct, True)
    follow = samples(rpc(host, driver, "echo", 100, 50, warmup=0))
    require(sequential["useful"] == BURST and follow["useful"] == 50, "failed recovery")
    campaign.verify_quiet(host)
    finish = snapshot(host, "end")
    return dict(row, distinct=distinct, prepared=before, post=after, final=finish,
                compiled=added, follow=follow, sequential=sequential,
                recovery_compiled=insertions(after["cache"], finish["cache"]))


def compare(args):
    _, cpus, client = campaign.environment(args.output.parent, True)
    trials = []
    for side in ("reference", "candidate", "candidate", "reference"):
        node = getattr(args, side)
        options = product.configuration(vars(args)) if side == "candidate" else None
        for distinct in (False, True):
            with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
                with server(node, args.capsules, Path(temp), binaries=node, cpus=cpus, enforce=True,
                            peers=BURST, options=options) as host, machine.affinity(client):
                    trials.append(dict(exercise(host, args.driver, distinct), side=side,
                                       node=file_id(node / "latentd"), startup_ns=host.ready_ns))
    return dict(trials=trials, engine=args.engine, driver=file_id(args.driver),
                transport=file_id(args.driver.with_name("optimization-transport")),
                component=file_id(args.capsules / "optimization/optimization-capsule.wasm"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "candidate", "capsules", "driver", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--engine", choices=("default", "latency"), default="default")
    args = parser.parse_args()
    require(all(p.is_absolute() for p in vars(args).values() if isinstance(p, Path)), "supply absolute paths")
    installed.write(args.output, compare(args))


if __name__ == "__main__":
    main()
