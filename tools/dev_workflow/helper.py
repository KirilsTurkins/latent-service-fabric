"""Linux side of the developer protocol, shipped inside the verified helper zip."""
from __future__ import annotations

import base64
import copy
import os
from pathlib import Path
import sys
import time

from . import effects, paths, protocol, state
from .client import Client, successful
from .common import DevError, MAX_DEPLOY_SECONDS, MAX_SNAPSHOT, decode, digest, encode, members, require, sha
from .journal import Journal


def root_directory(*, create: bool = True) -> Path:
    require(sys.platform == "linux" and os.geteuid() != 0, "unprivileged-linux-helper-required")
    import pwd
    home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
    root = home / ".lsf-dev"
    if create and not root.exists():
        paths.new_directory(root)
    paths.private_root(root)
    return root


def installation(root: Path):
    from tools.native_runtime.layout import Layout
    from tools.native_runtime import checks
    layout = Layout.local(root / "runtime")
    return layout, checks.current(layout)


def client(root: Path, *, deadline: float | None = None, runtime_root: Path | None = None) -> tuple[Client, Journal]:
    if runtime_root is not None:
        from .local_service_fixture import CHILD
        require(root == runtime_root / CHILD, "local-dependency-runtime-owner-required")
    layout, current = installation(runtime_root or root)
    config = decode(paths.read(layout.node.parent, layout.node.name))
    budget_profile = config.get("budgetProfile", {})
    phase4 = budget_profile.get("mode") == "phase4"
    operators = [record["tenant"] for record in config.get("credentials", []) if record.get("role") == "operator"]
    require(len(operators) == 1, "single-workspace-operator-required")
    return Client(current / "bin/latent", layout.client, root, deadline=deadline, phase4=phase4), Journal(root, config["nodeId"], operators[0],
        settle=lambda operation, result: effects.settle(root, operation, result))


def install(root: Path, arguments: dict) -> dict:
    from tools.native_runtime import lifecycle, verify
    from tools.native_runtime.layout import Layout
    from .assets import INSTALL_OPTIONS, install_options

    members(arguments, {"releaseDirectory", "version", "publisherPolicy", "trustedRoot", "verifier",
                        "profile", "allowCandidate", "consent", "port"}, {"trustPolicy"} | INSTALL_OPTIONS)
    require(arguments["consent"] is True, "explicit-runtime-install-consent-required")
    require(arguments["profile"] in {"local-experimental-v1", "external-capsule-v1"}, "explicit-node-profile-required")
    options = install_options(arguments)
    require(Path("/usr/bin/python3").is_file(), "native-installer-system-python-required")
    trust = verify.PublisherTrust(Path(arguments["publisherPolicy"]), Path(arguments["trustedRoot"]),
                                  Path(arguments["verifier"]), arguments["allowCandidate"])
    with verify.release(Path(arguments["releaseDirectory"]), arguments["version"], trust) as release:
        return lifecycle.install(Layout.local(root / "runtime"), release, profile=arguments["profile"],
            policy=Path(arguments["trustPolicy"]) if arguments.get("trustPolicy") else None,
            port=arguments["port"], start=False, enable=False, upgrade=options.get("upgrade", False),
            resume=options.get("resume", False), acknowledge=arguments["profile"] == "local-experimental-v1",
            approved_compiler=options.get("approveCompilerSha256"))


