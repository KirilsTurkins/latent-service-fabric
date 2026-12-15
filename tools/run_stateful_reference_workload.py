#!/usr/bin/env python3
"""Measure a fixed read/edit/replay schedule on stopped, preinstalled draft fixtures."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import Client, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.run_stateful_reference_browser import ROOT, validate_inputs
from tools.rust_capsule_project import fresh
from tools.stateful_reference_conductor import Backend, decode, regular, select
from tools.stateful_reference_metrics import Workload, ledger_deltas, retired
from tools.stateful_reference_capacity import inspect as inspect_capacity
from tools.stateful_reference_pressure import Pressure


class Operator(Client):
    def call(self, *args, **kwargs):
        require(self.calls < 512, "draft-operator-call-bound")
        if "--rpc-timeout-ms" not in args:
            args = ("--rpc-timeout-ms", "60000", *args)
        if "cutoff" in kwargs:
            kwargs["timeout"] = min(kwargs.get("timeout", 25), kwargs.pop("cutoff") - time.monotonic())
            require(kwargs["timeout"] > 0, "draft-dispatcher-read-deadline")
        else:
            kwargs["timeout"] = max(70, kwargs.get("timeout", 0))
        return super().call("--phase4", *args, **kwargs)


def private(path: Path, maximum=32768):
    info = path.stat()
    require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0, "private-order-draft-input")
    return decode(regular(path.parent, path.name, maximum))


def held_backlog(client, binary, config, token, plans, users, executable):
    pressure = Pressure(users, client.deadline, client.directory)
    boots = []
    for phase in ("fill", "reopen"):
        if phase == "reopen":
            inspect_capacity(client, binary, config, token, users, expected)
            # Ordinary admission clock lease from the first process.
            time.sleep(6)
        start = time.monotonic_ns()
        node = connect(client, binary, config.parent, config, "examples", phase,
                       startup_timeout=120, token=token)
        ready = time.monotonic_ns() - start
        try:
            probe = Probe(node, executable)
            if phase == "fill":
                expected = pressure.fill(client, probe, plans)
            else:
                pressure.reopen(client, probe, users, expected)
        finally:
            began = time.monotonic_ns()
            stop(client, node)
            stopped = stopped_record(node)
            require(stopped["record"]["clean"] and stopped["reaped"], "pressure-physical-shutdown")
            boots.append({"phase": phase, "node": node.reported_identity, "readinessNanos": ready,
                          "shutdownNanos": time.monotonic_ns() - began, "clean": True, "reaped": True})
    write_json(client.directory / "summary.json", {
        "schemaVersion": "latent.stateful-reference.held-workload.v1", "executable": executable,
        "requests": 66, "guestCount": len(plans), "boots": boots, "dispatcherLeftPaused": True,
        "committed": len(pressure.commands), "pendingEffects": len(pressure.effects),
        "providerDeliveryMeasured": False,
    })


def rollout(client, binary, config, token, plans, users, executable):
    from tools.stateful_reference_rollout import Rollout
    window = private(config, 262144)["state"].get("resultRetentionMillis")
    require(type(window) is int and 120000 <= window <= 180000, "rollout-select-short-result-window")
    campaign = Rollout(client, plans, users)
    boots = []
    for phase in ("original", "replacement", "expired"):
        if phase != "original":
            time.sleep(6)
        if phase == "expired":
            campaign.wait_for_expiry()
        node = connect(client, binary, config.parent, config, "examples", phase,
                       startup_timeout=120, token=token)
        try:
            probe = Probe(node, executable)
            result = campaign.seed(probe) if phase == "original" else campaign.check(probe, expired=phase == "expired")
        finally:
            stop(client, node)
            stopped = stopped_record(node)
            require(stopped["record"]["clean"] and stopped["reaped"], "rollout-physical-shutdown")
        observed = {"phase": phase, "node": node.reported_identity, "clean": True, "reaped": True, "verification": result}
        write_json(client.directory / (phase + "-handover.json"), observed)
        boots.append(observed)
    write_json(client.directory / "summary.json", {
        "schemaVersion": "latent.stateful-reference.rollout.v1", "executable": executable,
        "boots": boots, **campaign.totals(),
    })


def run(source: Path, binary: Path, config: Path, output: Path, *,
        overlap=False, hold_backlog=False, failure_limits=False, concurrent_retry=False, switch=False):
    overlap = overlap or concurrent_retry
    require(sum((overlap, hold_backlog, failure_limits, switch)) <= 1, "one-draft-workload")
    require(sys.platform == "linux" and not output.resolve().is_relative_to(ROOT), "draft-linux-workspace")
    inputs = private(source)
    scope, plans = validate_inputs(inputs)
    require(scope == "six-backend-matrix", "draft-all-guest-publications")
    profile, = private(Path(inputs["operatorConfiguration"]))["profiles"]
    require(profile["name"] == "operator" and profile["tenant"] == "examples", "draft-operator-profile")
    binary = binary.absolute()
    executable = file_identity(binary)
    destination = fresh(output.absolute())
    directory = config.absolute().parent
    deadline = time.monotonic() + 900
    records = []
    with owned_cancellation() as cancellation:
        client = Operator(Path(inputs["cli"]), destination, cancellation, deadline)
        if switch:
            return rollout(client, binary, config.absolute(), profile["token"], plans,
                           inputs["browser"]["users"], executable)
        if hold_backlog:
            return held_backlog(client, binary, config.absolute(), profile["token"], plans,
                                inputs["browser"]["users"], executable)
        workload = Workload(inputs["browser"]["users"], deadline, overlap=overlap, concurrent_retry=concurrent_retry)
        began = time.monotonic_ns()
        node = connect(client, binary, directory, config.absolute(), "examples", "draft-workload",
                       startup_timeout=120, token=profile["token"])
        startup = time.monotonic_ns() - began
        try:
            probe = Probe(node, executable)
            if failure_limits:
                from tools.stateful_reference_limits import exercise
                records = exercise(client, probe, plans, inputs["browser"]["users"], Path(inputs["aliceConfiguration"]),
                                   private(client.config)["profiles"][0]["endpoint"])
            for plan in plans if not failure_limits else ():
                language, entry = plan["language"], plan["entities"]["alice"]
                backend = Backend.read(language, "alice", Path(entry["directory"]), entry["publication"])
                start = time.monotonic_ns()
                select(client, backend, result_policy=entry["resultPolicy"], state_policies=entry["statePolicies"],
                       grants=entry["grants"])
                selection = time.monotonic_ns() - start
                deployment = backend.deployment["metadata"]["name"]

                def observe():
                    return retired(client, probe, deployment)

                def retain(stage, command):
                    write_json(destination / f"{language}-{stage}.json", command)

                before = observe()
                measured = workload.run(retain, observe)
                executions = ledger_deltas(before, measured["afterCommit"], measured["afterFailures"], overlap=overlap)
                row = {"guestExecutions": executions, "source": backend.observation(), "selectionAndPreparationNanos": selection,
                       "before": before, **measured}
                write_json(destination / (language + "-sample.json"), row)
                records.append(row)
        finally:
            began = time.monotonic_ns()
            stop(client, node)
            shutdown = stopped_record(node)
            elapsed = time.monotonic_ns() - began
    if failure_limits:
        require(shutdown["record"]["clean"] and shutdown["reaped"], "limits-physical-shutdown")
        write_json(destination / "summary.json", {
            "schemaVersion": "latent.stateful-reference.limits.v1", "executable": executable,
            "node": node.reported_identity, "readinessNanos": startup, "shutdownNanos": elapsed,
            "clean": True, "processReaped": True, "dispatcherLeftPaused": True,
            "guests": records, "providerDeliveryMeasured": False,
        })
        return
    requests = workload.http.requests + (workload.reader.requests if overlap else 0)
    if concurrent_retry:
        requests += workload.contender.requests
    expected = 132 if concurrent_retry else 126 if overlap else 108
    require(requests == expected and len(records) == 6
            and len({key for row in records for key in row["commands"]}) == 18
            and len({effect for row in records for effect in row["effectIds"]}) == 12, "draft-complete-schedule")
    write_json(destination / "summary.json", {
        "schemaVersion": "latent.stateful-reference.prepared-workload.v1", "executable": executable,
        "requests": requests, "overlap": overlap, "concurrentRetry": concurrent_retry, "guestCount": len(records), "node": node.reported_identity,
        "guestExecutions": sum(record["guestExecutions"] for record in records),
        "readinessNanos": startup, "shutdownNanos": elapsed, "clean": shutdown["record"]["clean"],
        "processReaped": shutdown["reaped"], "providerDeliveryMeasured": False,
        "measurements": "prepared HTTP request through complete response, one connection per call",
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "node", "config", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hold-backlog", action="store_true",
                      help="Fill a disposable node with 54 pending effects and leave its dispatcher paused")
    mode.add_argument("--failure-limits", action="store_true",
                      help="Exercise fuel, memory, deadlines and postcommit cancellation with delivery held")
    mode.add_argument("--overlap", action="store_true", help="Race a query with each edit and explicitly retry the stale attempt")
    mode.add_argument("--concurrent-retry", action="store_true",
                      help="Run the overlapping workload with two competing requests per proven technical abort")
    mode.add_argument("--rollout", action="store_true",
                      help="Switch all six signed backends over retained results and pending effects across two restarts")
    args = parser.parse_args()
    run(args.inputs, args.node, args.config, args.output, overlap=args.overlap, hold_backlog=args.hold_backlog,
        failure_limits=args.failure_limits, concurrent_retry=args.concurrent_retry, switch=args.rollout)


if __name__ == "__main__":
    main()
