"""Actual authenticated node commands for the separate-process Phase 2 test."""
from __future__ import annotations

import json
import re
import time

from tools.phase2_operator_process import (
    write_selected_deployment,
    Process, failed_call_record, file_digest, read_json, require, stopped_record, write_candidate_manifest, write_json,
)
from tools.phase2_operator_canary import invoke, positive_canary, rollback_target

TOKEN = "LSF-PUBLIC-OPERATOR-WORKFLOW-TEST-ONLY"
DENIED_TOKEN = "LSF-PUBLIC-WRONG-NODE-TOKEN-TEST-ONLY"
NODE_ID = "operator-workflow-test"


def inspect_deadline_operation(client, attempted):
    """Inspect one uncertain operation without replaying its mutation.

    A cancelled apply can still own the sole control dispatch slot until its
    future retires. Only the existing untyped capacity signature permits another
    read; typed platform failures and other transport failures remain fatal.
    """
    original = failed_call_record(attempted, client.calls, client.last_exit_status)
    observation = {"originalApply": original, "rejectedReads": [], "lookupReturned": False,
                   "maximumReadAttempts": 64, "inspectionBudgetMillis": 5000}
    client.deadline_inspection = observation
    deadline = min(client.deadline, time.monotonic() + 5)

    def available(condition, reason):
        if not condition and observation["rejectedReads"] and client.failed_call is None:
            client.failed_call = observation["rejectedReads"][-1]
        require(condition, reason)

    for _ in range(64):
        client.cancellation.check()
        remaining = deadline - time.monotonic()
        available(remaining > 0, "deadline-lookup-read-budget")
        value = client.call("deployment", "operation", "deadline-inspect", codes=(0, 5), timeout=remaining)
        if client.last_exit_status == 0:
            available(time.monotonic() < deadline, "deadline-lookup-read-budget")
            require(value.get("command") == "deployment operation", "deadline-lookup-command")
            observation["lookupReturned"] = True
            return value
        rejected = failed_call_record(value, client.calls, 5)
        error = value.get("error")
        capacity = (client.last_exit_status == 5 and value.get("command") == "deployment operation"
                    and value["category"] == "transport-failure"
                    and value.get("outcomeKnown") is False and value.get("requestDispatched") is True
                    and isinstance(error, dict) and error.get("code") == "rpc-failed"
                    and error.get("grpcCode") == "resource-exhausted"
                    and "details" not in error and value["data"] == {})
        if not capacity:
            if client.failed_call is None:
                client.failed_call = rejected
            require(False, "deadline-lookup-not-dispatch-capacity")
        observation["rejectedReads"].append(rejected)
        client.cancellation.check()
        remaining = deadline - time.monotonic()
        available(remaining > 0, "deadline-lookup-read-budget")
        time.sleep(min(0.025, remaining))
    available(False, "deadline-lookup-read-attempts")


def configure_node(directory, fixture, tenant):
    write_json(directory / "policy.json", read_json(fixture / "policy.json"))
    config = directory / "node.json"
    write_json(config, {
        "formatVersion": 1, "dataDirectory": "data", "nodeId": NODE_ID,
        "bind": "127.0.0.1:0", "workers": {"runtime": 1, "control": 1},
        "cells": [{"class": "standard", "capacity": 1, "queueCapacity": 2,
                   "maximumMemoryBytes": 67108864}],
        "execution": {"maximumCpuFuel": 10000000000, "maximumWallTimeMillis": 5000,
                      "maximumLogBytes": 16384},
        "cache": {"entries": 4, "preparations": 1},
        "catalogs": {"releaseEntries": 8, "deployments": 8},
        "retention": {"terminalEntries": 32, "terminalTtlMillis": 30000},
        "shutdownGraceMillis": 1000,
        "supplyChain": {"mode": "enforced", "policyFile": "policy.json", "clockLeaseSeconds": 5},
        "audit": {"mode": "durable", "records": 256, "diskBytes": 4194304,
                  "queuedOperations": 8, "queryOwners": 2},
        "rollouts": {"mode": "manual", "active": 4, "retained": 8, "stages": 4,
                     "receipts": 32, "metadataBytes": 1048576, "queuedOperations": 2,
                     "queuedBytes": 262144, "queryOwners": 2,
                     "canary": {"windows": 4, "samplesPerWindow": 32, "totalSamples": 128,
                                "liveSamples": 8, "snapshotOwners": 4}},
        "credentials": [{"token": TOKEN, "subject": "workflow-operator", "tenant": tenant,
                         "role": "operator"}]
    })
    return config


