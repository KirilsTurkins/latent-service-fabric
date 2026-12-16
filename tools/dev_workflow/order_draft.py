"""Select one named draft in an authenticated order-draft template."""
from __future__ import annotations

import base64
import json
import re

from .common import decode, encode, identifier, require


def names(language, draft):
    require(isinstance(draft, str) and len(draft) <= 32 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", draft),
            "order-draft-identifier-required")
    name = identifier(f"order-draft-{language}" + ("" if draft == "demo" else "-" + draft))
    return name, "examples/" + name, "order-drafts-" + draft


def edit_keys(draft):
    return [{"key": base64.b64encode(f"drafts/{draft}/{key}".encode("ascii")).decode("ascii"),
             "absent": True} for key in ("draft", "summary")]


def _write(content, path, value):
    content[path] = json.dumps(value, indent=2).encode() + b"\n"


def _scenarios(content, service, namespace, draft):
    from . import scenarios

    path = "tests/scenarios.json"
    cases = decode(content[path])
    scenarios.validate(cases, "node")
    rows = cases["scenarios"]
    require([row["id"] for row in rows] == ["order-draft-0", "order-draft-edit", "order-draft-reject"],
            "order-draft-template-scenarios-changed")
    for row in rows:
        row["service"] = service
        if row["function"] == "query":
            scope = row["transactionQuery"]
            data = [draft]
        else:
            require(row["function"] == "edit" and not row["required"], "order-draft-explicit-edit-required")
            scope = row["transactionCommand"]
            scope["expectedVersions"] = edit_keys(draft)
            data = decode(content[row["input"]])
            data[0]["draft-id"] = draft
        scope.update(namespace=namespace, route=service.split("/")[1])
        content[row["input"]] = encode(data)
    scenarios.validate(cases, "node")
    content[path] = encode(cases)


def select(project, content):
    """Derive application metadata only after checking the original signed snapshot."""
    from tools.transaction_guest_project import reference_binding
    from .transaction_profile import DRAFT_SOURCE

    language = project["language"]
    draft = project["transactionProfile"]["draftId"]
    name, service, namespace = names(language, draft)
    old, old_service, original_namespace = names(language, "demo")
    owner_path = "app/capsule-project.json"
    companion = "app/transaction-binding.json"
    marker_path = "app/" + DRAFT_SOURCE
    require(marker_path in content, "order-draft-template-required")
    owner = decode(content[owner_path])
    marker = decode(content[marker_path], 8192)
    require(project["name"] == owner["name"] == old and owner["service"] == project["service"] == old_service
            and marker.get("draftId") == "demo" and marker.get("namespace") == original_namespace,
            "order-draft-template-identity-changed")
    binding = reference_binding(owner, content[companion])
    require(binding["namespace"] == original_namespace and binding["stateSchema"] == marker["stateSchema"],
            "order-draft-original-companion-changed")
    if name != old:
        _write(content, owner_path, dict(owner, name=name, service=service))
        _write(content, companion, dict(binding, deployment=name, binding=name, capsule=service, namespace=namespace))
        _write(content, marker_path, dict(marker, draftId=draft, namespace=namespace))
        # Rust's package identity occurs in the author manifest and the root
        # entry of its captured lock. No dependency or source can be changed.
        if language == "rust":
            before = f'name = "{old}"\n'.encode()
            after = f'name = "{name}"\n'.encode()
            for path in ("app/Cargo.lock", "app/Cargo.toml"):
                require(content[path].count(before) == 1, "order-draft-rust-package-identity")
                content[path] = content[path].replace(before, after)
        content["app/README.md"] = content["app/README.md"].replace(old.encode(), name.encode())
        _scenarios(content, service, namespace, draft)
    return dict(project, name=name, service=service)
