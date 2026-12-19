"""Reviewed transaction profiles carry references, never provider credentials."""
from __future__ import annotations

import json
from pathlib import Path
import re

from . import paths
from .common import TRANSACTION_HOST_ABI, decode, identifier, members, require

COUNTER_PROFILE = "latent.dev.counter.v1"
DRAFT_PROFILE = "latent.dev.order-draft-profile.v1"
DRAFT_SOURCE = "order-draft-source.json"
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


# Only the mandatory imports on the delivered transactional-aggregate.
# The built descriptor and the published package are checked again at review.
SUPPORT = {'c': (), 'typescript': (), 'rust': (), 'dotnet': ('clockMonotonic',),
           'java': ('clockMonotonic', 'clockWall'), 'go': ('clockMonotonic', 'clockWall', 'random')}


def runtime_policies(language):
    require(language in SUPPORT, 'unsupported-transaction-guest')
    return {key: 'aggregate-' + key.lower() for key in SUPPORT[language]}


def policies(descriptor):
    require(descriptor["hostAbi"] == TRANSACTION_HOST_ABI, "transaction-profile-requires-transaction-abi")
    selected = descriptor["transactionProfile"]
    require(isinstance(selected, dict), "transaction-profile-object-required")
    counter = selected.get("schemaVersion") == COUNTER_PROFILE
    if counter:
        members(selected, {"schemaVersion", "policies"})
    elif selected.get("schemaVersion") == DRAFT_PROFILE:
        from .order_draft import names
        members(selected, {"schemaVersion", "draftId", "eventProfile", "httpProfile", "policies"})
        names(descriptor["language"], selected["draftId"])
        require(isinstance(selected["httpProfile"], str)
                and re.fullmatch(r"qualified-http-v1:[0-9a-f]{64}", selected["httpProfile"]),
                "reviewed-order-draft-http-profile-required")
        event = selected["eventProfile"]
    else:
        members(selected, {"schemaVersion", "idempotencyProfile", "policies"})
        require(selected["schemaVersion"] == "latent.dev.transaction-profile.v1", "unknown-transaction-profile")
        event = selected["idempotencyProfile"]
    if not counter:
        require(isinstance(event, str) and re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event),
                "reviewed-transaction-event-profile-required")
    language = descriptor["language"]
    names = {"state"} if counter else {"state", "staging"}
    if language in {"java", "dotnet", "go"}:
        names.add("clockMonotonic")
    if language in {"java", "go"}:
        names.add("clockWall")
    if language == "go":
        names.add("random")
    values = members(selected["policies"], names)
    require(len({identifier(value) for value in values.values()}) == len(names), "distinct-transaction-policies-required")
    return values


def draft_inputs(descriptor, owner, companion, origin: bytes, *, initializing: bool):
    from tools.transaction_guest_project import (
        EVENT_REQUIREMENTS, HTTP_REQUIREMENTS, REFERENCE_WORLD, reference_binding,
        reference_http_requirements, reference_event_requirements,
    )
    profile = descriptor["transactionProfile"]
    marker = decode(origin, 8192)
    fields = {"formatVersion", "application", "language", "world", "draftId", "source", "sourceDigest",
              "witDigest", "stateSchema", "namespace"}
    members(marker, fields if initializing else fields | {"httpProfile", "eventProfile"})
    from .order_draft import names
    binding = reference_binding(owner, companion)
    name, service, namespace = names(descriptor["language"], profile["draftId"])
    require((owner["name"], owner["service"], binding["namespace"]) == (name, service, namespace),
            "order-draft-selection-mismatch")
    require(marker["formatVersion"] == 1 and marker["application"] == "order-draft-v1"
            and marker["world"] == REFERENCE_WORLD and marker["language"] == descriptor["language"]
            and isinstance(marker["draftId"], str)
            and marker["namespace"] == binding["namespace"] == "order-drafts-" + marker["draftId"]
            and marker["stateSchema"] == binding["stateSchema"], "order-draft-template-binding-changed")
    selected = {**marker, "httpProfile": profile["httpProfile"], "eventProfile": profile["eventProfile"]}
    return {name: json.dumps(value, indent=2).encode() + b"\n" for name, value in (
        (DRAFT_SOURCE, selected),
        (EVENT_REQUIREMENTS, reference_event_requirements(owner, companion, selected["eventProfile"])),
        (HTTP_REQUIREMENTS, reference_http_requirements(owner, companion, selected["httpProfile"])),
    )}