def sync(root: Path, arguments: dict) -> dict:
    from . import dependencies, project, resource_inputs, snapshot
    members(arguments, {"snapshot", "content", "project", "trustedRecipe"}, {'captureAsset', 'sdk'})
    descriptor = project.validate(arguments["project"])
    require(arguments["trustedRecipe"] == project.trust_identity(descriptor), "workspace-recipe-trust-required")
    record = arguments["snapshot"]
    snapshot.validate(record)
    separate = 'capturedInputs' in record
    require(('captureAsset' in arguments) == separate, 'captured-input-transfer-required')
    require(isinstance(arguments["content"], dict), "snapshot-content-object")
    content = {}
    for name, raw in arguments["content"].items():
        require(isinstance(raw, str) and len(raw) <= 24 * 1024 * 1024, "snapshot-file-transfer-limit")
        try:
            content[name] = base64.b64decode(raw, validate=True)
        except ValueError:
            raise DevError("snapshot-base64-invalid") from None
    if 'sdk' in arguments:
        from . import shared_sources
        reused = shared_sources.restore(root, arguments['sdk'], descriptor, record, content)
    snapshots = root / "snapshots"
    if not snapshots.exists():
        paths.new_directory(snapshots)
    destination = snapshots / record["identity"][7:]
    if destination.exists():
        require(decode(paths.read(destination, "snapshot.json")) == record, "partial-or-stale-snapshot")
        for item in record["files"]:
            require(digest(paths.read(destination, item["path"])) == item["sha256"], "retained-snapshot-modified")
    else:
        from .cleanup import prune_snapshots
        prune_snapshots(root, incoming=record["identity"])
        require(sum(1 for _ in snapshots.iterdir()) < 4, "snapshot-retention-full-explicit-clean-required")
        snapshot.materialize(destination, record, content, commit=not separate)
        if separate:
            from . import assets, captured_inputs
            selected = sha(arguments['captureAsset'])
            transferred = assets.directory(root, selected, captured_inputs.DOMAIN)
            complete = assets.manifest(state.load(transferred, 'complete.json'))
            require(complete['identity'] == selected and complete.get('domain') == captured_inputs.DOMAIN,
                    'captured-input-transfer-unconfirmed')
            for item in complete['files']:
                require(paths.digest_file(transferred, item['path'], assets.MAX_ASSET) == (item['sha256'], item['size']),
                        'captured-input-transfer-modified')
            captured_inputs.restore(destination, record['capturedInputs'], transferred)
            snapshot.commit(destination, record)
    dependencies.verify(destination, descriptor)
    resource_inputs.verify(destination, descriptor)
    synchronized = {"snapshot": record["identity"], "sourceBytes": record["bytes"], "files": len(record["files"])}
    if 'sdk' in arguments:
        synchronized['sharedBytes'] = reused
    if (root / "test-signing-receipt.json").exists():
        synchronized["signedTestSource"] = sha(state.load(root, "test-signing-receipt.json").get("source"))
    state.atomic(root, "project.json", {"descriptor": descriptor, "trust": arguments["trustedRecipe"],
                                        "source": str(destination), "snapshot": record["identity"]})
    return synchronized


def same_deployment(current, desired, last, expected, intent):
    """Match the live operation snapshot before omitting an identical local apply."""
    if not (current and last and expected and last.get("operation") == expected
            and current["generation"] == last["generation"]
            and current["publication"]["id"] == last["publication"] == desired["spec"]["publication"]
            and current["publication"]["tenant"] == desired["metadata"]["tenant"]
            and last["deployment"] == desired["metadata"]["name"]
            and all(last.get(k) == intent[k] for k in ("source", "componentDigest", "attempt",
                                                        "buildKey", "publicationInput"))):
        return False

    def normalized(data):
        # The operation snapshot omits empty grants and sorts architectures.
        # All other fields, including route, resources and policy, are exact.
        value = copy.deepcopy(data)
        spec = value["spec"]
        spec.setdefault("grants", [])
        placement = spec.get("placement", {})
        if "architectures" in placement:
            placement["architectures"] = sorted(placement["architectures"])
        return encode(value)

    return (not desired["spec"].get("grants") and not current["manifest"]["spec"].get("grants")
            and normalized(current["manifest"]) == normalized(desired))


