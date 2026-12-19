"""Install one approved development workspace through the existing owned backend."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sys

from tools.native_runtime import verify
from tools.native_runtime.common import InstallError
from . import assets, backend, bundle, candidate_inputs, candidate_workspace, paths, protocol, state, tool_install, wsl
from .common import DevError, decode, digest, encode, identifier, members, require, sha


def register(commands) -> None:
    for profile in candidate_inputs.PROFILES:
        setup = commands.add_parser("setup-" + profile, help=f"install one reviewed {profile} workspace")
        setup.set_defaults(guest_profile=profile)
        _arguments(setup)


def _arguments(setup) -> None:
    setup.add_argument("--workspace", required=True)
    setup.add_argument("--inputs", type=Path, required=True)
    setup.add_argument("--language", choices=candidate_inputs.LANGUAGES, required=True)
    setup.add_argument("--port", type=int, required=True)
    setup.add_argument("--selection-sha256", required=True, help="independent digest returned by the downloader")
    setup.add_argument("--ssh-backend", type=Path, help="explicit SSH backend for SSH and devcontainer selections")
    setup.add_argument("--windows-verifier", type=Path, help="independent Windows GitHub CLI")
    setup.add_argument("--windows-verifier-sha256")
    setup.add_argument("--consent-provision", action="store_true", help="import the selected WSL2 root image")
    setup.add_argument("--consent-install", action="store_true", help="install the candidate node and guest tools")
    setup.add_argument("--reopen", action="store_true", help="recover a completed setup from the original verified selection")
    setup.add_argument("--resume", action="store_true", help="finish this exact interrupted candidate setup")


@dataclass(frozen=True)
class Plan:
    directory: Path
    receipt: dict
    config: dict | None
    compiler: dict
    image: dict | None
    profile: candidate_inputs.GuestProfile = candidate_inputs.TRANSACTION


def backend_config(args, directory: Path, receipt: dict) -> dict | None:
    mode = receipt["backend"]
    helper = sha(receipt["helperSha256"])
    require((mode in {"ssh", "devcontainer"}) == (args.ssh_backend is not None),
            "explicit-selected-ssh-backend-required")
    require(mode == "wsl2" or not args.consent_provision, "provision-only-for-selected-wsl-image")
    if mode == "wsl2":
        require(sys.platform == "win32", "wsl-requires-windows")
        return None
    if mode == "linux":
        require(sys.platform == "linux", "direct-backend-requires-linux")
        require(paths.digest_file(directory / "frontend", "helper.pyz")[0] == helper, "different-local-helper")
        return backend.validate({"kind": "linux", "helperSha256": helper, "python": backend.GUEST_PYTHON,
                                 "helper": str(directory / "frontend/helper.pyz")})
    require(mode == "ssh" or mode == "devcontainer" and sys.platform == "linux",
            "install-from-selected-frontend")
    path = paths.absolute(args.ssh_backend)
    config = backend.validate(decode(paths.read(path.parent, path.name)))
    require(config["kind"] == "ssh" and config["helperSha256"] == helper, "selected-ssh-helper-required")
    return config


def preflight(args) -> Plan:
    """Finish every local selection and signature check before creating a workspace."""
    require(not args.reopen or not (args.consent_install or args.consent_provision or args.resume),
            "reopen-without-install-provision-or-resume")
    require((args.consent_install or args.reopen) and identifier(args.workspace).startswith("test-"),
            f"explicit-disposable-{args.guest_profile}-install-required")
    require(1024 <= args.port <= 65535, "development-port-range")
    require(not (args.resume and args.consent_provision), "resume-existing-distribution-without-provision")
    directory = paths.absolute(args.inputs.absolute())
    receipt = candidate_inputs.read_receipt(directory, args.selection_sha256)
    require(receipt.get("backend") != "client" and receipt.get("language") == args.language
            and receipt.get("profile", "transaction") == args.guest_profile,
            f"matching-{args.guest_profile}-guest-selection-required")
    profile = candidate_inputs.PROFILES[args.guest_profile]
    optional = "aggregatePeerSha256" if profile == candidate_inputs.TRANSACTION else "profile"
    members(receipt, {"schemaVersion", "sourceCommit", "version", "backend", "language", "developerRun", "runtimeRun",
                      "helperSha256", "trustedRootSha256", "linuxVerifierSha256", "bundles", "releaseManifestSha256"},
            {optional, "workspaceScriptSha256"})
    tools = profile.directory(args.language)
    require(isinstance(receipt["bundles"], dict) and tools in receipt["bundles"]
            and set(receipt["bundles"]) <= {tools, "linux", "windows", "wsl", "clients"},
            "selected-compiler-bundle-required")
    candidate_inputs.verify_extras(directory, receipt, sys.platform)
    config = backend_config(args, directory, receipt)
    roots = directory / "trusted_root.jsonl"
    require(paths.digest_file(directory, roots.name, 262144)[0] == sha(receipt["trustedRootSha256"]),
            "candidate-trust-root-changed")
    verifier, identity = directory / "gh-linux", sha(receipt["linuxVerifierSha256"])
    require(paths.digest_file(directory, verifier.name, 134217728)[0] == identity, "candidate-linux-verifier-changed")
    if os.name == "nt":
        require(args.windows_verifier and args.windows_verifier_sha256, "explicit-windows-verifier-required")
        verifier, identity = paths.absolute(args.windows_verifier), sha(args.windows_verifier_sha256)
    else:
        require(args.windows_verifier is None and args.windows_verifier_sha256 is None,
                "windows-verifier-only-for-windows")
    try:
        version = verify.version(receipt["version"])
        native = verify.publisher_policy(decode(paths.read(directory, "native-policy.json")), version, True)
        developer = bundle.policy(decode(paths.read(directory, "developer-policy.json")), version, allow_candidate=True)
        for policy in (developer, native):
            require(policy["sourceRef"] == candidate_inputs.DEVELOPMENT and policy["purpose"] == "candidate"
                    and policy["sourceCommit"] == receipt["sourceCommit"], "candidate-policy-changed")
        authority = candidate_inputs.Authority(verifier, identity, roots, version)
        require(authority.runtime(directory / "native", native) == sha(receipt["releaseManifestSha256"]),
                "selected-runtime-changed")
        selected = {}
        for product in candidate_inputs.selection(sys.platform, receipt["backend"], args.language, False,
                                                  profile=args.guest_profile):
            if product.language or product.target == candidate_inputs.WSL:
                value = authority.authenticate(directory / product.directory, product)
                require(value["archive"]["sha256"] == receipt["bundles"].get(product.directory), "selected-bundle-changed")
                selected[product.directory] = value
        return Plan(directory, receipt, config, selected[tools], selected.get("wsl"), profile)
    except InstallError as error:
        raise DevError(str(error)) from None


def templates(cached: Path, language: str, selected: dict,
              profile: candidate_inputs.GuestProfile = candidate_inputs.TRANSACTION) -> dict:
    entries = {item["path"]: item["sha256"] for item in selected["files"]}
    if profile == candidate_inputs.SITE:
        from . import site_tools
        site_tools.read(cached, selected)
        return {"site": entries["guest-tools.json"]}
    raw = paths.read(cached, "templates.json")
    require(digest(raw) == entries["templates.json"], "template-index-changed")
    index = decode(raw)["templates"]
    result = {}
    names = profile.templates
    # Older authenticated .NET bundles carry the original three tutorials.
    if language == "dotnet" and profile == candidate_inputs.STANDARD and "templates/dotnet/task-delay/template.json" in entries:
        names = (*names, "task-delay")
    require(isinstance(index, dict) and set(index) == set(names), "selected-template-set-required")
    for name in names:
        path = f"templates/{language}/{name}"
        item = index[name]
        require(item["path"] == path and sha(item["identity"]) == entries[path + "/template.json"],
                "selected-template-identity")
        result[name] = item["identity"]
    return result


def setup_result(args, plan: Plan, config: dict, compiler: dict, identities: dict) -> dict:
    result = {"workspace": args.workspace, "backend": config["kind"], "bundle": compiler["bundle"],
              "sourceCommit": plan.receipt["sourceCommit"],
              "releaseManifestSha256": plan.receipt["releaseManifestSha256"]}
    if plan.profile == candidate_inputs.SITE:
        return dict(result, siteTools=compiler["directory"], siteInventory=identities["site"])
    if plan.profile == candidate_inputs.STANDARD:
        return dict(result, standardTools=compiler["directory"], greetingTemplate=identities["greeting"],
                    wordCountTemplate=identities["word-count"], shippingTemplate=identities["shipping"],
                    **({"taskDelayTemplate": identities["task-delay"]} if "task-delay" in identities else {}))
    return dict(result, transactionTools=compiler["directory"], transactionTemplate=identities["transactional-aggregate"],
                orderDraftTemplate=identities["order-draft"])


def reopen(root: Path, args, plan: Plan) -> dict:
    """Recover a completed setup reply without creating, installing or starting anything."""
    workspace = state.workspace(root, args.workspace)
    with state.lock(workspace, create=False):
        require(state.setup_stage(workspace) == "complete", "completed-candidate-setup-required")
        config = backend.validate(state.load(workspace, "backend.json"))
        if plan.config is None:
            require(config["kind"] == "wsl2" and config["helperSha256"] == plan.receipt["helperSha256"],
                    "candidate-backend-changed")
        else:
            require(config == plan.config, "candidate-backend-changed")
        record = candidate_workspace.intent(workspace, config, args)
        require(state.load(workspace, state.CANDIDATE_SETUP)["claim"] == record["claim"],
                "reopen-requires-original-candidate-setup")
        compiler = tool_install.selection(state.load(workspace, "tool-selection.json"))
        policy = paths.read(plan.directory, "developer-policy.json")
        tool_install.match(compiler, plan.compiler, args.language, digest(policy))
        cached = root / "bundles" / compiler["bundle"]
        bundle.verify_cache(cached, plan.compiler)
        identities = templates(cached, args.language, plan.compiler, plan.profile)

        connection = backend.Backend(config, args.workspace, workspace)
        installed = connection.call("status", {"candidateSetup": record["claim"]}, timeout=180)
        members(installed, {"releaseManifestSha256", "bind", "tools", "compilerManifestSha256"})
        require(installed["bind"] == f"127.0.0.1:{args.port}"
                and installed["releaseManifestSha256"] == plan.receipt["releaseManifestSha256"],
                "installed-runtime-changed")
        require(installed["tools"] == compiler and installed["compilerManifestSha256"] == digest(encode(plan.compiler)),
                "installed-compiler-bundle-changed")
        return setup_result(args, plan, config, compiler, identities)


def install(root: Path, args, plan: Plan) -> dict:
    directory, receipt = plan.directory, plan.receipt
    if args.resume:
        require(os.path.lexists(root / args.workspace)
                and state.setup_pending(state.workspace(root, args.workspace)),
                "resume-requires-original-candidate-setup")
    else:
        require(not os.path.lexists(root / args.workspace), "new-workspace-required-inspect-existing-status")
    check = {"requireNewWorkspace": True}
    # A missing SSH key, refused peer or wrong helper must not consume one
    # of the finite workspace slots. The hello operation is read-only.
    config = plan.config
    if config is not None and not args.resume:
        protocol.negotiate(backend.Backend(config, args.workspace, root).call("hello", check))
    tools = directory / plan.profile.directory(args.language)
    cached = bundle.cache(root, tools, plan.compiler)
    identities = templates(cached, args.language, plan.compiler, plan.profile)
    if args.consent_provision:
        image = bundle.cache(root, directory / "wsl", plan.image)
        verified = {item["path"]: item["sha256"] for item in plan.image["files"]}
        raw = paths.read(image, "rootfs-inventory.json")
        require(digest(raw) == verified["rootfs-inventory.json"]
                and decode(raw)["helperSha256"] == receipt["helperSha256"], "selected-wsl-helper-required")
        wsl.provision(root, image / "rootfs.tar", verified["rootfs.tar"], receipt["helperSha256"], consent=True)
    workspace = state.workspace(root, args.workspace) if args.resume else state.new_workspace(root, args.workspace)
    with state.lock(workspace):
        require(args.resume or not os.path.lexists(workspace / "backend.json"), "backend-already-selected-no-implicit-migration")
        if config is None:
            if args.resume:
                require(args.workspace in wsl._record(root)["workspaces"], "resume-existing-wsl-workspace-only")
            def record_user(selected: dict) -> None:
                require(not args.resume, "resume-existing-wsl-workspace-only")
                candidate_workspace.begin(workspace, candidate_workspace.intent(workspace, selected, args))

            try:
                config = wsl.workspace(root, args.workspace, receipt["helperSha256"], on_create=record_user)
            except DevError as error:
                # The WSL account limit is checked under its registry lock, before
                # recording a user. Never retire an unanswered creation request.
                if (not args.resume and not error.uncertain and error.code == state.WSL_LIMIT
                        and not os.path.lexists(workspace / state.CANDIDATE_SETUP)
                        and args.workspace not in wsl._record(root)["workspaces"]):
                    claim = digest(encode({"owner": state.load(workspace, "owner.json"), "refused": state.WSL_LIMIT}))
                    state.atomic(workspace, state.CANDIDATE_SETUP, {"claim": claim, "stage": "conflict"})
                raise
        connection = backend.Backend(config, args.workspace, workspace)
        if plan.config is None and not args.resume:
            protocol.negotiate(connection.call("hello", check))
        reservation = candidate_workspace.bind(workspace, connection, config, args)
        common = dict(version=receipt["version"], trustedRoot=str(directory / "trusted_root.jsonl"),
                      verifier=str(directory / "gh-linux"), verifierSha256=receipt["linuxVerifierSha256"],
                      allowCandidate=True, consent=True)
        runtime = assets.install_inputs(connection, dict(common, schemaVersion="latent.dev.install-inputs.v1",
            releaseDirectory=str(directory / "native"), publisherPolicy=str(directory / "native-policy.json"),
            profile="local-experimental-v1", port=args.port, resume=reservation["resumeNative"]))
        if getattr(args, "revision_host", False):
            asset_id = sha("sha256:" + runtime["releaseDirectory"].rsplit("/", 2)[-2])
            state.atomic(workspace, "revision-assets.json", {"identity": asset_id})
        installed = connection.call("install", runtime, timeout=180)
        require(installed["releaseManifestSha256"] == receipt["releaseManifestSha256"], "installed-runtime-changed")
        compiler = tool_install.inputs(workspace, connection, dict(common, schemaVersion="latent.dev.tool-inputs.v1",
            bundleDirectory=str(tools), publisherPolicy=str(directory / "developer-policy.json"),
            language=args.language, hostAbi=plan.profile.host_abi, resume=args.resume))
        require(compiler["bundle"] == cached.name and compiler["hostAbi"] == plan.profile.host_abi,
                "installed-compiler-bundle-changed")
        setup = state.load(workspace, state.CANDIDATE_SETUP)
        state.atomic(workspace, state.CANDIDATE_SETUP, {**setup, "stage": "complete"})
        return setup_result(args, plan, config, compiler, identities)
