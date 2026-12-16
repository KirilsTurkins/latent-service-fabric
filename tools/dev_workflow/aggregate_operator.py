"""Operator-owned steps for one installed, authenticated aggregate development test node."""
from __future__ import annotations

import os
import time

from tools import dev_packaged_transaction_operator as operator
from tools import dev_packaged_transaction_peer as peer
from tools.native_runtime import checks, lifecycle, verify
from tools.native_runtime.layout import service_identity

from . import aggregate_namespace as namespace, aggregate_peer, aggregate_prepare, helper
from . import node_transaction_status, policy_operations, state, tool_install, transaction_doctor
from .common import TRANSACTION_HOST_ABI, digest, encode, members, require
from .external_client import installed_manifest_digest


def installed(root):
    require(root.name.startswith("test-") and os.geteuid() != 0, "unprivileged-test-aggregate-required")
    layout, current = helper.installation(root)
    identity = service_identity(layout)
    lifecycle.require_settled_installation(layout)
    installation = lifecycle.read_state(layout)
    require(installation and installation["status"] == "installed"
            and current == layout.prefix / "releases" / installation["currentVersion"],
            "current-disposable-runtime-required")
    release = installation["releases"][installation["currentVersion"]]
    runtime = release["metadata"]
    tools = tool_install.selection(state.load(root, "tool-selection.json"))
    require(runtime.get("developmentTest") == verify.DEVELOPMENT_TEST
            and verify.transaction_engine(runtime["engine"])
            and tools["hostAbi"] == TRANSACTION_HOST_ABI and tools["language"] in operator.SUPPORT
            and tools["sourceCommit"] == runtime["sourceCommit"] and tools["version"] == runtime["version"],
            "matching-test-node-and-aggregate-compiler-required")
    lifecycle.verify_original_selection(layout, installation, identity)
    node = checks.load(layout, identity)
    require(node["securityProfile"] == "local-experimental-v1" and node["dataDirectory"] == str(layout.data),
            "disposable-local-runtime-only")
    selection = {"runtime": installed_manifest_digest(runtime, release["authentication"]),
                 "installation": installation["installationId"], "node": node["nodeId"],
                 "compiler": tools["bundle"], "language": tools["language"]}
    return layout, current, node, selection


def profile_result(profile):
    return {"profile": profile, "profileSha256": digest(encode(profile))}


def configure(root, layout, current, node, selection, request):
    require("state" not in node and "providers" not in node and node["supplyChain"]["mode"] == "trusted-local"
            and not any(os.path.lexists(root / name) for name in (
                "project.json", "lifecycle.json", "operations.json", "transaction-caller.json",
                "last-publication.json", "last-deployment.json", "test-signing", "test-policy-receipts.json",
                namespace.RECEIPT)), "pristine-local-disposable-runtime-required")
    directory, owner = aggregate_peer.install(root, selection, request["peer"])
    profile = operator.configure(root, layout, current, directory, selection["language"])
    aggregate_peer.configured(root, owner, profile, state.load(layout.node.parent, layout.node.name))
    return profile_result(profile)


def review_plan(root, directory, publication):
    scope = state.load(directory, "scope.json")
    require(len(scope["operations"]) == 3 and all(op["publication"] == publication for op in scope["operations"]),
            "original-aggregate-review-required")
    documents = operator.grant_documents(root, directory)
    return {"publication": publication, "operations": scope["operations"],
            "namespace": operator.namespace_document(directory),
            "grants": [{"kind": kind, "id": name, "document": document} for kind, name, document in documents]}


def approve(root, directory, request, client, journal):
    plan = review_plan(root, directory, request["publication"])
    checksum = digest(encode(plan))
    if request["step"] == "plan":
        return {"plan": plan, "reviewSha256": checksum, "changesApplied": False}
    require(checksum == request["reviewSha256"], "aggregate-plan-changed-review-again")
    # Recover a pending grant before converging on the same inspected plan. The
    # policy owner checks the stored receipt against the live generation.
    for row in plan["grants"]:
        policy_operations.apply(root, client, journal, row["id"], row["kind"], row["document"])
    result = {"publication": request["publication"], "reviewSha256": checksum,
              "scopeSha256": digest(encode(state.load(directory, "scope.json"))),
              "granted": [row["id"] for row in plan["grants"]]}
    state.atomic(directory, "grant.json", result)
    return result


