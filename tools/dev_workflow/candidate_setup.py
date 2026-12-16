"""Install one approved transaction workspace through the existing owned backend."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sys

from tools.native_runtime import verify
from tools.native_runtime.common import InstallError
from . import assets, backend, bundle, candidate_inputs, paths, protocol, state, tool_install, wsl
from .common import DevError, TRANSACTION_HOST_ABI, decode, digest, identifier, members, require, sha


def register(commands) -> None:
    setup = commands.add_parser("setup-transaction", help="install one reviewed development-test workspace")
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


@dataclass(frozen=True)
class Plan:
    directory: Path
    receipt: dict
    config: dict | None
    compiler: dict
    image: dict | None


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
    require(args.consent_install and identifier(args.workspace).startswith("test-"),
            "explicit-disposable-transaction-install-required")
    require(1024 <= args.port <= 65535, "development-port-range")
    directory = paths.absolute(args.inputs.absolute())
    raw = paths.read(directory, "candidate.json", 16384)
    require(digest(raw) == sha(args.selection_sha256), "candidate-selection-changed")
    receipt = decode(raw)
    require(isinstance(receipt, dict) and receipt.get("schemaVersion") == "latent.dev.candidate.v1"
            and receipt["backend"] != "client"
            and receipt["language"] == args.language, "matching-transaction-guest-selection-required")
    members(receipt, {"schemaVersion", "sourceCommit", "version", "backend", "language", "developerRun", "runtimeRun",
                      "helperSha256", "trustedRootSha256", "linuxVerifierSha256", "bundles", "releaseManifestSha256"},
            {"aggregatePeerSha256", "workspaceScriptSha256"})
    if "workspaceScriptSha256" in receipt:
        script = candidate_inputs.workspace_script(sys.platform, receipt["backend"])
        require(script is not None and receipt["workspaceScriptSha256"] == candidate_inputs.WORKSPACE_SCRIPTS[script]
                and paths.digest_file(directory, script, 65536)[0] == receipt["workspaceScriptSha256"],
                "workspace-script-changed")
    if "aggregatePeerSha256" in receipt:
        require(receipt["aggregatePeerSha256"] == candidate_inputs.PEER_SHA256
                and paths.digest_file(directory, candidate_inputs.PEER_NAME, candidate_inputs.PEER_BYTES)
                == (candidate_inputs.PEER_SHA256, candidate_inputs.PEER_BYTES), "aggregate-peer-changed")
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
        for product in candidate_inputs.selection(sys.platform, receipt["backend"], args.language, False):
            if product.language or product.target == candidate_inputs.WSL:
                value = authority.authenticate(directory / product.directory, product)
                require(value["archive"]["sha256"] == receipt["bundles"][product.directory], "selected-bundle-changed")
                selected[product.directory] = value
        return Plan(directory, receipt, config, selected[args.language + "-transaction"], selected.get("wsl"))
    except InstallError as error:
        raise DevError(str(error)) from None


def templates(cached: Path, language: str, selected: dict) -> dict:
    entries = {item["path"]: item["sha256"] for item in selected["files"]}
    raw = paths.read(cached, "templates.json")
    require(digest(raw) == entries["templates.json"], "template-index-changed")
    index = decode(raw)["templates"]
    result = {}
    for name in ("transactional-aggregate", "order-draft"):
        path = f"templates/{language}/{name}"
        item = index[name]
        require(item["path"] == path and sha(item["identity"]) == entries[path + "/template.json"],
                "transaction-template-identity")
        result[name] = item["identity"]
    return result


def install(root: Path, args, plan: Plan) -> dict:
    directory, receipt = plan.directory, plan.receipt
    require(not os.path.lexists(root / args.workspace), "new-workspace-required-inspect-existing-status")
    # A missing SSH key, refused peer or wrong helper must not consume one
    # of the finite workspace slots. The hello operation is read-only.
    config = plan.config
    if config is not None:
        protocol.negotiate(backend.Backend(config, args.workspace, root).call("hello", {}))
    tools = directory / (args.language + "-transaction")
    cached = bundle.cache(root, tools, plan.compiler)
    identities = templates(cached, args.language, plan.compiler)
    if args.consent_provision:
        image = bundle.cache(root, directory / "wsl", plan.image)
        verified = {item["path"]: item["sha256"] for item in plan.image["files"]}
        raw = paths.read(image, "rootfs-inventory.json")
        require(digest(raw) == verified["rootfs-inventory.json"]
                and decode(raw)["helperSha256"] == receipt["helperSha256"], "selected-wsl-helper-required")
        wsl.provision(root, image / "rootfs.tar", verified["rootfs.tar"], receipt["helperSha256"], consent=True)
    workspace = state.workspace(root, args.workspace, create=True)
    with state.lock(workspace):
        require(not (workspace / "backend.json").exists(), "backend-already-selected-no-implicit-migration")
        if config is None:
            config = wsl.workspace(root, args.workspace, receipt["helperSha256"])
        connection = backend.Backend(config, args.workspace, workspace)
        if plan.config is None:
            protocol.negotiate(connection.call("hello", {}))
        state.atomic(workspace, "backend.json", config)
        common = dict(version=receipt["version"], trustedRoot=str(directory / "trusted_root.jsonl"),
                      verifier=str(directory / "gh-linux"), verifierSha256=receipt["linuxVerifierSha256"],
                      allowCandidate=True, consent=True)
        runtime = assets.install_inputs(connection, dict(common, schemaVersion="latent.dev.install-inputs.v1",
            releaseDirectory=str(directory / "native"), publisherPolicy=str(directory / "native-policy.json"),
            profile="local-experimental-v1", port=args.port))
        installed = connection.call("install", runtime, timeout=180)
        require(installed["releaseManifestSha256"] == receipt["releaseManifestSha256"], "installed-runtime-changed")
        compiler = tool_install.inputs(workspace, connection, dict(common, schemaVersion="latent.dev.tool-inputs.v1",
            bundleDirectory=str(tools), publisherPolicy=str(directory / "developer-policy.json"),
            language=args.language, hostAbi=TRANSACTION_HOST_ABI))
        require(compiler["bundle"] == cached.name and compiler["hostAbi"] == TRANSACTION_HOST_ABI,
                "installed-transaction-bundle-changed")
        return {"workspace": args.workspace, "backend": config["kind"], "bundle": cached.name,
                "sourceCommit": receipt["sourceCommit"], "releaseManifestSha256": installed["releaseManifestSha256"],
                "transactionTools": compiler["directory"], "transactionTemplate": identities["transactional-aggregate"],
                "orderDraftTemplate": identities["order-draft"]}
