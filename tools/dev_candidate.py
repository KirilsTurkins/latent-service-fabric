"""Download an independently approved development candidate without installing it."""
from __future__ import annotations

import argparse
from functools import partial
import hashlib
import io
import os
from pathlib import Path
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

from tools.dev_workflow.candidate_inputs import (
    Authority, LANGUAGES, PROFILES, PEER_NAME, PEER_SHA256, PEER_BYTES, WORKSPACE_SCRIPTS, policies, selection, workspace_script,
)
from tools.dev_workflow import bundle, candidate_runs, paths, process
from tools.dev_workflow.common import DevError, decode, digest, encode, require, timing
from tools.native_runtime.common import InstallError

REPOSITORY = bundle.REPOSITORY


def gh(verifier: Path, cwd: Path, *args: str, timeout: int = 60) -> bytes:
    # Only the download calls have access to the user's GitHub CLI login.
    # Signature verification uses the controller's isolated offline environment.
    env = process.environment()
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
                "GH_CONFIG_DIR", "GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", GH_HOST="github.com")
    result = process.run([str(verifier), *args], cwd, env=env, maximum=2 * 1024 * 1024, timeout=timeout)
    require(result.returncode == 0, "github-download-failed-check-login-and-retention")
    return result.stdout


def successful_run(verifier: Path, root: Path, number: str, policy: dict) -> candidate_runs.Run:
    def get(endpoint):
        return decode(gh(verifier, root, "api", endpoint), 2 * 1024 * 1024)
    return candidate_runs.catalog(get, number, policy)


def download(verifier: Path, directory: Path, artifact: dict) -> None:
    paths.new_directory(directory)
    gh(verifier, directory, "run", "download", artifact["run"], "--repo", REPOSITORY,
       "--name", artifact["name"], "--dir", str(directory), timeout=900)


def plan(receipt: dict, products, archives: dict, release, with_peer: bool, linux_pin) -> dict:
    """Summarize transport metadata only. Never return an installation receipt."""
    if release:
        roles = [item.directory for item in products]
        if receipt["backend"] != "client":
            roles.append("native")
        sizes = {role: sum(row["size"] for row in release.index["bundles"][role]["files"]) for role in roles}
    else:
        sizes = {role: item["size"] for role, item in archives.items()}
    extra = {}
    if sys.platform == "win32":
        extra["linuxVerifier"] = linux_pin[0]
    if with_peer:
        extra["aggregatePeer"] = PEER_NAME
    return {"schemaVersion": "latent.dev.download-plan.v1", "sourceCommit": receipt["sourceCommit"],
            "version": receipt["version"], "backend": receipt["backend"], "language": receipt["language"],
            "profile": receipt.get("profile", "transaction") if receipt["language"] else None,
            "transport": "release-assets" if release else "workflow-artifacts",
            "bytesByRole": sizes, "bundleBytes": sum(sizes.values()), "extraDownloads": extra,
            "payloadsVerified": False, "installed": False,
            **(release.identity if release else {"archives": archives})}


def stage_peer(root: Path) -> str:
    """Download only the pinned archive. Only the consenting test helper may unpack the binary."""
    url = f"https://github.com/nats-io/nats-server/releases/download/v2.14.6/{PEER_NAME}"
    with urllib.request.urlopen(url, timeout=120) as response:
        require(response.geturl().startswith("https://"), "aggregate-peer-https-required")
        raw = response.read(PEER_BYTES + 1)
    require(len(raw) == PEER_BYTES and digest(raw) == PEER_SHA256, "aggregate-peer-pin-mismatch")
    paths.write_new(root / PEER_NAME, raw)
    return PEER_SHA256


def linux_verifier(name: str, checksum: str) -> bytes:
    # Windows must transfer a Linux binary. Use the same reviewed distribution
    # as the packaged host workflow, never a path supplied by a candidate.
    match = re.fullmatch(r"gh_(\d+\.\d+\.\d+)_linux_amd64\.tar\.gz", name)
    require(match, "linux-verifier-name")
    url = f"https://github.com/cli/cli/releases/download/v{match[1]}/{name}"
    with urllib.request.urlopen(url, timeout=120) as response:
        raw = response.read(64 * 1024 * 1024 + 1)
    require(len(raw) <= 64 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == checksum,
            "linux-verifier-archive-mismatch")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        member = archive.getmember(name.removesuffix(".tar.gz") + "/bin/gh")
        require(member.isfile() and 0 < member.size <= 134217728, "linux-verifier-member")
        return archive.extractfile(member).read()


