"""Standalone Windows/Linux developer frontend; no operator CLI dependency."""
from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path
import platform
import sys
import time

from . import backend, bundle, paths, project, protocol, snapshot, state, wsl
from .common import DevError, MAX_DEPLOY_SECONDS, MAX_START_SECONDS, decode, digest, encode, identifier, members, require


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="latent-dev", description="Explicit, bounded LSF application development")
    result.add_argument("--state-root", type=Path, help="private controller state outside project sources")
    result.add_argument("--editor-diagnostics", action="store_true", help="also print mapped compiler locations to stderr")
    commands = result.add_subparsers(dest="group", required=True)
    stream = commands.add_parser("stream-operator", help="explicit protected stream administration; no implicit grants")
    stream.add_argument("arguments", nargs=argparse.REMAINDER)
    dev = commands.add_parser("dev").add_subparsers(dest="command", required=True)
    from . import candidate_setup
    candidate_setup.register(dev)
    doctor = dev.add_parser("doctor", help="read-only prerequisite observation; executes no project recipe")
    doctor.add_argument("--workspace", help="inspect the selected node identity, filesystem and actual profile")
    doctor.add_argument("--transaction", action="store_true",
                        help="compare a disposable workspace's accepted transaction build, installed ABI and operation scopes")
    dependencies = dev.add_parser("dependencies", help="verify captured inputs offline without executing a project")
    dependencies.add_argument("--project", type=Path, required=True)
    dependencies.add_argument("--expect-lock", help="require the reviewed sha256: digest of the application lock")
    snapshot_help = "require the reviewed sha256: snapshot of all selected project and dependency inputs"
    dependencies.add_argument("--expect-snapshot", help=snapshot_help)
    dependencies.add_argument("--copy-to", type=Path, help="copy only selected build inputs into a new directory")
    preflight = dev.add_parser("preflight", help="bounded composition checks; never executes or deploys guests")
    preflight.add_argument("--input", type=Path, required=True)
    selection = preflight.add_mutually_exclusive_group()
    selection.add_argument("--workspace", help="observe an existing provisioned backend")
    selection.add_argument("--operator", type=Path, help="explicit standalone operator executable")
    preflight.add_argument("--operator-sha256", help="exact standalone operator bytes")
    preflight.add_argument("--config", type=Path, help="existing authenticated standalone operator configuration")
    preflight.add_argument("--output", choices=("json", "human"), default="json")
    editor = dev.add_parser("editor", help="write explicit VS Code process tasks; existing tasks are preserved")
    editor.add_argument("--workspace", required=True)
    editor.add_argument("--project", type=Path, required=True)
    editor.add_argument("--frontend", type=Path, required=True, help="absolute path to the authenticated standalone frontend")
    editor.add_argument("--tool-root", help="explicit Linux guest tools; defaults to the installed workspace selection")
    container = dev.add_parser("devcontainer", help="write opt-in container files from an authenticated Linux frontend bundle")
    container.add_argument("--project", type=Path, required=True)
    container.add_argument("--bundle", required=True)
    container.add_argument("--consent-files", action="store_true", help="write reviewed files; never build or start a container")
    configure = dev.add_parser("connect", help="select a separately provisioned owned backend")
    configure.add_argument("--workspace", required=True)
    configure.add_argument("--backend-config", type=Path, required=True)
    configure.add_argument("--require-backend", choices=("linux", "ssh"),
                           help="fail before workspace creation if the selected backend differs")
    trust = dev.add_parser("trust", help="explicitly trust the selected project's current build recipe")
    trust.add_argument("--workspace", required=True)
    trust.add_argument("--project", type=Path, required=True)
    trust.add_argument("--expect-snapshot", help=snapshot_help)
    init = dev.add_parser("init", help="materialize an authenticated language-owned template")
    init.add_argument("destination", type=Path)
    init.add_argument("--bundle", required=True)
    init.add_argument("--template", required=True)
    init.add_argument("--transaction-profile", type=Path,
                      help="Bind an aggregate or order draft to reviewed delivery profiles and named policies")
    init.add_argument("--template-sha256", required=True)
    from . import external_client
    client = dev.add_parser("client", help="select one external SDK against a verified native runtime profile")
    client.add_argument("destination", type=Path)
    client.add_argument("--language", choices=external_client.LANGUAGES, required=True)
    source = client.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", help="verified client cache ID, requires --index-sha256")
    source.add_argument("--inputs", type=Path, help="verified download on Linux, requires --selection-sha256")
    client.add_argument("--index-sha256", help="reviewed external client index digest from dev acquire")
    client.add_argument("--selection-sha256", help="original selection digest saved separately at download")
    runtime = client.add_mutually_exclusive_group(required=True)
    runtime.add_argument("--runtime-manifest", type=Path, help="authenticated release.json, requires --runtime-sha256")
    runtime.add_argument("--workspace", help="read the current transaction profile from the verified Linux installation")
    client.add_argument("--runtime-sha256", help="pin the expected native manifest, optional for --workspace")
    verify = dev.add_parser("acquire", help="verify a preprovisioned offline developer bundle into the private cache")
    for option in ("bundle-directory", "publisher-policy", "trusted-root", "verifier"):
        verify.add_argument("--" + option, type=Path, required=True)
    verify.add_argument("--verifier-sha256", required=True)
    verify.add_argument("--version", required=True)
    verify.add_argument("--target", choices=sorted(bundle.TARGETS), required=True)
    verify.add_argument("--allow-candidate", action="store_true")
    provision = dev.add_parser("provision", help="import only a verified tool-owned WSL2 image")
    provision.add_argument("--bundle", required=True)
    provision.add_argument("--consent-provision", action="store_true")
    attach = dev.add_parser("wsl-workspace", help="create an isolated Linux user in the managed WSL distro")
    attach.add_argument("--workspace", required=True)
    attach.add_argument("--helper-sha256", required=True)
    dev.add_parser("wsl-status", help="observe the exact owned WSL registration and workspace states")
    for name in ("wsl-recover", "wsl-purge"):
        command = dev.add_parser(name)
        command.add_argument("--confirm-distribution", required=True)
    from . import aggregate_prepare
    aggregate_prepare.register(dev)
    for name in ("install", "install-tools", "prepare-state-roots", "up", "status", "logs", "down", "purge", "build",
                 "build-status", "executable-approval-request", "deploy", "recover", "invoke", "test", "prepare-test"):
        command = dev.add_parser(name)
        command.add_argument("--workspace", required=True)
        if name == "status":
            command.add_argument("--client-key", help="read one settled transaction attempt as its current application caller")
            command.add_argument("--effect-id", help="with --client-key, inspect one effect from the original commit")
            command.add_argument("--runtime", action="store_true",
                                 help="read live tenant resource use for the last confirmed deployment")
            command.add_argument("--wait-idle", action="store_true",
                                 help="with --runtime, wait for a sample with no retained tenant sessions")
        if name == "deploy":
            command.add_argument("--publish-only", action="store_true",
                                 help="Publish a signed transaction build and stop before changing its deployment")
        if name == "prepare-test":
            command.add_argument("--consent-test-fixtures", action="store_true")
            command.add_argument("--fixtures", type=Path, help="explicit reviewed node fixture configuration")
            command.add_argument("--admission", choices=("trusted-local", "signed-fixture"), required=True)
            command.add_argument("--tool-root", help="Linux pinned tool inventory containing the reviewed test signer")
        if name == "install":
            command.add_argument("--runtime-inputs", type=Path, required=True,
                                 help="explicit guest-side installer inputs and profile, with consent")
        if name == "install-tools":
            command.add_argument("--tool-inputs", type=Path, required=True,
                                 help="offline compiler bundle and independent publisher/verifier inputs, with consent")
        if name == "build":
            command.add_argument("--expect-snapshot", help=snapshot_help)
        if name in {"build", "up"}:
            command.add_argument("--project", type=Path)
            command.add_argument("--tool-root", help="verified guest tool inventory directory")
            from .executable_approval import option
            option(command)
        if name in {"up", "test"}:
            command.add_argument("--measure-runtime", action="store_true",
                                 help="measure process memory and configured tenant accounting for 1 to 16 selected signed node tests")
        if name == "up":
            command.add_argument("--watch", action="store_true")
            command.add_argument("--build-only", action="store_true",
                                 help="Watch and build changes without publishing or switching deployments")
            command.add_argument("--original-after-refused-upgrade", action="store_true",
                                 help="start the verified original runtime for recovery")
            command.add_argument("--test-select", action="append", default=[], help="focused post-deploy cases in a test- workspace")
        if name == "purge":
            command.add_argument("--confirm-workspace", required=True)
        if name == "invoke":
            for field in ("service", "contract", "function"):
                command.add_argument("--" + field, required=True)
            command.add_argument("--input", type=Path, required=True)
            command.add_argument("--media-type", default="application/vnd.latent.wit-values.v1+json")
        if name == "test":
            command.add_argument("--environment", choices=("node", "portable"), required=True)
            command.add_argument("--select", action="append", default=[])
            command.add_argument("--with-aggregate-peer", action="store_true",
                                 help="run the private test stream during one authorized aggregate update")
            command.add_argument("--allow-transaction-commands", action="store_true",
                                 help="allow explicit command scenarios in a disposable node workspace")
            command.add_argument("--project", type=Path)
            command.add_argument("--artifacts", type=Path)
            command.add_argument("--portable-bundle")
            command.add_argument("--controlled-development", action="store_true")
    return result


