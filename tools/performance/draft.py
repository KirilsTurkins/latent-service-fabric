"""Time an installed Order Draft with two editors, HTTPS and JetStream."""
from __future__ import annotations

import argparse
import base64
from pathlib import Path
import tempfile
import time

from tools.dev_workflow.common import require
from tools.dev_workflow.node_transaction_command import summarize
from . import draft_backlog
from .draft_client import Client, scenario
from .draft_deploy import deploy
from .draft_peers import observed, recipients
from .draft_race import KEYS, UNITS, race, rejected
from .draft_workspace import prepare, revision


def fresh(client, winner, command):
    minimum = command["commit"]["committedVersion"]["data"]
    view, output = client.read(minimum)
    row, = output
    value = row["ok"]
    require(view["namespace"] == command["key"]["namespace"]
            and view["stateSchema"] == command["source"]["stateSchema"]
            and bytes(value["namespace-view"]) == base64.b64decode(view["version"]["data"], validate=True)
            and value["draft-id"] == "alice" and value["units"] == UNITS[winner]
            and str(value["revision"]) == "1", "draft query missed the winning edit")
    version = bytes(value["key-version"]["some"])
    require(version, "draft key has no version")
    return version


def recover(client, winner, originals, version, timings):
    started = time.monotonic_ns()
    reopened = [client.lookup(k) for k in KEYS]
    timings["recoveredLookupNs"] = time.monotonic_ns() - started
    for current, original in zip(reopened, originals, strict=True):
        require(summarize(current) == summarize(original)
                and all(current[k] == original[k] for k in ("commit", "source", "key", "fingerprintSha256")),
                "reopen changed original decision")
    started = time.monotonic_ns()
    replay = client.edit(KEYS[winner], units=UNITS[winner])
    timings["replayNs"] = time.monotonic_ns() - started
    require(replay["category"] == "success" and replay["data"]["replayed"]
            and summarize(replay["data"]["command"]) == summarize(originals[winner]), "second edit on replay")
    started = time.monotonic_ns()
    conflict = client.edit(KEYS[winner], units=11)
    timings["conflictingReuseNs"] = time.monotonic_ns() - started
    require(conflict["category"] == "platform-failure" and conflict["error"]["code"] == "state-conflict",
            "ambiguous key reuse")
    require(version == fresh(client, winner, originals[winner]), "unexpected draft version after replay")


def journey(draft, admission, broker, sink, qualification, disconnected, backlog, *, foreground=False):
    measurements = draft.measurements
    scenario(draft, "0")
    scenario(draft, "edit", withheld=True)
    rejected(scenario(draft, "reject", permit=True)["transactionCommand"])
    client = Client(draft, admission)
    start = time.monotonic_ns()
    winner, originals = race(client, measurements)
    original = originals[winner]
    committed = original["commit"]
    before = time.monotonic_ns()
    version = fresh(client, winner, original)
    measurements["queryNs"] = time.monotonic_ns() - before
    drain = time.monotonic_ns()
    effects, samples = client.drain(original)
    measurements["drainNs"] = time.monotonic_ns() - drain
    measurements["editThroughObservationNs"] = time.monotonic_ns() - start
    measurements["deliveries"] = draft_backlog.delivery([original], effects)
    measurements["polls"] = len(samples)
    measurements["recipients"] = observed(broker, sink, qualification, committed["effectIds"], disconnected)
    restart = time.monotonic_ns()
    draft.call("down")
    draft.call("up")
    measurements["restartNs"] = time.monotonic_ns() - restart
    client = Client(draft, admission)
    recover(client, winner, originals, version, measurements)
    after, _ = client.drain(original)
    # Retention age is recomputed at observation. The recorded decision,
    # authority, attempt, payload owner and provider receipt must all agree.
    for previous, current in zip(effects, after, strict=True):
        changed = {k for k in set(previous) | set(current) if previous.get(k) != current.get(k)}
        require(previous.keys() == current.keys() and changed <= {"retention"}, "effect changed across restart")
    observed(broker, sink, qualification, committed["effectIds"], disconnected)
    if backlog:
        measurements["backlog"] = draft_backlog.run(
            draft, admission, broker, sink, qualification, committed, version, foreground=foreground)
    measurements.update(commits=1, staleEdits=1, rejected=1, replays=1, acknowledged=len(effects))


def measure(store, archive, language, disconnected, *, backlog=False, foreground=False):
    start = time.monotonic_ns()
    timings = {"language": language}
    with tempfile.TemporaryDirectory() as work:
        with revision(store, Path(work), language, timings) as draft:
            inputs = prepare(draft, archive)
            staged, _, admission = deploy(draft, *inputs)
            qualification = staged["providers"]["events"]["deferred"][0]["qualification"]
            with recipients(draft.outside, inputs[2], disconnect=disconnected, delayed_post=foreground) as (broker, sink):
                journey(draft, admission, broker, sink, qualification, disconnected, backlog, foreground=foreground)
            retired = time.monotonic_ns()
    timings["retirementNs"] = time.monotonic_ns() - retired
    timings["totalNs"] = time.monotonic_ns() - start
    return timings


def main():
    from .installed import write

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("store", "archive", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--language", choices=("c", "rust", "typescript", "go", "java", "dotnet"), required=True)
    parser.add_argument("--disconnect", action="store_true", help="drop one HTTPS reply after acceptance")
    parser.add_argument("--backlog", action="store_true", help="hold eight effects across a paused restart")
    parser.add_argument("--foreground", action="store_true", help="repeat live edits during throttled delivery")
    args = parser.parse_args()
    require(not args.output.exists() and not args.output.is_symlink(), "new numeric output required")
    archive = args.archive.read_bytes()
    if args.foreground:
        from .draft_pressure import SESSIONS, summarize as summarize_pressure

        trials = [measure(args.store, archive, args.language, args.disconnect, backlog=True, foreground=True)
                  for _ in range(SESSIONS)]
        result = summarize_pressure(trials)
    else:
        result = measure(args.store, archive, args.language, args.disconnect, backlog=args.backlog)
    write(args.output, result)


if __name__ == "__main__":
    main()