def stage_workspace(root: Path, backend: str, setup: bytes | None) -> dict:
    name = workspace_script(sys.platform, backend)
    if name is None:
        require(setup is None, "unexpected-workspace-script")
        return {}
    require(setup is not None and digest(setup) == WORKSPACE_SCRIPTS[name], "workspace-script-changed")
    # Keep the script as a private input. Only the operator can choose to
    # source it and authorize provisioning or installation in a later step.
    paths.write_new(root / name, setup)
    return {"workspaceScriptSha256": WORKSPACE_SCRIPTS[name]}


def prepare(args, commit: str, linux_pin: tuple[str, str], roots: bytes, setup: bytes | None = None) -> dict:
    require(sys.version_info >= (3, 13) and platform.machine().lower() in {"amd64", "x86_64"},
            "python-3-13-and-x86-64-required")
    profile = getattr(args, "profile", None)
    products = selection(sys.platform, args.backend, args.language, args.include_clients, profile=profile)
    native = args.backend != "client"
    with_peer = getattr(args, "aggregate_peer", False)
    require(profile not in ("standard", "site") or not with_peer, "aggregate-peer-requires-transaction-profile")
    require(native or not with_peer, "aggregate-peer-requires-guest-workspace")
    release_commit = getattr(args, "release_commit", None)
    if release_commit is None:
        require(native == (args.runtime_run is not None), "select-runtime-run-only-for-guest-development")
    else:
        require(args.developer_run is None and args.runtime_run is None, "release-selects-original-candidate-runs")
    approved = policies(args.policies.absolute(), commit, runtime=native)
    planning = getattr(args, "plan", False)
    target = None if planning else paths.absolute(args.output.absolute())
    if target is not None:
        require(not os.path.lexists(target), "new-input-directory-required")
    parent = target.parent if target is not None else paths.absolute(Path(tempfile.gettempdir()).resolve())
    command = getattr(args, "verifier", None) or shutil.which("gh")
    require(command, "install-github-cli-first")
    verifier = Path(command).resolve(strict=True)
    identity, _ = paths.digest_file(verifier.parent, verifier.name, 134217728)
    version = approved["developer"]["version"]
    receipt = {"schemaVersion": "latent.dev.candidate.v1", "sourceCommit": commit, "version": version,
               "backend": args.backend, "language": args.language, "trustedRootSha256": digest(roots),
               "developerRun": args.developer_run, "bundles": {}}
    if profile in ("standard", "site"):
        # Keep the transaction and client receipts readable by their existing consumers.
        receipt["profile"] = profile
    with paths.directory(parent), tempfile.TemporaryDirectory(prefix=".lsf-candidate-", dir=parent) as temp:
        root = Path(temp) / "inputs"
        paths.new_directory(root)
        paths.private_root(root)
        cli = gh(verifier, root, "--version")
        match = re.match(rb"gh version (\d+)\.(\d+)\.(\d+)\b", cli)
        require(match and tuple(map(int, match.groups())) >= (2, 96, 0), "independent-gh-2-96-or-newer-required")
        paths.write_new(root / "developer-policy.json", encode(approved["developer"]))
        paths.write_new(root / "trusted_root.jsonl", roots)
        trust = Authority(verifier, identity, root / "trusted_root.jsonl", version)
        archives = {}
        release = None
        started = time.monotonic()
        if release_commit is not None:
            from tools.dev_workflow.candidate_release import open_release, terms
            starter = Path(sys.argv[0]).absolute()
            with zipfile.ZipFile(starter) as archive:
                project = terms(archive.read("LICENSE"), archive.read("NOTICE"))
            transfer = partial(gh, verifier)
            release = open_release(transfer, trust, release_commit, approved, starter, project, linux_pin)
            receipt["developerRun"] = str(release.index["developerRun"])
            if getattr(args, "retain_proof", False) and not planning:
                selected_raw = encode(release.index)
                require(digest(selected_raw) == release.identity["developerSelectionSha256"],
                        "noncanonical-release-selection")
                paths.write_new(root / "developer-selection.json", selected_raw)
                paths.write_new(root / "developer-selection.sigstore.json", release.proof)
        else:
            tools = successful_run(verifier, root, args.developer_run, approved["developer"])
            node = successful_run(verifier, root, args.runtime_run, approved["runtime"]) if native else None
            archives = candidate_runs.select(tools, products, node)
        timing('discover', started)
        if planning:
            return plan(receipt, products, archives, release, with_peer, linux_pin)
        def retrieve(directory, artifact):
            began = time.monotonic()
            handler = getattr(args, "release_transfer", None)
            cached = getattr(handler, "reused_bytes", 0)
            if release:
                if handler:
                    handler(release, transfer, directory)
                else:
                    release.download(transfer, directory)
            else:
                download(verifier, directory, archives[artifact])
            if os.environ.get('LSF_TIMINGS') == '1':
                reused = getattr(handler, "reused_bytes", 0) - cached
                delivered = sum(file.stat().st_size for file in directory.iterdir() if file.is_file())
                timing('download', began, payload=delivered - reused, reused=reused)

        if native:
            paths.write_new(root / "native-policy.json", encode(approved["runtime"]))
            retrieve(root / "native", "native")
            receipt["runtimeRun"] = str(release.index["nativeRun"]) if release else args.runtime_run
            began = time.monotonic()
            receipt["releaseManifestSha256"] = trust.runtime(root / "native", approved["runtime"])
            timing('authenticate', began)
        for product in products:
            directory = root / product.directory
            retrieve(directory, product.directory)
            began = time.monotonic()
            selected = trust.authenticate(directory, product)
            timing('authenticate', began)
            receipt["bundles"][product.directory] = selected["archive"]["sha256"]
            if product.directory in {"linux", "windows"}:
                helper = next(item["sha256"] for item in selected["files"] if item["path"] == "helper.pyz")
                require(receipt.setdefault("helperSha256", helper) == helper, "different-selected-helpers")
            if product == products[0]:
                began = time.monotonic()
                bundle.extract(directory, selected, root / "frontend")
                timing('extract', began)
        if sys.platform == "win32":
            began = time.monotonic()
            binary = linux_verifier(*linux_pin)
            timing('download', began, payload=len(binary))
        else:
            binary = paths.read(verifier.parent, verifier.name, 134217728)
            require(digest(binary) == identity, "host-verifier-changed")
        paths.write_new(root / "gh-linux", binary)
        if sys.platform == "linux":
            (root / "gh-linux").chmod(0o700)
        receipt["linuxVerifierSha256"] = digest(binary)
        if with_peer:
            receipt["aggregatePeerSha256"] = stage_peer(root)
        receipt.update(stage_workspace(root, args.backend, setup))
        paths.write_new(root / "candidate.json", encode(receipt))
        paths.publish_directory(root, target, "new-input-directory-required")
    # A release is a transport for the same signed candidates. Preserve the
    # offline receipt bytes and report the publisher identity separately.
    return {**receipt, "selectionSha256": digest(encode(receipt)), **(release.identity if release else {})}


