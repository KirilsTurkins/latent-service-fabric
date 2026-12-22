"""Own the servers, control-plane fixtures and independent load generators."""
from __future__ import annotations

import contextlib
import os
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace

from tools import run_optimization_benchmarks as harness
from tools.optimization_runner import fixtures
from tools.optimization_runner.plans import SERVICES, TENANT, TOKEN
from . import machine
from .plan import CONTROL, LOAD, ROOT, RPC
from .windows import NS, Offer, window


@contextlib.contextmanager
def server(source: Path, capsules: Path, directory: Path, *, native=False, web=False, churn=False,
           enforce=False, cpus=None, options=None, peers=0, profile="release", target=None, env=None,
           binaries=None, web_profile=None, dormant=0):
    population = None
    if dormant and (native or not web or not peers):
        raise ValueError("dormant comparison requires a mixed service node")
    target = target or source / "target"
    control, binary = ((binaries or target / profile) / name for name in ("latent", "latentd"))
    arm = "native" if native else "lsf"
    if native:
        command = [str(target / profile / "optimization-native"), "--listen", "127.0.0.1:0",
                   "--token", TOKEN, "--tenant", TENANT, "--services", ",".join(SERVICES),
                   "--concurrency", "4"]
    else:
        config = directory / "node.json"
        settings = fixtures.node_configuration(directory / "data")
        if options:
            options(settings)
        if web:
            from . import http
            packages = [http.materialize(capsules, directory / "fixtures", settings)]
            if web_profile:
                settings["httpIngress"]["transport"] = web_profile
                http.sign(ROOT / "tools/native-fixture/target/release/latent-native-vm-fixture",
                          packages[0], settings, directory)
            if peers:
                from .tenants import provision
                rpc_inputs = fixtures.materialize(capsules / "optimization/optimization-capsule.wasm",
                                                  directory / "rpc-inputs")
                packages.extend(provision(directory, rpc_inputs[0], settings, peers))
        else:
            packages = fixtures.materialize(capsules / "optimization/optimization-capsule.wasm",
                                            directory / "fixtures")
            if not churn:
                packages = packages[:1]
            if peers:
                from .tenants import provision
                packages.extend(provision(directory, packages[0], settings, peers))
        if dormant:
            from . import density
            population = density.prepare(directory, packages, settings, dormant)
        fixtures.write(config, settings)
        config.chmod(0o600)
        harness.seed(binary, control, config, packages, directory, dormant=dormant)
        if web_profile:
            # The signed admission clock floor survives the seed process.
            time.sleep(6)
        command = [str(binary), "serve", "--config", str(config)]
    with machine.node_group(enforce) as group:
        # Charge the image read to the launcher in both arms, including the first run.
        harness.digest(Path(command[0]))
        with machine.launch(group, cpus):
            environment = {k: v for k, v in os.environ.items() if not k.startswith("LSF_STAGE_")}
            owner = harness.OwnedProcess(command, directory / "server.log", f"{arm}-server", 3600, ROOT,
                                         env={**environment, **(env or {})})
        try:
            event = owner.ready()
            address = harness.endpoint(event)
            instance = SimpleNamespace(arm=arm, owner=owner, path=directory, address=address,
                                       group=group, control=control, ordinal=0)
            if not native:
                instance.config = fixtures.cli_config(directory, address, "measured-client.json")
                harness.ready_node(control, instance.config, directory, "measured")
                if web:
                    http.attach(instance, event["record"], web_profile)
            instance.ready_ns = time.monotonic_ns() - owner.started_ns
            instance.population = population
            if population:
                density.verify(instance, packages[-1]["credentials"], population, "initial")
            yield instance
            if population:
                density.verify(instance, packages[-1]["credentials"], population, "final")
            owner.stop()
        finally:
            owner.close()


def rpc_offers(path, plan):
    warm = set()
    with path.open("rb") as stream:
        for record in stream:
            if len(record) > 16384:
                raise ValueError("oversized record")
            row = json.loads(record)
            phase, index = row["phase"], int(row["index"])
            if (row["schema"] != "latent.optimization.attempt.v1"
                    or row["activation_id"] != f'{plan["run_id"]}-{phase}-{index}'
                    or row["service"] != plan["services"][index % len(plan["services"])]
                    or (row["outcome"] == "success" and row["semantic_match"] is not True)):
                raise ValueError("mismatched result")
            if phase == "warmup" and index not in warm and 0 <= index < plan["warmup_attempts"]:
                if row["outcome"] != "success" and plan["budget_millis"] >= 1000:
                    raise ValueError("warm-up failed with " + row["outcome"])
                warm.add(index)
                continue
            if phase != "measured" or len(warm) != plan["warmup_attempts"]:
                raise ValueError("bad warm-up inventory")
            start, deadline = int(row["scheduled_nanos"]), int(row["deadline_nanos"])
            if deadline != start + plan["budget_millis"] * 1_000_000:
                raise ValueError("changed request budget")
            yield Offer(index, start, None if row["dispatch_nanos"] is None else int(row["dispatch_nanos"]),
                        int(row["completed_nanos"]), deadline, row["outcome"])


def rpc(server, client: Path, case: str, rate: int, count: int, *, warmup=300, burst=1, keep=None, peer=0):
    control = RPC[case] if case in RPC else CONTROL[case]
    limits = LOAD["warm_objective_us"]
    if not 0 < count <= 30_000 or not 0 <= warmup <= 1000 or not 0 <= rate <= LOAD["max_rate"]:
        raise ValueError("out of range")
    if rate and count > 80 * rate:
        raise ValueError("window longer than 80s")
    server.ordinal += 1
    run_id = f"w{server.ordinal:06}"
    plan = {**control, "warmup_attempts": warmup, "measured_attempts": count,
            "maximum_output_bytes": 8 * 1024**2 + (count + warmup) * 16384}
    credential = TOKEN
    if peer:
        from .tenants import identity
        tenant, credential = identity(peer)
        plan.update(tenant=tenant, services=[f"{tenant}/workloads"],
                    contract=control["contract"].replace(TENANT, tenant, 1))
        run_id = f"peer{peer}-{run_id}"
    if rate:
        plan.update(schema="latent.optimization.client-plan.v2", concurrency=LOAD["max_outstanding"],
                    schedule={"mode": "paced", "interval_nanos": NS // rate, "burst": burst})
    with tempfile.TemporaryDirectory(dir=server.path) as scratch:
        dest = keep or Path(scratch) / case
        anchor = machine.sample(server.owner, server.group)
        harness.batch({"id": case, "client_plan": plan}, run_id, server.arm, server.address,
                      server.owner, client, dest, dest.parent, credential=credential)
        usage = machine.delta(anchor, machine.sample(server.owner, server.group))
        result = window(rpc_offers(dest / "client/attempts.jsonl", {**plan, "run_id": run_id}),
                        count, rate, limits.get(case, 5000), burst=burst)
        resources = json.loads((dest / "resources.json").read_bytes())["client"]
        start, stop = resources["before"], resources["after"]
        result["driver"] = {k: int(stop[k]) - int(start[k]) for k in ("cpu_user_ticks", "cpu_system_ticks")}
        result["driver"]["peak_rss_bytes"] = int(resources["peak_rss_bytes"])
        result.update(case=case, server=usage, warmup=warmup, burst=burst)
        return result
