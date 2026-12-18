"""Measure retained work with delivery intentionally held on a disposable draft node."""
from __future__ import annotations

from pathlib import Path
import time
from uuid import uuid4

from tools.java_transaction_qualification import pending_controls as dispatch
from tools.phase2_operator_process import require, write_json
from tools.phase3_resource_profile import integer
from tools.stateful_reference_conductor import Backend, select
from tools.stateful_reference_metrics import Workload, retired


GUESTS = 6
EDITS = 4
# Each reference effect prepays its record, due index and bounded attempt history.
EFFECT_BYTES = 4_194_304
RESERVED_PER_EFFECT = 78_563
COMMITS = EFFECT_BYTES // (2 * RESERVED_PER_EFFECT)
EFFECTS = COMMITS * 2


def timed(operation, *args):
    began = time.monotonic_ns()
    result = operation(*args)
    return result, time.monotonic_ns() - began


def choose(client, plan, entity):
    entry = plan["entities"][entity]
    backend = Backend.read(plan["language"], entity, Path(entry["directory"]), entry["publication"])
    select(client, backend, result_policy=entry["resultPolicy"], state_policies=entry["statePolicies"],
           grants=entry["grants"])
    return backend


def namespace(client, backend):
    response = client.call("state", "inspect", "--namespace", "order-drafts-" + backend.entity,
                           "--incarnation", "1", "--authorization-publication", backend.publication)
    row = response["data"]["namespace"]
    expected = {"tenant": "examples", "namespace": "order-drafts-" + backend.entity, "incarnation": "1"}
    require(response["outcomeKnown"] and row["view"]["namespace"] == expected
            and row["status"] == "NAMESPACE_STATUS_ACTIVE", "pressure-authenticated-namespace-inspection")
    return row


def check_state(row, commits, *, aborts=0):
    quota = row["quota"]
    require(quota["effectRows"] == "96" and quota["effectBytes"] == str(EFFECT_BYTES)
            and quota["resultRows"] == "64" and quota["recoveryBytes"] == "1048576",
            "pressure-reference-namespace-quota")
    require(integer(row["pendingEffectCount"]) == commits * 2 and integer(row["commandCount"]) == commits + aborts,
            "pressure-state-or-effects-diverged")


def held(client, expected):
    value, elapsed = timed(dispatch.drained_dispatcher, client)
    require(integer(value["pendingEffects"]) == expected
            and all(value[field] == "0" for field in ("dispatchingEffects", "uncertainEffects", "blockedEffects",
                                                      "deadLetterEffects", "claims")),
            "pressure-outstanding-ownership")
    return {"inspectAndDrainNanos": elapsed, "pendingEffects": expected,
            "retainedBytes": integer(value["unresolvedPayloadBytes"]),
            "liveWorkers": integer(value["liveWorkers"]),
            "physicalOwners": {key: value[key] for key in sorted(dispatch.PHYSICAL)}}


class Controls:
    def __init__(self, path):
        self.path = path

    def passed(self, operation, record):
        write_json(self.path / (operation + ".json"), record)