def default_root() -> Path:
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "LatentDev"
    return Path.home() / ".latent-dev"


def _root(path: Path | None, *, create: bool = True) -> Path:
    selected = (path or default_root()).absolute()
    if create and not selected.exists():
        paths.new_directory(selected)
    paths.private_root(selected)
    return selected


def _backend(root: Path, name: str, *, allow_pending=False):
    workspace = state.workspace(root, name)
    stage = state.setup_stage(workspace)
    require(stage != "conflict", state.CANDIDATE_CONFLICT)
    if stage == "pending":
        require(allow_pending and (workspace / "backend.json").exists(), state.CANDIDATE_PENDING)
    config = state.load(workspace, "backend.json")
    return workspace, backend.Backend(config, name, workspace)


def _build(workspace: Path, connection, source: Path, tool_root: str, *, editor_diagnostics: bool = False,
           selected: tuple[str, str] | None = None, executable_approval=None, expected_snapshot=None,
           build_only=False) -> dict:
    from .build_client import run
    return run(workspace, connection, source, tool_root, editor_diagnostics=editor_diagnostics, selected=selected,
               executable_approval=executable_approval, expected_snapshot=expected_snapshot, build_only=build_only)


def watch(workspace: Path, connection, source: Path, tool_root: str, *, editor_diagnostics: bool = False,
          check_session=lambda: None, test_selection=None, executable_approval=None, measure_runtime=False,
          build_only=False) -> dict:
    from .watch import run
    approval = {'executable_approval': executable_approval} if executable_approval is not None else {}
    if build_only:
        approval["build_only"] = True
    return run(workspace, connection, source, tool_root, build=_build, emit=emit,
               editor_diagnostics=editor_diagnostics, check_session=check_session, test_selection=test_selection,
               measure_runtime=measure_runtime, **approval)


