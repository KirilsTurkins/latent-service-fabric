#!/usr/bin/env python3
"""Measure matched echo and counter calls in a fresh authenticated local Linux installation."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import native_vm_guest as guest
from tools.build_process_signals import owned_cancellation
from tools.native_runtime import configuration, lifecycle, verify
from tools.native_runtime.layout import Layout
from tools.native_transaction_metrics import ROUNDS, WARMUP, calls, changes, comparison, distribution, idle, io
from tools.native_transaction_metrics import store_size, timed
from tools.native_vm_counter import Counter
from tools.java_transaction_qualification import pending_controls as dispatch
from tools.phase2_operator_process import require, stopped_record
from tools.run_stateful_reference_workload import Operator
from tools.stateful_reference_pressure import Controls
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.run_native_vm import check_public_fixture, fresh_fixture
from tools.rust_capsule_project import fresh


def install(args, root):
    require(1024 <= args.port <= 65535, "unprivileged-loopback-port")
    policy = root / "publisher-policy.json"
    approved = guest.value(args.publisher_policy)
    guest.write(policy, approved)
    require(approved["purpose"] == "candidate", "test-candidate-only")
    # Use a private copy because the VM fixture installer sets its executable mode.
    helper = root / "fixture-helper"
    require(args.fixture_helper.is_file() and args.fixture_helper.stat().st_size <= 134217728, "fixture-size")
    shutil.copyfile(args.fixture_helper, helper)
    fixture = fresh_fixture(argparse.Namespace(**(vars(args) | {"fixture_helper": helper, "purpose": "candidate"})),
                            args.release_directory, policy, root, "admission")
    layout = Layout.local(root / "runtime")
    trust = verify.PublisherTrust(policy, args.trusted_root, args.verifier, True)
    with verify.release(args.release_directory, approved["version"], trust) as release:
        metadata = release.metadata
        lifecycle.install(layout, release, profile=configuration.LOCAL, port=args.port,
                          start=False, enable=False, upgrade=False, resume=False, acknowledge=True)
    plan = {"localDirectory": str(layout.prefix), "inputDirectory": str(root), "profile": configuration.EXTERNAL,
            "version": approved["version"], "packageDirectory": str(fixture / "package"),
            "packageEvidence": str(fixture / "evidence/index.json"), "counterFixture": str(fixture / "counter"),
            "admissionPolicy": str(fixture / "policy.json")}
    counter = Counter(plan, guest)
    check_public_fixture(fixture / "counter", guest.digest(counter.example / "component.wasm"))
    node = guest.value(counter.node)
    trust_path = counter.config / "admission-policy.json"
    guest.write(trust_path, guest.value(fixture / "policy.json"))
    node["supplyChain"] = {"mode": "enforced", "policyFile": str(trust_path)}
    node["execution"].update(maximumCpuFuel=2000000000, maximumWallTimeMillis=120000, maximumLogBytes=16384)
    counter.replace_node(node)
    return layout, counter, {key: metadata[key] for key in ("archive", "engine", "sourceCommit", "target", "version")}


class Session:
    def __init__(self, layout, counter, cancellation):
        self.counter = counter
        self.binary = (counter.current / "bin/latentd").resolve(strict=True)
        self.identity = file_identity(self.binary)
        self.layout = layout
        self.store = layout.data / "state/transaction-state.redb"
        self.client = Operator(counter.current / "bin/latent", counter.root, cancellation, time.monotonic() + 1200)
        self.client.evidence = Controls(counter.root)
        self.token = guest.value(counter.operator)["profiles"][0]["token"]
        self.node_id = guest.value(counter.node)["nodeId"]
        self.runs = []

    @contextmanager
    def open(self, label):
        if self.runs:
            time.sleep(6)  # let the previous process's admission clock lease elapse
        start = time.monotonic_ns()
        node = connect(self.client, self.binary, self.counter.config, self.counter.node,
                       "examples", label, startup_timeout=120, token=self.token, node_id=self.node_id)
        try:
            row = {"stage": label, "readyNs": time.monotonic_ns() - start, "node": node.reported_identity}
            probe = Probe(node, self.identity)
            yield row, probe
        finally:
            elapsed, _ = timed(stop, self.client, node)
            stopped_record(node)
        row.update(stopNs=elapsed, clean=True, reaped=True)
        self.runs.append(row)
        guest.write(self.counter.root / (label + ".json"), row)

    def sample(self, probe):
        return idle(self.client, probe, self.node_id)

    def echo(self, label, retained):
        # Both measured runs begin on a new process with the same echo already published.
        with self.open(label) as (row, probe):
            row["startIdle"] = self.sample(probe)
            samples = []
            baseline = io(probe.pid)
            for index in range(WARMUP + ROUNDS):
                duration, _ = timed(guest.invoke, self.counter.plan, retained, f"{label}-{index}")
                if index == 0:
                    row["firstCallNs"] = duration
                if index >= WARMUP:
                    samples.append(duration)
            row["ioIncludingWarmup"] = changes(baseline, io(probe.pid))
            row["echo"] = distribution(samples)
            row["endIdle"] = self.sample(probe)

    def provision(self):
        with self.open("publish-echo"):
            echo = guest.publish(self.counter.plan)
        self.echo("stateless", echo)
        self.counter.configure()
        prepared = lifecycle.prepare_state_roots(self.layout)
        require(prepared["createdStoreRoot"] and prepared["createdCheckpointRoot"], "fresh-counter-storage")
        with self.open("publish-counter"):
            counter = self.counter.publish()
        self.echo("state-enabled", echo)
        time.sleep(6)  # stopped host inspection acquires the same clock lease
        hosts = self.counter.inspect(counter)
        with self.open("deploy-counter"):
            self.counter.deploy(counter, hosts)
        self.counter.replace_node(self.counter.active(counter))
        with self.open("create-counter"):
            self.counter.create(counter, result_rows=WARMUP + ROUNDS)
        return echo, counter


def value(invocation, selected, expected):
    result = invocation["result"]
    payload = result["value"]["payload"]
    require(invocation["publicationId"] == selected["publication"]
            and invocation["componentDigest"] == selected["componentDigest"] and result["kind"] == "success"
            and payload["encoding"] == "base64" and len(payload["data"]) <= 128
            and json.loads(base64.b64decode(payload["data"], validate=True)) == [{"ok": str(expected)}],
            "counter-response-or-publication")


def update(counter, selected, index):
    name = f"workload-{index}"
    counter.record(name, [1, False])
    elapsed, original = timed(counter.execute, name)
    command = original["command"]
    require(not original["replayed"] and command["metadataDurable"] and command["applicationStateCommitted"]
            and command["outcome"] == "COMMAND_OUTCOME_COMMITTED", "counter-first-commit")
    value(original["invocation"], selected, index + 1)
    replay_ns, replay = timed(counter.execute, name)
    require(replay["replayed"] is True and counter.identity(replay["command"]) == counter.identity(command),
            "counter-original-replay")
    counter_version = command["commit"]["committedVersion"]["data"]
    query_ns, query = timed(counter.execute, "query", counter_version)
    value(query["invocation"], selected, index + 1)
    return counter_version, {"commit": elapsed, "replay": replay_ns, "query": query_ns}


def at_capacity(session, selected, minimum):
    """Use one new key once, then inspect that original key and the last durable edit."""
    counter = session.counter
    counter.record("excess", [1, False])
    denied_ns, denied = timed(lambda: counter.call(*counter.request("excess"), user=True, codes=(4,), full=True))
    require(denied["category"] == "platform-failure" and denied["outcomeKnown"] is True
            and denied["error"]["code"] == "resource-exhausted", "counter-full-result-ledger")
    lookup_ns, lookup = timed(lambda: counter.call("transaction", "lookup", *counter.authority(selected),
                              "--operation", "update", "--client-key", "counter-excess", user=True, codes=(6,), full=True))
    require(lookup["category"] == "not-found" and lookup["outcomeKnown"] is True, "overflow-command-created")
    read_ns, query = timed(counter.execute, "query", minimum)
    value(query["invocation"], selected, ROUNDS + WARMUP)
    previous_ns, original = timed(counter.lookup, selected, f"workload-{ROUNDS + WARMUP - 1}")
    require(original["commit"]["committedVersion"]["data"] == minimum, "full-original-lookup")
    status_ns, status = timed(dispatch.inspect_dispatcher, session.client)
    require(status["pendingEffects"] == "0" and not status["pendingControl"], "unexpected-counter-work")
    pause_ns, _ = timed(lambda: dispatch.control_dispatcher(session.client, "pause", "full-counter-pause",
                                                            operator_subject="installation-operator"))
    dispatch.drained_dispatcher(session.client)
    elapsed, report = timed(counter.call, "state", "inspect", *counter.authority(selected))
    namespace = report["namespace"]
    require(namespace["commandCount"] == namespace["quota"]["resultRows"] == str(ROUNDS + WARMUP)
            and namespace["pendingEffectCount"] == "0", "counter-query-or-replay-wrote-command")
    return {"commands": int(namespace["commandCount"]), "quota": namespace["quota"],
            "encodedStateBytes": int(namespace["encodedStateBytes"]), "refusal": denied["error"]["code"],
            "ns": {"refusal": denied_ns, "absent": lookup_ns, "lastCommitLookup": previous_ns, "query": read_ns,
                   "status": status_ns, "pauseAndAuditLookup": pause_ns, "namespace": elapsed}}


def measure(session, selected):
    counter = session.counter
    with session.open("active") as (row, probe):
        row["prepareNs"], _ = timed(counter.prepare, selected)
        row["startIdle"] = session.sample(probe)
        row["startStore"] = store_size(session.store)
        before = io(probe.pid)
        rounds = []
        for index in range(WARMUP + ROUNDS):
            minimum, timings = update(counter, selected, index)
            if index == 0:
                row["firstCallNs"] = timings
            if index >= WARMUP:
                rounds.append(timings)
        row["ioIncludingWarmup"] = changes(before, io(probe.pid))
        row["rounds"] = {name: distribution([sample[name] for sample in rounds]) for name in rounds[0]}
        row["endIdle"] = session.sample(probe)
        row["cells"] = calls(row, 2 * (WARMUP + ROUNDS))
        row["atCapacity"] = at_capacity(session, selected, minimum)
        row["afterRefusal"] = session.sample(probe)
        row["finalStore"] = store_size(session.store)
    with session.open("recovered") as (row, probe):
        row["queryNs"], reply = timed(counter.execute, "query", minimum)
        value(reply["invocation"], selected, WARMUP + ROUNDS)
        row["store"] = store_size(session.store)
        row["endIdle"] = session.sample(probe)


def run(args):
    require(sys.platform == "linux" and os.geteuid() != 0, "nonroot-linux-only")
    require(not args.output.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
            "choose-a-private-output-outside-the-checkout")
    os.umask(0o077)
    root = fresh(args.output.absolute())
    layout, counter, metadata = install(args, root)
    with owned_cancellation() as cancellation:
        session = Session(layout, counter, cancellation)
        echo, selected = session.provision()
        measure(session, selected)
    release = {"native": metadata, "executable": session.identity, "echo": echo, "counter": selected}
    report = {"schemaVersion": "latent.native.transaction-workload.v1", "release": release,
              "enabledMinusStateless": comparison(session.runs), "profile": "local-installed-synthetic-trust", "kernel": platform.release(),
              "architecture": platform.machine(), "availableCpus": len(os.sched_getaffinity(0)),
              "rounds": ROUNDS, "warmup": WARMUP, "boots": session.runs,
              "unavailable": ["per-call storage flush time", "guest allocator bytes", "power loss"]}
    guest.write(root / "summary.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("fixture-helper", "publisher-policy", "release-directory", "trusted-root", "verifier", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
