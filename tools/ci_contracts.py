#!/usr/bin/env python3
"""Read the reviewed workflow and job contracts. Write proposals only to untracked output."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import ci_lane_inventory as lanes, ci_suite_inventory as registry

SCHEMA = "latent.ci.contracts.v1"
DIRECTORY = "tools/ci/contracts"
MAX_FRAGMENTS = 2048
COMMON = {"schemaVersion", "kind", "reviewReason"}
KINDS = {
    "workflow": {"workflow", "policy", "requiredJobs"},
    "job": {"workflow", "jobId", "definition"},
}


def require(condition: Any, reason: str) -> None:
    registry.require(condition, reason)


def safe_path(root: Path, name: str, *, regular: bool = True) -> Path:
    require(registry.path_name(name) and ":" not in name, "unsafe-contract-path")
    root = root.absolute()
    require(root.is_dir() and not root.is_symlink(), "unsafe-contract-root")
    path = root
    for part in name.split("/"):
        path = path / part
        require(not path.is_symlink(), "symlink-contract-path:" + name)
    require(path.resolve().is_relative_to(root.resolve()), "escaping-contract-path")
    if regular:
        require(stat.S_ISREG(path.lstat().st_mode), "nonregular-contract-path:" + name)
    return path


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def read_json(path: Path) -> dict:
    def constant(_value: str) -> None:
        raise ValueError("nonfinite-contract-number")
    with path.open("rb") as source:
        raw = source.read(registry.MAX_BYTES + 1)
    require(len(raw) <= registry.MAX_BYTES, "contract-byte-limit")
    value = json.loads(raw, object_pairs_hook=registry.unique_object, parse_constant=constant)
    require(isinstance(value, dict), "contract-object-required")
    return value


def workflow_paths(root: Path) -> list[Path]:
    directory = safe_path(root, ".github/workflows", regular=False)
    require(directory.is_dir(), "missing-workflow-directory")
    paths = [safe_path(root, path.relative_to(root).as_posix()) for path in sorted(directory.iterdir())
             if path.suffix in {".yml", ".yaml"}]
    require(paths, "empty-workflow-inventory")
    return paths


def observed_workflows(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): lanes.structural_workflow(lanes.workflow_model(path.read_text()))
            for path in workflow_paths(root)}


def workflow_name(value: Any) -> str:
    require(isinstance(value, str) and re.fullmatch(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml", value),
            "invalid-contract-workflow")
    return value.rsplit("/", 1)[1]


def fragment_path(record: dict) -> str:
    require(isinstance(record, dict), "contract-object-required")
    kind = record.get("kind")
    require(isinstance(kind, str) and kind in KINDS and set(record) == COMMON | KINDS[kind], "contract-fields-or-kind")
    require(record["schemaVersion"] == SCHEMA, "unsupported-contract-schema")
    require(isinstance(record["reviewReason"], str) and record["reviewReason"].strip(), "missing-contract-review-reason")
    workflow = workflow_name(record["workflow"])
    if kind == "workflow":
        return f"workflows/{workflow}/workflow.json"
    job = record["jobId"]
    require(isinstance(job, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", job), "invalid-contract-job")
    return f"workflows/{workflow}/jobs/{job}.json"


def fragments(root: Path, directory: Path | None = None) -> dict[str, dict]:
    directory = directory or root / DIRECTORY
    require(directory.absolute().is_relative_to(root.absolute()), "contract-directory-outside-repository")
    safe_path(root, directory.relative_to(root).as_posix(), regular=False)
    require(directory.is_dir(), "missing-contract-directory")
    records = {}
    directories = set()
    parents = set()
    for path in sorted(directory.rglob("*")):
        safe_path(root, path.relative_to(root).as_posix(), regular=False)
        relative = path.relative_to(directory).as_posix()
        if path.is_dir():
            directories.add(relative)
            continue
        require(path.suffix == ".json", "unexpected-contract-fragment:" + relative)
        safe_path(root, path.relative_to(root).as_posix())
        record = read_json(path)
        require(relative == fragment_path(record), "misplaced-or-duplicate-contract:" + relative)
        records[relative] = record
        require(len(records) <= MAX_FRAGMENTS, "contract-fragment-limit")
        parents.update(parent.as_posix() for parent in Path(relative).parents if parent != Path("."))
    require(records, "empty-contract-directory")
    require(directories == parents, "unexpected-empty-contract-directory")
    return dict(sorted(records.items()))


def assemble(records: dict[str, dict]) -> dict:
    data = {"schemaVersion": SCHEMA, "after": {}, "workflowContracts": {}}
    policies, jobs = {}, {}
    for record in records.values():
        fragment_path(record)
        kind = record["kind"]
        if kind == "workflow":
            name = record["workflow"]
            require(name not in policies, "duplicate-workflow-contract")
            require(isinstance(record["policy"], dict) and "jobs" not in record["policy"], "workflow-policy-fields")
            required = record["requiredJobs"]
            require(isinstance(required, list) and required and all(isinstance(job, str) for job in required)
                    and required == sorted(set(required)), "empty-or-duplicate-required-jobs")
            policies[name] = record
        else:
            name, job = record["workflow"], record["jobId"]
            require(job not in jobs.setdefault(name, {}), "duplicate-job-contract")
            require(isinstance(record["definition"], dict), "job-definition-type")
            jobs[name][job] = record["definition"]
    require(set(policies) == set(jobs) and policies, "missing-or-extra-workflow-contract")
    for name, policy in policies.items():
        require(set(policy["requiredJobs"]) == set(jobs[name]), "missing-or-extra-job-contract:" + name)
        model = {**policy["policy"], "jobs": jobs[name]}
        lanes.validate_workflow_model(model)
        data["workflowContracts"][name] = model
        data["after"].update(lanes.run_commands(name, model))
    return data


def load(root: Path = registry.ROOT, directory: Path | None = None) -> dict:
    return assemble(fragments(root, directory))


def record(kind: str, reason: str, **fields: Any) -> dict:
    value = {"schemaVersion": SCHEMA, "kind": kind, "reviewReason": reason, **fields}
    fragment_path(value)
    return value


def write_records(directory: Path, records: list[dict]) -> None:
    directory = directory.absolute()
    for value in records:
        path = directory / fragment_path(value)
        text = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
        require(len(text.encode("utf-8")) <= registry.MAX_BYTES, "contract-byte-limit")
        # Check the complete destination chain, not just the output directory.
        # Otherwise a pre-existing nested proposal symlink could escape it.
        for parent in (path, *path.parents):
            require(not parent.is_symlink(), "symlink-contract-proposal-path")
        require(not path.exists(), "refuse-overwrite-contract-proposal")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as output:
            output.write(text)


def propose(root: Path, kind: str, source: str, job: str | None, output: Path, reason: str) -> Path:
    """Propose one reviewed change and preserve every required job and command."""
    require(reason.strip(), "proposal-needs-review-reason")
    require(output.absolute().is_relative_to((root / "target/ci/proposals").absolute()), "proposal-output-must-be-untracked")
    safe_path(root, output.relative_to(root).as_posix(), regular=False)
    existing = fragments(root)
    assemble(existing)
    require(kind in KINDS, "unsupported-proposal-kind")
    model = lanes.structural_workflow(lanes.workflow_model(safe_path(root, source).read_text()))
    workflow_name(source)
    if kind == "workflow":
        value = record(kind, reason, workflow=source, policy={k: v for k, v in model.items() if k != "jobs"}, requiredJobs=sorted(model["jobs"]))
        previous = existing.get(fragment_path(value))
        require(previous is None or set(previous["requiredJobs"]) <= set(value["requiredJobs"]), "proposal-would-remove-required-job")
    else:
        require(job in model["jobs"], "proposal-job-missing")
        path = f"workflows/{workflow_name(source)}/jobs/{job}.json"
        previous = existing.get(path)
        value = record(kind, reason, workflow=source, jobId=job, definition=model["jobs"][job])
        actual = lanes.run_commands(source, {"jobs": {job: value["definition"]}})
        old = lanes.run_commands(source, {"jobs": {job: previous["definition"]}}) if previous else {}
        require(set(old) <= set(actual), "proposal-would-remove-required-command")
    write_records(output, [value])
    return output / fragment_path(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    proposal = commands.add_parser("propose", help="prepare one untracked fragment for explicit review")
    proposal.add_argument("kind", choices=("workflow", "job"))
    proposal.add_argument("source")
    proposal.add_argument("--job")
    proposal.add_argument("--output", type=Path, default=registry.ROOT / "target/ci/proposals")
    proposal.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        output = args.output if args.output.is_absolute() else registry.ROOT / args.output
        print(propose(registry.ROOT, args.kind, args.source, args.job, output, args.reason))
        return 0
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(f"CI contract proposal failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
