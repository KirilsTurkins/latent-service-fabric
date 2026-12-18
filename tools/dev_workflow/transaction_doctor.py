"""Read the installed node and accepted build without running any recipe or sending an RPC."""
from __future__ import annotations

from pathlib import Path

from . import build, node_test_profile, paths, scenarios, state, transaction_binding, transaction_profile
from .client import Client
from .common import TRANSACTION_HOST_ABI, decode, digest, require, sha


def requirements(descriptor, source: Path, receipt):
    """Review the same files used for publication. Never return credentials or policy identifiers."""
    require(descriptor.get("hostAbi") == receipt["hostAbi"] == TRANSACTION_HOST_ABI
            and "transactionProfile" in descriptor, "transaction-doctor-requires-reviewed-transaction-project")
    require(receipt["template"] == descriptor["template"] and receipt["tools"] == descriptor["build"]["tools"],
            "transaction-build-selection-changed")
    grants = transaction_profile.review_deployment(descriptor, source)
    artifacts = descriptor["artifacts"]
    raw = paths.read(source, artifacts["transactionBinding"], transaction_binding.MAX_BINDING)
    deployment = decode(paths.read(source, artifacts["deployment"]))["metadata"]["name"]
    companion = transaction_binding.validate(raw, capsule=descriptor["service"], deployment=deployment, binding=deployment)
    require(digest(raw) == receipt["artifacts"]["transactionBinding"], "transaction-companion-digest-mismatch")
    selection = descriptor["transactionProfile"]
    draft = selection["schemaVersion"] == transaction_profile.DRAFT_PROFILE
    counter = selection["schemaVersion"] == transaction_profile.COUNTER_PROFILE
    return {
        "language": descriptor["language"],
        "template": "counter" if counter else "order-draft" if draft else "transactional-aggregate",
        "templateDigest": sha(receipt["template"]["sha256"]),
        "componentDigest": sha(receipt["artifacts"]["component"]),
        "companionDigest": digest(raw),
        "hostAbi": descriptor["hostAbi"],
        "stateSchema": companion["stateSchema"],
        "operations": [{"function": item["operation"], "mode": item["mode"]} for item in companion["operations"]],
        "requiredImports": [{"capability": grant["capability"], "operations": grant["operations"]} for grant in grants],
        "requiredDispatch": [] if counter else ["jetstream", "http"] if draft else ["jetstream"],
    }


def scoped_operations(configuration, descriptor, source, receipt, deployed):
    """Match the exact recorded deployment, including exports without a default scenario."""
    require(deployed["componentDigest"] == receipt["artifacts"]["component"]
            and deployed.get("buildKey") == receipt["buildKey"], "transaction-deployment-build-drift")
    raw = paths.read(source, descriptor["artifacts"]["transactionBinding"], transaction_binding.MAX_BINDING)
    companion = transaction_binding.validate(raw, capsule=descriptor["service"], deployment=deployed["deployment"])
    cases = [case for name in descriptor["scenarios"]
             for case in scenarios.validate(decode(paths.read(source, name)), "node")["scenarios"]]
    require(cases and all(case["service"] == descriptor["service"] and
            ("transactionCommand" in case or "transactionQuery" in case) for case in cases),
            "transaction-doctor-requires-transaction-scenarios")
    for case in cases:
        transaction_binding.require_installation(case, descriptor["tenant"], deployed, configuration, raw)
    # The aggregate's scan export shares the query route but has no default test invocation.
    for item in companion["operations"]:
        if any(case["function"] == item["operation"] for case in cases):
            continue
        key = "transactionCommand" if item["mode"] == "strict-command" else "transactionQuery"
        peer = next((case for case in cases if key in case), None)
        require(peer is not None, "transaction-operation-scope-unavailable")
        transaction_binding.require_installation(dict(peer, function=item["operation"]), descriptor["tenant"],
                                                 deployed, configuration, raw)


def stage(root, layout, current, node, saved, source, receipt):
    descriptor = saved["descriptor"]
    if "state" not in node:
        return "configure-node"
    node_test_profile.configuration(node, descriptor)
    require(node["dataDirectory"] == str(layout.data), "test-node-data-owner")
    operations = node["state"].get("operations")
    require(isinstance(operations, list), "configured-transaction-operations-required")
    operator = Client(current / "bin/latent", layout.client, root, phase4=True)
    transaction_profile.application_client(root, operator)
    from .node_test_signing import location
    signer = location(root, node)
    if not (signer / "test-signing-receipt.json").exists():
        require(not operations and not (root / "last-deployment.json").exists(),
                "transaction-existing-workspace-review-required")
        return "prepare-signer"
    from .node_test_signing import selected
    selected(signer, receipt)
    require(node["supplyChain"] == {"mode": "enforced", "policyFile": str(signer / "test-signing/policy.json")},
            "signed-test-profile-changed")
    if not operations:
        return "operations-disabled"
    require((root / "last-deployment.json").exists(), "transaction-operation-without-deployment")
    scoped_operations(node["state"], descriptor, source, receipt, state.load(root, "last-deployment.json"))
    return "recorded-scope-matched"


def inspect(root: Path, layout, current: Path):
    from tools.native_runtime import files, verify

    require(root.name.startswith("test-"), "disposable-transaction-node-required")
    saved = state.load(root, "project.json")
    source, receipt = build.accepted(root, saved)
    result = requirements(saved["descriptor"], source, receipt)
    require(paths.digest_file(current / "bin", "latent", 268435456)[0] == receipt["packager"],
            "runtime-packager-changed-rebuild-required")
    release = decode(files.read(current / "release-source.json", 65536), 65536)
    engine = release["engine"]
    # Check support for the requested profile even before the operator enables state.
    require(verify.abi_profile(current, {"state": {}}, engine) == TRANSACTION_HOST_ABI
            and engine["transactionState"]["hostAbiDigest"] == transaction_binding.HOST_ABI_DIGEST,
            "transaction-runtime-abi-mismatch")
    node = decode(paths.read(layout.node.parent, layout.node.name))
    result["stage"] = stage(root, layout, current, node, saved, source, receipt)
    return {"transactionReview": result, "authorityChecked": False, "brokerObserved": False, "executionAttempted": False}