def launcher_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="get-lsf-candidate.pyz launcher", allow_abbrev=False,
        description="Build a candidate-only lsf wheel from this authenticated Development starter.")
    parser.add_argument("--policies", required=True, type=Path, help="independently approved policy pair")
    parser.add_argument("--developer-run", required=True, help="exact successful developer tools run")
    parser.add_argument("--runtime-run", required=True, help="exact successful development test-node run")
    parser.add_argument("--output", required=True, type=Path, help="new directory outside your application")
    return parser.parse_args(sys.argv[2:])


def launcher(args, starter: Path, commit: str, linux_pin) -> dict:
    """Authenticate the selected starter again before producing any installable bytes."""
    from tools import lsf_wheel
    from tools.dev_workflow import candidate_release

    target = paths.absolute(args.output.absolute())
    require(not os.path.lexists(target), "new-launcher-directory-required")
    approved = policies(args.policies.absolute(), commit, runtime=True)
    version = approved["developer"]["version"]
    require(candidate_release.has_launcher(version), "candidate-has-no-launcher")
    location = shutil.which("gh")
    require(location, "install-github-cli-first")
    verifier = Path(location).resolve(strict=True)
    identity, _ = paths.digest_file(verifier.parent, verifier.name, 134217728)
    with paths.directory(target.parent), tempfile.TemporaryDirectory(
            dir=target.parent, prefix=".lsf-candidate-") as temporary:
        root = Path(temporary)
        dev = successful_run(verifier, root, args.developer_run, approved["developer"])
        runtime = successful_run(verifier, root, args.runtime_run, approved["runtime"])
        products = candidate_release.products(version)
        selected = candidate_runs.select(dev, products.values(), runtime, starter=True)
        setup = root / "setup"
        download(verifier, setup, selected.pop("setup"))
        name = candidate_release.STARTER
        signed = paths.read(setup, name, candidate_release.MAX_STARTER)
        require(signed == paths.read(starter.parent, starter.name, candidate_release.MAX_STARTER),
                "different-starter-from-reviewed-run")
        with zipfile.ZipFile(io.BytesIO(signed)) as source:
            roots = root / "trusted_root.jsonl"
            paths.write_new(roots, source.read("trusted_root.jsonl"))
        bundle.verify_inventory(signed, paths.read(setup, "attestation.json", 1048576), approved["developer"],
                                roots, verifier, identity, subject=name)
        build = root / "launcher"
        paths.new_directory(build)
        wheel = lsf_wheel.write(build, setup / name, approved, candidate=True, linux_pin=linux_pin,
                                developer_run=int(dev.number), native_run=int(runtime.number),
                                estimates={role: item["size"] for role, item in selected.items()})
        checksum = digest(wheel.read_bytes())
        paths.write_new(build / "install.txt", f"{wheel.name} --hash=sha256:{checksum[7:]}\n".encode("ascii"))
        paths.publish_directory(build, target, "launcher output changed during verification")
    return {"version": version, "channel": "candidate", "sourceCommit": dev.source, "wheel": wheel.name,
            "sha256": checksum, "developerRun": dev.number, "runtimeRun": runtime.number}