def deploy(root: Path, *, test_grants: list | None = None, deadline: float | None = None, publish_only=False,
           runtime_root: Path | None = None, signing_root: Path | None = None, reuse=None) -> dict:
    deadline = min(deadline if deadline is not None else float("inf"), time.monotonic() + MAX_DEPLOY_SECONDS)
    saved = state.load(root, "project.json")
    from . import build
    source, receipt = build.accepted(root, saved)
    descriptor = saved["descriptor"]
    require((runtime_root is None) == (signing_root is None), "local-dependency-signing-owner-required")
    if runtime_root is not None:
        from .local_service_fixture import CHILD, signing_input
        require(root == runtime_root / CHILD and signing_root == runtime_root,
                "local-dependency-runtime-owner-required")
        signing_input(runtime_root)
    cli, journal = client(root, deadline=deadline, runtime_root=runtime_root)
    artifacts = descriptor["artifacts"]
    from . import build_artifacts, build_cache
    require(paths.digest_file(cli.binary.parent, cli.binary.name, 268435456)[0] == receipt["packager"],
            "runtime-packager-changed-rebuild-required")
    require(build_artifacts.package(cli.binary, source, artifacts, min(time.monotonic() + 30, deadline or float("inf")),
            build_cache.monitor(source.parent), cached=True) == receipt["package"], "built-package-modified-before-deploy")
    node = decode(paths.read((runtime_root or root) / "runtime/config", "node.json"))
    require(type(publish_only) is bool and (not publish_only or "transactionBinding" in artifacts),
            "publish-only-requires-transaction-profile")
    reviewed = None
    if "transactionBinding" in artifacts:
        state_config = node.get("state")
        require(isinstance(state_config, dict) and state_config.get("formatVersion") == 2
                and node.get("budgetProfile", {}).get("mode") == "phase4"
                and node["supplyChain"]["mode"] == "enforced",
                "transaction-deployment-requires-signed-phase4-node")
        require(test_grants is None, "transaction-deployment-requires-reviewed-source-grants")
        if "transactionProfile" in descriptor:
            from .transaction_profile import review_deployment
            reviewed = review_deployment(descriptor, source)
    signing = None
    from .node_test_signing import location
    signer = signing_root or location(root, node)
    if (signer / "test-signing-receipt.json").exists():
        from .node_test_signing import selected, dependency_selected
        signing = dependency_selected(signer, receipt) if signing_root is not None else selected(signer, receipt)
        require(node["supplyChain"] == {"mode": "enforced", "policyFile": str(signer / "test-signing/policy.json")},
                "signed-test-profile-changed")
    require(descriptor["tenant"] == journal.tenant, "project-tenant-does-not-match-workspace-credential")
    if journal.read()["pending"] is not None:
        raise DevError("recover-original-operation-before-new-mutation", uncertain=True)
    if runtime_root is None and (root / "local-service-build.json").exists():
        from . import local_service_fixture
        if not (root / local_service_fixture.CHILD / "last-deployment.json").exists():
            local_service_fixture.deploy(root, deadline=deadline)
        local_service_fixture.observe(root, cli)
    prior = state.load(root, "last-publication.json") if (root / "last-publication.json").exists() else None
    publication_input = digest(encode({"mode": node["supplyChain"]["mode"],
        "package": signing["packageDigest"] if signing else receipt["package"]["packageDigest"],
        **{name: receipt["artifacts"][name] for name in ("component", "capsule", "contracts")}}))
    release_intent = {"source": saved["snapshot"], "componentDigest": receipt["artifacts"]["component"],
        "expectedGeneration": "0", "attempt": receipt["attempt"], "buildKey": receipt["buildKey"], "publicationInput": publication_input}
    if prior and prior.get("publicationInput") == publication_input:
        publication = prior["publication"]
    elif node["supplyChain"]["mode"] == "trusted-local":
        published = journal.execute("release", release_intent,
            lambda operation: cli.control(descriptor["language"], "release", "publish", "--manifest", source / artifacts["capsule"],
                "--component", source / artifacts["component"], "--contracts", source / artifacts["contracts"],
                "--operation-id", operation, "--expected-generation", "0"))
        publication = successful(published)["release"]["publication"]["id"]
    else:
        require("packageRoot" in artifacts and "evidence" in artifacts, "signed-package-handoff-required")
        package_root = signer / "test-signing" / signing["name"] / "package" if signing else source / artifacts["packageRoot"]
        evidence = signer / "test-signing" / signing["name"] / "evidence/index.json" if signing else source / artifacts["evidence"]
        published = journal.execute("release", release_intent,
            lambda operation: cli.control(descriptor["language"], "release", "publish-package", package_root,
                "--evidence", evidence, "--operation-id", operation, "--expected-generation", "0"))
        publication = successful(published)["release"]["publication"]["id"]
    if publish_only:
        confirmed = state.load(root, "last-publication.json")
        require(confirmed["publication"] == publication and confirmed["publicationInput"] == publication_input,
                "transaction-publication-unconfirmed")
        return {"publication": publication, "componentDigest": receipt["artifacts"]["component"],
                "operation": confirmed["operation"], "deployed": False}
    deployment = decode(paths.read(source, artifacts["deployment"]))
    if reviewed is not None:
        deployment["spec"]["grants"] = reviewed
    if test_grants is not None:
        require(root.name.startswith("test-") and (root / "test-profile.json").exists(), "disposable-test-grants-only")
        deployment["spec"]["grants"] = copy.deepcopy(test_grants)
    deployment["spec"]["publication"] = publication
    name = deployment["metadata"]["name"]
    observation = cli.call("deployment", "get", name, "--operation-snapshot")
    require(observation["outcomeKnown"] and observation["category"] in {"success", "not-found"},
            "deployment-snapshot-unavailable")
    observed = observation["data"]
    generation = observed["deployment"]["generation"] if observed["deployment"] else "0"
    version = observed["stateVersion"]
    require(isinstance(version, str) and version.isdecimal(), "deployment-state-version-required")
    # Only the generation owned by the last successful switch may be replaced.
    last = state.load(root, "last-deployment.json") if (root / "last-deployment.json").exists() else None
    require(generation == (last["generation"] if last else "0"), "concurrent-deployment-change-no-overwrite")
    if (reuse and test_grants is None and reviewed is None and root.name.startswith("test-")
            and same_deployment(observed["deployment"], deployment, last, reuse, release_intent)):
        return last
    # The retained file is a review copy. The operation and CLI consume the
    # same frozen input even if that file or the caller's grants change.
    deployment_input = encode(deployment)
    state.atomic(root, "selected-deployment.json", deployment)
    applied = journal.execute("deployment", {"publication": publication, "source": saved["snapshot"],
        "attempt": receipt["attempt"], "buildKey": receipt["buildKey"], "publicationInput": publication_input,
        "componentDigest": receipt["artifacts"]["component"], "deployment": name, "deploymentInput": digest(deployment_input),
        "expectedGeneration": generation, "expectedStateVersion": version}, lambda operation:
        cli.control(descriptor["language"], "deployment", "apply", "-", "--expected-generation", generation,
                 "--operation-id", operation, "--expected-state-version", version, stdin=deployment_input))
    successful(applied)
    return state.load(root, "last-deployment.json")


