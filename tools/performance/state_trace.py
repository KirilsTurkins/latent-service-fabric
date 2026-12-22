"""Trace queueing, durable publication and retirement on the installed counter."""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from . import campaign, counter, product, profile
from .plan import file_id, ROOT
from .score import require
from .state import MIXED_RATE, Trial


def windows(offers, rate):
    require(64 <= offers <= counter.STATE["mix_window"] and offers % 4 == 0 and 10 <= rate <= 350,
            "use 64 to 2048 offers in groups of four and a command rate of 10 to 350")
    # Stay inside the retained-history budget of the scored command window.
    commands = min(offers, counter.STATE["command_window"])
    # Local activation keys are randomized per process. Unlike every nth
    # scheduled offer, this does not align with the four-request write cycle.
    return [(mode, count, speed, (count + 511) // 512) for mode, count, speed in (
        ("commands", commands, rate), ("read-only", offers, MIXED_RATE), ("mixed", offers, MIXED_RATE))]


def summarize(path, stride=1):
    report = profile.parse(path, None, batch_id=0)
    require(report["stride"] == stride and not report["truncated"], "incomplete store trace")
    events = report["events_us"]
    require(all(name in events for name in ("TxAdmission", "StoreQueue", "StoreJob",
                                             "StoreCommit", "TxCompletion")),
            "missing transaction or immediate commit stages")
    # Keep diagnostic sample loss. Never invent clock correlation, a result
    # count, or a zero-duration event for an unobserved request.
    return {name: value for name, value in report.items()
            if name not in ("outcomes", "transport_residual_us")}


def run(args):
    plan = windows(args.offers, args.rate)
    home = args.output.resolve().parent
    host, cpus, client = campaign.environment(home, True)
    driver = ROOT / "target/release/optimization-state"
    with tempfile.TemporaryDirectory(dir=home) as dirname:
        folder = Path(dirname)
        source, fixture = counter.new_source(folder, args.installation)
        result = {
            "schema": "lsf.transaction.diagnostic.v1", "host": host, "engine": args.engine,
            "server": file_id(args.node), "driver": file_id(driver), "control": file_id(args.control),
            **fixture,
            "warmup_commands_per_trace": counter.STATE["warmup"], "trials": [],
        }
        trial = Trial(source, folder, args.node.resolve(strict=True), args.control.resolve(strict=True),
                      driver, cpus=cpus, client_cpus=client, engine=product.configuration(result))
        for mode, count, rate, stride in plan:
            path = folder / (mode + ".tsv")
            sample = trial.sample(mode, count, rate, diagnostic=path, diagnostic_stride=stride)
            result["trials"].append({"window": sample, "stages": summarize(path, stride)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("installation", "node", "control", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--offers", type=int, default=256,
                        help="up to 2048 offers per window, capped at 1024 for writes alone")
    parser.add_argument("--rate", type=int, default=MIXED_RATE, help="command-only offers per second")
    parser.add_argument("--engine", choices=("default", "latency"), default="default")
    args = parser.parse_args()
    require(not args.output.exists() and args.output.parent.is_dir(), "choose a fresh output file")
    campaign.checkpoint(args.output, run(args))


if __name__ == "__main__":
    main()
