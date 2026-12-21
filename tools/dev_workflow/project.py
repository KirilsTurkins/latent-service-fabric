"""Language-owned templates and recipes, never a replacement guest SDK."""
from __future__ import annotations

from pathlib import Path
import re

from . import paths, snapshot
from .common import HOST_ABI, TRANSACTION_HOST_ABI, MAX_DOCUMENT, decode, digest, encode, guest_host_abi, identifier, integer, members, require, sha

LANGUAGES = {"rust": 544, "c": 545, "typescript": 546, "go": 547, "java": 548, "dotnet": 549}


def guest_recipe_arguments(language: str) -> list[str]:
    return ['python', '-I', '-B', '@tool:recipe', '--language', language, '--project', '.', '--output', '../output']


def validate(value: dict) -> dict:
    members(value, {"schemaVersion", "name", "tenant", "service", "language", "template", "hostAbi",
                    "inputRoots", "exclude", "build", "artifacts", "scenarios"}, {"dependencyInputs", "resourceInputs", "transactionProfile"})
    if "dependencyInputs" in value:
        from . import dependencies
        dependencies.validate(value["dependencyInputs"])
    if "resourceInputs" in value:
        from . import resource_inputs
        resource_inputs.validate(value["resourceInputs"])
    require(value["schemaVersion"] == "latent.dev.project.v1", "project-version")
    for key in ("name", "tenant"):
        identifier(value[key])
    require(isinstance(value["service"], str) and re.fullmatch(r"[a-z][a-z0-9-]*/[a-z][a-z0-9-]*", value["service"]),
            "invalid-service")
    require(value["language"] in LANGUAGES, "unsupported-guest-language")
    template = members(value["template"], {"ownerIssue", "revision", "sha256"})
    require(template["ownerIssue"] == LANGUAGES[value["language"]]
            and isinstance(template["revision"], str) and re.fullmatch(r"[a-f0-9]{40}", template["revision"]),
            "language-template-owner-or-revision")
    sha(template["sha256"])
    guest_host_abi(value["hostAbi"])
    if "transactionProfile" in value:
        from .transaction_profile import policies
        policies(value)
    for key in ("inputRoots", "exclude"):
        require(isinstance(value[key], list) and len(value[key]) <= 64, "project-path-count")
        for name in value[key]:
            paths.relative(name)
    require(value["inputRoots"], "project-inputs-required")
    require(len(set(map(paths.alias, value["inputRoots"]))) == len(value["inputRoots"]), "duplicate-input-root")
    build = members(value["build"], {"argv", "workingDirectory", "outputRoot", "tools", "target",
                                    "hostTargets", "timeoutSeconds", "maximumOutputBytes"}, {"inventory", "adapter"})
    require(build["target"] == "wasm-component", "guest-component-target-required")
    require(isinstance(build["hostTargets"], list) and 0 < len(build["hostTargets"]) <= 4
            and set(build["hostTargets"]) <= {"linux-x86_64", "windows-x86_64"}, "unsupported-guest-build-host")
    require(isinstance(build["argv"], list) and 0 < len(build["argv"]) <= 64, "recipe-argv-limit")
    for argument in build["argv"]:
        require(isinstance(argument, str) and 0 < len(argument) <= 4096 and "\0" not in argument, "recipe-argument")
    for key in ("workingDirectory", "outputRoot"):
        paths.relative(build[key])
    require(all(paths.alias(name.split("/")[0]) != "build-cache"
                for name in [*value["inputRoots"], build["outputRoot"], build["workingDirectory"]]), "controller-cache-path-reserved")
    require(isinstance(build["tools"], list) and 0 < len(build["tools"]) <= 16, "recipe-tools-required")
    tool_names = set()
    for tool in build["tools"]:
        members(tool, {"name", "path", "version", "sha256"})
        identifier(tool["name"])
        require(tool["name"] not in tool_names, "duplicate-recipe-tool")
        tool_names.add(tool["name"])
        paths.relative(tool["path"])
        sha(tool["sha256"])
        require(isinstance(tool["version"], str) and 0 < len(tool["version"]) <= 80, "recipe-tool-version")
    require(build["argv"][0] in tool_names, "recipe-executable-must-be-pinned-tool")
    for argument in build["argv"][1:]:
        if argument.startswith("@tool:"):
            require(argument[6:] in tool_names, "unknown-recipe-tool-argument")
    if "inventory" in build:
        members(build["inventory"], {"path", "sha256"})
        paths.relative(build["inventory"]["path"])
        sha(build["inventory"]["sha256"])
    if "adapter" in build:
        require(build["adapter"] == {"language": value["language"], "ownerIssue": LANGUAGES[value["language"]], "version": "1"}
                and "inventory" in build, "language-adapter-owner-or-inventory")
    integer(build["timeoutSeconds"], 1, 900)
    integer(build["maximumOutputBytes"], 1, 4 * 1024 * 1024)
    artifacts = members(value["artifacts"], {"component", "capsule", "contracts", "deployment", "packageSource", "packageRoot"},
                        {"evidence", "transactionBinding"})
    require(("transactionBinding" in artifacts) == (value["hostAbi"] == TRANSACTION_HOST_ABI),
            "transaction-profile-requires-exact-companion-artifact")
    for name in artifacts.values():
        paths.relative(name)
        require(name.startswith(build["outputRoot"] + "/"), "artifact-outside-output-root")
    require(len(set(map(paths.alias, artifacts.values()))) == len(artifacts), "duplicate-artifact-path")
    require(all(not paths.alias(name).startswith(paths.alias(artifacts["packageRoot"]) + "/")
                for key, name in artifacts.items() if key != "packageRoot"), "package-output-overlaps-input")
    require(isinstance(value["scenarios"], list) and 0 < len(value["scenarios"]) <= 16, "scenario-file-limit")
    for name in value["scenarios"]:
        paths.relative(name)
    require(all(not paths.excluded(name) for name in value["inputRoots"]), "excluded-input-root")
    # Build output must never become a source input, including a parent input.
    require(not any(paths.alias(build["outputRoot"]) == paths.alias(name)
                    or paths.alias(build["outputRoot"]).startswith(paths.alias(name) + "/")
                    for name in value["inputRoots"]), "build-output-overlaps-source-inputs")
    return value