def recover(root: Path, arguments: dict) -> dict:
    """A compact caller pins the intent observed before acquiring the live node."""
    members(arguments, set(), {"expectedOperation"})
    scoped = "expectedOperation" in arguments
    cli, journal = client(root)
    pending = journal.read()["pending"]
    dependency = False
    if pending is None:
        from . import local_service_fixture
        child = root / local_service_fixture.CHILD
        if (root / "local-service-build.json").exists() and (child / "operations.json").exists():
            local_service_fixture.signing_input(root)
            child_cli, child_journal = client(child, runtime_root=root)
            pending = child_journal.read()["pending"]
            if pending is not None:
                cli, journal, dependency = child_cli, child_journal, True
    if scoped:
        require(arguments["expectedOperation"] == (pending["id"] if pending else None),
                "operation-changed-during-recovery")
    if pending is None:
        if not scoped:
            from .workflow_status import observe
            return {"state": "no-pending-operation", "workflow": observe(root)}
        # The previous reply may have been lost after the helper had already settled.
        # Report the last receipt as history, never as proof of a new dispatch.
        history = journal.read()["history"]
        last = {key: history[-1][key] for key in ("id", "kind", "category")} if history else {}
        return {"state": "no-pending-operation", **last}
    if scoped:
        from . import service
        node = service.request(root, "status")
        require(node.get("state") == "ready" and node.get("readiness", {}).get("authenticated") is True,
                "original-node-not-ready-for-recovery")
    if dependency:
        result = {"dependency": "localService", "result": journal.recover(cli.lookup)}
    elif pending["kind"] == "aggregate-create":
        from . import aggregate_namespace
        result = aggregate_namespace.recover(cli, journal, pending)
    elif pending["kind"] == "transaction-command":
        from . import node_transaction_command
        if "caller" in pending["intent"]:
            from .transaction_profile import application_client
            cli, _ = application_client(root, cli, original=pending["intent"]["caller"])
        result = node_transaction_command.recover(cli, journal, pending)
    else:
        result = journal.recover(cli.lookup)
    if not scoped:
        return result
    after = journal.read()
    require(not after["pending"] and after["history"] and after["history"][-1]["id"] == pending["id"],
            "original-operation-not-confirmed")
    return {"state": "recovered", "id": pending["id"], "kind": pending["kind"],
            "category": after["history"][-1]["category"], **({"dependency": "localService"} if dependency else {})}


