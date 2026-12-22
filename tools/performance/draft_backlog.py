"""Build a known dispatcher queue, restart paused, then reconcile both recipients."""
from __future__ import annotations

import base64
import time

from tools.dev_workflow import helper, paths
from tools.dev_workflow.client import successful
from tools.dev_workflow.common import decode, require
from tools.dev_workflow.node_transaction_command import COMMITTED, summarize
from .draft_client import Client
from .draft_deploy import restart


def status(operator):
    response = successful(operator.call("dispatcher", "inspect", "--scope", "node"))
    row = response["dispatcher"]
    require(response["auditAcknowledgement"] and row["failure"] == "DISPATCHER_FAILURE_NONE",
            "dispatcher inspection failed")
    return row


def observed_backlog(operator, expected, *, paused):
    # InspectDispatcher publishes aggregate counts on the dispatcher's poll
    # interval, including during a pause. Inspect only. Never repeat an edit
    # or a control operation to make the sampled count catch up.
    deadline = time.monotonic() + 3
    generation = None
    for _ in range(24):
        row = status(operator)
        require(row["paused"] is paused and not row["pendingControl"], "unexpected dispatcher control")
        if generation is None:
            generation = row["generation"]
        require(row["generation"] == generation, "dispatcher generation changed")
        count = int(row["pendingEffects"])
        require(count >= 0, "invalid pending effect count")
        if int(row["countsObservedAtUnixMillis"]) > 0 and count == expected:
            return row
        require(not paused or count <= expected, "extra paused effects")
        if time.monotonic() + 0.1 >= deadline:
            break
        time.sleep(0.1)
    raise ValueError(f"dispatcher expected {expected} pending effects, last observed {count}")


def control(operator, action):
    generation = status(operator)["generation"]
    op = "draft-dispatch-" + action
    changed = successful(operator.call("dispatcher", action, "--scope", "node", "--operation-id", op,
                         "--expected-owner-epoch", generation["ownerEpoch"],
                         "--expected-revision", generation["revision"]))
    require(changed["published"] and not changed["replayed"] and changed["paused"] == (action == "pause")
            and changed["auditAcknowledgement"] and changed["receipt"]["operationId"] == op,
            "dispatcher control failed")


def verify_recipients(broker, sink, qualification, commits):
    total = len(commits)
    summary = decode(paths.read(sink, "current-recipient-observation.json"))
    require(summary["posts"] == summary["mutations"] == summary["retainedRecords"] == total
            and summary["duplicatePosts"] == 0, "HTTP mutation count differs from draft count")
    require(broker.qualification() == qualification, "broker identity changed")
    state = broker.request("$JS.API.STREAM.INFO.DURABLE", {})["state"]
    require(state["messages"] == state["last_seq"] == total, "stream length differs from draft count")
    web, events = set(), set()
    for path in sink.glob("lsf-effect-*.json"):
        claim = decode(path.read_bytes())
        require(claim["idempotencyKey"] + ".json" == path.name and
                base64.b64decode(claim["payloadBase64"], validate=True) == b"draft-change-v1:alice",
                "wrong retained HTTP payload")
        web.add(claim["idempotencyKey"])
    for seq in range(1, total + 1):
        message = broker.request("$JS.API.STREAM.MSG.GET.DURABLE", {"seq": seq})["message"]
        headers = base64.b64decode(message["hdrs"], validate=True).split(b"\r\n")
        key, = [h.split(b":", 1)[1].strip() for h in headers if h.lower().startswith(b"nats-msg-id:")]
        require(message["subject"] == "lsf.deferred.allowed" and message["seq"] == seq
                and base64.b64decode(message["data"], validate=True) == b"draft-change-v1:alice",
                "wrong retained stream payload")
        events.add(key.decode("ascii"))
    require(len(web) == len(events) == total and web.isdisjoint(events), "duplicate draft deliveries")
    require(web | events == {"lsf-effect-" + effect for record in commits for effect in record["effectIds"]},
            "uncorrelated recipient effects")
    for record in commits:
        keys = {"lsf-effect-" + effect for effect in record["effectIds"]}
        require(len(keys) == 2 and len(keys & web) == len(keys & events) == 1, "wrong draft deliveries")


def delivery(commands, rows):
    """Report durable receipt offsets separately from CLI lookup time."""
    owners = {(c["commandId"], effect): int(c["commit"]["committedAtUnixMillis"])
              for c in commands for effect in c["commit"]["effectIds"]}
    keys = [(r["commandId"], r["effectId"]) for r in rows]
    require(len(owners) == len(keys) == len(set(keys)) and set(owners) == set(keys),
            "unexpected delivery owner")
    return [{"attempts": row["dispatchAttempt"],
             "commitToRecordMillis": int(row["occurredAtUnixMillis"]) - owners[key]}
            for row, key in zip(rows, keys, strict=True)]


def update(client, revision, version, timings):
    key, units = "backlog-" + str(revision), 20 + revision
    start = time.monotonic_ns()
    result = client.edit(key, units=units, version=version, revision=revision)
    timings["editNs"].append(time.monotonic_ns() - start)
    require(result["category"] == "success" and not result["data"]["replayed"], "draft update failed")
    command = client.lookup(key)
    require(command["outcome"] == COMMITTED and command["applicationStateCommitted"]
            and summarize(command) == summarize(result["data"]["command"]), "missing durable update")
    start = time.monotonic_ns()
    _, value = client.read(command["commit"]["committedVersion"]["data"])
    timings["queryNs"].append(time.monotonic_ns() - start)
    row = value[0]["ok"]
    require(row["draft-id"] == "alice" and row["units"] == units and int(row["revision"]) == revision + 1,
            "queued effect changed the visible draft")
    current = bytes(row["key-version"]["some"])
    require(version != current, "stale key version")
    return command, current


def run(draft, admission, broker, sink, qualification, first, version, *, foreground=False):
    operator, _ = helper.client(draft.root)
    client = Client(draft, admission)
    if (sink / "mode").exists():
        (sink / "mode").unlink()
    if foreground:
        from .draft_pressure import ACTIVE, idle

        observed_backlog(operator, 0, paused=False)
        empty = idle(draft.root)
    control(operator, "pause")
    results = {"editNs": [], "queryNs": []}
    pending = []
    for revision in range(1, 5):
        original, version = update(client, revision, version, results)
        pending.append(original)
    expected = len(pending) * 2
    before = observed_backlog(operator, expected, paused=True)
    results.update(pending=expected, oldestMillis=before["oldestUnresolvedAgeMillis"])
    restart(draft, admission, results)
    client = Client(draft, admission)
    observed_backlog(operator, expected, paused=True)
    verify_recipients(broker, sink, qualification, [first])
    start = time.monotonic_ns()
    control(operator, "resume")
    for _ in range(ACTIVE if foreground else 1):
        original, version = update(client, len(pending) + 1, version, results)
        pending.append(original)
    rows = [item for command in pending for item in client.drain(command)[0]]
    results["resumeThroughObservationNs"] = time.monotonic_ns() - start
    require(len({row["effectId"] for row in rows}) == len(rows) == 2 * len(pending), "duplicate effect")
    results["deliveries"] = delivery(pending, rows)
    commits = [first] + [o["commit"] for o in pending]
    verify_recipients(broker, sink, qualification, commits)
    results.update(acknowledged=len(rows), commits=len(pending), posts=len(commits), events=len(commits))
    if foreground:
        remaining = int(observed_backlog(operator, 0, paused=False)["pendingEffects"])
        results.update(remaining=remaining, idleBefore=empty, idleAfter=idle(draft.root), postReplyDelayMs=120)
    return results