def load(root: Path) -> tuple[dict, str]:
    raw = paths.read(root, "latent.project.json", MAX_DOCUMENT)
    descriptor = validate(decode(raw))
    from . import dependencies, resource_inputs
    return validate(resource_inputs.bind(root, dependencies.bind(root, descriptor))), digest(raw)


def trust_identity(project: dict) -> str:
    # Source edits can reuse trust; recipe/tool/path/ABI/dependency changes cannot.
    return digest(encode(validate(project)))


def shared_source(name: str) -> bool:
    return name.removeprefix("callee/").startswith(("app/vendor/lsf/", "app/wit/deps/"))


def shared_object(template_root: Path, row: dict) -> Path:
    return template_root.parent / "_sdk" / sha(row["sha256"])[7:]


def template_source(template_root: Path, row: dict) -> bytes:
    name = row["path"]
    # Beta.0 includes these sources inline. A new kit carries their original
    # logical identities in each signed snapshot and one copy in the pool.
    if shared_source(name) and not paths.filesystem_path(template_root / name).exists():
        shared = shared_object(template_root, row)
        template_root, name = shared.parent, shared.name
    # Keep the legacy snapshot error category when a file grows. Check
    # length before retaining a whole template's worth of untrusted data.
    raw = paths.read(template_root, name, paths.MAX_FILE)
    require(len(raw) == row["size"], "snapshot-bytes-mismatch")
    return raw


def template_inputs(template_root: Path, manifest: dict, expected: str) -> tuple[dict, dict, dict[str, bytes]]:
    """Template bytes must already belong to an authenticated tool inventory."""
    members(manifest, {"schemaVersion", "project", "snapshot"})
    require(manifest["schemaVersion"] == "latent.dev.template.v1", "template-version")
    require(digest(encode(manifest)) == sha(expected), "template-identity-mismatch")
    project = validate(manifest["project"])
    record = manifest["snapshot"]
    snapshot.validate(record)
    require(project["template"]["sha256"] == record["identity"], "template-source-identity-mismatch")
    require("latent.project.json" not in {item["path"] for item in record["files"]}, "template-descriptor-collision")
    content = {item["path"]: template_source(template_root, item) for item in record["files"]}
    snapshot.verify_contents(record, content)
    return project, record, content


def scaffold(template_root: Path, destination: Path, manifest: dict, expected: str, *,
             transaction_profile: dict | None = None) -> dict:
    project, record, content = template_inputs(template_root, manifest, expected)
    if transaction_profile is not None:
        from .transaction_profile import DRAFT_PROFILE, DRAFT_SOURCE, inputs
        require("transactionProfile" not in project and project["build"]["workingDirectory"] == "app"
                and {"app/capsule-project.json", "app/transaction-binding.json"} <= content.keys()
                and record["schemaVersion"] == "latent.dev.snapshot.v1",
                "transaction-profile-requires-unconfigured-template")
        # Validate all original template bytes before replacing the one reviewed
        # application marker. The signed template identity remains on the
        # descriptor. The new source snapshot includes the exact selected files.
        project = validate({**project, "transactionProfile": transaction_profile})
        if transaction_profile["schemaVersion"] == DRAFT_PROFILE:
            from .order_draft import select
            project = validate(select(project, content))
        additions = inputs(project, content["app/capsule-project.json"], content["app/transaction-binding.json"],
                           draft=content.get("app/" + DRAFT_SOURCE), initializing=True)
        for name, value in additions.items():
            require(name == DRAFT_SOURCE or "app/" + name not in content, "transaction-profile-template-collision")
            content["app/" + name] = value
        files = [{"path": name, "size": len(raw), "sha256": digest(raw)} for name, raw in sorted(content.items())]
        record = {"schemaVersion": "latent.dev.snapshot.v1", "files": files, "bytes": sum(row["size"] for row in files)}
        record["identity"] = digest(encode(record))
    snapshot.materialize(destination, record, content)
    paths.write_new(destination / "latent.project.json", encode(project))
    if ".gitignore" not in content:
        ignored = b".latent/\noutput/\n*.log\n"
        if project["language"] == "typescript":
            ignored += b"/tsconfig.json\n/node_modules\n"
        paths.write_new(destination / ".gitignore", ignored)
    return {"project": project["name"], "template": expected, "trustRequired": True}