def foreground_up(args, workspace: Path, connection) -> dict:
    from tools.build_process_signals import owned_cancellation
    from .foreground import lease
    require(not (workspace / "purged.json").exists(), "workspace-purged-create-new-workspace")
    approval = getattr(args, 'executable_approval', None)
    original = getattr(args, "original_after_refused_upgrade", False)
    if getattr(args, "measure_runtime", False):
        require(args.watch and 1 <= len(args.test_select) <= 16,
                "runtime-measurement-needs-focused-signed-tests")
    build_only = getattr(args, "build_only", False)
    require(not build_only or args.watch and not args.test_select, "build-only-requires-watch-without-deployment-tests")
    if original:
        require(not args.watch and args.project is None and args.tool_root is None and approval is None,
                "original-runtime-recovery-requires-startup-only")
    if approval is not None:
        from .executable_approval import selection
        require(args.watch and args.project is not None, 'executable-approval-requires-watch-project')
        selection(project.load(args.project.absolute())[0], approval)
    if args.watch:
        require(args.project is not None, "watch-project-required")
        if args.test_select:
            from .build_client import selection as selected_source
            from .watch import validate_selection
            validate_selection(args.workspace, args.test_select)
            selected_source(args.project.absolute(), test_selection=args.test_select)
        if args.tool_root is None:
            from .tool_install import selected_root
            selected_root(workspace, project.load(args.project.absolute())[0])
    else:
        require(not getattr(args, "test_select", []), "test-selection-requires-watch")
    with state.lock(workspace, "foreground.lock"), owned_cancellation() as cancellation, lease(connection) as check:
        start_dispatched = False
        try:
            with state.lock(workspace):
                start_dispatched = True
                try:
                    ready = connection.call("up", {"originalAfterRefusedUpgrade": True} if original else {},
                                            timeout=MAX_START_SECONDS + 15)
                except DevError as error:
                    if error.code == "workspace-start-installation-state-refused" and not error.uncertain:
                        start_dispatched = False
                    raise
            emit({"event": "ready", "workspace": args.workspace, "result": ready})
            if args.watch:
                return watch(workspace, connection, args.project, args.tool_root,
                             editor_diagnostics=args.editor_diagnostics, check_session=check, test_selection=args.test_select,
                             measure_runtime=getattr(args, "measure_runtime", False), build_only=build_only,
                             **({'executable_approval': approval} if approval is not None else {}))
            while True:
                cancellation.check()
                check()
                observed = connection.call("status", {})
                if observed.get("state") != "ready":
                    return observed
                time.sleep(2)
        finally:
            if start_dispatched:
                with cancellation.defer():
                    stopped = connection.call("down", {})
                    emit({"event": "foreground-stopped", "workspace": args.workspace, "cleanup": stopped})