def dispatch(request: dict) -> dict:
    operation, arguments = request["operation"], request["arguments"]
    if operation == "hello":
        members(arguments, set(), {"requireNewWorkspace"})
        if "requireNewWorkspace" in arguments:
            from .candidate_workspace import check_available
            require(arguments["requireNewWorkspace"] is True, "new-workspace-check-required")
            check_available(request["workspace"])
        return protocol.hello()
    if "developmentRevision" in arguments:
        from .helper_revision import route
        return route(request, root_directory(create=False))
    if operation == "install" and "reserveWorkspace" in arguments:
        from .candidate_workspace import reserve
        return reserve(request["workspace"], arguments)
    if operation == "status" and "candidateSetup" in arguments:
        from .candidate_workspace import observe
        return observe(state.workspace(root_directory(create=False), request["workspace"]), arguments)
    prepare_state_roots = operation == "install" and "prepareStateRoots" in arguments
    if prepare_state_roots:
        members(arguments, {"prepareStateRoots"})
        require(arguments["prepareStateRoots"] is True, "explicit-state-root-preparation-required")
    create = operation in {"install", "asset-begin", "capture-begin", "purge"} and not prepare_state_roots
    transaction_status = operation == "status" and "transaction" in arguments
    existing_root = prepare_state_roots or transaction_status or operation in {"preflight", "executable-approval-request", "doctor"}
    controller = root_directory(create=False) if existing_root else root_directory()
    root = state.workspace(controller, request["workspace"], create=create)
    return operate(request, root, prepare_state_roots, transaction_status)


