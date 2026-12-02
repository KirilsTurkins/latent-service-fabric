"""Bind every executable external action to a reviewed dependency snapshot."""
from __future__ import annotations

from pathlib import Path
import re
import yaml

from tools import workflow_action_yaml
from tools.security_common import SecurityError, decode_json, digest, read_file, require

RECORD = ".github/security/actions.json"
PREFIX = ".github/security/actions/"


def references(payload: bytes):
    try:
        return workflow_action_yaml.references(payload.decode())
    except (yaml.YAMLError, ValueError, UnicodeError, RecursionError):
        raise SecurityError("invalid-action-graph-yaml") from None


def verify(repo: Path, paths: list[str]) -> list[dict]:
    pending = [path for path in paths if path.startswith(".github/workflows/")
               and path.endswith((".yml", ".yaml"))]
    if not pending:
        return []
    configuration = decode_json(read_file(repo, RECORD))
    require(configuration.get("schema") == 2, "invalid-action-graph-policy")
    actions = configuration.get("actions")
    require(isinstance(actions, dict) and 0 < len(actions) <= 64, "invalid-action-graph-count")
    seen_files, seen_actions, records = set(), set(), []
    while pending:
        path = pending.pop()
        if path in seen_files:
            continue
        seen_files.add(path)
        require(len(seen_files) <= 320, "action-graph-file-limit")
        for reference in references(read_file(repo, path, 128 * 1024)):
            value = reference.value
            if value.startswith(("./", "$/")):
                directory = value[2:]
                if directory.startswith(".github/workflows/") and directory in paths:
                    pending.append(directory)
                    continue
                candidates = [directory + "/" + name for name in ("action.yml", "action.yaml")
                              if directory + "/" + name in paths]
                require(len(candidates) == 1, "unresolved-local-action-graph")
                pending.extend(candidates)
                continue
            # Identify the offending source without echoing an untrusted action
            # value. All policy/refusal checks remain mandatory.
            require(value in actions,
                    f"unreviewed-external-action-graph:{path}:{reference.line}")
            if value in seen_actions:
                continue
            seen_actions.add(value)
            row = actions[value]
            source, revision = value.rsplit("@", 1)
            require(re.fullmatch(r"[0-9a-f]{40}", revision) is not None, "action-graph-revision-drift")
            snapshot = PREFIX + source.replace("/", "--") + "-" + revision[:12] + ".yml.snapshot"
            require(isinstance(row, dict) and row.get("snapshot") == snapshot,
                    "action-entrypoint-drift")
            require(digest(read_file(repo, snapshot)) == row.get("sha256"), "action-dependency-snapshot-drift")
            pending.append(snapshot)
            records.append({"path": snapshot, "reference": value, "coverage": "reviewed-external-action-graph",
                            "upstream": "/".join(source.split("/")[:2]), "packages": 0})
    require(seen_actions == set(actions), "unused-or-stale-action-graph")
    return records
