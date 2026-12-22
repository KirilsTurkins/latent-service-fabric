"""Installed command and fresh query trials with an independent reopen audit."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import time

from . import installed, machine, state_model
from .counter import STATE, prepare
from .plan import fingerprint
from .windows import capacity

MIXED_RATE = 40
SEARCH = {"low": 10, "hint": 55, "high": 350}


def inspect(server):
    fixture = server.fixture
    data = installed.call(server.control, fixture, [
        "state", "inspect", "--namespace", "transactional-aggregate", "--incarnation", "1",
        "--authorization-publication", fixture.deployed["publication"]])["namespace"]
    return {"status": data["status"], **{key: int(data[key]) for key in
            ("commandCount", "encodedStateBytes", "generation", "pendingEffectCount")}}


def send(server, driver, mode, count, rate, *, audit=False):
    fixture = server.fixture
    token = installed.read(fixture.source / "transaction-caller.json")["profiles"][0]["token"]
    plan = dict(address=fixture.settings["bind"], token=token, component=fixture.deployed["componentDigest"],
                publication=fixture.deployed["publication"], mode=mode, offers=count, rate=rate, verify=audit)
    completed = subprocess.run([driver], input=json.dumps(plan).encode(), timeout=195, capture_output=True)
    if completed.returncode != 0 or len(completed.stdout) > 2 * 1024**2 + 1:
        raise ValueError("counter driver failed or returned oversized data")
    return json.loads(completed.stdout)


class Trial:
    def __init__(self, source, folder, node, control, driver, *, cpus, client_cpus, enforce=True, engine=None):
        self.engine = engine
        self.source, self.folder = source, folder
        self.node, self.control, self.driver = node, control, driver
        self.placement = dict(enforce=enforce, cpus=cpus, client_cpus=client_cpus)

    def sample(self, mode, count, rate, *, audit=False, diagnostic=None, diagnostic_stride=1):
        started = time.monotonic_ns()
        with tempfile.TemporaryDirectory(dir=self.folder) as temporary:
            from .product import select
            fixture = installed.clone(self.source, Path(temporary), state=True)
            select(fixture, self.engine)
            steps = (self.node, self.control, fixture)
            with installed.serve(*steps, **self.placement, diagnostic=diagnostic,
                                 diagnostic_stride=diagnostic_stride) as server:
                prepare(server)
                initial = inspect(server)
                if (initial["generation"], initial["commandCount"], initial["pendingEffectCount"]) != (1, 0, 0):
                    raise ValueError("requires an empty protected namespace")
                prepared = time.monotonic_ns()
                before = machine.sample(server.owner, server.group)
                rows = send(server, self.driver, mode, count, rate)
                after = machine.sample(server.owner, server.group)
                end = time.monotonic_ns()
                result = state_model.measure(rows, mode, count, rate)
                namespace = inspect(server)
                result.update(mode=mode, server=machine.delta(before, after), namespace=namespace,
                              startup_ns=server.startup_ns, preparation_ns=prepared - started - server.startup_ns,
                              warmup_and_driver_ns=end - prepared - result["elapsed_ns"],
                              workload=fingerprint([fixture.identity, fixture.settings["state"]["store"],
                                                    STATE, mode, MIXED_RATE, SEARCH]),
                              file_bytes=(fixture.path / "data/state/transaction-state.redb").stat().st_size)
                state_model.check_history(result, rows, namespace)
            if audit and (result["stable"] or result["useful"] == count):
                # The anti-rollback floor applies to the restarted test node too.
                time.sleep(5.1)
                with installed.serve(*steps, **self.placement) as server:
                    prepare(server)
                    recovered = send(server, self.driver, mode, count, rate, audit=True)
                    result["audit"] = state_model.verify(rows, namespace, recovered, inspect(server))
        result["retire_and_audit_ns"] = time.monotonic_ns() - end
        return result

    def contention(self, count):
        with tempfile.TemporaryDirectory(dir=self.folder) as temporary:
            from .product import select
            fixture = installed.clone(self.source, Path(temporary), state=True)
            select(fixture, self.engine)
            with installed.serve(self.node, self.control, fixture, **self.placement) as server:
                prepare(server)
                observed = send(server, self.driver, "contention", count, 1)
                return state_model.contention(observed, count, inspect(server))

    def recovery(self):
        with tempfile.TemporaryDirectory(dir=self.folder) as temporary:
            from .product import select
            fixture = installed.clone(self.source, Path(temporary), state=True)
            select(fixture, self.engine)
            steps = (self.node, self.control, fixture)
            with installed.serve(*steps, **self.placement) as server:
                prepare(server)
                lost = send(server, self.driver, "recovery", 1, 1)
                before = inspect(server)
            time.sleep(5.1)
            with installed.serve(*steps, **self.placement) as server:
                prepare(server)
                rows = send(server, self.driver, "recovery", 1, 1, audit=True)
                return state_model.lost_reply(lost, before, rows, inspect(server))

    def commands(self):
        def probe(rate):
            return self.sample("commands", STATE["command_window"], rate)
        search = capacity(probe, **SEARCH)
        if search["status"] == "bracketed":
            # Use a fresh matched repeat of the selected rate for reconciliation.
            replay = self.sample("commands", STATE["command_window"], search["stable_rate"], audit=True)
            search["verified"] = replay
            if not replay["stable"] or "audit" not in replay:
                search["status"] = "unstable"
        return search

    def mixed(self):
        return self.sample("mixed", STATE["mix_window"], MIXED_RATE, audit=True)