def operate(request, root, prepare_state_roots, transaction_status, *, prior_tools=None):
    operation, arguments = request["operation"], request["arguments"]
    if operation == "preflight":
        from .preflight_operation import packaged
        members(arguments, {"composition"})
        return packaged(root, arguments["composition"])
    from . import build_control
    if operation == "build-status":
        members(arguments, set())
        return build_control.status(root)
    if operation == "cancel-build":
        members(arguments, {"buildId", "reason"})
        result = build_control.cancel(root, arguments["buildId"], arguments["reason"])
        from .local_service_fixture import CHILD
        if not result["accepted"] and (root / CHILD / "project.json").exists():
            return build_control.cancel(root / CHILD, arguments["buildId"], arguments["reason"])
        return result
    if transaction_status:
        from .node_transaction_status import inspect
        members(arguments, {"transaction"})
        with state.lock(root):
            require(not state.helper_purged(root), "workspace-purged-create-new-workspace")
            cli, journal = client(root, deadline=time.monotonic() + 15)
            return inspect(root, cli, journal, arguments["transaction"])
    if operation in {"status", "logs", "down", "up"}:
        from . import service
        if operation == "up":
            members(arguments, set(), {"originalAfterRefusedUpgrade"})
            original = arguments.get("originalAfterRefusedUpgrade", False)
            require(type(original) is bool, "explicit-original-runtime-recovery-required")
            with state.lock(root):
                require(not state.helper_purged(root), "workspace-purged-create-new-workspace")
                require(not state.purge_pending(root), "workspace-purge-pending-confirm-original-workspace")
                return service.start(root, Path(sys.argv[0]).absolute(), original_after_refused_upgrade=original)
        members(arguments, set(), {"runtime", "waitIdle"} if operation == "status" else set())
        runtime = arguments.get("runtime", False)
        wait_idle = arguments.get("waitIdle", False)
        require(type(runtime) is bool and type(wait_idle) is bool, "runtime-status-boolean-required")
        require(not wait_idle or runtime, "wait-idle-requires-runtime")
        if operation == "down":
            build_control.stop(root)
            from .local_service_fixture import CHILD
            if (root / CHILD / "project.json").exists():
                build_control.stop(root / CHILD)
        try:
            result = service.request(root, operation)
        except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, BrokenPipeError):
            # A concurrent down can commit cleanup and close a queued status,
            # logs or down connection. Reconcile durable ownership without
            # resending the request; a live/unknown owner still fails closed.
            result = service.disconnected(root)
        if operation == "down":
            result["build"] = build_control.wait_stopped(root)
            if (root / CHILD / "project.json").exists():
                result["localServiceBuild"] = build_control.wait_stopped(root / CHILD)
        if operation == "status":
            from .workflow_status import observe, runtime_usage
            if runtime:
                require(result.get("state") == "ready", "runtime-status-node-not-ready")
                cli, _ = client(root, deadline=time.monotonic() + 12)
                return runtime_usage(root, cli, wait_idle=wait_idle)
            result["workflow"] = observe(root)
        return result
    with state.lock(root):
        require(operation == "purge" or not state.helper_purged(root), "workspace-purged-create-new-workspace")
        require(operation == "purge" or not state.purge_pending(root),
                "workspace-purge-pending-confirm-original-workspace")
        if operation == 'editor':
            from . import helper_editor
            return helper_editor.serve(root, arguments)
        if operation == 'handoff':
            from . import helper_handoff
            return helper_handoff.serve(root, arguments)
        if operation == 'web':
            from . import web_host
            return web_host.serve(root, arguments)
        if operation == "library":
            from .helper_library import serve
            return serve(root, arguments)
        if operation.startswith('capture-'):
            from .assets import receive
            from .captured_inputs import DOMAIN
            require(arguments.get('domain') == DOMAIN, 'captured-input-transfer-domain-required')
            return receive(root, operation.replace('capture-', 'asset-', 1), arguments)
        if operation.startswith("asset-"):
            from .assets import receive
            return receive(root, operation, arguments)
        if operation == "install":
            if prepare_state_roots:
                from tools.native_runtime import lifecycle
                from tools.native_runtime.layout import Layout
                return lifecycle.prepare_state_roots(Layout.local(root / "runtime"))
            return install(root, arguments)
        if operation == "install-tools":
            from .tool_install import install as install_tools
            return install_tools(root, arguments)
        if operation == "doctor":
            if "transactionClient" in arguments:
                from .external_client import installed_runtime
                members(arguments, {"transactionClient"})
                require(arguments["transactionClient"] is True, "explicit-client-runtime-selection-required")
                return installed_runtime(*installation(root))
            if "transaction" in arguments:
                from .transaction_doctor import inspect
                members(arguments, {"transaction"})
                require(arguments["transaction"] is True, "explicit-transaction-review-required")
                return inspect(root, *installation(root))
            from tools.native_runtime import checks
            members(arguments, set())
            return checks.preflight(installation(root)[0])
        if operation == "snapshot":
            return sync(root, arguments)
        if operation == "build":
            members(arguments, {"toolRoot", "buildId"}, {'executableApproval'})
            saved = state.load(root, "project.json")
            from .executable_approval import selection
            approval = arguments.get('executableApproval')
            require('executableApproval' not in arguments or approval is not None, 'invalid-sha256')
            selection(saved['descriptor'], approval)
            with build_control.session(root, arguments["buildId"]) as control:
                from . import build
                return build.execute(root, Path(saved["source"]), saved["descriptor"], Path(arguments["toolRoot"]),
                                     trusted=saved["trust"], cli=installation(root)[1] / "bin/latent", control=control, measure=True,
                                     **({'prior_tools': prior_tools} if prior_tools else {}),
                                     **({'executable_approval': approval} if approval is not None else {}))
        if operation == 'executable-approval-request':
            members(arguments, set())
            from .executable_approval_request import read
            with state.lock(root, 'build-control.lock', timeout=1):
                return read(root)
        if operation == "deploy":
            members(arguments, set(), {"publishOnly", "reuseOperation"})
            if "reuseOperation" in arguments:
                require(isinstance(arguments["reuseOperation"], str) and len(arguments) == 1, "invalid-local-reuse")
                return deploy(root, reuse=arguments["reuseOperation"])
            return deploy(root, publish_only=arguments.get("publishOnly", False))
        if operation == "prepare-test":
            if "counter" in arguments:
                from .counter_operator import perform
                members(arguments, {"counter"})
                return perform(root, arguments["counter"])
            if "aggregate" in arguments:
                from .aggregate_operator import perform
                members(arguments, {"aggregate"})
                return perform(root, arguments["aggregate"])
            from .node_test_profile import prepare
            members(arguments, {"consent", "admission"}, {"toolRoot", "fixtures", "foreground"})
            installation(root)
            descriptor = state.load(root, "project.json")["descriptor"]
            tool_root = arguments.get("toolRoot")
            if arguments["admission"] == "signed-fixture" and not tool_root:
                from .tool_install import selected_root
                tool_root = selected_root(root, descriptor)
            return prepare(root, descriptor, consent=arguments["consent"], admission=arguments["admission"],
                           tool_root=Path(tool_root) if tool_root else None, fixtures=arguments.get("fixtures"),
                           foreground=arguments.get("foreground", False))
        if operation == "recover":
            return recover(root, arguments)
        if operation == "purge":
            from .cleanup import purge
            members(arguments, {"confirmWorkspace"})
            return purge(root, request["workspace"], arguments["confirmWorkspace"])
        if operation == "test":
            return test(root, arguments)
        if operation == "invoke":
            members(arguments, {"service", "contract", "function", "input", "mediaType"}, {"applicationBuild"})
            require(isinstance(arguments["input"], str) and len(arguments["input"]) <= 1398104, "invoke-input-limit")
            raw = base64.b64decode(arguments["input"], validate=True)
            input_path = root / "invoke-input.json"
            # Payloads are opaque canonical WIT bytes, not a generic JSON value.
            if input_path.exists():
                paths.read(root, "invoke-input.json", 1048576)
                input_path.unlink()
            paths.write_new(input_path, raw)
            # The retained file is a review copy. Freeze the complete target
            # and send the same opaque bytes named in the original intent.
            target = {name: str(arguments[name]) for name in ("service", "contract", "function", "mediaType")}
            cli, journal = client(root)
            flags, intent, timeout = [], {"inputSha256": digest(raw), **target}, 30
            if 'applicationBuild' in arguments:
                from . import node_scenarios
                saved = state.load(root, 'project.json')
                from . import build
                source, receipt = build.accepted(root, saved)
                descriptor = saved['descriptor']
                require(sha(arguments['applicationBuild']) == receipt['buildKey'] and target['service'] == descriptor['service']
                        and descriptor.get('transactionProfile') is None, 'different-application-build')
                metadata = paths.read(source, descriptor['artifacts']['capsule'])
                require(digest(metadata) == receipt['artifacts']['capsule'], 'application-manifest-changed')
                limits = node_scenarios._selected_budget(decode(metadata)['execution']['limits'], 120000, None)
                profile = state.load(root, 'runtime/config/node.json').get('budgetProfile', {}).get('mode', 'phase1')
                require(profile in ('phase1', 'phase3'), 'stateless-application-budget-required')
                requested = encode(limits).removesuffix(b'\n')
                flags = ['--budget-json', requested.decode('ascii'), '--budget-profile', profile,
                         '--rpc-timeout-ms', str(limits['wallTimeLimitMillis'] + 1000)]
                intent.update(budgetSha256=digest(requested), budgetProfile=profile)
                timeout = limits['wallTimeLimitMillis'] / 1000 + 5
            return journal.execute("invoke", intent,
                lambda activation: cli.call("invoke", "--service", target["service"], "--contract", target["contract"],
                    "--function", target["function"], "--media-type", target["mediaType"],
                    "--input", "-", "--activation-id", activation, *flags, stdin=raw, timeout=timeout))
        require(False, "operation-not-yet-qualified")