def download_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
        epilog="To recheck downloaded inputs offline, see verify --help.")
    parser.add_argument("--policies", required=True, type=Path, help="independently approved policy JSON")
    origin = parser.add_mutually_exclusive_group(required=True)
    origin.add_argument("--developer-run", help="successful Developer tools workflow run")
    origin.add_argument("--release-commit", help="approved release tag commit for a published toolkit selection")
    parser.add_argument("--runtime-run")
    parser.add_argument("--backend", choices=("linux", "wsl2", "ssh", "devcontainer", "client"), required=True)
    parser.add_argument("--language", choices=LANGUAGES)
    parser.add_argument("--profile", choices=tuple(PROFILES),
                        help="tool selection (default transaction, site has no guest compiler, omit for client-only)")
    parser.add_argument("--include-clients", action="store_true")
    parser.add_argument("--aggregate-peer", action="store_true",
                        help="also stage the pinned NATS archive for a disposable aggregate workspace")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--plan", action="store_true",
                        help="show required bundles and download sizes without fetching their payloads")
    action.add_argument("--output", type=Path, help="new directory outside your application")
    return parser.parse_args()


def verify_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name + " verify",
        description="Verify saved inputs offline with an independent GitHub CLI. No installation or login.")
    parser.add_argument("--inputs", required=True, type=Path, help="directory created by the original download")
    parser.add_argument("--selection-sha256", required=True, help="digest saved separately at download")
    parser.add_argument("--policies", required=True, type=Path, help="original approved policy JSON")
    parser.add_argument("--verifier", required=True, type=Path, help="installed GitHub CLI outside the inputs")
    return parser.parse_args(sys.argv[2:])


def main(commit: str, linux_pin: tuple[str, str]) -> int:
    offline = sys.argv[1:2] == ["verify"]
    try:
        if sys.argv[1:2] == ["launcher"]:
            receipt = launcher(launcher_options(), Path(sys.argv[0]).absolute(), commit, linux_pin)
            print(encode(receipt).decode(), end="")
            return 0
        args = verify_options() if offline else download_options()
        with zipfile.ZipFile(sys.argv[0]) as source:
            roots = source.read("trusted_root.jsonl")
            if not offline:
                name = workspace_script(sys.platform, args.backend)
                setup = source.read(name) if name else None
        if offline:
            from tools.dev_workflow.candidate_review import review
            receipt = review(args.inputs, args.selection_sha256, args.policies, args.verifier, commit, roots)
        else:
            receipt = prepare(args, commit, linux_pin, roots, setup)
    except (DevError, InstallError) as error:
        print(f"Setup stopped: {error}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, zipfile.BadZipFile):
        print("Setup stopped. Check input files, permissions and available space.", file=sys.stderr)
        return 1
    print(encode(receipt).decode(), end="")
    return 0
