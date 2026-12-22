"""Assemble three independently run warm campaigns with the same frozen inputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import campaign, report
from .combine import read
from .plan import LOAD, WARM, assignment, fingerprint
from .score import calculate, require


def check_case(data, case, pairs):
    """Require one whole balanced campaign, including both arms of each failed search."""
    require(not data.get("campaigns") and data["complete"] is True and data["mode"] == "full",
            "expected one complete case")
    require([(r["case"], r["pair"], r["side"]) for r in data["trials"]] ==
            [(case, index, side) for index in range(pairs) for side in assignment(index)],
            "missing, extra or out-of-order arm")
    failed = data.get("invalid_pairs", [])
    require(len(failed) <= LOAD["max_invalid_pairs"], "campaign exhausted its fault allowance")
    previous = 0
    for attempt in failed:
        arms = attempt["arms"]
        index = arms[0]["pair"]
        require(previous <= index < pairs and
                [(row["case"], row["pair"], row["side"]) for row in arms] ==
                [(case, index, side) for side in assignment(index)], "incomplete measurement fault")
        reasons = campaign.faults(arms)
        require(reasons and sorted(reasons) == attempt["reasons"], "unexplained exclusion")
        previous = index


def join(inputs):
    require(set(inputs) == set(WARM), "all warm cases required")
    base = inputs[WARM[0]]
    pairs = len(base["trials"]) // 2
    require(LOAD["minimum_pairs"] <= pairs <= 100, "invalid pair count")
    combined = {**base, "campaigns": {}, "trials": [], "invalid_pairs": []}
    for case in WARM:
        data = inputs[case]
        check_case(data, case, pairs)
        for key in ("schema", "plan", "reference", "candidate", "driver", "host", "calibration"):
            require(data[key] == base[key], f"changed {key} between campaigns")
        failures = data.get("invalid_pairs", [])
        combined["campaigns"][case] = {"identity": fingerprint(data), "pairs": pairs, "faults": len(failures)}
        combined["trials"].extend(data["trials"])
        combined["invalid_pairs"].extend(failures)
    observations = {"schema": "lsf.performance.pairs.v1", "candidate": base["candidate"]["commit"],
                    "pairs": pairs, "rows": report.observations(combined)}
    return combined, calculate(observations, family=("warm_p99_us", "useful_per_second"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for case in WARM:
        parser.add_argument("--" + case, type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists() and not args.output.is_symlink(), "new output required")
    combined, result = join({case: read(getattr(args, case)) for case in WARM})
    campaign.checkpoint(args.output, combined)
    print(json.dumps(result, indent=2))
    return int(result["decision"] != "partial")


if __name__ == "__main__":
    raise SystemExit(main())
