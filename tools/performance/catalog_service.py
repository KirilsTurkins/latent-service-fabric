"""Exercise actual RPC dispatch after the catalog collector has reopened and shut down."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import secrets
import socket
import tempfile
import time
from types import SimpleNamespace

from . import installed, installed_calls, machine
from .plan import file_id, RPC


def release(echo, index):
    name = b"latent.scale.identity.v1"
    suffix = bytes([0, len(name) + 5, len(name)]) + name + index.to_bytes(4, "little")
    return "sha256:" + hashlib.sha256(echo.read_bytes() + suffix).hexdigest()


def fixture(root, config, folder, component):
    if config["dataDirectory"] != "data" or config["nodeId"] != "catalog-comparison":
        raise ValueError("unexpected catalog configuration")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        bind = "127.0.0.1:" + str(reservation.getsockname()[1])
    credential = {"token": secrets.token_hex(24), "tenant": "examples"}
    config.update(dataDirectory=str(root / "data"), bind=bind,
                  credentials=[{**credential, "subject": "catalog-examples", "role": "operator"}])
    profile = {**credential, "name": "operator", "endpoint": "http://" + bind,
               "connectTimeoutMillis": 2000, "rpcTimeoutMillis": 60000}
    installed.write(folder / "node.json", config)
    installed.write(folder / "operator.json", {"formatVersion": 1, "defaultProfile": "operator", "profiles": [profile]})
    return SimpleNamespace(path=folder, settings=config, state=False, deployed={"componentDigest": component})


def update(server, target):
    value = installed.call(server.control, server.fixture, ["deployment", "get", target])
    current = value["deployment"]
    deployment = current["manifest"]
    spec = deployment["spec"]
    if spec["release"] != server.fixture.deployed["componentDigest"] or spec["route"] != {"weight": 1}:
        raise ValueError("unexpected deployment")
    spec.update(publication=current["publication"]["id"], route={"weight": 3})
    started = time.monotonic_ns()
    installed.call(server.control, server.fixture, [
        "deployment", "apply", "-", "--expected-generation", current["generation"]],
        payload=json.dumps(deployment).encode(), timeout=70)
    return started, time.monotonic_ns()


def calls(server, client, plan, name, count, *, audit=True):
    # The catalog has one control worker. Check idleness outside the mutation
    # window so a second control RPC cannot contend with the writer.
    if audit:
        trial = installed_calls.batch(server, client, name, plan, count)
        rows = server.fixture.path / name / "client/attempts.jsonl"
    else:
        rows, _, trial = installed_calls.window_calls(server, client, name, plan, count)
    pins = set()
    refused = Counter()
    with rows.open("rb") as stream:
        for record in stream:
            row = json.loads(record)
            if row["outcome"] == "platform-failure" and row["rpc_received"] and not audit:
                refused[row["code"]] += 1
                continue
            response = row["response"]
            if (not response or not row["rpc_received"] or row["semantic_match"] is not True
                    or response["release_digest"] != server.fixture.deployed["componentDigest"]):
                raise ValueError(f"{name} invalid catalog response {trial['outcomes']}")
            pins.add((int(response["route_generation"]), response["revision_id"]))
    if (not pins and sum(refused.values()) != count) or any(not revision for _, revision in pins):
        raise ValueError("missing catalog pin")
    return {**trial, "pins": sorted(pins), "refusals": dict(refused)}


def verify_pins(result):
    before, after = result["warm"]["pins"], result["after"]["pins"]
    if (len(before) != 1 or len(after) != 1 or after[0][0] != before[0][0] + 1
            or before[0][1] == after[0][1] or result["cold"]["pins"] != before
            or any(pin not in before + after for window in result["during"] for pin in window["pins"])):
        raise ValueError("wrong revision for catalog generation")


def exercise(args, root, echo):
    config = json.loads((args.output / "reopen/catalog.json").read_bytes())["configuration"]
    service = "scale-shared" if args.shape == "shared" else "scale-000001"
    component = release(echo, 1)
    target = "scale-000001"
    plan = {**RPC["echo"], "tenant": "examples", "services": [service], "contract": "examples:echo/api@0.1.0",
            "payload": ["route-control"], "route": target, "budget_millis": 4000}
    node = args.runtime.resolve(strict=True) / "latentd"
    client = args.client.resolve(strict=True)
    cpus, client_cpus = machine.split(machine.environment(args.output))
    result = {"runtime": file_id(node), "client": file_id(client), "route": target, "component": component}
    with tempfile.TemporaryDirectory(dir=root, prefix="service-") as work:
        selected = fixture(root, config, Path(work), component)
        with installed.serve(node, node.with_name("latent"), selected, enforce=args.enforce,
                             cpus=cpus, client_cpus=client_cpus, ready_seconds=120) as server:
            measure(server, client, plan, 512 if args.profile == "full" else 16, result)
    return result


def measure(server, client, plan, count, result):
    target = plan["route"]
    result["readyNs"] = server.startup_ns
    result["cold"] = calls(server, client, plan, "first", 1)
    result["firstResponseNs"] = result["cold"]["first_response_ns"]
    if result["firstResponseNs"] is None or result["firstResponseNs"] < result["readyNs"]:
        raise ValueError("missing first response observation")
    result["warm"] = calls(server, client, plan, "warm", count)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(update, server, target)
        windows = []
        for index in range(120):
            windows.append(calls(server, client, plan, f"updating-{index}", count, audit=False))
            if future.done():
                break
        started, finished = future.result(timeout=75)
    result["updateNs"] = finished - started
    result["during"] = windows
    result["after"] = calls(server, client, plan, "updated", count)
    verify_pins(result)
    result["peakRssBytes"] = machine.sample(server.owner, server.group)["peak_rss_bytes"]
