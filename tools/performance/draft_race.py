"""Concurrent installed Order Draft edits followed by authoritative reconciliation."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import time

from tools.dev_workflow.common import require
from tools.dev_workflow.node_transaction_command import ABORTED, COMMITTED, REJECTED, matches_durable_outcome, summarize

KEYS = ("draft-bench-left", "draft-bench-right")
UNITS = (9, 10)


# A multiprocessing barrier must be shared at spawn. The initializer
# runs in each child before the executor sends it the actual client.
_start_line = None


def _ready(barrier):
    global _start_line
    _start_line = barrier


def _edit(client, index):
    # Rendezvous after both tasks have been received and deserialized.
    # Otherwise one worker can run both edits while its peer is starting.
    _start_line.wait(timeout=30)
    start = time.monotonic_ns()
    result = client.edit(KEYS[index], units=UNITS[index])
    return start, time.monotonic_ns(), result


def settled(answers, originals):
    require(len(answers) == len(originals) == 2, "two drafts required")
    require(sorted(x["category"] for x in answers) == ["platform-failure", "success"],
            "one draft must commit")
    winner = next(i for i, x in enumerate(answers) if x["category"] == "success")
    for i, (answer, original) in enumerate(zip(answers, originals, strict=True)):
        expect = {"category": "success" if i == winner else "platform-failure"}
        if i != winner:
            expect["platformCode"] = "state-conflict"
            require(answer["error"]["code"] == expect["platformCode"], "missing stale version conflict")
        receipt = summarize(original)
        require(receipt["clientKey"] == KEYS[i] and not answer["data"]["replayed"]
                and receipt == summarize(answer["data"]["command"])
                and matches_durable_outcome(expect, receipt), "inconsistent draft attempt")
    require(originals[winner]["outcome"] == COMMITTED and originals[1-winner]["outcome"] == ABORTED
            and originals[0]["commandId"] != originals[1]["commandId"], "incorrect original identities")
    return winner


def race(client, measurements):
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=2, mp_context=context, initializer=_ready,
                             initargs=(context.Barrier(2),)) as pool:
        futures = [pool.submit(_edit, client, i) for i in range(2)]
        choices = [f.result(timeout=60) for f in futures]
    begin = max(t[0] for t in choices)
    overlap = min(t[1] for t in choices) - begin
    require(overlap > 0, "edit clients did not overlap")
    measurements["clientOverlapNs"] = overlap
    measurements["editNs"] = [end - start for start, end, _ in choices]
    started = time.monotonic_ns()
    originals = [client.lookup(k) for k in KEYS]
    measurements["lookupNs"] = time.monotonic_ns() - started
    winner = settled([row[2] for row in choices], originals)
    measurements["winner"] = winner
    return winner, originals


def rejected(row):
    require(matches_durable_outcome({"category": "declared-error"}, row)
            and row["disposition"] == REJECTED,
            "rejection changed application state")