def test(root: Path, arguments: dict) -> dict:
    from . import build
    from .node_scenarios import run
    if "expectedProject" in arguments:
        from .node_tests import require_project
        saved = require_project(root, arguments["expectedProject"])
        if "aggregatePeer" in arguments:
            # The broker starts before node_scenarios.run checks the build.
            build.accepted(root, saved)
        arguments = {key: value for key, value in arguments.items() if key != "expectedProject"}
        if "imports" in arguments:
            members(arguments, {"imports"})
            require(arguments["imports"] is True, "explicit-import-inspection-required")
            source, receipt = build.accepted(root, saved)
            raw = paths.read(source, saved["descriptor"]["artifacts"]["capsule"])
            require(digest(raw) == receipt["artifacts"]["capsule"], "different-capsule-manifest")
            return {"imports": sorted(row["contract"] for row in decode(raw)["imports"]),
                    "component": receipt["artifacts"]["component"]}
        if "prepareInvocation" in arguments:
            from .node_scenarios import prepare_invocation
            members(arguments, {"prepareInvocation"})
            require(arguments["prepareInvocation"] is True, "explicit-invocation-preparation-required")
            return prepare_invocation(root, saved)
        if "counter" in arguments:
            from .counter_transactions import perform
            members(arguments, {"counter"})
            return perform(root, saved, arguments["counter"])
        if arguments.get("environment") == "native":
            from . import compact_native
            return compact_native.run(root, saved, arguments)
        if 'compareValues' in arguments:
            from . import compact_tests
            return compact_tests.observed(root, saved, arguments, run)
    if "aggregatePeer" in arguments:
        from .aggregate_operator import exercise
        return exercise(root, arguments, run)
    return run(root, arguments)


