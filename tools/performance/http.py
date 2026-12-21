"""Real loopback HTTP ingress with a distinct guest activation for every POST."""
from __future__ import annotations

import base64
import json
import re
import subprocess

from tools import run_optimization_benchmarks as harness
from tools.optimization_runner.fixtures import write
from tools.optimization_runner.plans import TENANT
from .plan import HTTP, ROOT, file_id

CONTRACT = "latent:web/application@0.1.0"
CONTEXT = "latent:context/context@0.1.0"
TOKEN = "public-optimization-web-local-fixture-token-v1"
CONNECTIONS = 32


def materialize(capsules, directory, settings):
    directory.mkdir()
    component = capsules / "web-contract/component.wasm"
    manifest = json.loads((ROOT / "examples/echo-contract/capsule.json").read_bytes())
    deployment = json.loads((ROOT / "examples/echo-contract/deployment.json").read_bytes())
    manifest["metadata"] = deployment["metadata"] = {"name": "web", "tenant": TENANT}
    manifest["component"].update(digest=file_id(component), world=f"{TENANT}:web/service@0.1.0")
    manifest["exports"] = [CONTRACT]
    manifest["imports"] = [{"contract": CONTEXT, "optional": False}]
    manifest["execution"].update(threading="single-threaded", snapshotEligible=False, fusionEligible=False)
    budget = manifest["execution"]["limits"]
    budget.update(cpuFuel=10_000_000_000, memoryBytes=67_108_864, wallTimeLimitMillis=5000, logBytes=0)
    deployment["spec"].update(service="web", release=manifest["component"]["digest"], resources=budget,
                              grants=[{"capability": CONTEXT, "policy": "test/context"}])

    def field(name):
        return {"name": name, "value_type": {"Record": name}, "documentation": None}

    function = {"id": "handle", "name": "handle", "asynchronous": True, "parameters": [field("request")],
                "results": [field("response")], "documentation": None, "attributes": {}}
    digest = file_id(ROOT / "wit/platform/web/package.wit")
    interface = {"id": CONTRACT, "documentation": None, "digest": digest, "functions": [function]}
    contract = {"id": CONTRACT, "package_name": "latent:web", "semantic_version": "0.1.0",
                "dependencies": [], "interfaces": [interface], "digest": digest}
    package = {"component": component}
    for name, value in (("manifest", manifest), ("contracts", {"format_version": 1, "contracts": [contract]}),
                        ("deployment", deployment)):
        package[name] = directory / (name + ".json")
        write(package[name], value)
    write(directory / "budget.json", {k: v for k, v in budget.items()
                                       if k not in {"outboundRequests", "blobReadBytes", "blobWriteBytes"}})
    settings["limits"]["maximumPayloadBytes"] = 2_097_152
    settings["audit"] = {"mode": "durable", "records": 512, "diskBytes": 8388608,
                         "queuedOperations": 8, "queryOwners": 2}
    settings["credentials"].append({"token": TOKEN, "subject": "web-user", "tenant": TENANT,
                                    "role": "invoke"})
    settings["httpIngress"] = {"formatVersion": 1, "bind": "127.0.0.1:0", "transport": {"mode": "loopback"},
                               "authentication": {"mode": "bearer"},
                               "limits": {"maximumConnections": 64, "maximumExchanges": CONNECTIONS,
                                          "maximumBufferBytes": 256 * 1024**2,
                                          "maximumRequestsPerConnection": 1000}}
    return package


def attach(instance, startup):
    endpoint = startup["httpEndpoint"]
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", endpoint):
        raise ValueError("unexpected listener")
    instance.web = ("127.0.0.1", int(endpoint.split(":")[1]))
    path = instance.path
    deployment = json.loads((path / "deploy-0.log").read_bytes())["data"]["deployment"]
    operation = "web-http"
    write(path / "pin.json", [{"profile": "buffered-v1", "method": "post", "scheme": "http",
                               "authority": HTTP["host"], "path": HTTP["path"], "query": {"none": None},
                               "headers": [], "media-type": {"some": HTTP["content_type"]},
                               "body-base64": base64.b64encode(HTTP["body"].encode()).decode()}])
    result = harness.cli(instance.control, instance.config, [
        "invoke", "--service", "web", "--contract", CONTRACT, "--function", "handle",
        "--route", "web", "--activation-id", "web-pin", "--input", str(path / "pin.json"),
        "--budget", str(path / "fixtures/budget.json")], path / "pin.log")
    pin = result["data"]["resolvedRevision"]
    if pin["publicationId"] != deployment["publication"]["id"]:
        raise ValueError("wrong web revision")
    trigger = json.loads((ROOT / "examples/http-application/trigger.json").read_bytes())
    trigger["metadata"].update(tenant=TENANT, name=operation)
    trigger["spec"]["target"].update(service="web", publication=pin["publicationId"], revision=pin["revisionId"],
                                     deploymentGeneration=int(deployment["generation"]))
    trigger["spec"]["configuration"].update(scheme="http", host=HTTP["host"], pathMatch="exact",
                                            path=HTTP["path"], method=HTTP["method"])
    write(path / "trigger.json", trigger)
    absent = subprocess.run([instance.control, "--config", instance.config, "--output", "json",
                             "trigger", "get", operation], stdout=subprocess.PIPE, timeout=5, check=False)
    if absent.returncode != 6:
        raise ValueError("trigger already present or lookup failed")
    state = json.loads(absent.stdout)["data"]["stateVersion"]
    applied = harness.cli(instance.control, instance.config, ["trigger", "apply", str(path / "trigger.json"),
                          "--operation-id", operation, "--expected-generation", "0", "--expected-state-version",
                          state], path / "trigger.log")
    if applied["outcomeKnown"] is not True:
        raise ValueError("unknown trigger state")
