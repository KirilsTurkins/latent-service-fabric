"""An explicitly reviewed aggregate event profile carries references, never provider credentials."""
from __future__ import annotations

import json
from pathlib import Path
import re

from . import paths
from .common import TRANSACTION_HOST_ABI, decode, identifier, members, require

STATE = "latent:state/key-value@0.2.0"
INTENT = "latent:intents/staging@0.1.0"
CAPABILITIES = {
    "state": STATE,
    "staging": INTENT,
    "clockMonotonic": "latent:clock/monotonic@0.1.0",
    "clockWall": "latent:clock/wall@0.1.0",
    "random": "latent:random/random@0.1.0",
}
OPERATIONS = {
    "state": ("acquire-command", "acquire-query", "info", "query-info", "get", "get-query", "scan", "scan-query",
              "describe-page", "page-next", "put", "delete", "commit", "read-result"),
    "staging": ("stage",), "clockMonotonic": ("now-nanos",), "clockWall": ("now-unix-millis",),
    "random": ("u64-value",),
}


def policies(descriptor):
    require(descriptor["hostAbi"] == TRANSACTION_HOST_ABI, "transaction-profile-requires-transaction-abi")
    selected = members(descriptor["transactionProfile"], {"schemaVersion", "idempotencyProfile", "policies"})
    require(selected["schemaVersion"] == "latent.dev.transaction-profile.v1"
            and isinstance(selected["idempotencyProfile"], str)
            and re.fullmatch(r"js-window-v1:[0-9a-f]{64}", selected["idempotencyProfile"]),
            "reviewed-transaction-event-profile-required")
    language = descriptor["language"]
    names = {"state", "staging"}
    if language in {"java", "dotnet", "go"}:
        names.add("clockMonotonic")
    if language in {"java", "go"}:
        names.add("clockWall")
    if language == "go":
        names.add("random")
    values = members(selected["policies"], names)
    require(len({identifier(value) for value in values.values()}) == len(names), "distinct-transaction-policies-required")
    return values


def inputs(descriptor, project_raw, companion):
    """Use the same application inputs as the six language creators."""
    from tools.transaction_guest_project import current_event_requirements, EVENT_REQUIREMENTS
    policies(descriptor)
    owner = decode(project_raw)
    require(owner.get("service") == descriptor["service"] and owner.get("name") == descriptor["name"]
            and owner.get("tenant") == descriptor["tenant"], "transaction-profile-application-mismatch")
    language = descriptor["language"]
    profile = descriptor["transactionProfile"]["idempotencyProfile"]
    event = current_event_requirements(owner, companion, profile)
    marker = {"schemaVersion": f"latent.{language}.current-event-source-input.v1", "idempotencyProfile": profile}
    return {name: json.dumps(value, indent=2).encode() + b"\n" for name, value in (
        (language + "-current-event-profile.json", marker), (EVENT_REQUIREMENTS, event))}


def deployment_grants(descriptor, source: Path):
    """Check the selected requirement against the actual signed package inputs before publishing."""
    from tools.transaction_guest_project import EVENT_REQUIREMENTS
    selected = policies(descriptor)
    artifacts = descriptor["artifacts"]
    app = source / descriptor["build"]["workingDirectory"]
    companion = paths.read(source, artifacts["transactionBinding"])
    require(paths.read(app, "transaction-binding.json") == companion, "transaction-profile-companion-changed")
    expected = inputs(descriptor, paths.read(app, "capsule-project.json"), companion)
    for name, value in expected.items():
        require(paths.read(app, name, 8192) == value, "transaction-profile-edited-reselect-required")
    recipe = decode(paths.read(source, artifacts["packageSource"]))
    layers = [row for row in recipe.get("layers", []) if row.get("path") == EVENT_REQUIREMENTS]
    require(len(layers) == 1 and layers[0].get("role") == "asset" and layers[0].get("mediaType") == "application/json"
            and layers[0].get("source") == EVENT_REQUIREMENTS, "transaction-package-event-asset-required")
    package = source / Path(artifacts["packageSource"]).parent
    require(paths.read(package, EVENT_REQUIREMENTS, 8192) == expected[EVENT_REQUIREMENTS],
            "transaction-profile-package-mismatch")
    capsule = decode(paths.read(source, artifacts["capsule"]))
    imports = capsule.get("imports")
    require(isinstance(imports, list) and len(imports) == len(selected)
            and all(row.get("optional") is False for row in imports)
            and {row.get("contract") for row in imports} == {CAPABILITIES[key] for key in selected},
            "transaction-profile-imports-changed")
    return [{"capability": CAPABILITIES[name], "policy": selected[name], "operations": list(OPERATIONS[name])}
            for name in sorted(selected)]


def application_client(root, operator, *, original=None):
    """The operator selects one local application actor independently from the project."""
    import os
    from tools.native_runtime import files
    from tools.native_runtime.configuration import client_document
    from .client import Client
    from .common import digest

    require(root.name.startswith("test-") and operator.phase4, "disposable-transaction-node-required")
    node = decode(paths.read(root / "runtime/config", "node.json", 65536), 65536)
    caller = root / "transaction-caller.json"
    raw = files.read(caller, 8192, private=True, owners={0, os.geteuid()})
    value = decode(raw, 8192)
    require(isinstance(value, dict) and isinstance(value.get("profiles"), list) and len(value["profiles"]) == 1
            and isinstance(value["profiles"][0], dict), "one-transaction-application-profile-required")
    profile = value["profiles"][0]
    matches = [item for item in node["credentials"] if item.get("token") == profile.get("token")]
    require(len(matches) == 1 and matches[0].get("role") == "invoke" and matches[0].get("tenant") == "examples"
            and profile.get("tenant") == "examples", "installed-transaction-invoke-credential-required")
    subject = identifier(matches[0].get("subject"))
    require(original is None or subject == original, "transaction-recovery-requires-original-caller")
    expected = client_document(node)
    expected["profiles"][0]["token"] = matches[0]["token"]
    require(value == expected, "transaction-application-client-must-match-local-node")
    selected = Client(operator.binary, caller, root, deadline=operator.deadline, phase4=True)
    selected.pin_config(digest(raw))
    return selected, subject


def ensure_prepared(operator, deployed):
    """Observe the selected publication before opening a durable command intent."""
    from .client import successful
    publication = deployed["publication"]
    status = successful(operator.call("release", "lifecycle", "--publication", publication))["status"]
    require(status.get("eligibility") == "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE"
            and status["record"]["componentDigest"] == deployed["componentDigest"],
            "transaction-test-publication-unavailable")
    result = successful(operator.call("--rpc-timeout-ms", "125000", "release", "prepare",
        "--publication", publication, "--lifecycle-generation", status["record"]["generation"],
        "--maximum-wait-ms", "120000", timeout=130))
    require(result.get("componentDigest") == deployed["componentDigest"] and result.get("prepared") is True
            and result.get("executionAuthorized") is False, "transaction-test-preparation-required")