def inputs(descriptor, project_raw, companion, *, draft=None, initializing=False):
    """Use the same application inputs as the six language creators."""
    from tools.transaction_guest_project import current_event_requirements, EVENT_REQUIREMENTS, REFERENCE_WORLD
    policies(descriptor)
    owner = decode(project_raw)
    require(owner.get("service") == descriptor["service"] and owner.get("name") == descriptor["name"]
            and owner.get("tenant") == descriptor["tenant"], "transaction-profile-application-mismatch")
    if descriptor["transactionProfile"]["schemaVersion"] == DRAFT_PROFILE:
        require(draft is not None and owner.get("world") == REFERENCE_WORLD,
                "order-draft-template-required")
        return draft_inputs(descriptor, owner, companion, draft, initializing=initializing)
    require(draft is None and owner.get("world") != REFERENCE_WORLD, "aggregate-template-required")
    language = descriptor["language"]
    if descriptor["transactionProfile"]["schemaVersion"] == COUNTER_PROFILE:
        require(owner.get("world") == "examples:transactional-aggregate/service@1.0.0"
                and owner["limits"]["effectCount"] == owner["limits"]["outboundRequests"] == 0,
                "counter-must-be-state-only")
        return {}
    profile = descriptor["transactionProfile"]["idempotencyProfile"]
    event = current_event_requirements(owner, companion, profile)
    marker = {"schemaVersion": f"latent.{language}.current-event-source-input.v1", "idempotencyProfile": profile}
    return {name: json.dumps(value, indent=2).encode() + b"\n" for name, value in (
        (language + "-current-event-profile.json", marker), (EVENT_REQUIREMENTS, event))}


def deployment_grants(descriptor, source: Path):
    """Check the selected requirement against the actual signed package inputs before publishing."""
    from tools.transaction_guest_project import EVENT_REQUIREMENTS, HTTP_REQUIREMENTS
    selected = policies(descriptor)
    artifacts = descriptor["artifacts"]
    app = source / descriptor["build"]["workingDirectory"]
    companion = paths.read(source, artifacts["transactionBinding"])
    require(paths.read(app, "transaction-binding.json") == companion, "transaction-profile-companion-changed")
    draft = descriptor["transactionProfile"]["schemaVersion"] == DRAFT_PROFILE
    expected = inputs(descriptor, paths.read(app, "capsule-project.json"), companion,
                      draft=paths.read(app, DRAFT_SOURCE, 8192) if draft else None)
    for name, value in expected.items():
        require(paths.read(app, name, 8192) == value, "transaction-profile-edited-reselect-required")
    recipe = decode(paths.read(source, artifacts["packageSource"]))
    assets = set(expected) & {EVENT_REQUIREMENTS, HTTP_REQUIREMENTS}
    layers = [row for row in recipe.get("layers", []) if row.get("path") in {EVENT_REQUIREMENTS, HTTP_REQUIREMENTS}]
    require(len(layers) == len(assets) and {row["path"] for row in layers} == assets,
            "transaction-package-effect-assets-required")
    package = source / Path(artifacts["packageSource"]).parent
    for layer in layers:
        name = layer["path"]
        require(layer.get("role") == "asset" and layer.get("mediaType") == "application/json"
                and layer.get("source") == name, "transaction-package-effect-asset-required")
        require(paths.read(package, name, 8192) == expected[name], "transaction-profile-package-mismatch")
    capsule = decode(paths.read(source, artifacts["capsule"]))
    imports = capsule.get("imports")
    require(isinstance(imports, list) and len(imports) == len(selected)
            and all(row.get("optional") is False for row in imports)
            and {row.get("contract") for row in imports} == {CAPABILITIES[key] for key in selected},
            "transaction-profile-imports-changed")
    return [{"capability": CAPABILITIES[name], "policy": selected[name], "operations": list(OPERATIONS[name])}
            for name in sorted(selected)]


def review_deployment(descriptor, source: Path):
    grants = deployment_grants(descriptor, source)
    deployment = decode(paths.read(source, descriptor["artifacts"]["deployment"]))
    require(deployment["spec"].get("grants") == [], "transaction-profile-cannot-replace-other-grants")
    return grants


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