def prepared(root, layout, current, node, directory, profile, selection, request, client, journal):
    step, publication = request["step"], request["publication"]
    require(state.load(root, "last-publication.json")["publication"] == publication,
            "original-aggregate-publication-required")
    if step == "observe":
        require(state.load(root, namespace.RECEIPT)["publication"] == publication,
                "original-aggregate-namespace-required")
        return observe(root, client, journal, directory, node, request)
    saved = state.load(root, "project.json")["descriptor"]
    require(saved["language"] == selection["language"] and saved["service"] == operator.SERVICE
            and saved["transactionProfile"] == profile, "installed-aggregate-profile-required")
    stage = transaction_doctor.inspect(root, layout, current)["transactionReview"]["stage"]
    require(stage == ("recorded-scope-matched" if step == "create" else "operations-disabled"),
            "aggregate-step-requires-signed-profile")
    if step in ("review", "activate"):
        stopped = state.load(root, "lifecycle.json")
        require(stopped["state"] == "stopped" and stopped.get("reaped") is True,
                "aggregate-review-requires-clean-stop")
    if step == "review":
        require(not (directory / "grant.json").exists(), "aggregate-grant-already-reviewed")
        return operator.select(root, layout, current, directory, activate=False)
    if step in ("plan", "grant"):
        return approve(root, directory, request, client, journal)
    grant = state.load(directory, "grant.json")
    require(grant["publication"] == publication
            and grant["scopeSha256"] == digest(encode(state.load(directory, "scope.json"))),
            "aggregate-authorization-review-required")
    if step == "activate":
        return operator.select(root, layout, current, directory, activate=True)
    require(step == "create" and node["state"]["operations"] == state.load(directory, "scope.json")["operations"],
            "original-aggregate-operations-required")
    return namespace.create(root, client, journal, directory, publication, operator.namespace_document(directory))


def perform(root, request):
    step = aggregate_prepare.validate(root.name, request)
    layout, current, node, selection = installed(root)
    client, journal = helper.client(root, deadline=time.monotonic() + 250)
    require(journal.read()["pending"] is None, "recover-original-operation-before-aggregate-step")
    if step == "configure":
        result = configure(root, layout, current, node, selection, request)
    else:
        directory, profile = aggregate_peer.checked(root, selection, node)
        if step == "profile":
            result = profile_result(profile)
        else:
            result = prepared(root, layout, current, node, directory, profile, selection, request, client, journal)
    return {"step": step, "language": selection["language"], **result}


def checked_stream(broker, node):
    qualification = node["providers"]["events"]["deferred"][0]["qualification"]
    require(broker.qualification() == qualification, "aggregate-stream-incarnation-changed")
    return qualification


def wait_effect(root, client, journal, broker, qualification, selector):
    until = time.monotonic() + 30
    for _ in range(60):
        observed = node_transaction_status.inspect(root, client, journal, selector)
        if observed["effect"]["disposition"] == "EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED":
            return {"acknowledged": True, **observed,
                    "stream": peer.accepted(broker, qualification, selector["effectId"])}
        if time.monotonic() >= until:
            break
        time.sleep(0.5)
    return {"acknowledged": False, **observed}


def observe(root, client, journal, directory, node, request):
    selector = {key: request[key] for key in ("clientKey", "effectId")}
    # Confirm the actor, command and effect before even starting the broker.
    node_transaction_status.inspect(root, client, journal, selector)
    with peer.running(directory) as broker:
        return wait_effect(root, client, journal, broker, checked_stream(broker, node), selector)


def exercise(root, arguments, run):
    members(arguments, {"selection", "environment", "aggregatePeer", "allowTransactionCommands"})
    require(arguments["environment"] == "node" and arguments["allowTransactionCommands"] is True
            and arguments["aggregatePeer"] is True and arguments["selection"] == ["transactional-aggregate-update"],
            "explicit-signed-aggregate-update-required")
    _, _, node, selection = installed(root)
    directory, _ = aggregate_peer.checked(root, selection, node)
    creation = state.load(root, namespace.RECEIPT)
    require(creation["publication"] == state.load(root, "last-deployment.json")["publication"],
            "original-aggregate-namespace-required")
    client, journal = helper.client(root)
    require(journal.read()["pending"] is None, "recover-original-operation-before-aggregate-step")
    with peer.running(directory) as broker:
        qualification = checked_stream(broker, node)
        info = broker.request("$JS.API.STREAM.INFO.DURABLE", {})
        require(info["state"]["messages"] == info["state"]["last_seq"] == 0,
                "aggregate-event-exists-inspect-original-command")
        result = run(root, {key: value for key, value in arguments.items() if key != "aggregatePeer"})
        if result.get("passed") is True:
            command = result["results"][0]["transactionCommand"]
            require(command["applicationStateCommitted"] is True and len(command["effectIds"]) == 1,
                    "aggregate-update-expected-one-effect-inspect-original-command")
            selector = {"clientKey": command["clientKey"], "effectId": command["effectIds"][0]}
            client.deadline = time.monotonic() + 45
            result["aggregatePeer"] = wait_effect(root, client, journal, broker, qualification, selector)
        return result
