"""Correlate the existing node timers with a bounded external sample."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import tempfile

from . import machine
from .campaign import verify_quiet
from .run import rpc, rpc_offers, server
from .windows import distribution, quantile

MICROS = {"BackendSetup", "Guest", "HostImports", "PostReturn", "Reclamation",
          "Classification", "BackendTotal"}
COUNTS = {"InputBytes", "ReplyBytes", "HostCalls", "PrepareHit",
          "CompileLeader", "CompileFollower", "ResolveRetry", "HttpReuse", "HttpDnsHit",
          "StoreBatchBytes"}


def parse(path, inventory, *, batch_id=2):
    # Installed commands carry server-generated activation identities. Their
    # spans are local to the node and cannot be joined to a client clock.
    local = inventory is None and batch_id == 0
    if inventory is None and not local:
        raise ValueError("missing client inventory")
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("unbounded stage record")
    by_activation = defaultdict(lambda: defaultdict(list))
    counts, spans = defaultdict(list), defaultdict(list)
    with path.open(encoding="ascii") as stream:
        version, step, busy, overflow, unknown = stream.readline().split()
        if version != "lsf.stages.v1":
            raise ValueError("unexpected profiler format")
        for i, line in enumerate(stream):
            if i >= 131_072:
                raise ValueError("too many stage records")
            key, batch, attempt, stage, offset, number = line.split()
            batch, attempt, value = int(batch), int(attempt), int(number)
            new_stage = stage not in spans and stage not in counts
            if (not stage.isalpha() or len(stage) > 40
                    or (new_stage and len(spans) + len(counts) >= 91)
                    or not 0 <= int(key) < 2**64 or not 0 <= value < 2**64 or not 0 <= int(offset) < 2**64):
                raise ValueError("invalid stage record")
            if batch != batch_id:
                continue
            if not local and (batch, attempt) not in inventory:
                raise ValueError("unknown attempt")
            if stage == "AsyncChild":
                # Numeric edge only. The child may be unsampled or overlap its
                # siblings. Do not mix identifiers into times or total work.
                counts[stage].append(1)
            elif stage in COUNTS:
                counts[stage].append(value)
            else:
                ns = value * 1000 if stage in MICROS else value
                spans[stage].append(ns)
                activation = int(key) if local else (batch, attempt)
                by_activation[activation][stage].append(ns)
    # Client and server origins are unrelated. Compare durations only. Residual
    # includes both directions, tonic decoding, wakeups and client processing.
    residual, tails, outcomes = [], defaultdict(list), Counter()
    for activation, stages in by_activation.items():
        if not local:
            event = inventory[activation]
            outcomes[event.outcome] += 1
            if len(stages["WireOwner"]) != 1 or event.dispatch is None:
                continue
            wire = stages["WireOwner"][0]
            if event.outcome == "success":
                residual.append(event.finished - event.dispatch - wire)
        for stage, ns in stages.items():
            if ns:
                tails[stage].append(sum(ns))
    return {"stride": int(step), "contention": int(busy), "truncated": int(overflow),
            "unattributed": int(unknown), "sampled_activations": len(by_activation),
            "outcomes": dict(outcomes), "transport_residual_us": distribution(residual),
            "events_us": {k: {"count": len(v), **distribution(v)} for k, v in spans.items()},
            "per_request_us": {k: distribution(v) for k, v in tails.items()},
            "counts": {k: {"events": len(v), "sum": sum(v), "p50": quantile(v, .5)} for k, v in counts.items()}}


def profile(args):
    import json
    reports = []
    cpus, client = machine.split(machine.environment(args.output.parent))
    # Same executable, same host, same requests, alternating observation cost.
    for case in ("echo", "transform"):
        for stride in (0, 64, 1, 1, 64, 0):
            with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="profile-") as directory:
                root = Path(directory)
                destination = root / "stages.tsv"
                env = {"LSF_STAGE_STRIDE": str(stride), "LSF_STAGE_OUTPUT": str(destination)} if stride else {}
                with server(args.candidate, args.reference / "target/capsules", root, cpus=cpus, env=env,
                            enforce=args.enforce) as host, machine.affinity(client):
                    rpc(host, args.driver, case, 0, 4, warmup=1)
                    sample = rpc(host, args.driver, case, 1250, 1000, warmup=100, keep=root / "observed")
                    verify_quiet(host)
                if sample["useful"] != 1000:
                    raise ValueError("diagnostic run failed")
                report = {"sample": sample, "stride": stride}
                if stride:
                    inventory = {}
                    plan = json.loads((root / "observed/plan.json").read_bytes())
                    for event in rpc_offers(root / "observed/client/attempts.jsonl", plan):
                        inventory[2, event.index] = event
                    report["stages"] = parse(destination, inventory)
                reports.append(report)
    return reports
