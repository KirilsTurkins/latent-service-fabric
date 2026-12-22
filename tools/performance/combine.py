"""Join the paired installed-host records and the three standalone campaigns."""
from __future__ import annotations

import json
from pathlib import Path
import re

from . import portable, report, state_campaign
from .plan import assignment, fingerprint, GUESTS, HOSTS, LOAD, PLAN, REFERENCE, signature
from .score import require
from tools.experience.performance import BASE_SOURCE, WHEEL_HASH


def read(path):
    require(path.is_file() and 0 < path.stat().st_size <= 16 * 1024**2, "invalid campaign document")
    return json.loads(path.read_bytes())


def installed(data, candidate, pairs):
    host = {"linux": "linux", "wsl2": "windows-wsl2"}[data["backend"]]
    case, run = data["language"], data["comparison"]
    require(data["completed"] and candidate == data["source"] and case in GUESTS
            and run["referenceSource"] == BASE_SOURCE and run["referenceWheel"] == WHEEL_HASH
            and re.fullmatch(r"[a-f0-9]{64}", run["candidateWheel"]) and run["candidateWheel"] != WHEEL_HASH
            and data["host"]["system"].lower() == ("windows" if host == "windows-wsl2" else "linux")
            and len(run["trials"]) == pairs * 2 and pairs >= LOAD["minimum_pairs"], "wrong developer selection")
    require(re.fullmatch("sha256:[a-f0-9]{64}", run["driver"]), "wrong conductor")
    rows = {}
    for i, trial in enumerate(run["trials"]):
        pair, position = divmod(i, 2)
        side = assignment(pair)[position]
        require(trial["pair"] == pair and trial["side"] == side and trial["initial"]["temporarySnapshots"]
                and not trial["initial"]["status"] and not trial["initial"]["downloadBytes"], "wrong project reset")
        for stage in ("unchanged", "edit", "invoke"):
            timed = trial[stage]
            execution, usage = timed["stages"], timed["usage"]
            changed = stage == "edit"
            require(execution["stage"] == stage and not execution["status"] and not execution["downloadBytes"]
                    and timed["componentChanged"] is changed and bool(execution["temporarySnapshots"]) == changed
                    and ("build" in execution["stagesMillis"]) == changed and "invoke" in execution["stagesMillis"]
                    and usage["entries"] == 1 + len(execution["decisions"]) and usage["guest"]["samples"] >= 2
                    and usage["guest"]["resident"] > 0 and usage["peakBytes"] >= usage["guest"]["resident"]
                    and usage["cpuNs"] > 0 and abs(timed["elapsedNs"] / 1e6 - execution["elapsedMillis"]) < 10,
                    "invalid installed command")
            if stage == "invoke":
                continue
            reference = side == "reference"
            version = (BASE_SOURCE, WHEEL_HASH) if reference else (candidate, run["candidateWheel"])
            rows.setdefault((stage, pair), {})[side] = {
                "profile": "release", "commit": REFERENCE if reference else candidate, "plan": signature(),
                "machine": fingerprint([data["host"], run["runner"]]), "product": fingerprint(version),
                "workload": fingerprint([case, stage, PLAN["developer"]]), "limits": fingerprint(PLAN["developer"]),
                "driver": run["driver"], "valid": True, "value": timed["elapsedNs"] / 1e6, "resolution": .001,
                "cpu_ns_per_result": usage["cpuNs"], "peak_charged_bytes": usage["peakBytes"],
                "initial_ms": trial["initial"].get("elapsedMillis")}
    return [{"case": case, "host": host, "metric": stage + "_ms", "unit": "ms", "pair": index,
             "order": list(assignment(index)), **sides} for (stage, index), sides in rows.items()]


def combine(artifacts: Path, campaigns=()):
    inputs = sorted(artifacts.rglob("application.json"))
    require(len(inputs) == len(GUESTS) * len(HOSTS), "one application report per host and guest required")
    app = read(inputs[0])
    candidate = app["source"]
    count = len(app["comparison"]["trials"]) // 2
    rows = []
    for path in inputs:
        data = read(path)
        require(data["comparison"]["driver"] == app["comparison"]["driver"]
                and data["developerRun"] == app["developerRun"] and data["nativeRun"] == app["nativeRun"]
                and data["comparison"]["candidateWheel"] == app["comparison"]["candidateWheel"],
                "mixed conductor or candidate run")
        rows.extend(installed(data, candidate, count))
    for mode, path in zip(("full", "state", "portable") if campaigns else (), campaigns, strict=True):
        data = read(path)
        require(data["mode"] == mode and data["candidate"]["commit"] == candidate, "mixed source builds")
        reader = {"full": report, "state": state_campaign, "portable": portable}[mode]
        rows.extend(reader.observations(data))
    return {"schema": "lsf.performance.pairs.v1", "candidate": candidate, "pairs": count, "rows": rows}
