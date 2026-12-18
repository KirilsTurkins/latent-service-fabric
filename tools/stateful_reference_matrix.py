#!/usr/bin/env python3
"""Compare installed Order Draft runs without opening a node or printing caller material."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.phase3_resource_profile import integer
from tools.run_stateful_reference_browser import validate_inputs
from tools.run_stateful_reference_workload import private
from tools.stateful_reference_browser_protocol import LANGUAGES, digest, identifier, require, validate_observation
from tools.stateful_reference_browser_retirement import MAX_RECEIPT_BYTES
from tools.stateful_reference_conductor import Backend, BUILD_TYPES, decode, regular
from tools.stateful_reference_delivery import acknowledged_effects, HTTP, EVENT, paired_summary
from tools.stateful_reference_metrics import ledger_deltas


def read(directory, name="summary.json", limit=65536):
    return decode(regular(directory, name, limit))


def sources(plans, receipt):
    indexed = {}
    observed = []
    for plan in plans:
        language = plan["language"]
        for entity in ("alice", "bob"):
            selection = plan["entities"][entity]
            build = Backend.read(language, entity, Path(selection["directory"]), selection["publication"])
            item = build.observation()
            indexed[language, entity] = item
            observed.append(item)
    require(observed == receipt["source"] and len(indexed) == 2 * len(LANGUAGES)
            and len({b["hostAbiDigest"] for b in observed}) == 1
            and len({b["publication"] for b in observed}) == len(observed), "matrix-build-selection")
    return indexed


def browser_rows(receipt, paired, builds):
    # Recompute the public effect-set binding. Verification of the peers themselves
    # stays with the delivery checker that produced the separate paired result.
    expected = acknowledged_effects(receipt)
    require(paired == paired_summary(expected[HTTP], expected[EVENT]), "matrix-delivery-binding")
    for row, selection in zip(receipt["browser"]["observations"], receipt["selections"], strict=True):
        language = row["language"]
        validate_observation(row, builds[language, "alice"], selection["browserOriginalCommandIds"])
        selected = selection["selected"]
        require(len(selected) == 2 and {s["backend"]["entity"] for s in selected} == {"alice", "bob"}
                and all(s["backend"] == builds[language, s["backend"]["entity"]]
                        and s["nodeSelectionObserved"] is True and s["httpTriggersSelected"] is True
                        for s in selected), "matrix-publication-selection")


def owners(sample):
    os_row = sample["os"]
    cells = sample["cellCapacity"]
    providers = sample["activeProviders"]
    require(integer(sample["runtimeRoots"]) == integer(sample["queued"]) == 0
            and integer(os_row["processes"]) == 1 and integer(os_row["listeners"]) == 2
            and integer(os_row["threads"]) > 0
            and cells and all(c["active"] == c["quarantined"] == c["queueDepth"] == 0
                              and c["available"] == c["total"] for c in cells)
            and {"broker_sessions", "pool_workers", "io_calls"} <= providers.keys()
            and all(integer(v) == 0 for v in providers.values()), "matrix-unretired-owners")
    return integer(sample["retiredLedgers"])


def held(dispatcher, count):
    charges = dispatcher["physicalOwners"]
    require(dispatcher["pendingEffects"] == count and dispatcher["retainedBytes"] > 0
            and {"acceptedEffects", "physicalOwners", "retainedAttemptBytes"} <= charges.keys()
            and all(integer(v) == 0 for v in charges.values()), "matrix-dispatcher-retirement")


def ids(values, count):
    require(type(values) is list and len(values) == count and all(identifier(v) for v in values)
            and len(set(values)) == count, "matrix-distinct-identities")


def costs(sample, executions):
    """Report one observed application interval. Shared totals are never guest allocations."""
    times = sample["timingsNanos"]
    single = ("firstPreparedQuery", "commit", "replay", "denied", "stale", "reject",
              "afterStale", "replayRejection", "finalQuery")
    require(set(times) == {*single, "before", "after"}
            and len(times["before"]) == 4 and len(times["after"]) == 5,
            "matrix-application-schedule")
    warm = sorted(integer(n) for n in times["before"] + times["after"])
    retry = sample["explicitRetry"]
    elapsed = {key: integer(times[key]) for key in single}
    elapsed.update(queryDuringWrite=integer(sample["concurrentQuery"]["elapsedNanos"]),
                   competingRetry=integer(retry["competingNanos"]), explicitRetry=integer(retry["retryNanos"]),
                   retryLookup=integer(retry["lookupNanos"]))
    require(min(warm) > 0 and min(elapsed.values()) > 0 and integer(sample["selectionAndPreparationNanos"]) > 0,
            "matrix-positive-intervals")

    observations = []
    for name in ("before", "afterCommit", "afterFailures"):
        row = sample[name]
        os_row, cache = row["os"], row["cache"]
        require(cache["available"] is True and integer(cache["preparing"]) == 0,
                "matrix-idle-cache-unavailable")
        shared = {}
        for field in ("entries", "sourceBytes", "metadataBytes", "compiledImageBytes"):
            limit = "maximum" + field[0].upper() + field[1:]
            shared[field] = integer(cache[field])
            require(shared[field] <= integer(cache[limit]), "matrix-idle-cache-limit")
        grants, wait = 0, 0
        for cell in row["cellCapacity"]:
            require(cell["observationAvailable"] is True, "matrix-cell-observation")
            grants += integer(cell["granted"])
            wait += integer(cell["totalWaitMicros"])
        observations.append({"stage": name, "sharedCache": shared, "cellGrants": grants,
                             "cellWaitMicros": wait, "retired": owners(row),
                             "node": {k: integer(os_row[k]) for k in (
                                 "rssBytes", "highWaterRssBytes", "threads", "handles", "tcpConnections")}})
    first, middle, last = observations
    for start, end in ((first, middle), (middle, last)):
        require(end["cellGrants"] - start["cellGrants"] == end["retired"] - start["retired"]
                and end["cellWaitMicros"] >= start["cellWaitMicros"], "matrix-grant-retirement")
    require(last["cellGrants"] - first["cellGrants"] == executions, "matrix-application-grants")
    return {"selectionAndPreparationNs": sample["selectionAndPreparationNanos"],
            "httpNs": elapsed, "warmSerialQueryNs": {"count": 9, "median": warm[4], "min": warm[0], "max": warm[-1]},
            "cellWaitMicros": last["cellWaitMicros"] - first["cellWaitMicros"], "observations": observations,
            "unavailable": ["per-guest allocator bytes", "managed GC time", "per-call flush latency"]}


def campaign(source, sample, limit, backlog, index):
    require(all(row["source"] == source for row in (sample, limit, backlog)), "matrix-workload-source")
    ran = ledger_deltas(sample["before"], sample["afterCommit"], sample["afterFailures"], overlap=True)
    retry = sample["explicitRetry"]
    require(sample["guestExecutions"] == ran and retry["attempt"] == "2"
            and retry["competingStatus"] == 503 and sample["concurrentQuery"]["observed"] in ("before", "after"),
            "matrix-duplicate-and-read")
    ids(sample["commands"], 3)
    ids(sample["effectIds"], 2)

    failures = limit["limits"]
    cases = {"fuel": ("resource-exhausted", "activation.fuel-exhausted", True),
             "memory": ("resource-exhausted", "activation.resource-exhausted", False),
             "deadline": ("admission-rejected", "admission.limit", False)}
    require(set(failures) == cases.keys() and all(
        failures[k]["code"] == code and failures[k]["detail"]["kind"] == kind
        and failures[k]["executed"] is executed for k, (code, kind, executed) in cases.items()),
        "matrix-admission-and-fuel")
    require(limit["cancellation"] == "COMMAND_CANCEL_DISPOSITION_ALREADY_COMMITTED"
            and limit["attempt"] == "1" and owners(limit["after"]) - owners(limit["before"]) == 6,
            "matrix-cancel-and-fresh-reads")
    ids(limit["effects"], 2)
    held(limit["dispatcher"], 2 * index)

    edits = backlog["commits"]
    ids([entry["commandId"] for entry in edits], 4)
    for edit in edits:
        ids(edit["effects"], 2)
    ids([effect for entry in edits for effect in entry["effects"]], 8)
    held(backlog["dispatcher"], 8 * index)
    require(owners(backlog["after"]) - owners(backlog["before"]) == 9, "matrix-held-edit-and-read-count")
    return {"retryExecutions": ran, "limitExecutions": 6, "backlogExecutions": 9,
            "idleThreads": integer(sample["afterFailures"]["os"]["threads"]), "costs": costs(sample, ran)}


def handovers(rollout, builds, languages, roots):
    boots = rollout["boots"]
    require([b["phase"] for b in boots] == ["original", "replacement", "expired"]
            and rollout["retainedCommands"] == rollout["pendingEffects"] == 12
            and rollout["guestExecutions"] == 36 and rollout["requests"] == 126, "matrix-rollout-boots")
    held(boots[0]["verification"], 12)
    identities = []
    effects = []
    originals = {}
    for language in languages:
        row = read(roots, f"{language}-original.json")
        edit, reject = row["edit"], row["reject"]
        require(row["source"] == builds[language, "alice"] and edit["disposition"] == "committed"
                and reject["disposition"] == "rejected" and not reject["effect-ids"]
                and edit["attempt-id"] == reject["attempt-id"] == "1", "matrix-original-pair")
        pair = [edit["command-id"], reject["command-id"]]
        ids(pair, 2)
        ids(edit["effect-ids"], 2)
        originals[language] = (pair, edit["effect-ids"])
        identities.extend(pair)
        effects.extend(edit["effect-ids"])
    ids(identities, 12)
    ids(effects, 12)
    for offset, boot in enumerate(boots[1:], 1):
        checked = boot["verification"]
        held(checked["dispatcher"], 12)
        require(checked["receiptOnly"] is (offset == 2), "matrix-retention-phase")
        for i, (language, route) in enumerate(zip(languages, checked["routes"], strict=True)):
            replacement = languages[(i + offset) % len(languages)]
            require(route["original"] == builds[language, "alice"]
                    and route["selected"] == builds[replacement, "alice"]
                    and (route["commandIds"], route["pending"]) == originals[language],
                    "matrix-original-command-binding")


def histories(retry, limits, backlog, rollout):
    for result, schema in ((retry, "prepared-workload"), (limits, "limits"),
                           (backlog, "held-workload"), (rollout, "rollout")):
        require(result["schemaVersion"] == f"latent.stateful-reference.{schema}.v1"
                and result["executable"] == retry["executable"]
                and result["providerDeliveryMeasured"] is False, "matrix-workload-host")
    node = retry["node"]
    require(all(r["guestCount"] == len(LANGUAGES) for r in (retry, rollout, backlog))
            and node["operatingSystem"] == "linux" and digest(retry["executable"]["sha256"])
            and retry["concurrentRetry"] is True and retry["overlap"] is True
            and (retry["guestExecutions"], retry["requests"]) == (90, 132), "matrix-retry-profile")
    require(all(b["node"] == node and b["clean"] is True and b["processReaped"] is True
                for b in (retry, limits)), "matrix-workload-cleanup")
    require(all(b["dispatcherLeftPaused"] is True for b in (limits, backlog, rollout))
            and [b["phase"] for b in backlog["boots"]] == ["fill", "reopen"]
            and (backlog["committed"], backlog["pendingEffects"], backlog["requests"]) == (27, 54, 66)
            and all(b["node"] == node and b["clean"] is True and b["reaped"] is True
                    for b in backlog["boots"] + rollout["boots"]), "matrix-restart-cleanup")


def compare(args):
    scope, plans = validate_inputs(private(args.inputs))
    require(scope == "six-backend-matrix", "matrix-requires-all-six")
    languages = [plan["language"] for plan in plans]
    receipt = read(args.browser, "receipt.json", MAX_RECEIPT_BYTES)
    builds = sources(plans, receipt)
    browser_rows(receipt, read(args.delivery.parent, args.delivery.name), builds)
    retry, limits, backlog, rollout = map(read, (args.retry, args.limits, args.backlog, args.rollout))
    histories(retry, limits, backlog, rollout)
    handovers(rollout, builds, languages, args.rollout)
    rows = []
    for index, (language, limit) in enumerate(zip(languages, limits["guests"], strict=True), 1):
        build = builds[language, "alice"]
        sample = read(args.retry, f"{language}-sample.json")
        pressure = read(args.backlog, f"{language}-pressure.json")
        checks = campaign(build, sample, limit, pressure, index)
        rows.append({"language": language, "buildType": BUILD_TYPES[language],
                     "alice": build, "bob": builds[language, "bob"], **checks})
    return {"schemaVersion": "latent.stateful-reference.comparison.v1",
            "workloadExecutable": retry["executable"]["sha256"], "rows": rows,
            "phase4ApplicationQualified": False}


def arguments(parser):
    for argument in ("inputs", "browser", "delivery", "retry", "limits", "backlog", "rollout"):
        parser.add_argument("--" + argument, type=Path, required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    args = parser.parse_args()
    try:
        summary = compare(args)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, IndexError, RecursionError):
        sys.exit("Order Draft comparison failed. Recheck the original builds and completed run directories.")
    print(json.dumps(summary, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main()
