"""Exercise bounded failures and cancellation on the installed six-draft node."""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from tools.java_transaction_qualification import pending_controls as dispatch
from tools.phase2_operator_process import require, write_json
from tools.phase3_resource_profile import integer
from tools.stateful_reference_metrics import Workload, retired
from tools.stateful_reference_pressure import Controls, check_state, choose, held, namespace


LIMITS = {"fuel": {"cpuFuel": 1}, "memory": {"memoryBytes": 65536}, "deadline": {"wallTimeLimitMillis": 1}}


def limited_result(kind, result, backend):
    require(result["category"] == "platform-failure" and result["outcomeKnown"] is True
            and result["command"] == "transaction query", "limits-typed-query-failure")
    error = result["error"]
    detail, = error["details"]
    fields = detail["fields"]
    if kind == "fuel":
        invocation = result["data"]["invocation"]
        usage = invocation["consumption"]
        require(error["code"] == "resource-exhausted" and detail["kind"] == "activation.fuel-exhausted"
                and fields == {"dimension": "cpu-fuel"} and invocation["result"]["kind"] == "technical-failure"
                and invocation["componentDigest"] == backend.component_digest
                and invocation["publicationId"] == backend.publication and usage["cpuFuel"] == "1"
                and usage["stateWriteBytes"] == "0" and usage["effectCount"] == usage["outboundRequests"] == 0,
                "limits-one-unit-guest-fuel")
    elif kind == "memory":
        require(not result["data"] and error["code"] == "resource-exhausted"
                and detail["kind"] == "activation.resource-exhausted"
                and fields["dimension"] == "memory-bytes" and fields["limit"] == "65536"
                and fields["consumed"] == "0" and integer(fields["requested"]) > 65536,
                "limits-memory-before-execution")
    else:
        require(kind == "deadline" and not result["data"] and error["code"] == "admission-rejected"
                and detail["kind"] == "admission.limit" and fields["dimension"] == "deadline"
                and fields["reason"] == "queue-deadline-infeasible", "limits-deadline-before-execution")
    return {"code": error["code"], "detail": detail, "executed": kind == "fuel"}


def cancelled_after_commit(result, backend, key, original):
    require(result["outcomeKnown"] and result["category"] == "success"
            and result["data"]["cancellationDisposition"] == "COMMAND_CANCEL_DISPOSITION_ALREADY_COMMITTED",
            "limits-cancellation-after-commit")
    command = result["data"]["command"]
    require(command["commandId"] == original["command-id"] and command["attemptId"] == original["attempt-id"]
            and command["metadataDurable"] is True and command["applicationStateCommitted"] is True
            and command["outcome"] == "COMMAND_OUTCOME_COMMITTED" and command["key"]["clientKey"] == key
            and command["source"]["publicationId"] == backend.publication
            and command["source"]["componentDigest"] == backend.component_digest, "limits-original-commit")


def exercise(client, probe, plans, users, actor, endpoint):
    """Use a fresh private installation and leave all accepted intents paused."""
    from tools.java_transaction_qualification import http as web

    initial = dispatch.inspect_dispatcher(client)
    require(not initial["paused"] and not initial["pendingControl"] and initial["pendingEffects"] == "0",
            "limits-needs-fresh-disposable-node")
    client.evidence = Controls(client.directory)
    dispatch.control_dispatcher(client, "pause", "limits-pause-" + uuid4().hex)
    held(client, 0)
    workload = Workload(users, client.deadline)
    alice = type(client)(client.executable, client.directory, client.cancellation, client.deadline)
    # The private actor profile supplies credentials. Only the ephemeral loopback endpoint changes at boot.
    transport = ("--config", actor, "--endpoint", endpoint, "transaction")
    target = ("--namespace", "order-drafts-alice", "--incarnation", "1", "--entity", "alice")
    query_input = client.directory / "limits-query.json"
    write_json(query_input, ["alice"])
    commands, effects, records = set(), set(), []
    for index, plan in enumerate(plans):
        backend = choose(client, plan, "alice")
        spec, name = backend.deployment["spec"], backend.deployment["metadata"]["name"]
        check_state(namespace(client, backend), index)
        current, _ = workload.query()
        before = retired(client, probe, name)
        previous = before
        limits = {}
        for kind, change in LIMITS.items():
            budget = client.directory / f"{backend.language}-{kind}-budget.json"
            write_json(budget, dict(spec["resources"], stateWriteBytes=0, effectCount=0, **change))
            result = alice.call(*transport, "query", *target, "--service", spec["service"],
                                "--contract", "examples:order-draft/api@1.0.0", "--function", "query",
                                "--route", name, "--input", query_input, "--budget", budget, codes=(4,))
            limits[kind] = limited_result(kind, result, backend)
            settled = retired(client, probe, name)
            require(integer(settled["retiredLedgers"]) - integer(previous["retiredLedgers"]) == int(kind == "fuel"),
                    "limits-guest-accounting")
            require(workload.query()[0] == current, "limits-fresh-query-after-failure")
            previous = retired(client, probe, name)
            require(integer(previous["retiredLedgers"]) == integer(settled["retiredLedgers"]) + 1,
                    "limits-fresh-guest-accounting")
        check_state(namespace(client, backend), index)
        key, units = "limits-" + uuid4().hex, 7 + index
        write_json(client.directory / (backend.language + "-request.json"),
                   {"clientKey": key, "revision": current[0], "ifMatch": current[2], "units": units})
        commit, _ = workload.call("edit", 200, key=key, edit=(current, units, False))
        ids = commit["effect-ids"]
        require(commit["disposition"] == "committed" and len(set(ids)) == len(ids) == 2 and effects.isdisjoint(ids)
                and commit["command-id"] not in commands, "limits-distinct-original-commit")
        result = alice.call(*transport, "cancel", *target, "--authorization-publication", backend.publication,
                            "--operation", "edit", "--client-key", key, "--attempt-id", commit["attempt-id"],
                            "--reason", "cancelled")
        cancelled_after_commit(result, backend, key, commit)
        recovered, _ = workload.call("result", 200, key=key)
        web.replay(commit, recovered)
        fresh, _ = workload.query()
        require(fresh[:2] == (current[0] + 1, units) and fresh[2] != current[2], "limits-read-after-cancel")
        check_state(namespace(client, backend), index + 1)
        commands.add(commit["command-id"])
        effects.update(ids)
        paused = held(client, len(effects))
        after = retired(client, probe, name)
        require(integer(after["retiredLedgers"]) - integer(previous["retiredLedgers"]) == 2,
                "limits-cancel-recovery-reran-guest")
        records.append({"source": backend.observation(), "limits": limits, "before": before, "after": after,
                        "commandId": commit["command-id"], "attempt": commit["attempt-id"], "effects": ids,
                        "cancellation": result["data"]["cancellationDisposition"], "dispatcher": paused})
    require(len(records) == len(commands) == 6 and len(effects) == 12, "limits-six-distinct-commands")
    return records
