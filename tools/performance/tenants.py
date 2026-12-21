"""Concurrent public fixture principals on one bounded standalone node."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import copy
import json
from pathlib import Path
import tempfile
from threading import Lock

from tools.optimization_runner.fixtures import signed, write
from tools.optimization_runner.plans import TENANT
from .plan import file_id
from . import machine
from .campaign import verify_quiet
from .run import rpc, server


def identity(index):
    if not 1 <= index < 32:
        raise ValueError("invalid fixture tenant")
    return f"perftenant{index:02}", f"optimization-peer-{index:02}-public-local-fixture-token-v1"


def provision(directory, source, settings, peers):
    if not 1 <= peers < 32:
        raise ValueError("invalid peer count")
    for field in ("releaseEntries", "deployments"):
        settings["catalogs"][field] = max(settings["catalogs"][field], peers + 1)
    for index in range(1, peers + 1):
        tenant, token = identity(index)
        service = f"{tenant}/workloads"
        settings["credentials"].append({"subject": tenant, "token": token, "tenant": tenant, "role": "operator"})
        manifest = json.loads(source["manifest"].read_bytes())
        manifest["metadata"].update(tenant=tenant, name=service)
        manifest["component"]["world"] = f"{tenant}:benchmark/service@0.1.0"
        # Give each tenant its own WIT export. The fixed-width rename preserves
        # component section lengths, executable code and the shared business logic.
        original = (TENANT + ":benchmark").encode()
        namespace = (tenant + ":benchmark").encode()
        wasm = source["component"].read_bytes()
        if len(namespace) != len(original) or original not in wasm:
            raise ValueError("unexpected workload component identity")
        component = directory / f"{tenant}.wasm"
        component.write_bytes(wasm.replace(original, namespace))
        manifest["component"]["digest"] = file_id(component)
        contract, = json.loads(source["contracts"].read_bytes())["contracts"]
        contract["id"] = contract["id"].replace(TENANT, tenant, 1)
        contract["package_name"] = namespace.decode()
        interface, = contract["interfaces"]
        interface["id"] = contract["id"]
        del contract["digest"], interface["digest"]
        contract["interfaces"] = [signed(interface)]
        manifest["exports"] = [contract["id"]]
        contracts = directory / f"{tenant}-contracts.json"
        write(contracts, {"format_version": 1, "contracts": [signed(contract)]})
        deployment = json.loads(source["deployment"].read_bytes())
        deployment["metadata"].update(tenant=tenant, name=tenant)
        deployment["spec"].update(service=service, release=manifest["component"]["digest"])
        peer = {"component": component, "contracts": contracts, "manifest": directory / f"{tenant}-manifest.json",
                "deployment": directory / f"{tenant}-deployment.json",
                "credentials": {"tenant": tenant, "token": token}}
        write(peer["manifest"], manifest)
        write(peer["deployment"], deployment)
        yield peer


class Monitor:
    """Serialize access to the shared process log, never the RPCs."""
    def __init__(self, process):
        self.process, self.child = process, process.child
        self.lock = Lock()

    def poll(self):
        with self.lock:
            self.process.poll()

    def sample(self):
        with self.lock:
            return self.process.sample()

    def resources(self, before):
        with self.lock:
            return self.process.resources(before)

    def exited(self):
        with self.lock:
            return self.process.exited()


def compare(args, population):
    cpus, client = machine.split(machine.environment(args.output.parent))
    capsules = args.reference / "target/capsules"
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="peers-") as directory:
        with server(args.candidate, capsules, Path(directory), cpus=cpus, peers=population - 1,
                    enforce=args.enforce) as host, machine.affinity(client):
            for index in range(population):
                rpc(host, args.driver, "echo", 0, 2, warmup=1, peer=index)
            monitor = Monitor(host.owner)

            def send(index):
                instance = copy(host)
                instance.owner = monitor
                rate = 1200 if index == 0 else max(50, 600 // (population - 1))
                sample = rpc(instance, args.driver, "echo", rate, 2 * rate, warmup=16, peer=index)
                # Process counters cover all concurrent clients together.
                return {**sample, "peer": index, "population": population, "arm": host.arm}

            with ThreadPoolExecutor(max_workers=population) as pool:
                rows = list(pool.map(send, range(population)))
            verify_quiet(host)
            return rows