def _client_observer(root: Path, name: str | None):
    if name is None:
        return None

    def observe():
        paths.private_root(root)
        workspace, connection = _backend(root, name)
        require(not (workspace / "purged.json").exists(), "workspace-purged-create-new-workspace")
        return connection.call("doctor", {"transactionClient": True}, timeout=90)

    return observe


def dispatch(args) -> dict:
    if args.command == "dependencies":
        from .dependency_transfer import transfer
        return transfer(args.project.absolute(), expected=args.expect_lock,
                        expected_snapshot=args.expect_snapshot,
                        destination=args.copy_to.absolute() if args.copy_to else None)
    if args.command == "preflight":
        from . import preflight
        selected = args.input.absolute()
        value = preflight.load(selected)
        # Structural byte observations stay on the frontend. Authenticated live
        # observations use the existing helper protocol or standalone CLI.
        if args.operator is not None:
            from .preflight_operation import standalone
            require(args.operator_sha256 is not None and args.config is not None,
                    "preflight-explicit-operator-configuration-required")
            return standalone(value, args.operator.absolute(), args.operator_sha256,
                              args.config.absolute(), directory=selected.parent)
        require(args.operator_sha256 is None and args.config is None,
                "preflight-operator-selection-required")
        if args.workspace is None:
            return preflight.run(value, directory=selected.parent)
        root = _root(args.state_root, create=False)
        _workspace, connection = _backend(root, args.workspace)
        structural = preflight.run(value, directory=selected.parent)
        declaration = {**value, "components": [{key: item for key, item in component.items()
            if key not in {"componentPath", "manifestPath", "manifestDigest", "metadataPath"}}
            for component in value["components"]]}
        result = connection.call("preflight", {"composition": declaration}, timeout=135)
        require(result.get("schemaVersion") == preflight.RESULT, "preflight-backend-result-version")
        result["compositionDigest"] = structural["compositionDigest"]
        byte_checks = [row for row in structural["checks"] if row["code"].startswith("immutable-selected-bytes-")]
        result["checks"] = byte_checks + result["checks"]
        result["passed"] = result["passed"] and structural["passed"]
        require(len(encode(result)) <= 262144, "preflight-result-byte-limit")
        return result
    if args.command == "doctor" and args.transaction:
        require(args.workspace and args.workspace.startswith("test-"), "disposable-transaction-node-required")
        workspace, connection = _backend(_root(args.state_root, create=False), args.workspace)
        require(not (workspace / "purged.json").exists(), "workspace-purged-create-new-workspace")
        return connection.call("doctor", {"transaction": True}, timeout=90)
    if args.command == "doctor" and not args.workspace:
        if os.name == "nt":
            return wsl.doctor()
        return {"host": sys.platform, "architecture": platform.machine(), "nodeReadiness": "not-checked"}
    if args.command in {"setup-transaction", "setup-standard", "setup-site"}:
        from . import candidate_setup
        plan = candidate_setup.preflight(args)
        if args.reopen:
            return candidate_setup.reopen(_root(args.state_root, create=False), args, plan)
        return candidate_setup.install(_root(args.state_root), args, plan)
    if args.command == "prepare-aggregate":
        from . import aggregate_prepare
        aggregate = aggregate_prepare.preflight(args)
    if args.command == "test" and getattr(args, "with_aggregate_peer", False):
        require(args.environment == "node" and args.allow_transaction_commands
                and args.workspace.startswith("test-") and args.select == ["transactional-aggregate-update"],
                "explicit-signed-aggregate-update-required")
    transaction = None
    if args.command == "status" and (args.client_key is not None or args.effect_id is not None):
        from .node_transaction_status import validate
        require(not args.runtime and not args.wait_idle, "transaction-status-separate-from-runtime")
        transaction = {"clientKey": args.client_key}
        if args.effect_id is not None:
            transaction["effectId"] = args.effect_id
        validate(transaction)
    if args.command == "connect":
        config = backend.validate(decode(paths.read(args.backend_config.absolute().parent, args.backend_config.name)))
        require(args.require_backend is None or config["kind"] == args.require_backend, "unexpected-selected-backend")
    if args.command == "client":
        from . import external_client
        if args.inputs is not None:
            # A separate client host needs no controller state. Resolve an
            # installed workspace only after authenticating the download.
            root = paths.absolute((args.state_root or default_root()).absolute())
            return external_client.install_download(root, args, observe=_client_observer(root, args.workspace))
        require(args.index_sha256 is not None and args.selection_sha256 is None,
                "client-bundle-requires-index-instead-of-selection")
    root = _root(args.state_root, create=transaction is None and args.command != "executable-approval-request")
    if args.command == "devcontainer":
        from .devcontainer import generate
        require(len(args.bundle) == 64 and all(c in "0123456789abcdef" for c in args.bundle), "bundle-id-required")
        return generate(args.project.absolute(), root / "bundles" / args.bundle, consent=args.consent_files)
    if args.command == "editor":
        from .editor import generate
        return generate(args.project.absolute(), args.frontend.absolute(), root, args.workspace, args.tool_root)
    if args.command == "wsl-status":
        return wsl.status(root)
    if args.command == "wsl-recover":
        return wsl.recover(root, args.confirm_distribution)
    if args.command == "wsl-purge":
        return wsl.purge(root, args.confirm_distribution)
    if args.command == "test" and getattr(args, "measure_runtime", False):
        require(args.environment == "node" and not args.allow_transaction_commands and 1 <= len(args.select) <= 16,
                "runtime-measurement-needs-focused-signed-tests")
    if args.command == "test" and args.allow_transaction_commands:
        require(args.environment == "node", "transaction-command-scenario-requires-node")
        require(args.workspace.startswith("test-") and args.select, "explicit-transaction-command-scenario-selection-required")
    if args.command == "test":
        if args.environment == "portable":
            from . import portable
            return portable.run(root, args)
        require(args.artifacts is None and args.portable_bundle is None and not args.controlled_development,
                "portable-inputs-require-portable-environment")
    if args.command == "acquire":
        selected = bundle.authenticate(args.bundle_directory.absolute(), args.publisher_policy.absolute(),
            args.trusted_root.absolute(), args.verifier.absolute(), args.verifier_sha256,
            target=args.target, version=args.version, allow_candidate=args.allow_candidate)
        name = bundle.cache(root, args.bundle_directory.absolute(), selected).name
        result = {"bundle": name, "target": selected["target"], "sourceCommit": selected["sourceCommit"], "purpose": "candidate"}
        from . import external_client
        if any(row["path"] == external_client.INDEX for row in selected["files"]):
            result["clientIndexSha256"] = external_client.index_entry(selected)["sha256"]
        return result
    if args.command in {"provision", "init", "client"}:
        require(len(args.bundle) == 64 and all(c in "0123456789abcdef" for c in args.bundle), "bundle-id-required")
        cache = root / "bundles" / args.bundle
        selected = bundle.cached(cache)
        require(selected["archive"]["sha256"] == "sha256:" + args.bundle, "verified-bundle-cache-identity")
        if args.command == "client":
            return external_client.install(root, cache, selected, args, observe=_client_observer(root, args.workspace))
        if args.command == "provision":
            require(selected["target"] == "linux-x86_64-wsl-rootfs", "verified-wsl-image-required")
            entry = next((item for item in selected["files"] if item["path"] == "rootfs.tar"), None)
            require(entry is not None, "verified-wsl-rootfs-missing")
            inventory = next((item for item in selected["files"] if item["path"] == "rootfs-inventory.json"), None)
            require(inventory is not None, "verified-wsl-inventory-missing")
            raw = paths.read(cache, inventory["path"])
            require(digest(raw) == inventory["sha256"], "verified-wsl-inventory-changed")
            return wsl.provision(root, cache / "rootfs.tar", entry["sha256"], decode(raw)["helperSha256"],
                                 consent=args.consent_provision)
        parts = paths.relative(args.template).split("/")
        require(len(parts) in {1, 2}, "language-template-path")
        for part in parts:
            identifier(part)
        if len(parts) == 2:
            require(parts[0] in project.LANGUAGES, "language-template-owner")
        template = cache / "templates" / args.template
        name = "templates/" + args.template + "/template.json"
        entry = next((item for item in selected["files"] if item["path"] == name), None)
        require(entry is not None, "authenticated-template-manifest-required")
        raw = paths.read(template, "template.json")
        require((digest(raw), len(raw)) == (entry["sha256"], entry["size"]), "authenticated-template-manifest-changed")
        manifest = decode(raw)
        require(len(parts) == 1 or manifest["project"]["language"] == parts[0], "language-template-owner")
        require(manifest["project"]["hostAbi"] == selected["hostAbi"]
                and manifest["project"]["template"]["revision"] == selected["sourceCommit"],
                "template-and-bundle-profile-mismatch")
        options = {}
        if args.transaction_profile is not None:
            selection = args.transaction_profile.absolute()
            value = decode(paths.read(selection.parent, selection.name, 8192), 8192)
            require(isinstance(value, dict), "transaction-profile-object-required")
            options["transaction_profile"] = value
        return project.scaffold(template, args.destination.absolute(), manifest, args.template_sha256, **options)
    if args.command == "wsl-workspace":
        workspace = state.workspace(root, args.workspace, create=True)
        with state.lock(workspace):
            require(not state.setup_pending(workspace), state.CANDIDATE_PENDING)
            config = wsl.workspace(root, args.workspace, args.helper_sha256)
            if (workspace / "backend.json").exists():
                require(state.load(workspace, "backend.json") == config, "backend-already-selected-no-implicit-migration")
            else:
                state.atomic(workspace, "backend.json", config)
        return {"workspace": args.workspace, "backend": "wsl2", "user": config["user"]}
    if args.command == "connect":
        workspace = state.workspace(root, args.workspace, create=True)
        with state.lock(workspace):
            require(not state.setup_pending(workspace), state.CANDIDATE_PENDING)
            require(not (workspace / "backend.json").exists(), "backend-already-selected-no-implicit-migration")
            connection = backend.Backend(config, args.workspace, workspace)
            protocol.negotiate(connection.call("hello", {}))
            state.atomic(workspace, "backend.json", config)
        return {"workspace": args.workspace, "backend": config["kind"]}
    if args.command == "purge" and (root / "wsl.json").exists():
        record = wsl._record(root)
        pending = record["workspaces"].get(args.workspace)
        if pending and pending["state"] in {"creating", "removing"}:
            require(args.confirm_workspace == args.workspace, "confirm-exact-workspace-required")
            workspace = state.workspace(root, args.workspace)
            with state.lock(workspace):
                wsl.remove_workspace(root, args.workspace)
                result = {"workspace": args.workspace, "state": "purged", "sourceTreeRetained": True}
                state.atomic(workspace, "purged.json", result)
            return result
    if args.command == "status" and transaction is None and not (args.runtime or args.wait_idle):
        workspace = state.workspace(root, args.workspace)
        stage = state.setup_stage(workspace)
        if stage == "conflict":
            return {"state": "setup-conflict", "workflow": {"backendConfirmed": False}}
        if stage == "pending":
            return {"state": "setup-pending", "workflow": {"setupPending": True,
                    "backendConfirmed": (workspace / "backend.json").exists(), "remoteState": "unknown"}}
    workspace, connection = _backend(root, args.workspace, allow_pending=args.command == "purge")
    if transaction is not None:
        require(not (workspace / "purged.json").exists(), "transaction-status-workspace-purged")
        return connection.call("status", {"transaction": transaction})
    if args.command == "status" and (args.runtime or args.wait_idle):
        require(args.runtime, "wait-idle-requires-runtime")
        require(not (workspace / "purged.json").exists(), "runtime-status-workspace-purged")
        return connection.call("status", {"runtime": True, **({"waitIdle": True} if args.wait_idle else {})})
    if args.command == "up":
        return foreground_up(args, workspace, connection)
    if args.command in {"down", "status", "logs", "build-status"} and not (workspace / "purged.json").exists():
        return connection.call(args.command, {})
    with state.lock(workspace):
        if (workspace / "purged.json").exists():
            require(args.command in {"purge", "status"}, "workspace-purged-create-new-workspace")
            if args.command == "purge":
                require(args.confirm_workspace == args.workspace, "confirm-exact-workspace-required")
            return state.load(workspace, "purged.json")
        if args.command == "trust":
            source = args.project.absolute()
            descriptor, original = project.load(source)
            if args.expect_snapshot is not None:
                snapshot.observe_project(source, descriptor, original, args.expect_snapshot)
            state.atomic(workspace, "trust.json", {"project": str(args.project.absolute()), "recipe": project.trust_identity(descriptor)})
            return {"workspace": args.workspace, "trustedRecipe": project.trust_identity(descriptor)}
        if args.command == "install":
            inputs = decode(paths.read(args.runtime_inputs.absolute().parent, args.runtime_inputs.name))
            if "schemaVersion" in inputs:
                from .assets import install_inputs
                inputs = install_inputs(connection, inputs)
            return connection.call("install", inputs, timeout=180)
        if args.command == "prepare-aggregate":
            return aggregate_prepare.execute(connection, args, aggregate)
        if args.command == "prepare-state-roots":
            return connection.call("install", {"prepareStateRoots": True}, timeout=180)
        if args.command == "install-tools":
            from .tool_install import inputs as tool_inputs
            return tool_inputs(workspace, connection, decode(paths.read(args.tool_inputs.absolute().parent, args.tool_inputs.name)))
        if args.command == "build":
            return _build(workspace, connection, args.project, args.tool_root, editor_diagnostics=args.editor_diagnostics,
                          expected_snapshot=args.expect_snapshot,
                          **({'executable_approval': args.executable_approval} if args.executable_approval is not None else {}))
        if args.command == "purge":
            require(args.confirm_workspace == args.workspace, "confirm-exact-workspace-required")
            # Several full compiler attempts can require tens of thousands of durable removals.
            result = connection.call("purge", {"confirmWorkspace": args.confirm_workspace}, timeout=600)
            if connection.config["kind"] == "wsl2":
                result["linuxUser"] = wsl.remove_workspace(root, args.workspace)
            state.atomic(workspace, "purged.json", result)
            return result
        if args.command == "invoke":
            return connection.call("invoke", {"service": args.service, "contract": args.contract, "function": args.function,
                "mediaType": args.media_type, "input": base64.b64encode(paths.read(args.input.absolute().parent, args.input.name, 1048576)).decode()})
        if args.command == "test":
            inputs = {"environment": args.environment, "selection": args.select}
            if args.project is not None:
                from .build_client import selection
                recipe, source = selection(args.project.absolute())
                inputs["expectedProject"] = {"recipe": recipe, "source": source}
            if getattr(args, "measure_runtime", False):
                inputs["measureRuntime"] = True
            if args.allow_transaction_commands:
                inputs["allowTransactionCommands"] = True
            if getattr(args, "with_aggregate_peer", False):
                inputs["aggregatePeer"] = True
                return connection.call("test", inputs, timeout=390)
            return connection.call("test", inputs, timeout=315)
        if args.command == "deploy":
            return connection.call("deploy", {"publishOnly": True} if args.publish_only else {}, timeout=MAX_DEPLOY_SECONDS + 15)
        if args.command == "prepare-test":
            require(args.workspace.startswith("test-") and args.consent_test_fixtures,
                    "explicit-disposable-test-fixture-consent-required")
            fixtures = {}
            if args.fixtures:
                from .node_fixtures import validate
                path = args.fixtures.absolute()
                fixtures = {"fixtures": validate(decode(paths.read(path.parent, path.name, 256 * 1024), 256 * 1024))}
            return connection.call("prepare-test", {"consent": args.consent_test_fixtures,
                "admission": args.admission, **({"toolRoot": args.tool_root} if args.tool_root else {}), **fixtures},
                timeout=1050 if "localService" in fixtures.get("fixtures", {}) else 90)
        return connection.call(args.command, {})


