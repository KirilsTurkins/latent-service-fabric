"""Run the signed stream-reachability example on a private development standalone node."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.sdk_resolution_cost import installed_cost
from tools.build_process_signals import owned_cancellation
from tools.capsule_invocation_diagnostics import capture
from tools.guest_runtime_profiles import RUNTIME
from tools.outbound_stream_operator import CAPABILITY, PROFILE
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, TOKEN, connect, stop
from tools.phase3_resource_os import Probe
from tools.rust_capsule_node import AuditPageRecordingClient, TenantJournalReader, call, configure, delete_all, deploy, selected_revision
from tools.rust_capsule_project import ROOT, fresh
from tools.stream_reachability_credentials import ManagementHandoff
from tools.stream_reachability_drain import drain_after_recovery, drain_pending_read, wait_after_stop
from tools.stream_reachability_memory import observe, parked_call
from tools.typescript_net_client_fixture import SOURCE_FILES

TEMPLATE = "stream-reachability"
ACTIVATION = "latent:runtime/activation@0.1.0"
RUNTIME_PROVIDERS = {
    "clockMonotonic": (RUNTIME["clockMonotonic"][0], RUNTIME["clockMonotonic"][1], ["now-nanos"]),
    "clockWall": (RUNTIME["clockWall"][0], RUNTIME["clockWall"][1], ["now-unix-millis"]),
    "activationRuntime": (ACTIVATION, "activation-owned-v1", [
        "register", "park", "wake", "settle", "close", "observe", "wait-for",
        "wait-until", "timer-start", "timer-next", "timer-stop"]),
}
RUNTIME_LIMITS = {"tasks": 32, "executors": 2, "queuedWork": 32, "waits": 8,
                  "timers": 8, "results": 8, "nativeOwners": 128}
# is-port-reachable calls end() after connection. Its original Socket waits
# for a send half-close, one bounded EOF read, then physical close.
STREAM_OPERATIONS = ["connect", "read", "shutdown", "close"]
PRINCIPAL = {"kind": "administrator", "subject": "workflow-operator"}


class ReachabilityClient(AuditPageRecordingClient):
    audit_page_schema = "latent.stream-reachability.audit-page.v1"


def identity(path):
    with path.open("rb") as source:
        return "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()


def frontend_identity(frontend):
    from tools.dev_distribution import frontend_files
    receipt = frontend / "build.json"
    build = read_json(receipt, 2 * 1024 * 1024)
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=10).strip()
    require(build.get("schemaVersion") == "latent.dev.frontend-build.v1"
            and build.get("target") == "linux-x86_64" and build.get("sourceCommit") == source
            and build.get("sourceDirty") is False, "stream-example-frontend-source")
    files = frontend_files(frontend)
    executable = "dist/latent-dev/latent-dev"
    require(files == build.get("files") and executable in files
            and files[executable]["sha256"] == build.get("frontendSha256"), "stream-example-frontend-inventory")
    return {"build": identity(receipt), "executable": files[executable]["sha256"], "source": source,
            "target": build["target"], "fileCount": len(files)}


class Operator:
    def __init__(self, frontend, work):
        self.commands = []
        self.options = {"cwd": ROOT}
        self.prefix = [sys.executable, "-B", "-m", "tools.outbound_stream_operator"]
        if frontend is not None:
            directory = work / "operator"
            directory.mkdir(mode=0o700)
            self.options = {"cwd": directory, "env": {"PATH": str(directory), "HOME": str(directory),
                                                      "LANG": "C.UTF-8"}}
            self.prefix = [str(frontend / "dist/latent-dev/latent-dev"), "stream-operator"]

    def __call__(self, command, *args):
        result = subprocess.run([*self.prefix, command, *map(str, args)], capture_output=True, timeout=100,
                                **self.options)
        response = json.loads(result.stdout if result.returncode == 0 else result.stderr)
        require(result.returncode == 0 and response["status"] == "completed"
                and response["schemaVersion"] == "latent.outbound-stream.operator.result.v1"
                and response["command"] == command,
                "stream-example-operator-" + command + "-" + str(response.get("code", "failed")))
        self.commands.append(command)
        return response["result"]


def runtime_node_configuration(work, signed, service, *, port=1, management_port=0, saturation=False):
    node_dir = work / "node"
    node_dir.mkdir(mode=0o700)
    _, settings = configure(node_dir, signed, port, language="typescript")
    settings["bind"] = f"127.0.0.1:{management_port}"
    if saturation:
        settings["workers"]["runtime"] = 2
        settings["cells"][0]["capacity"] = 2
        settings["providers"]["maximumSessionsPerTenant"] = 2
    # Use the node's normal durable journal envelope for the Promise and
    # stream observations generated by the three signed activations.
    settings["audit"].update(records=4096, diskBytes=64 * 1024 * 1024, queuedOperations=64)
    providers = settings["providers"]
    del providers["http"]
    providers["bindings"] = []
    for key, (capability, _, _) in RUNTIME_PROVIDERS.items():
        name = key.lower()
        providers[key] = {"identity": {"id": name, "service": name, "tenant": "examples", "epoch": 1}}
        providers["bindings"].append({"name": name, "tenant": "examples", "consumerService": service,
            "providerService": name, "contract": capability, "providerBinding": name + "-installed"})
    providers["activationRuntime"]["limits"] = RUNTIME_LIMITS
    base = node_dir / "base.json"
    write_json(base, settings)
    return node_dir, base


def node_configuration(work, signed, node_binary, service, port, *, operator, management_port=0, saturation=False,
                       tenant_pressure=False):
    node_dir, base = runtime_node_configuration(work, signed, service, port=port,
                                                management_port=management_port, saturation=saturation or tenant_pressure)
    limits = {"maximumTransferBytes": 16384, "idleTimeoutMillis": 1000, "absoluteTimeoutMillis": 5000}
    if saturation:
        limits.update(maximumConnections=1, maximumConnectionsPerActivation=1, idleTimeoutMillis=2000)
    elif tenant_pressure:
        limits.update(maximumConnections=2, maximumConnectionsPerTenant=1, idleTimeoutMillis=2000)
    endpoint = {"host": "127.0.0.1", "port": port, "transport": "tcp"}
    record = node_dir / "installation.json"
    write_json(record, {
        "installation": {"identity": {"id": "streams", "tenant": "examples", "service": "stream-host", "epoch": 1},
            "configuration": {"formatVersion": 1, "profile": PROFILE, "destinations": [{
                "endpoint": endpoint, "addresses": {"networks": ["127.0.0.1/32"], "specialAddresses": ["127.0.0.1"]},
                "resolution": {"kind": "static", "addresses": ["127.0.0.1"]}}],
                "limits": limits}},
        "bindings": [{"name": "stream-example", "tenant": "examples", "consumerService": service,
                      "providerService": "stream-host", "providerBinding": "stream-installed", "contract": CAPABILITY}]})
    prepared = node_dir / "prepared.json"
    operator("prepare", "--node", node_binary, "--base-config", base, "--installation-record", record,
             "--output", prepared, "--development-profile")
    return node_dir, prepared, endpoint


def runtime_grants(client, descriptors, service, publication):
    grants = []
    for key, (capability, profile, operations) in RUNTIME_PROVIDERS.items():
        name = key.lower()
        provider = descriptors[capability]
        require(provider["id"] == name and provider["tenant"] == "examples" and provider["profile"] == profile,
                "stream-example-runtime-provider")
        binding = client.directory / (name + "-binding.json")
        write_json(binding, {"formatVersion": 1, "tenant": "examples", "capability": capability,
            "providerProfile": profile, "configurationDigest": provider["configurationDigest"],
            "configurationEpoch": int(provider["configurationEpoch"]), "restriction": {"operations": operations}})
        client.call("policy", "--kind", "provider-binding", "apply", "--id", name + "-installed",
                    "--file", binding, "--expected-generation", "0", "--operation-id", "bind-" + name)
        policy = client.directory / (name + "-policy.json")
        write_json(policy, {"formatVersion": 1, "tenant": "examples", "rules": [{
            "id": name, "effect": "allow", "principals": [PRINCIPAL], "services": [service],
            "publications": [publication], "capability": capability, "operations": operations,
            "resources": {"kind": "clock"},
            "ceiling": {"operations": 4096, "inputBytes": 0, "outputBytes": 32768, "wallTimeMillis": 5000}}]})
        client.call("policy", "apply", "--id", name + "-allow", "--file", policy,
                    "--expected-generation", "0", "--operation-id", "allow-" + name)
        grants.append({"capability": capability, "policy": name + "-allow"})
    return grants


def serve_one_eof(listener):
    # The native guest close waits for the peer's EOF. Serve it concurrently
    # with the synchronous public CLI invocation and join this exact worker.
    listener.settimeout(100)
    with listener.accept()[0] as connection:
        connection.settimeout(5)
        require(connection.recv(1) == b"", "stream-example-guest-fin")
        connection.shutdown(socket.SHUT_WR)


def no_contact(listener):
    listener.settimeout(0.25)
    try:
        connection, _ = listener.accept()
    except TimeoutError:
        return
    connection.close()
    raise ValueError("stream-example-unexpected-peer-contact")


def write_invocation(path, result):
    response = result["response"]
    error = response.get("error") or {}
    write_json(path, {
        "activation": result["activation"], "exitCode": result["exitCode"],
        "outcomeKnown": response["outcomeKnown"], "errorCode": error.get("code"),
        "requestDispatched": response["requestDispatched"],
        "resolvedRevision": response["data"].get("resolvedRevision"),
        "consumption": response["data"].get("consumption"),
        "details": error.get("details", []), "result": result["decoded"],
    })


def installed_programme(artifact, cli, node_binary, signer, output, *, drain_provider=False, measure_memory=False,
                        frontend=None):
    output = fresh(output)
    manifest = read_json(artifact / "deployment.json")
    service = manifest["spec"]["service"]
    selected = read_json(artifact / "bundle-selected-inputs.json")
    npm = [row for row in selected["capturedInputs"] if row["path"] ==
           "dependencies/npm/node_modules/is-port-reachable/index.js"]
    require(len(npm) == 1 and npm[0]["digest"] == SOURCE_FILES["is-port-reachable/index.js"] and
            "lsf-owned-node-net:node:net" in selected["inputs"], "stream-example-original-published-library")
    component = identity(artifact / "component.wasm")
    report = {"sourcePackage": "is-port-reachable@4.0.0", "componentDigest": component,
              "nativeBinaries": {k: identity(p) for k, p in (("latent", cli), ("latentd", node_binary),
                                                               ("capsule_authoring", signer))}}
    with tempfile.TemporaryDirectory(prefix="stream-reachability-") as tmp, owned_cancellation() as cancellation, ExitStack() as owners:
        work = Path(tmp)
        operator = Operator(frontend, work)
        signed = work / "signed"
        subprocess.run([signer, "demo-sign", signed, artifact], check=True, capture_output=True, timeout=90)
        release = read_json(signed / "release-set.json")["releases"]
        require(len(release) == 1 and release[0]["componentDigest"] == component, "stream-example-signed-publication")
        allowed = owners.enter_context(socket.create_server(("127.0.0.1", 0), backlog=4))
        alternate = owners.enter_context(socket.create_server(("127.0.0.1", 0), backlog=4))
        port = allowed.getsockname()[1]
        with ExitStack() as preparing:
            management_port = 0
            if drain_provider:
                # The durable operator owner pins the authenticated client endpoint.
                management = preparing.enter_context(socket.socket())
                management.bind(("127.0.0.1", 0))
                management_port = management.getsockname()[1]
            node_dir, settings, endpoint = node_configuration(work, signed, node_binary, service, port, operator=operator,
                                                               management_port=management_port, saturation=measure_memory,
                                                               tenant_pressure=drain_provider)
        handoff = ManagementHandoff(settings) if drain_provider else None
        if handoff:
            settings = handoff.initial_settings
        client = ReachabilityClient(cli, work, cancellation, time.monotonic() + 400, evidence=work / "controls",
                                 invocation_timeout_millis=120000, control_timeout_millis=125000)
        node = connect(client, node_binary, node_dir, settings, "examples", 0,
                       token=handoff.original_token if handoff else TOKEN)
        owners.callback(node.close)
        descriptors = {row["capability"]: row for row in node.startup_record["providers"]}
        source = signed / manifest["metadata"]["name"]
        published = client.call("release", "publish-package", source / "package", "--evidence", source / "evidence/index.json",
                                "--operation-id", "stream-example-publish", "--expected-generation", "0")
        publication = published["data"]["operation"]["publication"]["id"]
        require(published["data"]["release"]["digest"] == component, "stream-example-original-release")
        grants = runtime_grants(client, descriptors, service, publication)
        provider = descriptors[CAPABILITY]
        specification = work / "grant.json"
        write_json(specification, {"node": NODE_ID, "tenant": "examples",
            "provider": {k: provider[k] for k in ("id", "tenant", "service", "capability", "profile",
                                                     "configurationDigest", "configurationEpoch")},
            "consumer": service, "publication": publication, "principal": PRINCIPAL, "destination": endpoint,
            "operations": STREAM_OPERATIONS, "bindingId": "stream-installed", "policyId": "stream-example-allow",
            "ceiling": {"operations": 4, "inputBytes": 16384, "outputBytes": 32768, "wallTimeMillis": 5000}})
        state = work / "grant-state"
        state.mkdir(mode=0o700)
        def policy(command, *extra):
            return operator(command, "--cli", cli, "--client-config", client.config, "--state-dir", state,
                            "--specification", specification, *extra)

        grants.append(policy("grant"))
        target = deploy(client, artifact / "deployment.json", publication, grants=grants)
        if measure_memory:
            probe = Probe(node, {"sha256": report["nativeBinaries"]["latentd"], "bytes": node_binary.stat().st_size})
            cold = observe(probe, client, target, "before-first-call", 0)
        peer_worker = owners.enter_context(ThreadPoolExecutor(max_workers=1))
        if drain_provider:
            reader = TenantJournalReader(client, work / "journal-pages", read_json(settings)["audit"]["records"])
            idle = policy("inspect", "--deployment", target["name"])["nodeUsage"]
            report["managementHandoff"], granted = handoff.adopt_during_read(
                client, reader, policy, state, target, TEMPLATE, allowed, idle, selected_revision(client, target))
            granted_peer = None
        else:
            granted_peer = peer_worker.submit(serve_one_eof, allowed)
            granted = call(client, target, TEMPLATE, "reachable", [port], "stream-example-granted")
        observed = []
        for label, destination, expected in (("granted", port, True), ("alternate-port", alternate.getsockname()[1], False)):
            result = granted if expected else call(client, target, TEMPLATE, "reachable", [destination], "stream-example-" + label)
            response = result["response"]
            write_invocation(output / (label + ".json"), result)
            matched = (result["exitCode"] == 0 and response["outcomeKnown"] and
                       result["decoded"] == [expected] and result["decoded"][0] is expected)
            if not matched:
                capture(client, result, destination=output / (label + "-audit.json"))
            require(matched, "stream-example-guest-result-" + label)
            if expected and granted_peer is not None:
                granted_peer.result(timeout=5)
            no_contact(allowed)
            no_contact(alternate)
            observed.append({"case": label, "reachable": expected, "peerContacts": int(expected)})
        usage = policy("inspect", "--deployment", target["name"])["nodeUsage"]
        require(not usage["unavailable"] and int(usage["counters"]["stream_owners"]) == 0 and
                int(usage["streamQuarantinedConnections"]) == 0, "stream-example-stream-retirement")
        if measure_memory:
            warm = observe(probe, client, target, "after-first-calls", 0)
            original = read_json(output / "granted.json")
            idle_seconds = read_json(settings)["providers"]["outboundStreams"]["configuration"]["limits"]["idleTimeoutMillis"] / 1000
            capacity = cold["availableConnectionSlots"]
            # Each refusal competes with a fresh pending read under the original
            # idle deadline. The second round also proves reuse after the first.
            rounds = []
            refusals = []
            for attempt in range(2):
                parked, retired, invocation, refused = parked_call(
                    probe, client, target, TEMPLATE, allowed, idle_seconds, original["resolvedRevision"], attempt)
                require(capacity == warm["availableConnectionSlots"] == retired["availableConnectionSlots"] == 1
                        and parked["availableConnectionSlots"] == 0, "stream-example-connection-capacity")
                no_contact(allowed)
                no_contact(alternate)
                rounds.append({"parked": parked, "retired": retired, "held": invocation})
                refusals.append({**refused, "heldActivation": invocation["activation"]})
            recovery_peer = peer_worker.submit(serve_one_eof, allowed)
            recovered = call(client, target, TEMPLATE, "reachable", [port], "stream-capacity-recovered")
            write_invocation(output / "capacity-recovered.json", recovered)
            require(recovered["processReaped"] and recovered["exitCode"] == 0 and recovered["response"]["outcomeKnown"]
                    and recovered["decoded"] == [True] and recovered["decoded"][0] is True
                    and recovered["response"]["data"]["resolvedRevision"] == original["resolvedRevision"],
                    "stream-capacity-fresh-invocation")
            recovery_peer.result(timeout=5)
            no_contact(allowed)
            no_contact(alternate)
            report["providerCapacity"] = {"maximumConnections": 1, "executionCells": 2,
                "heldActivation": invocation["activation"], "refusals": refusals, "rounds": rounds,
                "freshActivation": recovered["activation"], "freshPeerContacts": 1,
                "afterRecovery": observe(probe, client, target, "after-recovery", 0)}
            report["resourceMeasurements"] = {"checkpoints": [cold, warm, parked, retired],
                "coldInvocation": {"resolvedRevision": original["resolvedRevision"], "consumption": original["consumption"]},
                "parkedInvocation": invocation, "scope": "owned node process and installed provider",
                "unavailable": ["SpiderMonkey allocator and GC heap breakdown", "native allocator retention"]}
        if drain_provider:
            no_contact(allowed)
            no_contact(alternate)
            report["drain"] = drain_pending_read(client, reader, node, settings, provider, target, TEMPLATE, allowed,
                                                 output, granted["response"]["data"]["resolvedRevision"])
            report["auditObservation"] = {"pages": reader.control_attempts, "maximumPages": reader.maximum_calls,
                                          "retainedBytes": reader.retained, "controlAttempts": client.control_attempts}
            no_contact(allowed)
            no_contact(alternate)
            original_endpoint = node.startup_record["endpoint"]
            stop(client, node)
            require(stopped_record(node)["record"]["clean"] is True, "stream-drain-clean-original-stop")
            wait_after_stop(client, settings)
            node = connect(client, node_binary, node_dir, handoff.restart_settings, "examples", 1,
                           token=handoff.replacement_token)
            owners.callback(node.close)
            require(node.startup_record["endpoint"] == original_endpoint, "stream-drain-original-management-endpoint")
            handoff.confirm_replacement(client)
            report["managementHandoff"]["originalBearerAfterRestart"] = "unauthenticated"
            peer = peer_worker.submit(serve_one_eof, allowed)
            resumed = call(client, target, TEMPLATE, "reachable", [port], "stream-drain-restarted")
            data = resumed["response"]["data"]
            write_invocation(output / "after-restart.json", resumed)
            matched = (resumed["processReaped"] and resumed["exitCode"] == 0 and resumed["response"]["outcomeKnown"]
                    and resumed["decoded"] == [True] and resumed["decoded"][0] is True
                    and int(data["consumption"]["outboundRequests"]) == 1
                    and data["resolvedRevision"] == read_json(output / "granted.json")["resolvedRevision"])
            if not matched:
                capture(client, resumed, destination=output / "after-restart-audit.json")
            require(matched, "stream-drain-restarted-original-publication")
            peer.result(timeout=5)
            no_contact(allowed)
            no_contact(alternate)
            report["drain"]["restarted"] = {"reachable": True, "peerContacts": 1,
                                             "resolvedRevision": data["resolvedRevision"], "consumption": data["consumption"]}
        policy("revoke")
        denied = call(client, target, TEMPLATE, "reachable", [port], "stream-example-revoked")
        require(denied["exitCode"] == 4 and denied["response"]["error"]["code"] == "permission-denied",
                "stream-example-revocation")
        no_contact(allowed)
        no_contact(alternate)
        delete_all(client, [target["name"]])
        if measure_memory:
            capacity = report["providerCapacity"]
            capacity["drain"] = drain_after_recovery(client, node, provider, capacity["refusals"])
        stop(client, node)
        require(stopped_record(node)["record"]["clean"] is True, "stream-example-clean-node-shutdown")
        report.update(status="passed", publication=publication, cases=observed, revoked="permission-denied",
                      streamOwners=0, quarantinedConnections=0, deploymentDeleted=True, cleanShutdown=True)
        report["operatorCommands"] = operator.commands
    return report


def run(artifact, cli, node_binary, signer, output, *, drain_provider=False, resolution=None, frontend=None):
    packaged = frontend_identity(frontend) if frontend is not None else None
    report = installed_programme(artifact, cli, node_binary, signer, output, drain_provider=drain_provider,
                                 frontend=frontend)
    if drain_provider:
        # Keep the original handoff, drain and restart on their own bounded journal.
        # The additional parked-memory call has its own installation of the same binary and guest.
        measured = installed_programme(artifact, cli, node_binary, signer, output / "memory", measure_memory=True,
                                       frontend=frontend)
        require(all(report[key] == measured[key] for key in ("componentDigest", "nativeBinaries", "sourcePackage"))
                and measured["cleanShutdown"] and measured["deploymentDeleted"], "stream-memory-qualified-installation")
        report["resourceMeasurements"] = {**measured["resourceMeasurements"], "publication": measured["publication"],
                                          "cleanShutdown": measured["cleanShutdown"]}
        report["providerCapacity"] = measured["providerCapacity"]
        report["providerCapacity"]["operatorCommands"] = measured["operatorCommands"]
        write_json(output / "resource-measurements.json", report["resourceMeasurements"])
    if packaged is not None:
        require(frontend_identity(frontend) == packaged, "stream-example-frontend-changed")
        report["packagedOperator"] = packaged
    if resolution is not None:
        report["sourceResolution"] = installed_cost(artifact, read_json(resolution))
    write_json(output / "result.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("artifact", "cli", "node", "signer", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--drain-provider", action="store_true", help="Drain the installed provider during a signed read and restart the node")
    parser.add_argument("--resolution", type=Path, help="Original timed dependency candidate for this component")
    parser.add_argument("--frontend", type=Path, help="Fresh Linux developer frontend build directory")
    args = parser.parse_args()
    paths = (args.artifact, args.cli, args.node, args.signer, args.output)
    print(json.dumps(run(*(p.absolute() for p in paths), drain_provider=args.drain_provider, resolution=args.resolution,
                         frontend=args.frontend.absolute() if args.frontend else None)))
