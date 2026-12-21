"""Run one explicitly trusted recipe in a new, bounded build attempt."""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import platform
import time

from . import build_artifacts, build_cache, diagnostics, paths, process, project, snapshot, state, tool_inventory
from .common import DevError, decode, digest, encode, members, require, validate_link_diagnostic


def unchanged(source: Path, descriptor: dict, record: dict) -> None:
    from . import dependencies, resource_inputs
    dependencies.verify(source, descriptor)
    resource_inputs.verify(source, descriptor)
    observed, _content = snapshot.observe(source, descriptor["inputRoots"], tuple(descriptor["exclude"]))
    require(observed == record, "source-or-generated-bindings-changed-during-build")


def compile_recipe(root: Path, source: Path, descriptor: dict, record: dict, tools: dict, deadline: float, check,
                   *, executable_approval=None, prior_tools=None) -> list:
    from .executable_approval import selection
    selection(descriptor, executable_approval)
    recipe = descriptor["build"]
    output = source / recipe["outputRoot"]
    require(not output.exists(), "stale-build-output-rejected")
    working = source / recipe["workingDirectory"]
    environment = process.environment(source)
    if "adapter" in recipe:
        # Older adapters ignore this. Older frontends continue to receive the original response shape.
        environment["LSF_DEV_LINK_DIAGNOSTIC"] = "1"
        if prior_tools is not None and recipe.get("inventory"):
            environment["LSF_VERIFIED_KIT_INPUTS"] = str(prior_tools)
    environment["PATH"] = os.pathsep.join(sorted({str(path.parent) for path in tools.values()})) + os.pathsep + os.defpath
    # No inherited compiler wrappers, production keys or developer HOME.
    environment.update({"CARGO_HOME": str(source / "build-cache/cargo"), "CARGO_TARGET_DIR": str(output / "cargo"),
                        "GOCACHE": str(source / "build-cache/go"), "GOMODCACHE": str(source / "build-cache/modules"),
                        "NPM_CONFIG_CACHE": str(source / "build-cache/npm"), "DOTNET_CLI_HOME": str(source / "build-cache/dotnet")})
    paths.new_directory(source / "build-cache")
    paths.new_directory(source / "build-cache/tmp")
    environment.update({name: str(source / "build-cache/tmp") for name in ("TMPDIR", "TMP", "TEMP")})
    remaining = deadline - time.monotonic()
    require(remaining > 0, "build-deadline-exceeded")
    with paths.directory(working):
        arguments = [str(tools[item[6:]]) if item.startswith("@tool:") else item for item in recipe["argv"][1:]]
        if executable_approval is not None:
            arguments += ['--executable-approval', executable_approval]
        result = process.run([str(tools[recipe["argv"][0]]), *arguments], working, env=environment,
                             timeout=remaining, maximum=recipe["maximumOutputBytes"], check=check, graceful=6)
    paths.write_new(source / "build-cache/compiler-stdout.log", result.stdout)
    paths.write_new(source / "build-cache/compiler-stderr.log", result.stderr)
    observed = diagnostics.collect(result.stdout, result.stderr, source, working, {item["path"] for item in record["files"]})
    state.atomic(root, "build-diagnostics.json", {"source": record["identity"], "diagnostics": observed})
    link_diagnostic = None
    if "adapter" in recipe:
        try:
            response = members(decode(result.stdout), {"schemaVersion", "language", "ownerIssue", "cleanup", "code"},
                               {"linkDiagnostic"})
            require(response["schemaVersion"] == "latent.dev.compiler-result.v1"
                    and response["language"] == descriptor["language"]
                    and response["ownerIssue"] == descriptor["template"]["ownerIssue"], "language-adapter-response")
            require(response["code"] in {"success", "compiler-process-failed", "compiler-cleanup-unconfirmed",
                    "compiler-cancelled", "compiler-input-or-build-failed"}, "language-adapter-code")
            require((result.returncode == 0) == (response["code"] == "success"), "language-adapter-exit-mismatch")
            if "linkDiagnostic" in response:
                require(response["code"] == "compiler-input-or-build-failed" and response["cleanup"] == "reaped",
                        "language-adapter-link-diagnostic-outcome")
                link_diagnostic = validate_link_diagnostic(response["linkDiagnostic"])
        except DevError as error:
            raise DevError("language-adapter-result-invalid", uncertain=True, diagnostics=observed) from error
        if response["cleanup"] != "reaped":
            raise DevError("guest-build-cleanup-unconfirmed", uncertain=True, diagnostics=observed)
        if response['code'] == 'compiler-input-or-build-failed' and executable_approval is None:
            from .executable_approval_request import retain_managed_refusal
            retain_managed_refusal(source, descriptor)
    if result.returncode != 0:
        raise DevError("guest-build-failed-last-deployment-retained", diagnostics=observed, link_diagnostic=link_diagnostic)
    return observed


