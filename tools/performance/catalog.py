"""Run one release-built catalog scale pair, including a fresh-process reopen."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from tools.optimization_backend_revision.catalog import data, model
from .plan import file_id
from .windows import distribution


def write(path, value):
    with path.open("x", encoding="utf-8") as destination:
        json.dump(value, destination, sort_keys=True)


def duration(sample):
    return (int(sample["finished_nanos"]) - int(sample["started_nanos"])) / 1e6


def summarize(report):
    """The startup timer and individual operations have different boundaries."""
    totals = {"publication_ms": 0, "apply_ms": [], "resolve_ms": 0}
    lookups = {}
    for row in report["samples"]:
        if row["kind"] == "publication-chunk":
            totals["publication_ms"] += duration(row)
        if row["kind"] == "apply":
            totals["apply_ms"].append(duration(row))
        if row["kind"] == "resolve-chunk":
            totals["resolve_ms"] += duration(row)
            tier = lookups.setdefault(str(row["count"]), {})
            tier.setdefault(row["case"], []).extend(
                int(o["elapsed_nanos"]) for o in row["observations"])
    totals["lookup_us"] = {
        tier: {case: {"samples": len(times), **distribution(times)}
               for case, times in cases.items()}
        for tier, cases in lookups.items()
    }
    return totals


def child(args, selected, root, echo, identity, reopen):
    mode = selected["mode"]
    dest = args.output / mode
    dest.mkdir()
    plan = model.plan(args.profile, **selected)
    plan["aliases"] = True
    write(dest / "plan.json", plan)
    write(dest / "identity.json", identity)
    env = dict(os.environ, LSF_PHASE1_COMPARISON_PLAN=str(dest / "plan.json"),
               LSF_PHASE1_COMPARISON_IDENTITY=str(dest / "identity.json"),
               LSF_PHASE1_COMPARISON_OUTPUT=str(dest), LSF_PHASE1_COMPARISON_DATA_ROOT=str(root),
               LSF_ECHO_COMPONENT=str(echo))
    env.pop("LSF_CATALOG_REOPEN_RECEIPT", None)
    if reopen:
        env["LSF_CATALOG_REOPEN_RECEIPT"] = str(reopen)
    command = [args.binary, "--exact", model.COLLECTOR, "--ignored", "--nocapture", "--test-threads=1"]
    start = time.monotonic_ns()
    with (dest / "collector.log").open("xb") as log, subprocess.Popen(
            command, env=env, stdout=log, stderr=subprocess.STDOUT) as proc:
        try:
            ticks = Path(f"/proc/{proc.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
            code = proc.wait(timeout=model.run_seconds(args.profile, mode))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
        if code:
            raise RuntimeError(f"{mode} collector failed, inspect {dest / 'collector.log'}")
    process = {"process_id": str(proc.pid), "start_time_ticks": ticks,
               "elapsed_ns": time.monotonic_ns() - start}
    raw = dest / "catalog.json"
    size = raw.stat().st_size
    if not 0 < size <= model.MAX_DOCUMENT_BYTES:
        raise ValueError("invalid catalog measurement size")
    report = json.loads(raw.read_bytes())
    if report["plan"] != plan or report["identity"] != identity:
        raise ValueError("mismatched collector, plan or build")
    result = {"process": process, "startup": report["startup"], **summarize(report)}
    write(dest / "summary.json", result)
    print(mode, process["elapsed_ns"] / 1e9, result["apply_ms"], flush=True)
    return process, {"sha256": file_id(raw), "path": str(raw.relative_to(args.output)), "bytes": str(size)}


def collect(args):
    args.output = args.output.resolve()
    args.binary = args.binary.resolve(strict=True)
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    selections = [s for s in model.population(args.profile) if s["variant"] == args.variant
                  and s["shape"] == args.shape and s["repetition"] == 1 and s["mode"] != "allocation"]
    marker = data.marker(selections[0], args.revision)
    echo = args.output / "echo" / "echo-capsule.wasm"
    echo.parent.mkdir()
    shutil.copyfile(args.echo, echo)
    for name in ("capsule.json", "contracts.json"):
        shutil.copyfile(args.echo.with_name(name), echo.with_name(name))
    identity = {"schema": "lsf.performance.catalog.v1", "source": {"commit": args.revision},
                "binary": file_id(args.binary), "echo": file_id(echo)}
    root = Path(tempfile.mkdtemp(prefix="catalog-data-owned-", dir=args.output.parent))
    owner = data.create(root, marker)
    try:
        write(args.output / "space.json", data.reserve(root, args.profile == "full"))
        process, raw = child(args, selections[0], root, echo, identity, None)
        receipt = args.output / "reopen.json"
        write(receipt, data.post_exit(root, marker, process, raw))
        child(args, selections[1], root, echo, identity, receipt)
        write(args.output / "retained.json", data.close_tree(root))
        if args.runtime is not None:
            from .catalog_service import exercise
            write(args.output / "served.json", exercise(args, root, echo))
    finally:
        data.remove_owned(root, args.output.parent, owner)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path, help="release latentd libtest with the catalog collector")
    parser.add_argument("--revision", required=True, help="full source commit used for the binary")
    parser.add_argument("--echo", required=True, type=Path, help="beta.1 echo-capsule.wasm")
    parser.add_argument("--variant", choices=("control", "candidate"), required=True)
    parser.add_argument("--shape", choices=model.SHAPES, required=True)
    parser.add_argument("--profile", choices=("smoke", "full"), default="smoke")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--runtime", type=Path, help="directory with corresponding latentd and latent executables")
    parser.add_argument("--client", type=Path, help="same optimization-client on both arms")
    parser.add_argument("--enforce", action="store_true")
    args = parser.parse_args()
    if (args.runtime is None) != (args.client is None) or (args.enforce and not args.runtime):
        parser.error("service measurement requires both --runtime and --client")
    collect(args)


if __name__ == "__main__":
    main()