def connect(client, binary, directory, config, tenant, ordinal, startup_timeout=30, *,
            control_refusal_diagnostic=False, http_refusal_diagnostic=False, token=TOKEN, node_id=NODE_ID):
    require(type(startup_timeout) is int and 1 <= startup_timeout <= 120, "node-startup-watchdog")
    environment = dict(client.environment, HOME=str(directory))
    environment.pop("LSF_JAVA_CONTROL_REFUSAL_DIAGNOSTIC", None)
    if control_refusal_diagnostic is True:
        environment["LSF_JAVA_CONTROL_REFUSAL_DIAGNOSTIC"] = "1"
    environment.pop("LSF_JAVA_HTTP_REFUSAL_DIAGNOSTIC", None)
    if http_refusal_diagnostic is True:
        environment["LSF_JAVA_HTTP_REFUSAL_DIAGNOSTIC"] = "1"
    node = Process([str(binary), "serve", "--config", str(config)], directory,
                   environment, client.cancellation, maximum=262144)
    try:
        started = node.line(min(client.deadline, time.monotonic() + startup_timeout))
        node.startup_record = started
        endpoint = started.get("endpoint", "")
        require(re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", endpoint), "node-endpoint")
        profile = client.directory / f"client-{ordinal}.json"
        write_json(profile, {"formatVersion": 1, "defaultProfile": "operator", "profiles": [{
            "name": "operator", "endpoint": "http://" + endpoint, "tenant": tenant,
            "token": token, "connectTimeoutMillis": 2000, "rpcTimeoutMillis": 15000}]})
        client.config, client.node = profile, node
        deadline = min(client.deadline, time.monotonic() + 10)
        while True:
            state = client.call("node", "get", node_id)["data"]
            if state["inventory"]["health"]["ready"]:
                reported = state["inventory"]["node"]
                node.reported_identity = {key: reported[key] for key in (
                    "id", "architecture", "operatingSystem", "cpuFeatures", "trustClasses")}
                return node
            require(time.monotonic() < deadline, "node-readiness")
            time.sleep(0.025)
    except BaseException:
        client.node = None
        node.close()
        raise


def stop(client, node):
    client.node = None
    node.stop()


def receipt(result, operation):
    require(result["outcomeKnown"], "mutation-uncertain")
    value = result["data"]["receipt"]
    require(value["operationId"] == operation, "operation-association")
    require(result["data"].get("auditAck") is not None, "mutation-audit-missing")
    return value


def route(client):
    return client.call("route", "get")["data"]["snapshot"]


def route_identity(snapshot):
    # Recovery recompiles the same route generation. Its diagnostic compile
    # timestamp is not part of the persisted operator operation identity.
    return {key: snapshot[key] for key in ("generation", "services", "bindings", "policyDigests", "tenant")}


def change(client, action, rollout, revision, operation, *extra, codes=(0,)):
    return client.call("rollout", action, rollout, "--expected-revision", revision,
                       "--operation-id", operation, *extra, codes=codes)


def audit_pages(client, expected_operations):
    token = None
    seen_tokens = set()
    found = set()
    previous = 0
    pages = 0
    for _ in range(64):
        arguments = ["audit", "query", "--scope", "tenant", "--page-size", "2"]
        if token:
            arguments += ["--page-token", token]
        data = client.call(*arguments)["data"]
        require(isinstance(data["coverage"], dict), "audit-coverage")
        for row in data["records"]:
            sequence = int(row["sequence"])
            require(sequence > previous, "audit-page-order")
            previous = sequence
            attempt = row["data"].get("attempt")
            if attempt:
                found.add(attempt["operationId"])
        pages += 1
        token = data["page"]["nextPageToken"]
        if not token:
            break
        require(token not in seen_tokens and len(token) <= 4096, "audit-page-token")
        seen_tokens.add(token)
    require(not token and pages > 1, "audit-pagination-bound")
    require(expected_operations <= found, "audit-operation-coverage")


def node_workflow(client, binary, directory, fixture, outputs, summaries, metadata):
    tenant = metadata["tenant"]
    config = configure_node(directory, fixture, tenant)
    config_digest = file_digest(config, 262144, client.cancellation, client.deadline)
    node = connect(client, binary, directory, config, tenant, 1)
    runtime_identity = node.reported_identity
    publications = {}
    shutdown = []
    try:
        # A distinct client configuration carries an invalid public test token.
        valid_config = client.config
        denied = read_json(valid_config)
        denied["profiles"][0]["token"] = DENIED_TOKEN
        denied_path = client.directory / "denied-client.json"
        write_json(denied_path, denied)
        client.config = denied_path
        try:
            denial = client.call("node", "get", NODE_ID, codes=(4,))
            require(denial["category"] == "platform-failure", "node-auth-classification")
        finally:
            client.config = valid_config

        for name in ("blue", "green"):
            arguments = ["release", "publish-package", outputs / (name + "-pulled"),
                         "--evidence", outputs / (name + "-evidence/index.json"),
                         "--operation-id", "publish-" + name, "--expected-generation", "0"]
            result = client.call(*arguments)
            published = result["data"]
            require(result["outcomeKnown"] and published["release"]["digest"] == summaries[name]["componentDigest"],
                    "publication-component")
            operation = client.call("release", "operation", "publish-" + name)["data"]["receipt"]
            require(operation == published["operation"], "publication-receipt")
            replay = client.call(*arguments)["data"]
            require(replay["operation"] == operation, "publication-replay")
            publications[name] = operation
            client.call("release", "lifecycle", "--publication", operation["publication"]["id"])
        first = client.call("release", "list", "--page-size", "1")["data"]
        require(len(first["releases"]) == 1 and first["nextPageToken"], "release-pagination")
        second = client.call("release", "list", "--page-size", "1", "--page-token", first["nextPageToken"])["data"]
        require(len(second["releases"]) == 1 and second["releases"][0]["digest"] != first["releases"][0]["digest"],
                "release-page-disjoint")

        blue = write_selected_deployment(fixture / "blue/deployment.json", client.directory / "blue-selected.json",
                                         publications["blue"]["publication"]["id"])
        green = write_selected_deployment(fixture / "green/deployment.json", client.directory / "green-selected.json",
                                          publications["green"]["publication"]["id"])
        candidate = write_candidate_manifest(green, client.directory / "candidate-1000.json", 1000)
        snapshot = client.call("deployment", "get", "blue", "--operation-snapshot", codes=(6,))["data"]
        arguments = ["deployment", "apply", blue, "--operation-id", "apply-blue",
                     "--expected-state-version", snapshot["stateVersion"], "--expected-generation", "0"]
        applied = receipt(client.call(*arguments), "apply-blue")
        replay = client.call(*arguments)
        require(replay["data"]["replayed"] and replay["data"]["receipt"] == applied, "deployment-replay")
        require(client.call("deployment", "operation", "apply-blue")["data"]["receipt"] == applied,
                "deployment-operation-lookup")
        input_path = client.directory / "invoke.json"
        write_json(input_path, metadata["input"])
        initial_pin = invoke(client, metadata, input_path, "operator-initial-blue")
        require(initial_pin["releaseDigest"] == summaries["blue"]["componentDigest"]
                and initial_pin["routeGeneration"] == applied["routeGeneration"], "initial-route-selection")
        before = route(client)
        # A distinct operation ID cannot turn a stale create precondition into a retry.
        stale = arguments.copy()
        stale[stale.index("apply-blue")] = "apply-stale"
        client.call(*stale, codes=(4,))
        require(route(client) == before, "stale-apply-mutated-route")

        start = client.call("rollout", "start", "manual", "--base", "blue",
                            "--expected-base-generation", applied["objectGeneration"],
                            "--candidate", candidate, "--weights", "1000,10000",
                            "--operation-id", "manual-start", "--expected-revision", "0")
        current = receipt(start, "manual-start")
        target = rollback_target(client, "manual", current)
        current = receipt(change(client, "pause", "manual", current["revision"], "manual-pause"), "manual-pause")
        current = receipt(change(client, "resume", "manual", current["revision"], "manual-resume"), "manual-resume")
        current = receipt(change(client, "advance", "manual", current["revision"], "manual-next", "--next-step", "1"), "manual-next")
        rollback_args = ("--target-generation", target)
        rolled = receipt(change(client, "rollback", "manual", current["revision"], "manual-rollback", *rollback_args), "manual-rollback")
        require(rolled["state"].endswith("ROLLED_BACK") and int(rolled["routeGeneration"]) > int(target), "rollback-new-generation")
        replay = change(client, "rollback", "manual", current["revision"], "manual-rollback", *rollback_args)
        require(replay["data"]["replayed"] and replay["data"]["receipt"] == rolled, "rollback-replay")

        base = client.call("deployment", "get", "blue")["data"]["deployment"]
        policy = client.directory / "canary.json"
        write_json(policy, {"formatVersion": 1, "observationMillis": 1, "minimumCandidateSamples": 1,
                            "maximumFailureBasisPoints": 0, "latencyThresholdMicros": 10000,
                            "maximumSlowBasisPoints": 0})
        started = receipt(client.call("rollout", "start", "canary", "--base", "blue",
                                      "--expected-base-generation", base["generation"],
                                      "--candidate", candidate, "--weights", "1000,10000",
                                      "--operation-id", "canary-start", "--expected-revision", "0",
                                      "--canary-policy", policy), "canary-start")
        negative_target = rollback_target(client, "canary", started)
        evaluation = client.call("rollout", "evaluate", "canary", "--expected-revision", started["revision"])["data"]["report"]
        require(evaluation["assessment"]["verdict"].endswith("NO_DATA"), "zero-data-verdict")
        before = route(client)
        change(client, "promote", "canary", started["revision"], "canary-denied", "--next-step", "1", codes=(4,))
        require(route(client) == before, "denied-promotion-mutated-route")
        aborted = receipt(change(client, "abort", "canary", started["revision"], "canary-abort"), "canary-abort")
        negative_rollback = receipt(change(client, "rollback", "canary", aborted["revision"], "canary-rollback",
                                          "--target-generation", negative_target), "canary-rollback")

        canary_counts = positive_canary(client, metadata, input_path, green, summaries, receipt, change)

        # Apply exactly once with a tiny transport deadline, then inspect that
        # operation whether this machine completed or timed out. Only inspection
        # reads can wait for the cancelled control future's physical retirement.
        snapshot = client.call("deployment", "get", "blue", "--operation-snapshot")["data"]
        attempted = client.call("--rpc-timeout-ms", "1", "deployment", "apply", blue,
                                "--operation-id", "deadline-inspect", "--expected-state-version", snapshot["stateVersion"],
                                "--expected-generation", snapshot["deployment"]["generation"], codes=(0, 4, 5))
        inspected = inspect_deadline_operation(client, attempted)
        require(inspected["outcomeKnown"] == (inspected["data"]["receipt"] is not None), "deadline-lookup-certainty")
        # No assertion fabricates a committed or rejected receipt for Unknown.
        require(attempted["category"] in ("success", "platform-failure", "transport-failure"), "deadline-category")

        audit_pages(client, {"publish-blue", "publish-green", "apply-blue", "manual-start",
                             "manual-rollback", "canary-denied", "healthy-promote"})
        stable_route = route(client)
        stop(client, node)
        shutdown.append(stopped_record(node))
        node = None
        # The enforced authority persists a future clock lease. Restart is
        # intentionally unavailable before that floor; wait the configured
        # maximum from the completed shutdown, without retrying node startup.
        restart_after = time.monotonic() + 5
        while time.monotonic() < restart_after:
            client.cancellation.check()
            time.sleep(min(0.025, max(0, restart_after - time.monotonic())))
        node = connect(client, binary, directory, config, tenant, 2)
        recovered_route = route(client)
        require(route_identity(recovered_route) == route_identity(stable_route), "restart-route-identity")
        require(node.reported_identity == runtime_identity, "restart-runtime-identity")
        require(client.call("deployment", "operation", "apply-blue")["data"]["receipt"] == applied, "restart-apply-receipt")
        require(client.call("rollout", "operation", "manual", "manual-rollback")["data"]["receipt"] == rolled,
                "restart-rollback-receipt")
        snapshot = client.call("deployment", "get", "blue", "--operation-snapshot")["data"]
        deletion = ["deployment", "delete", "blue", "--operation-id", "delete-blue",
                    "--expected-state-version", snapshot["stateVersion"],
                    "--expected-generation", snapshot["deployment"]["generation"]]
        client.call(*deletion)
        deleted = client.call("deployment", "operation", "delete-blue")["data"]["receipt"]
        require(deleted["action"].endswith("DELETE"), "delete-receipt-action")
        require(client.call(*deletion)["data"]["operation"]["replayed"], "delete-replay")
        client.call("deployment", "get", "blue", "--operation-snapshot", codes=(6,))
        green = publications["green"]["publication"]["id"]
        lifecycle = client.call("release", "lifecycle", "--publication", green)["data"]["status"]["record"]
        revoked = client.call("release", "revoke", "--publication", green, "--operation-id", "revoke-green",
                              "--expected-generation", lifecycle["generation"])["data"]["operation"]
        status = client.call("release", "lifecycle", "--publication", green)["data"]["status"]
        require(status["record"]["state"].endswith("REVOKED")
                and int(status["record"]["generation"]) == int(lifecycle["generation"]) + 1
                and status["record"]["operationId"] == "revoke-green", "revoke-status")
        require(client.call("release", "operation", "revoke-green")["data"]["receipt"] == revoked,
                "revoke-operation-receipt")
        stop(client, node)
        shutdown.append(stopped_record(node))
        node = None
        require(file_digest(config, 262144, client.cancellation, client.deadline) == config_digest,
                "node-configuration-changed")
        return {"successfulInvocations": 18, "positiveCanary": canary_counts, "revocationVerified": True,
                "nodeConfigurationDigest": config_digest, "reportedRuntime": runtime_identity,
                "publicationReceipts": publications, "applyReceipt": applied,
                "manualRollbackReceipt": rolled, "zeroDataEvaluation": evaluation,
                "zeroDataRollbackReceipt": negative_rollback, "deleteReceipt": deleted,
                "revocationReceipt": revoked, "revocationStatus": status,
                "initialInvocation": initial_pin, "routeBeforeRestart": route_identity(stable_route),
                "routeAfterRestart": route_identity(recovered_route),
                "deadlineOperationLookup": inspected["data"],
                "deadlineOperationInspection": client.deadline_inspection, "shutdown": shutdown}
    finally:
        client.node = None
        if node is not None:
            node.close()
