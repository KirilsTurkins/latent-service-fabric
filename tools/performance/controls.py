"""Fast checks against the native responder and a deterministic clock."""
from __future__ import annotations

from pathlib import Path
import tempfile
import random
import time

from . import machine
from .campaign import verify_quiet
from .plan import CONTROL, LOAD
from .run import rpc, server
from .windows import NS, Offer, window


def clock(count=1000, rate=1000, delay_us=100, bad=None):
    if delay_us < 0:
        raise ValueError("negative service time")
    def rows():
        for i in range(count):
            start = i * (NS // rate)
            yield Offer(i, start, start, start + delay_us * 1000, start + NS,
                        "invalid-response" if i == bad else "success")
    return window(rows(), count, rate, 5000)


def controls(args):
    """Diagnostic sweep only. These rows cannot be passed to the scoring command."""
    result = []
    cpus, client = machine.split(machine.environment(args.output.parent))
    capsules = args.reference / "target/capsules"
    for native in (True, False):
        with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="perf-") as directory:
            with server(args.reference, capsules, Path(directory), native=native, cpus=cpus, churn=True,
                        enforce=args.enforce) as host, machine.affinity(client):
                for case, control in CONTROL.items():
                    if case.startswith("rate-"):
                        continue
                    size = min(250, control["measured_attempts"])
                    sample = rpc(host, args.driver, case, 0, size, warmup=control["warmup_attempts"])
                    result.append({"arm": host.arm, "start_ns": host.ready_ns, **sample})
                for case in ("echo", "transform"):
                    order = random.Random(LOAD["seed"]).sample([2, 4, LOAD["burst_size"], 16], 4)
                    for burst in [1, *order]:
                        rate = args.hints[case]
                        if native:
                            rate = int(rate * 1.5)
                        sample = rpc(host, args.driver, case, rate, 2000, warmup=100, burst=burst)
                        result.append({"arm": host.arm, **sample})
                verify_quiet(host)
    from .tenants import compare
    result.extend(compare(args, 2))
    return result


def smoke(source, target, profile):
    """Exercise the actual driver against the binaries just built in this job."""
    started = time.monotonic()
    summary = []
    with tempfile.TemporaryDirectory(prefix="performance-smoke-", dir=target) as scratch:
        with server(source, target / "capsules", Path(scratch), profile=profile, target=target) as host:
            for name in ("echo", "transform"):
                sample = rpc(host, target / profile / "optimization-client", name, 250, 64, warmup=4)
                if sample["outcomes"] != {"success": 64}:
                    raise RuntimeError(f"smoke outcome mismatch for {name}: {sample['outcomes']}")
                summary.append(f"{name} {sample['useful']}/{sample['offers']}")
            verify_quiet(host)
    return (f"Scheduled smoke on {profile} binaries with {', '.join(summary)}. "
            f"Clean shutdown in {time.monotonic() - started:.2f} s including setup and load. "
            "Reproduce with `python3 tools/run_optimization_benchmarks.py --profile smoke`. "
            "Timing comparisons require the separate full run.")
