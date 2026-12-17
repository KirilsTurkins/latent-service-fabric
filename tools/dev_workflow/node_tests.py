"""Bind application-test evidence to a confirmed, still-selected deployment."""
from pathlib import Path

from . import state
from .common import DevError, members, require, sha


def require_project(root: Path, expected: dict) -> dict:
    """Check under the helper's workspace lock before preparing any fixture."""
    members(expected, {"source", "recipe"})
    source, recipe = sha(expected["source"]), sha(expected["recipe"])
    if (root / "project.json").exists() and (root / "last-build.json").exists():
        saved = state.load(root, "project.json")
        receipt = state.load(root, "last-build.json")["receipt"]
        if (source == saved["snapshot"] == receipt["source"]
                and recipe == saved["trust"] == receipt["recipe"]):
            return saved
    raise DevError("test-project-mismatch-rebuild-and-deploy", diagnostics=[{
        "path": "latent.project.json", "line": 1, "column": 1, "severity": "error",
        "code": "test-project-mismatch",
        "message": "No matching accepted build. Review the project, run dev build with this --project, "
                   "then review and run dev deploy in the same workspace before testing."
    }])


def target(root: Path, descriptor: dict, receipt: dict, cli, *, phase4: bool = False) -> tuple[dict, dict, list]:
    require((root / "last-deployment.json").exists(), "test-requires-confirmed-deployment")
    deployed = state.load(root, "last-deployment.json")
    require(deployed["source"] == receipt["source"]
            and deployed["componentDigest"] == receipt["artifacts"]["component"],
            "test-build-is-not-confirmed-deployment")
    profile = ("--phase4",) if phase4 else ()
    observed = cli.call(*profile, "deployment", "get", deployed["deployment"], "--operation-snapshot")
    require(observed["outcomeKnown"] and observed["category"] == "success",
            "test-deployment-observation-unavailable")
    current = observed["data"].get("deployment")
    require(isinstance(current, dict) and current["generation"] == deployed["generation"],
            "test-deployment-changed-no-invocation")
    manifest = current["manifest"]
    require(manifest["metadata"]["tenant"] == descriptor["tenant"]
            and manifest["metadata"]["name"] == deployed["deployment"]
            and manifest["spec"]["service"] == descriptor["service"]
            and manifest["spec"]["publication"] == deployed["publication"]
            and manifest["spec"]["release"] == deployed["componentDigest"],
            "test-deployment-target-mismatch")
    generation = observed["data"]["routeGeneration"]
    require(isinstance(generation, str) and generation.isdecimal(), "test-route-generation-required")
    return deployed, {"publicationId": deployed["publication"], "releaseDigest": deployed["componentDigest"],
                      "routeGeneration": generation}, manifest["spec"].get("grants", [])
