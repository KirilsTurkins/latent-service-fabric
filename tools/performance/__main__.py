"""python3 -m tools.performance --help"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .plan import LOAD, ROOT, WARM, manifest
from .score import evaluate, require


def read(path):
    require(path.is_file() and path.stat().st_size <= 16 * 1024**2, "input exceeds 16 MiB")
    return json.loads(path.read_bytes())


def execute(args):
    from . import build, campaign, controls, report
    if args.mode == "prepare":
        inputs = build.prepare(args)
        print(json.dumps({arm: inputs[arm]["commit"] for arm in ("driver", "reference", "candidate")}))
        return 0
    if args.mode == "smoke":
        print(controls.smoke(ROOT, args.target, args.profile))
        return 0
    require(not args.output.exists() and args.output.parent.is_dir(), "choose a fresh output file")
    args.hints = LOAD["search_start"]
    args.cases = args.cases or WARM
    require(1 <= args.pairs <= 100 and len(args.cases) == len(set(args.cases)), "invalid repetitions or cases")
    if args.mode == "full":
        require(args.calibration and args.pairs >= LOAD["minimum_pairs"], "need calibration and at least five pairs")
    inputs = build.prepare(args)
    if args.mode in ("state", "portable"):
        from . import portable, state_campaign
        source = state_campaign if args.mode == "state" else portable
        source.trials(args, inputs)
    elif args.mode == "profile":
        from .profile import profile
        inputs["diagnostic"] = profile(args)
        from .linux_profile import diagnostic
        inputs["profiles"] = [diagnostic(args, name, case) for name in ("perf", "heaptrack")
                              if getattr(args, name) for case in ("echo", "transform")]
    elif args.mode == "controls":
        inputs["controls"] = controls.controls(args)
        inputs["clock"] = controls.clock()
    else:
        if args.mode in ("repeat", "full"):
            control = read(args.calibration)
            args.anchor = report.calibration(control)
            require(all(control[key] == inputs[key] for key in ("driver", "reference", "plan")),
                    "changed reference or client")
            require(control["host"] == campaign.machine.environment(args.output.parent), "host changed")
            inputs["calibration"] = control
        campaign.trials(args, inputs, lambda text: print(text, flush=True))
    inputs["complete"] = True
    campaign.checkpoint(args.output, inputs)
    if args.mode == "calibrate":
        print(json.dumps(report.calibration(inputs)))
    if args.mode in ("full", "state", "portable"):
        if args.mode == "full":
            source, metrics = report, ("warm_p99_us", "useful_per_second")
        else:
            metrics = source.METRICS
        data = {"schema": "lsf.performance.pairs.v1", "candidate": inputs["candidate"]["commit"],
                "pairs": args.pairs, "rows": source.observations(inputs)}
        if args.mode == "full" and len(args.cases) < len(WARM):
            require(len(data["rows"]) == 2 * len(args.cases) * args.pairs, "missing warm observation")
            print(json.dumps({"decision": "partial", "cases": args.cases, "pairs": args.pairs,
                              "reason": "all three cases are required to score warm performance"}))
            return 0
        summary = evaluate(data, family=metrics)
        print(json.dumps(summary, indent=2))
        return int(summary["decision"] != "partial")
    return 0


def display(markdown, data, result):
    if markdown and "metrics" in result:
        from .table import render
        print(render(data, result))
    else:
        print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description="Standalone performance comparisons")
    parser.add_argument("mode", choices=("plan", "prepare", "smoke", "calibrate", "repeat", "controls", "profile", "full", "state", "portable", "combine", "score"))
    parser.add_argument("--reference", type=Path, help="clean beta.1 checkout")
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--profile", default="release", choices=("debug", "release"), help="smoke only")
    for language in ("rust", "java"):
        parser.add_argument("--" + language, type=Path, help="stopped signed test workspace for " + language)
    parser.add_argument("--installation", type=Path, help="verified beta.1 developer installation runtime/current")
    parser.add_argument("--runtime-package", type=Path, help="already verified, extracted native release candidate")
    parser.add_argument("--engine", choices=("default", "latency"), default="default",
                        help="candidate engine profile, applied consistently across the three comparisons")
    parser.add_argument("--target", type=Path, default=ROOT / "target", help="existing smoke target root")
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--cases", choices=WARM, nargs="+")
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--reuse", action="store_true", help="recheck local source and binary receipts")
    parser.add_argument("--enforce", action="store_true", help="also bound the diagnostic controls")
    parser.add_argument("--perf", type=Path, help="optional installed Linux perf executable for profile")
    parser.add_argument("--heaptrack", type=Path, help="optional installed libheaptrack_preload.so for profile")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--applications", type=Path, help="directory with the twelve installed application reports")
    parser.add_argument("--campaigns", type=Path, nargs=3, metavar=("WARM", "STATE", "COLD"))
    parser.add_argument("--markdown", action="store_true", help="format the score or combine result as a table")
    args = parser.parse_args()
    if args.markdown and args.mode not in ("combine", "score"):
        parser.error("--markdown requires combine or score")
    if args.mode == "plan":
        print(json.dumps(manifest(), indent=2))
        return 0
    if args.mode == "combine":
        from .combine import combine
        from .campaign import checkpoint
        if not (args.output and not args.output.exists() and args.applications):
            parser.error("combine needs --applications and a fresh --output")
        combined = combine(args.applications, args.campaigns or ())
        result = evaluate(combined, family=None if args.campaigns else ("unchanged_ms", "edit_ms"))
        display(args.markdown, combined, result)
        if "reason" not in result:
            checkpoint(args.output, combined)
        return int(result["decision"] != ("pass" if args.campaigns else "partial"))
    if args.mode == "score":
        if not args.input:
            parser.error("score requires --input")
        data = read(args.input)
        result = evaluate(data)
        display(args.markdown, data, result)
        return int(result["decision"] != "pass")
    if args.mode == "prepare":
        if not args.reference or args.output:
            parser.error("prepare needs a --reference and does not write measurements")
    elif args.mode != "smoke" and (not args.output or not args.reference):
        parser.error("choose --reference and --output outside the repository")
    if (args.runtime_package or args.engine != "default") and args.mode not in ("prepare", "full", "portable", "state"):
        parser.error("packaged runtime and engine selection require prepare, full, portable or state mode")
    if args.runtime_package:
        args.runtime_package = args.runtime_package.resolve(strict=True)
    if args.mode == "portable" and (not args.rust or not args.java or args.pairs < LOAD["minimum_pairs"]):
        parser.error("portable needs stopped --rust and --java test workspaces and at least five pairs")
    if args.mode == "state" and (not args.installation or args.pairs < LOAD["minimum_pairs"]):
        parser.error("state needs a verified beta.1 --installation and at least five pairs")
    if args.mode in ("repeat", "full") and not args.calibration:
        parser.error("choose --calibration")
    if args.mode in ("calibrate", "repeat", "controls"):
        args.candidate = args.reference
    if args.output:
        args.output = args.output.resolve()
    return execute(args)


if __name__ == "__main__":
    raise SystemExit(main())
