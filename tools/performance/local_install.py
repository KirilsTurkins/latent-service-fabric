"""Install a fresh signed caller and isolated local targets using public operator commands."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
from types import SimpleNamespace

from tools.dev_workflow import build, node_test_profile, state
from tools.dev_workflow.client import Client
from tools.dev_workflow.common import encode, require
from tools.dev_workflow.local_service_fixture import PROVIDER
from tools.native_runtime import configuration
from tools.native_runtime.layout import Layout
from . import installed, local_build
from .counter import reserve_port

TENANT = "examples"
CALLER = "examples/local-caller"
CALLEE = "examples/local-callee"
LEAF = "examples/local-leaf"
TARGET = "examples:callee/api@1.0.0"


def configure(path, work, payload, installation, chain, *, short_pool=False):
    installed.private(path, True)
    signed = path / "test-signing"
    local_build.sign(work, payload, signed, chain=chain)
    source = path / "r" / ("test-" + secrets.token_hex(12))
    layout = Layout.local(source / "runtime")
    layout.prefix.mkdir(mode=0o700, parents=True)
    source.chmod(0o700)
    original = configuration.provision(layout, (os.geteuid(), os.getegid()), configuration.LOCAL,
                                       {"engine": {"compilerSha256": installed.file_id(
                                           installation / "bin/latent-aot-compiler")[7:]}},
                                       None, reserve_port(), True)
    (layout.prefix / "run.lock").touch(mode=0o600)
    caller = state.load(work / "test-caller", "project.json")
    callee = state.load(work / ("test-middle" if chain else "test-callee"), "project.json")
    local = {"service": CALLEE, "deployment": "local-callee", "contract": TARGET,
             "project": "callee", "recipeSha256": callee["trust"]}
    config, _ = node_test_profile.configuration(original, caller["descriptor"], {"localService": local}, root=source)
    config["supplyChain"] = {"mode": "enforced", "policyFile": str(signed / "policy.json")}
    capacity = (2 if chain else 1) if short_pool else 3
    config["cells"][0].update(capacity=capacity, queueCapacity=4)
    config["budgetProfile"].update(maximumDepth=3, maximumLiveDescendants=2, maximumLiveChildren=1)
    if chain:
        config["providers"]["additionalLocalServices"] = [
            {"identity": {"id": "leaf", "tenant": TENANT, "service": LEAF, "epoch": 1},
             "deployment": "local-leaf", "contract": TARGET}]
        config["providers"]["bindings"].append({"name": "local-leaf", "tenant": TENANT,
            "consumerService": CALLEE, "providerService": LEAF, "contract": PROVIDER[0],
            "providerBinding": "local-leaf"})
    state.atomic(layout.config, "node.json", config)
    installed.write(path / "operator.json", installed.read(layout.client))
    return SimpleNamespace(path=path, source=source, settings=config, node=layout.node, state=False)


def checked(cli, *args, data=None, missing=False):
    response = cli.control("rust", *args, stdin=encode(data) if data is not None else None)
    if not response["outcomeKnown"] or response["category"] != ("not-found" if missing else "success"):
        raise ValueError(f"{args[0]} {args[1]} {response['category']} {response.get('error', {}).get('code')}")
    return response["data"]


def grant(cli, installation, service, source, target, principal):
    capability, profile, operation, kind = PROVIDER
    require(installation["capability"] == capability and installation["profile"] == profile
            and installation["configurationEpoch"] == "1" and installation["tenant"] == TENANT,
            "installed-local-provider")
    binding_name = "dev-localService" if service == CALLER else "local-leaf"
    binding = {"formatVersion": 1, "tenant": TENANT, "capability": capability, "providerProfile": profile,
               "configurationDigest": installation["configurationDigest"], "configurationEpoch": 1,
               "restriction": {"operations": [operation]}}
    policy_name = "caller-policy" if service == CALLER else "middle-policy"
    policy = {"formatVersion": 1, "tenant": TENANT, "rules": [{
        "id": "local", "effect": "allow", "principals": [principal],
        "services": [service], "publications": [source], "capability": capability, "operations": [operation],
        "resources": {"kind": kind, "services": [installation["service"]], "publications": [target]},
        "ceiling": {"operations": 8, "inputBytes": 65536, "outputBytes": 65536, "wallTimeMillis": 5000}}]}
    for record, name, content in (("provider-binding", binding_name, binding), ("policy", policy_name, policy)):
        checked(cli, "policy", "--kind", record, "apply", "--id", name, "--file", "-",
                "--operation-id", "add-" + name, "--expected-generation", "0", data=content)
    return [{"capability": capability, "policy": policy_name}]


def deploy(server, work, chain):
    fixture = server.fixture
    cli = Client(server.control, fixture.path / "operator.json", fixture.path)
    signed = fixture.path / "test-signing"
    selection = json.loads((signed / "release-set.json").read_bytes())
    require(selection["trust"] == "isolated-short-lived-demo-only" and selection["tenant"] == TENANT,
            "local-demo-policy")
    upstream = {record["service"]: record for record in server.owner.ready()["record"]["providers"]}
    require(set(upstream) == ({CALLEE, LEAF} if chain else {CALLEE}), "local-installations")
    publications = {}
    for role in (("leaf", "middle", "caller") if chain else ("callee", "caller")):
        owner = work / ("test-" + role)
        saved = state.load(owner, "project.json")
        directory, receipt = build.accepted(owner, saved)
        digest = receipt["artifacts"]["component"]
        selected, = [item for item in selection["releases"] if item["componentDigest"] == digest]
        service = saved["descriptor"]["service"]
        bundle = signed / selected["name"]
        release = checked(cli, "release", "publish-package", bundle / "package", "--evidence",
                          bundle / "evidence/index.json", "--operation-id", "publish-" + role,
                          "--expected-generation", "0")
        publication = release["release"]["publication"]["id"]
        publications[service] = publication
        deployment = json.loads((directory / "output/deployment.json").read_bytes())
        name = deployment["metadata"]["name"]
        require(deployment["spec"]["service"] == service and deployment["spec"]["release"] == digest,
                "selected-local-release")
        deployment["spec"]["publication"] = publication
        if role in ("caller", "middle"):
            target = CALLEE if role == "caller" else LEAF
            principal = ({"kind": "administrator", "subject": "installation-operator"} if role == "caller" else
                {"kind": "service", "subject": f"service:{len(TENANT)}:{TENANT}:{len(CALLER)}:{CALLER}"})
            deployment["spec"]["grants"] = grant(cli, upstream[target], service, publication, publications[target], principal)
        current = checked(cli, "deployment", "get", name, "--operation-snapshot", missing=True)
        require(current["deployment"] is None, "fresh-local-deployment")
        checked(cli, "deployment", "apply", "-", "--expected-generation", "0", "--operation-id", "deploy-" + role,
                "--expected-state-version", current["stateVersion"], data=deployment)
    selected = {"publication": publication, "componentDigest": digest}
    installed.write(fixture.source / "last-deployment.json", selected)
    fixture.deployed = selected
    return publications
