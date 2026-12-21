"""Compare equivalent inline, sibling and isolated local calls from an installed signed caller."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import installed, installed_calls, local_install
from .plan import RPC
from .portable import empty


def plan(mode):
    return {**RPC["echo"], "tenant": "examples", "services": [local_install.CALLER],
            "contract": "examples:greeting/api@1.0.0", "function": "run", "payload": [mode],
            "budget_millis": 5000, "cpu_fuel": 1000000000, "memory_bytes": 67108864,
            "log_bytes": 0, "response_timeout_millis": 5000}


def measure(server, driver, chain, count):
    if not 1 <= count <= 128 or not empty(server.inventory):
        raise ValueError("cold local service fixture required")
    steps = [("cold-direct", 0), ("cold-target", 2 if chain else 1), ("direct", 0),
             ("one-hop", 1), ("direct-large", 10), ("one-hop-large", 11)]
    if chain:
        steps.extend([("two-hops", 2), ("two-hops-large", 12)])
    steps.extend([("siblings", 3), ("declared", 4), ("trap", 5), ("slow", 6),
                  ("wrong-target", 7), ("after-faults", 1)])
    for name, mode in steps:
        attempts = 1 if name.startswith("cold-") else min(count, 4) if mode in (5, 6, 7) else count
        entry = installed_calls.batch(server, driver, name, plan(mode), attempts)
        expected = 0 if mode in (0, 10, 7) else 2 if mode in (2, 12, 3) else 1
        if entry["child_calls"] != [expected]:
            raise ValueError(f"{name} did not consume the expected child budget")
        entry["edge_payload_bytes"] = (0 if mode in (0, 10, 4, 5, 7) else
            (49152 if mode >= 10 else 16) * (2 if mode in (2, 12, 3) else 1))
        yield entry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("kit", "work", "installation", "driver", "node", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--chain", action="store_true")
    parser.add_argument("--count", type=int, default=64)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    fixture = local_install.configure(args.output, args.work, args.kit, args.installation, args.chain)
    with installed.serve(args.node, args.installation / "bin/latent", fixture,
                         enforce=True, cpus=(0, 2, 4, 6), client_cpus=(8, 10, 12, 14)) as server:
        local_install.deploy(server, args.work, args.chain)
        with (args.output / "summary.jsonl").open("x") as stream:
            for entry in measure(server, args.driver, args.chain, args.count):
                print(json.dumps(entry), file=stream, flush=True)


if __name__ == "__main__":
    main()
