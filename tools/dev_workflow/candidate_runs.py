"""Select complete candidate downloads from bounded Actions metadata.

The catalog describes transfer costs and availability. Only the original
attestations authenticate the selected contents.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from . import bundle
from .common import require, sha

MAX_DOWNLOAD = bundle.MAX_BUNDLE + 4 * 1024 * 1024


@dataclass(frozen=True)
class Run:
    number: str
    source: str
    branch: str
    repository_id: int
    artifacts: list[dict]

    def select(self, role: str, prefix: str) -> dict:
        name = prefix + self.source
        matches = [item for item in self.artifacts if item.get("name") == name]
        require(len(matches) == 1, "unique-unexpired-candidate-required-" + role)
        row = matches[0]
        size = row.get("size_in_bytes")
        require(row.get("expired") is False and type(size) is int and 0 < size <= MAX_DOWNLOAD,
                "unique-unexpired-candidate-required-" + role)
        origin = row.get("workflow_run")
        require(isinstance(origin, dict) and origin.get("id") == int(self.number)
                and origin.get("head_sha") == self.source and origin.get("head_branch") == self.branch
                and origin.get("repository_id") == origin.get("head_repository_id") == self.repository_id,
                "candidate-artifact-run-mismatch-" + role)
        require(type(row.get("id")) is int and row["id"] > 0, "candidate-artifact-id-required")
        return {"run": self.number, "name": name, "id": row["id"], "size": size,
                "digest": sha(row.get("digest")), "expiresAt": row.get("expires_at")}


def catalog(get, number: str, policy: dict) -> Run:
    require(isinstance(number, str) and re.fullmatch(r"[1-9][0-9]{0,19}", number), "numeric-run-required")
    endpoint = f"repos/{bundle.REPOSITORY}/actions/runs/{number}"
    run = get(endpoint)
    require(isinstance(run, dict), "successful-approved-run-required")
    repository, head = run.get("repository"), run.get("head_repository")
    require(type(run.get("id")) is int and run["id"] == int(number)
            and run.get("status") == "completed" and run.get("conclusion") == "success"
            and isinstance(repository, dict) and isinstance(head, dict)
            and run.get("event") in {"workflow_dispatch", "push"} and run.get("path") == policy["workflow"]
            and repository.get("full_name") == head.get("full_name") == bundle.REPOSITORY
            and type(repository.get("id")) is int and repository["id"] == head.get("id") > 0
            and run.get("head_sha") == policy["sourceCommit"]
            and isinstance(run.get("head_branch"), str) and "refs/heads/" + run["head_branch"] == policy["sourceRef"],
            "successful-approved-run-required")
    inventory = get(endpoint + "/artifacts?per_page=100")
    require(isinstance(inventory, dict) and type(inventory.get("total_count")) is int, "candidate-inventory-limit")
    rows = inventory.get("artifacts")
    require(isinstance(rows, list) and inventory.get("total_count") == len(rows) <= 100
            and all(isinstance(item, dict) for item in rows), "candidate-inventory-limit")
    return Run(number, run["head_sha"], run["head_branch"], repository["id"], rows)


def select(developer: Run, products, runtime: Run | None = None, *, starter: bool = False) -> dict:
    """Resolve the whole request before fetching even the first archive."""
    rows = {}
    if starter:
        rows["setup"] = developer.select("setup", "developer-setup-candidate-")
    if runtime:
        require(runtime.source == developer.source, "different-candidate-sources")
        rows["native"] = runtime.select("native", "native-runtime-candidate-development-test-")
    for item in products:
        require(item.directory not in rows, "duplicate-candidate-role")
        rows[item.directory] = developer.select(item.directory, item.artifact + "-candidate-")
    require(rows and len({row["id"] for row in rows.values()}) == len(rows), "distinct-candidate-archives-required")
    return rows
