"""Trace queueing, durable publication and retirement on the installed counter."""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from . import campaign, counter, product, profile
from .plan import file_id, ROOT
from .score import require
from .state import MIXED_RATE, Trial


def summarize(path):
    report = profile.parse(path, None, batch_id=0)
    require(report["stride"] == 1 and not report["truncated"], "incomplete store trace")
    events = report["events_us"]
    require(all(name in events for name in ("TxAdmission", "StoreQueue", "StoreJob",
                                             "StoreCommit", "TxCompletion")),
            "missing transaction or immediate commit stages")
    # Keep diagnostic sample loss. Never invent clock correlation, a result
    # count, or a zero-duration event for an unobserved request.
    return {name: value for name, value in report.items()
            if name not in ("outcomes", "transport_residual_us")}


def run(args):
    home = args.output.resolve().parent
    host, cpus, client = campaign.environment(home, True)
    driver = ROOT / "target/release/optimization-state"
    helper = ROOT / "tools/native-fixture/target/release/latent-native-vm-fixture"
    release = args.installation.resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=home) as dirname:
        folder = Path(dirname)
        package = counter.build(folder / "build", ROOT / "target/release/examples/capsule_contracts")
        (folder / "signed").mkdir(mode=0o700)
        source = counter.setup(folder / "signed", release, package, helper)
        result = {
            "schema": "lsf.transaction.diagnostic.v1", "host": host, "engine": args.engine,
            "server": file_id(args.node), "driver": file_id(driver), "control": file_id(args.control),
            "helper": file_id(helper), "component": file_id(package / "component.wasm"),
            "warmup_commands_per_trace": counter.STATE["warmup"], "trials": [],
        }
        trial = Trial(source, folder, args.node.resolve(strict=True), args.control.resolve(strict=True),
                      driver, cpus=cpus, client_cpus=client, engine=product.configuration(result))
        for mode in ("commands", "read-only", "mixed"):
            path = folder / (mode + ".tsv")
            rate = args.rate if mode == "commands" else MIXED_RATE
            sample = trial.sample(mode, args.offers, rate, diagnostic=path)
            result["trials"].append({"window": sample, "stages": summarize(path)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("installation", "node", "control", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--offers", type=int, default=256)
    parser.add_argument("--rate", type=int, default=MIXED_RATE, help="command-only offers per second")
    parser.add_argument("--engine", choices=("default", "latency"), default="default")
    args = parser.parse_args()
    require(64 <= args.offers <= 512 and args.offers % 4 == 0 and 10 <= args.rate <= 350,
            "use 64 to 512 offers in groups of four and a command rate of 10 to 350")
    require(not args.output.exists() and args.output.parent.is_dir(), "choose a fresh output file")
    campaign.checkpoint(args.output, run(args))


if __name__ == "__main__":
    main()