class Pressure:
    """Hold the dispatcher once, keep exact original keys and never redrive on failure."""

    def __init__(self, users, deadline, destination):
        self.workload = Workload(users, deadline)
        self.destination = destination
        self.effects = set()
        self.commands = set()

    def commit(self, entity, previous, ordinal):
        key = "pressure-" + uuid4().hex
        units = 11 + ordinal
        write_json(self.destination / f"{entity}-{ordinal}-request.json",
                   {"clientKey": key, "revision": previous[0], "ifMatch": previous[2], "units": units})
        outcome, latency = self.workload.call("edit", 200, subject=entity, entity=entity, key=key,
                                         edit=(previous, units, False))
        ids = outcome["effect-ids"]
        require(outcome["disposition"] == "committed" and len(ids) == len(set(ids)) == 2
                and self.effects.isdisjoint(ids) and outcome["command-id"] not in self.commands,
                "pressure-exact-edit-and-new-effect-pair")
        self.commands.add(outcome["command-id"])
        self.effects.update(ids)
        new, read = self.workload.query(entity)
        require(new[:2] == (previous[0] + 1, units) and new[2] != previous[2], "pressure-committed-query")
        return new, {"commitNanos": latency, "queryNanos": read, "commandId": outcome["command-id"],
                     "effects": ids, "key": key}

    def batch(self, client, probe, backend, offset):
        name = backend.deployment["metadata"]["name"]
        before = retired(client, probe, name)
        row, inspect = timed(namespace, client, backend)
        check_state(row, offset)
        current, cold = self.workload.query()
        require(current[0] == offset, "pressure-draft-revision")
        commits = []
        for ordinal in range(offset, offset + EDITS):
            current, command = self.commit("alice", current, ordinal)
            commits.append(command)
        check_state(namespace(client, backend), offset + EDITS)
        observed = held(client, (offset + EDITS) * 2)
        after = retired(client, probe, name)
        require(integer(after["retiredLedgers"]) - integer(before["retiredLedgers"]) == 1 + 2 * EDITS,
                "pressure-all-activations-retired")
        write_json(self.destination / (backend.language + "-pressure.json"),
                   {"source": backend.observation(), "before": before, "after": after,
                    "inspectionNanos": inspect, "firstQueryNanos": cold, "commits": commits, "dispatcher": observed})
        return current, observed

    def overflow(self, client, backend, current):
        key = "overflow-" + uuid4().hex
        write_json(self.destination / "overflow-request.json",
                   {"clientKey": key, "revision": current[0], "ifMatch": current[2], "units": 99})
        response, latency = self.workload.call("edit", 409, key=key, edit=(current, 99, False))
        lookup, recovery = self.workload.call("result", 409, key=key)
        observed, read = self.workload.query()
        state, inspect = timed(namespace, client, backend)
        require(response["disposition"] == "aborted" and response["attempt-id"] == "1"
                and response["abort-fence"] and not response["effect-ids"] and response == lookup
                and response["command-id"] not in self.commands and observed == current,
                "pressure-full-queue-expected-abort")
        record = {"abortedCommandId": response["command-id"], "attempt": response["attempt-id"],
                  "refusalNanos": latency, "lookupNanos": recovery, "queryNanos": read,
                  "inspectNanos": inspect, "commands": state["commandCount"],
                  "pending": state["pendingEffectCount"], "sameDraft": observed == current}
        write_json(self.destination / "overflow.json", record)
        check_state(state, COMMITS, aborts=1)
        return record

    def fill(self, client, probe, plans):
        alice = choose(client, plans[0], "alice")
        bob = choose(client, plans[-1], "bob")
        for backend in (alice, bob):
            check_state(namespace(client, backend), 0)
        initial = dispatch.inspect_dispatcher(client)
        require(not initial["paused"] and not initial["pendingControl"] and initial["pendingEffects"] == "0",
                "pressure-needs-fresh-disposable-node")
        client.evidence = Controls(self.destination)
        _, pause = timed(dispatch.control_dispatcher, client, "pause", "measure-pause-" + uuid4().hex)
        baseline = held(client, 0)
        samples = []
        for index, plan in enumerate(plans):
            if index:
                alice = choose(client, plan, "alice")
            current, sample = self.batch(client, probe, alice, index * EDITS)
            samples.append(sample)
        # Equal measured batches, followed by the two remaining pairs as a separate saturation control.
        tail = []
        for ordinal in range(GUESTS * EDITS, COMMITS):
            current, command = self.commit("alice", current, ordinal)
            tail.append(command)
        require(len(self.commands) == COMMITS and len(self.effects) == EFFECTS, "pressure-full-backlog")
        check_state(namespace(client, alice), COMMITS)
        refusal = self.overflow(client, alice, current)
        full = held(client, EFFECTS)
        independent, cold = self.workload.query("bob")
        require(independent[0] == 0, "pressure-independent-namespace-used")
        other, successful = self.commit("bob", independent, 0)
        check_state(namespace(client, bob), 1)
        check_state(namespace(client, alice), COMMITS, aborts=1)
        _, reaffirm = timed(dispatch.control_dispatcher, client, "pause", "measure-full-" + uuid4().hex)
        final = held(client, EFFECTS + 2)
        require(self.workload.http.requests == 64, "pressure-http-count")
        result = {"pauseControlAndLookupNanos": pause, "empty": baseline, "batches": samples,
                  "extraPairs": tail, "effectLimitBytes": EFFECT_BYTES, "reservedPerEffect": RESERVED_PER_EFFECT,
                  "refusal": refusal, "atLimit": full, "secondNamespace": {"source": bob.observation(),
                  "firstQueryNanos": cold, "independentCommit": successful},
                  "fullPauseControlAndLookupNanos": reaffirm, "final": final,
                  "owners": retired(client, probe, bob.deployment["metadata"]["name"])}
        write_json(self.destination / "filled.json", result)
        return [(alice, current, COMMITS, 1), (bob, other, 1, 0)]

    def reopen(self, client, probe, users, expected):
        reader = Workload(users, client.deadline)
        observed = held(client, EFFECTS + 2)
        recovered = {}
        for backend, current, count, aborts in expected:
            row, latency = timed(namespace, client, backend)
            check_state(row, count, aborts=aborts)
            value, query = reader.query(backend.entity)
            require(value == current, "pressure-restart-changed-committed-state")
            recovered[backend.entity] = {"revision": value[0], "commits": count, "aborts": aborts,
                                         "queryNanos": query,
                                         "inspectNanos": latency}
        unchanged = held(client, EFFECTS + 2)
        require(observed["retainedBytes"] == unchanged["retainedBytes"], "pressure-restart-ownership-change")
        owners = retired(client, probe, expected[0][0].deployment["metadata"]["name"])
        require(integer(owners["retiredLedgers"]) == 2, "pressure-reopened-query-owners")
        write_json(self.destination / "reopened.json", {"initial": observed, "after": unchanged,
                                                        "queries": recovered, "owners": owners})