def conversation(verify):
    from .helper_channel import serve
    return serve(sys.stdin.buffer, sys.stdout.buffer, verify, respond)


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "supervise":
        from .service import supervise
        options = sys.argv[3:]
        require(len(sys.argv) >= 3 and options in ([], ["--original-after-refused-upgrade"]), "supervisor-arguments-invalid")
        return supervise(Path(sys.argv[2]), original_after_refused_upgrade=bool(options))
    if len(sys.argv) == 2 and sys.argv[1] in {"create-user", "user-status", "remove-user"}:
        from .guest_users import main as users
        return users(sys.argv[1])
    require(len(sys.argv) == 2 and sys.argv[1] == "rpc", "helper-protocol-required")
    request = protocol.validate_request(decode(sys.stdin.buffer.read(MAX_SNAPSHOT * 2 + 1), MAX_SNAPSHOT * 2))
    sys.stdout.buffer.write(encode(respond(request)))
    return 0


def respond(request):
    from tools.native_runtime.common import InstallError
    try:
        result = protocol.response(request, dispatch(request))
    except DevError as error:
        details = error.link_fields()
        if error.diagnostics:
            details["diagnostics"] = error.diagnostics
        result = protocol.response(request, details,
                                   code=error.code, uncertain=error.uncertain)
    except InstallError as error:
        result = protocol.response(request, {}, code=protocol.installer_error_code(str(error)),
                                   uncertain=request["operation"] in {"install", "purge"})
    except Exception:
        result = protocol.response(request, {}, code="helper-operation-failed", uncertain=request["operation"] not in
                                   {"hello", "doctor", "status", "logs", "executable-approval-request"})
    return result
