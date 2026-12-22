"""Measure verified OCI delivery, a live revision change and a durable rollback."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from pathlib import Path
import tempfile
import time

from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_canary import invoke, rollback_target
from tools.phase2_operator_process import (Client, read_json, require, write_candidate_manifest,
                                           write_json, write_selected_deployment)
from tools.phase2_operator_scenario import (change, configure_node, connect, receipt, route, stop)
from tools.run_phase2_operator_workflow import inventory, registry_profile
from . import catalog_changes, installed, registry
from .plan import file_id
from .registry_link import shape


@contextmanager
def timed(results, key):
    start = time.monotonic_ns()
    yield
    results[key] = time.monotonic_ns() - start


def seed(cli, directory, fixture, origin, ca, cancel, deadline):
    directory.mkdir()
    client = Client(cli, directory, cancel, deadline)
    profile = registry_profile(directory, origin, ca)
    components, blobs = {}, {}
    for name in ("blue", "green"):
        source = fixture / name
        package = source / "package"
        summary = client.call("package", "inspect", package)["data"]
        components[name] = summary["componentDigest"]
        blobs[name] = set(inventory(package).values())
        client.call("package", "push", package, "--registry-profile", profile, "--reference", name,
                    "--evidence-index", source / "evidence/index.json", "--evidence-root", source / "evidence")
    require(components["blue"] != components["green"] and blobs["blue"] & blobs["green"],
            "need distinct components and a shared layer")
    return profile, components, len(blobs["blue"] & blobs["green"])


def select(client, manifest, name):
    if name == "blue":
        snapshot = client.call("deployment", "get", "blue", "--operation-snapshot", codes=(6,))["data"]
        result = client.call("deployment", "apply", manifest, "--operation-id", "apply-blue",
                             "--expected-state-version", snapshot["stateVersion"], "--expected-generation", "0")
        return receipt(result, "apply-blue"), None
    base = client.call("deployment", "get", "blue")["data"]["deployment"]
    candidate = write_candidate_manifest(manifest, client.directory / "candidate.json", 1000)
    result = client.call("rollout", "start", "switch", "--base", "blue",
                         "--expected-base-generation", base["generation"], "--candidate", candidate,
                         "--weights", "1000,10000", "--operation-id", "start-green", "--expected-revision", "0")
    started = receipt(result, "start-green")
    target = rollback_target(client, "switch", started)
    advanced = change(client, "advance", "switch", started["revision"], "set-green", "--next-step", "1")
    return receipt(advanced, "set-green"), target


def check(client, metadata, ticket, digest, key):
    pin = invoke(client, metadata, client.directory / "invoke.json", "delivery-" + key)
    require(pin["releaseDigest"] == digest and pin["routeGeneration"] == ticket["routeGeneration"],
            "wrong registry deployment")


def usage(client):
    import resource
    # Only the CLI children have exited in this window. The node and Zot
    # remain alive and the relay is a thread in this harness.
    work = resource.getrusage(resource.RUSAGE_CHILDREN)
    pid = client.node.owner.process.pid
    io = Path(f"/proc/{pid}/io").read_text("ascii")
    values = dict(line.split(": ", 1) for line in io.splitlines())
    return dict(cli_cpu_us=round((work.ru_utime + work.ru_stime) * 1_000_000),
                cli_input_blocks=work.ru_inblock, cli_output_blocks=work.ru_oublock,
                node_read_bytes=int(values["read_bytes"]), node_write_bytes=int(values["write_bytes"]),
                node_read_chars=int(values["rchar"]), node_write_chars=int(values["wchar"]))


def delta(after, before):
    return {key: value - before[key] for key, value in after.items()}


def deploy(client, fixture, meta, name, digest, profile, link):
    stages = {}
    source = fixture / name
    package, evidence = source / "package", source / "evidence"
    before, initial = link.snapshot(), usage(client)
    with timed(stages, "to_reply"):
        if profile:
            package, evidence = client.directory / name, client.directory / (name + "-evidence")
            with timed(stages, "download"):
                result = client.call("package", "pull", "--registry-profile", profile, "--reference", name,
                                     "--output-dir", package, "--evidence-output", evidence)
                transfer = result["data"]["transfer"]
                require(transfer["packageExported"] and transfer["evidenceExported"]
                        and transfer["registryCleanupConfirmed"] and not transfer["uncertainDigest"],
                        "incomplete registry export")
        with timed(stages, "verify"):
            client.call("--tenant", meta["tenant"], "package", "verify", package,
                        "--evidence-index", evidence / "index.json", "--evidence-root", evidence,
                        "--policy", fixture / "policy.json")
        with timed(stages, "publish"):
            result = client.call("release", "publish-package", package, "--evidence", evidence / "index.json",
                                 "--operation-id", "publish-" + name, "--expected-generation", "0")
            require(result["outcomeKnown"] and result["data"]["release"]["digest"] == digest,
                    "published selection differs")
            publication = result["data"]["operation"]["publication"]["id"]
        with timed(stages, "route"):
            manifest = write_selected_deployment(source / "deployment.json", client.directory / (name + ".json"),
                                                 publication)
            ticket, target = select(client, manifest, name)
        with timed(stages, "first"):
            check(client, meta, ticket, digest, name)
    after, work = link.snapshot(), usage(client)
    staged = 0
    for folder, original in ((package, source / "package"), (evidence, source / "evidence")):
        files = inventory(folder)
        require(files == inventory(original), "changed transport bytes")
        staged += sum((folder / path).stat().st_size for path in files)
    return dict(ns=stages, link=delta(after, before), usage=delta(work, initial),
                input_bytes=staged), ticket, target


def trial(bin_dir, folder, cancel, deadline, fixture, meta, digests, profile, link):
    settings = folder / "node"
    settings.mkdir()
    client = Client(bin_dir / "latent", folder, cancel, deadline)
    tenant = meta["tenant"]
    config = configure_node(settings, fixture, tenant)
    write_json(folder / "invoke.json", meta["input"])
    binary = bin_dir / "latentd"
    phases = {}
    with timed(phases, "startup"):
        node = connect(client, binary, settings, config, tenant, 1)
    try:
        initial, _, _ = deploy(client, fixture, meta, "blue", digests["blue"], profile, link)
        update, current, generation = deploy(client, fixture, meta, "green", digests["green"], profile, link)
        with timed(phases, "rollback"):
            result = change(client, "rollback", "switch", current["revision"], "rollback-blue",
                            "--target-generation", generation)
            rolled = receipt(result, "rollback-blue")
            require(rolled["state"].endswith("ROLLED_BACK") and
                    int(rolled["routeGeneration"]) > int(current["routeGeneration"]), "rollback receipt")
            check(client, meta, rolled, digests["blue"], "rollback")
        traffic, receipts = (catalog_changes.trace(client, meta, rolled, digests)
                             if profile is None else ([], {}))
        stable = route(client)
        stop(client, node)
        # Keep the original enforced authority's restart clock floor.
        time.sleep(5.1)
        with timed(phases, "reopen"):
            node = connect(client, binary, settings, config, tenant, 2)
        require(stable == route(client), "route lost at restart")
        saved = client.call("rollout", "operation", "switch", "rollback-blue")["data"]["receipt"]
        require(saved == rolled, "lost rollback receipt")
        if receipts:
            catalog_changes.recovered(client, receipts)
        with timed(phases, "reopened_call"):
            check(client, meta, receipts.get("trace-delete", rolled), digests["blue"], "reopen")
        stop(client, node)
    finally:
        client.node = None
        node.close()
    return dict(blue=initial, green=update, ns=phases, component=digests, traffic=traffic,
                binary=file_id(binary), cli=file_id(bin_dir / "latent"))


def compare(args):
    meta = read_json(args.fixture / "fixture.json")
    require(not meta["publicationWorkflow"] and int(meta["proofAgeExpiresAtUnixSeconds"]) > time.time() + 240,
            "fresh operator fixture required")
    results = []
    deadline = time.monotonic() + 240
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp, owned_cancellation() as cancel:
        root = Path(temp)
        with registry.running(args.peer, root) as (origin, peer), shape(origin) as (limited, link):
            profile, digests, shared = seed(args.reference / "latent", root / "push", args.fixture,
                                            origin, root / "ca.der", cancel, deadline)
            shaped = root / "slow"
            shaped.mkdir()
            slow = registry_profile(shaped, limited, root / "ca.der")
            for mode, selected in (("local", None), ("loopback", profile), ("limited", slow)):
                for side in ("reference", "candidate", "candidate", "reference"):
                    require(peer.poll() is None, "registry exited")
                    with tempfile.TemporaryDirectory(dir=root) as run:
                        record = trial(getattr(args, side), Path(run), cancel, deadline, args.fixture,
                                       meta, digests, selected, link)
                    results.append(dict(side=side, mode=mode, **record))
                    print(mode, side, *(record[k]["ns"]["to_reply"] // 1000 for k in ("blue", "green")),
                          record["ns"]["rollback"] // 1000, flush=True)
    return dict(shared_files=shared, trials=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "candidate", "fixture", "peer", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    require(all(p.is_absolute() for p in vars(args).values()), "supply absolute paths")
    installed.write(args.output, compare(args))


if __name__ == "__main__":
    main()