def execute(root: Path, source: Path, descriptor: dict, tool_root: Path, *, trusted: str, cli: Path, control=None,
            executable_approval=None, measure=False, prior_tools=None) -> dict:
    from .executable_approval import selection
    started = time.monotonic_ns()
    project.validate(descriptor)
    selection(descriptor, executable_approval)
    require(trusted == project.trust_identity(descriptor), "workspace-recipe-trust-required")
    record = decode(paths.read(source, "snapshot.json"))
    snapshot.validate(record)
    unchanged(source, descriptor, record)
    host = ("windows" if os.name == "nt" else "linux") + "-" + ("x86_64" if platform.machine().lower() == "amd64" else platform.machine())
    recipe = descriptor["build"]
    require(host in recipe["hostTargets"], "guest-compiler-host-unsupported-select-explicit-build-alternative")
    deadline = time.monotonic() + recipe["timeoutSeconds"]
    def active():
        if control is not None:
            control.check()
        require(time.monotonic() < deadline, "build-deadline-exceeded")
    inventory = tool_inventory.check(tool_root, descriptor, host, observe=active)
    with ExitStack() as stack:
        tools = {}
        # Recheck pinned binaries even on a cache hit and hold them throughout the operation.
        for tool in recipe["tools"]:
            stack.enter_context(paths.opened(tool_root, tool["path"]))
            require(paths.digest_file(tool_root, tool["path"], 256 * 1024 * 1024, check=active)[0] == tool["sha256"], "guest-tool-digest-mismatch")
            tools[tool["name"]] = tool_root / tool["path"]
        stack.enter_context(paths.opened(cli.parent, cli.name))
        packager = paths.digest_file(cli.parent, cli.name, 256 * 1024 * 1024, check=active)[0]
        selected = {'executable_approval': executable_approval} if executable_approval is not None else {}
        attempt, working, receipt = build_cache.allocate(root, source, record, descriptor, trusted, host, packager, **selected)
        reused = receipt is not None
        compile_micros = 0
        if control is not None:
            control.attach(attempt)
        observe_usage = build_cache.monitor(attempt)
        def check():
            active()
            observe_usage()
        try:
            check()
            if receipt is None:
                if inventory is not None:
                    # Bind the explicit failed-request viewer to the authenticated
                    # compiler closure without retaining an ambient tool path.
                    raw = paths.read(tool_root, recipe['inventory']['path'], tool_inventory.MAX_DOCUMENT)
                    require(digest(raw) == recipe['inventory']['sha256'], 'guest-tool-inventory-digest')
                    paths.write_new(attempt / 'tool-inventory.json', raw)
                build_cache.transition(attempt, "running")
                observe_usage = build_cache.monitor(attempt, compiling=True)
                compile_start = time.monotonic_ns()
                inputs = {"prior_tools": prior_tools} if prior_tools else {}
                observed = compile_recipe(root, working, descriptor, record, tools, deadline, check, **inputs, **selected)
                compile_micros = (time.monotonic_ns() - compile_start) // 1000
                observe_usage = build_cache.monitor(attempt)
                check()
                unchanged(working, descriptor, record)
                packaged = build_artifacts.package(cli, working, descriptor["artifacts"], deadline, check, cached=False)
                from .build_provenance import complete
                complete(working, descriptor, cli, packager, packaged)
                receipt = {"schemaVersion": "latent.dev.build.v1", "source": record["identity"], "recipe": trusted,
                    "host": host, "target": recipe["target"], "hostAbi": descriptor["hostAbi"],
                    "artifacts": build_artifacts.identities(working, descriptor["artifacts"]), "package": packaged,
                    "tools": recipe["tools"], "template": descriptor["template"], "authority": "observed-local-build",
                    "toolInventory": inventory,
                    "diagnostics": observed, "attempt": attempt.name, "packager": packager,
                    "buildKey": build_cache.identity(record, descriptor, trusted, host, packager, **selected)}
                if executable_approval is not None:
                    receipt['executableApproval'] = executable_approval
                paths.write_new(working / "build-receipt.json", encode(receipt))
            else:
                build_artifacts.verify_receipt(working, descriptor, receipt)
                require(build_artifacts.package(cli, working, descriptor["artifacts"], deadline, check, cached=True)
                        == receipt["package"], "cached-package-modified")
            unchanged(working, descriptor, record)
            unchanged(source, descriptor, record)
            require(tool_inventory.check(tool_root, descriptor, host, observe=check) == inventory,
                    "guest-tool-inventory-changed-during-build")
            build_cache.usage(attempt)
            check()
            if measure:
                with paths.opened(working, descriptor["artifacts"]["component"]) as component:
                    size = os.fstat(component).st_size
                observation = {"cacheHit": reused, "componentBytes": size, "snapshotBytes": record["bytes"],
                               "compileMicros": compile_micros, "elapsedMicros": (time.monotonic_ns() - started) // 1000}
            build_cache.transition(attempt, "complete")
            state.atomic(root, "last-build.json", {"sourceDirectory": str(working), "receipt": receipt})
            return {**receipt, "buildObservation": observation} if measure else receipt
        except BaseException as error:
            # Process.run confirms child reaping before propagating ordinary failure/cancellation.
            uncertain = isinstance(error, DevError) and error.uncertain
            build_cache.transition(attempt, "uncertain" if uncertain else "failed")
            raise


def accepted(root: Path, saved: dict) -> tuple[Path, dict]:
    last = state.load(root, "last-build.json")
    receipt = last["receipt"]
    require(receipt["source"] == saved["snapshot"] and receipt["recipe"] == saved["trust"], "stale-build-receipt")
    source = Path(last["sourceDirectory"])
    require(source == root / "builds" / receipt["attempt"] / "source", "build-attempt-path-mismatch")
    owner = build_cache.owner(source.parent)
    require(owner["state"] == "complete" and owner["key"] == receipt["buildKey"], "build-attempt-not-complete")
    require(decode(paths.read(source, "build-receipt.json")) == receipt, "build-receipt-modified")
    build_artifacts.verify_receipt(source, saved["descriptor"], receipt)
    return source, receipt
