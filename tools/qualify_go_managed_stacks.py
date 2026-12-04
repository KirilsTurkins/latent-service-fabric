"""Qualify physical Go stack spans with ordinary workers and package initialization."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from tools.build_process_signals import owned_cancellation
from tools.go_capsule_build import build
from tools.go_capsule_project import create
from tools.go_guest.stacks import PROFILE
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.go_standard_http_node import runtime_grants
from tools.qualify_go_node_stop import configuration
from tools.qualify_installed_go_smtp import RUNTIME_LIMITS
from tools.qualify_go_runtime_costs import idle
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision

LIMITED = 768 * 1024
WIDER = 4 * 1024**2
VARIANTS = {
    "limited": (LIMITED, 0, ("plain", "one", "reuse", "aggregate", "plain")),
    "wider": (WIDER, 0, ("plain", "one", "aggregate", "reuse", "plain")),
    "limited-initializer": (LIMITED, 4, ("plain", "plain")),
    "wider-initializer": (WIDER, 4, ("plain", "one", "plain")),
}
# Sum the bytes retained in every original recursive frame of one worker.
CHECKSUM = sum((index + depth) % 256 for depth in range(22) for index in range(0, 8192, 257))


def build_variant(destination, native, offline_cache, limit, initial_workers):
    project = create(destination / "project", "greeting", runtime_profile=PROFILE)
    source = (ROOT / "tools/fixtures/go-managed-stacks/main.go").read_bytes()
    declaration = b"const initialWorkers = 0"
    require(source.count(declaration) == 1, "go-stack-initializer-selection")
    (project / "src/main.go").write_bytes(source.replace(declaration, f"const initialWorkers = {initial_workers}".encode()))
    path = project / "capsule-project.json"
    manifest = read_json(path)
    manifest["managedStackBytes"] = limit
    path.write_text(json.dumps(manifest), encoding="utf-8")
    artifact = destination / "package"
    build(project, artifact, native / "capsule_contracts", native / "package",
          "https://github.com/KirilsTurkins/latent-service-fabric", offline_cache=offline_cache)
    return artifact


def check_result(row, mode, limit, initial_workers, budget, revision):
    response = row["response"]
    data = response["data"]
    usage = data["consumption"]
    require(row["processReaped"] and response["outcomeKnown"] and response["requestDispatched"]
            and data["resolvedRevision"] == revision, "go-stack-original-invocation")
    require(0 < int(usage["cpuFuel"]) <= budget["cpuFuel"]
            and 0 < int(usage["peakMemoryBytes"]) <= budget["memoryBytes"]
            and int(usage["outboundRequests"]) == 0, "go-stack-original-budget")
    refused = limit == LIMITED and (initial_workers == 4 or mode == "aggregate")
    error = (response.get("error") or {}).get("code")
    if refused:
        require(response["category"] == "platform-failure" and row["exitCode"] == 4
                and error == "guest-trap" and row["decoded"] is None, "go-stack-expected-refusal")
    else:
        require(response["category"] == "success" and row["exitCode"] == 0 and error is None,
                "go-stack-expected-success")
        label, *fields = row["decoded"][0]["ok"].split("/")
        require(label == mode and all(v.isascii() and v.isdecimal() for v in fields), "go-stack-guest-result")
        values = list(map(int, fields))
        if mode == "plain":
            require(len(values) == 2 and 0 < values[0] <= limit
                    and values[1] == (initial_workers * CHECKSUM if initial_workers else 1),
                    "go-stack-initializer-result")
        else:
            workers = 4 if mode == "aggregate" else 1
            require(len(values) == (8 if mode == "reuse" else 4), "go-stack-guest-measurement-count")
            for offset in range(0, len(values), 4):
                before, live, after, checksum = values[offset:offset + 4]
                require(0 < before < live <= limit and 0 < after < live
                        and live - before >= workers * 22 * 8192 and checksum == workers * CHECKSUM,
                        "go-stack-live-pages-and-reclamation")
    return {"mode": mode, "category": response["category"], "error": error,
            "result": row["decoded"], "consumption": usage}


def run_signed(artifact, native, output, variant):
    limit, initial_workers, modes = VARIANTS[variant]
    component = file_identity(artifact / "component.wasm")["sha256"]
    with tempfile.TemporaryDirectory(prefix="go-stack-spans-") as directory, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(directory)
        signed = work / "signed"
        subprocess.run([native / "capsule_authoring", "demo-sign", signed, artifact],
                       check=True, capture_output=True, timeout=60)
        for folder in ("client", "node"):
            (work / folder).mkdir(mode=0o700)
        client = RecordingClient(native / "latent", work / "client", cancel, time.monotonic() + 360,
                                 evidence=output / "controls", invocation_timeout_millis=120_000,
                                 control_timeout_millis=125_000)
        settings = read_json(configuration(work / "node", signed))
        settings["providers"]["activationRuntime"]["limits"] = RUNTIME_LIMITS
        config = work / "node" / "stack-runtime.json"
        write_json(config, settings)
        node = connect(client, native / "latentd", work / "node", config, "examples", 0)
        owners.callback(node.close)
        source = signed / "my-greeting"
        published = client.call("release", "publish-package", source / "package", "--evidence",
                                source / "evidence/index.json", "--operation-id", "publish-stacks",
                                "--expected-generation", "0")
        require(published["data"]["release"]["digest"] == component, "go-stack-signed-component")
        publication = published["data"]["operation"]["publication"]["id"]
        target = deploy(client, source / "deployment.json", publication)
        denied = call(client, target, "greeting", "greet", ["plain"], "stack-no-grant")
        require(denied["exitCode"] == 4 and denied["response"]["error"]["code"] == "permission-denied"
                and int(denied["response"]["data"]["consumption"]["cpuFuel"]) == 0, "go-stack-preguest-denial")
        grants = runtime_grants(client, node, publication, target["service"])
        target = deploy(client, source / "deployment.json", publication,
                        grants=grants, generation=str(target["generation"]))
        budget = target["budget"]
        require(budget["memoryBytes"] == 67_108_864 and budget["cpuFuel"] == 1_000_000_000
                and budget["wallTimeLimitMillis"] == 120_000, "go-stack-original-invocation-limits")
        revision = selected_revision(client, target)
        cases = []
        for index, mode in enumerate(modes):
            activation = f"stack-{index}-{mode}"
            row = call(client, target, "greeting", "greet", [mode], activation)
            result = check_result(row, mode, limit, initial_workers, budget, revision)
            inventory = idle(client)["inventory"]
            result["retired"] = {"queueDepth": inventory["queueDepth"], "quotas": inventory["quotas"]["usage"],
                                 "cells": inventory["cellCapacity"]}
            cases.append(result)
        delete_all(client, [target["name"]])
        idle(client)
        stop(client, node)
        require(stopped_record(node)["record"]["clean"], "go-stack-clean-node-shutdown")
        return {"component": component, "node": file_identity(native / "latentd")["sha256"],
                "managedStackBytes": limit, "limits": budget, "initialWorkers": initial_workers,
                "deniedWithoutGrants": "permission-denied", "cleanShutdown": True, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--offline-cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    output = options.output.resolve()
    output.mkdir(parents=True)
    native = options.native.resolve(strict=True)
    for name, (limit, initial_workers, _) in VARIANTS.items():
        dest = output / name
        dest.mkdir()
        artifact = build_variant(dest, native, options.offline_cache, limit, initial_workers)
        write_json(dest / "signed.json", run_signed(artifact, native, dest, name))


if __name__ == "__main__":
    main()