def emit(result: dict) -> None:
    sys.stdout.buffer.write(encode({"schemaVersion": "latent.dev.result.v1", **result}))
    sys.stdout.buffer.flush()


def main(argv: list[str] | None = None) -> int:
    values = sys.argv[1:] if argv is None else argv
    if values[:1] == ["app"]:
        from .compact_cli import main as app_main
        return app_main(values[1:])
    args = parser().parse_args(argv)
    try:
        if args.group == "stream-operator":
            require(args.state_root is None and not args.editor_diagnostics,
                    "stream-operator-explicit-private-arguments-required")
            from tools.outbound_stream_operator import main as stream_operator
            return stream_operator(args.arguments)
        result = dispatch(args)
        if args.command == "preflight" and args.output == "human":
            from .preflight import human
            sys.stdout.write(human(result))
            return 0 if result["passed"] else 3
        if result.get("passed") is False:
            emit({"code": "composition-checks-failed" if args.command == "preflight" else "required-tests-failed", "result": result})
            return 3
        emit({"code": "success", "result": result})
        return 0
    except DevError as error:
        emit({"code": error.code, "uncertain": error.uncertain, "diagnostics": error.diagnostics, **error.link_fields()})
        return 5 if error.uncertain else 2
    except KeyboardInterrupt:
        emit({"code": "interrupted-inspect-workspace-status", "uncertain": True})
        return 130
    except (OSError, ValueError, KeyError, TypeError):
        emit({"code": "invalid-or-unavailable-input-inspect-doctor", "uncertain": False})
        return 2
