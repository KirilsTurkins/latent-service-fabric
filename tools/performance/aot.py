"""Verify isolated compile, authenticated restart, missing-blob recovery and reuse."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import tempfile
import time

from . import campaign, installed, portable
from .plan import file_id
from .score import require


def observations(fixture):
    records = fixture.path / "data/audit/records"
    seen = []
    for path in records.glob("r-*"):
        record = installed.read(path)
        if record["actor"]["subject"] != "native-aot-cache":
            continue
        entry = record["data"]["value"]
        if entry["identities"]["component"] != fixture.deployed["componentDigest"]:
            continue
        require(entry["cacheKind"] == "native" and entry["actor"]["kind"] == "host"
                and entry["outcome"] == ("failed" if entry["kind"] == "cache-corruption" else "succeeded"),
                "unexpected native cache event")
        seen.append((int(record["sequence"]), entry["kind"]))
    return sorted(seen)


def stored(folder):
    objects = list((folder / "blobs/objects").glob("b-*/data"))
    receipts = list((folder / "receipts").rglob("*.json"))
    require(len(objects) == len(receipts) == 1, "expected one native image and receipt")
    return installed.private(objects[0]), installed.private(receipts[0])


def exercise(folder, args, cpus, client_cpus):
    key = folder / "test.key"
    with open(key, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(os.urandom(32))
    settings = {"compilerExecutable": str(args.compiler), "compilerDigest": file_id(args.compiler),
                "keyFile": str(key), "blobRoot": str(folder / "blobs"), "receiptRoot": str(folder / "receipts")}
    fixture = installed.clone(args.source, folder, options=lambda config: config.update(isolatedAot=settings))
    plan = portable.greeting(args.language)
    entries = observations(fixture)
    result = []
    for i, stage in enumerate(("compile", "restart", "missing", "recovered")):
        if i:
            # The stopped fixture's restart fence is independent of request latency.
            time.sleep(6)
        if stage == "missing":
            # Simulate collection of one whole object only on our private copy.
            blob, _ = stored(folder)
            blob.parent.rename(folder / "withheld")
        with installed.serve(args.node, args.control, fixture, enforce=True,
                             cpus=cpus, client_cpus=client_cpus) as server:
            row = portable.pair(server, args.client, plan, args.language, 2 * i)
        after = observations(fixture)
        events = [event for _, event in after[len(entries):]]
        expected = {"compile": [["cache-miss"]], "restart": [["cache-hit"]],
                    "missing": [["cache-miss"], ["cache-corruption"]], "recovered": [["cache-hit"]]}
        require(entries == after[:len(entries)] and events in expected[stage],
                f"missing or incorrect native observations for {stage} ({events})")
        entries = after
        blob, receipt = stored(folder)
        identity = file_id(blob)
        if stage in ("restart", "recovered"):
            require(identity == result[-1]["image"], "restart replaced the cached image")
        result.append(dict(row, stage=stage, events=events, image=identity, imageBytes=blob.stat().st_size,
                           receiptBytes=receipt.stat().st_size))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "node", "compiler", "client", "control", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--language", choices=portable.GUESTS, required=True)
    args = parser.parse_args()
    require(all(p.is_absolute() for p in vars(args).values() if isinstance(p, Path)), "supply absolute paths")
    _, cpus, client_cpus = campaign.environment(args.output.parent, True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        data = exercise(Path(temp), args, cpus, client_cpus)
    installed.write(args.output, {"node": file_id(args.node), "compiler": file_id(args.compiler), "trials": data})
    for trial in data:
        print(trial["stage"], trial["events"][0], trial["first"]["latency_ns"], trial["prepared"]["latency_ns"])


if __name__ == "__main__":
    main()
