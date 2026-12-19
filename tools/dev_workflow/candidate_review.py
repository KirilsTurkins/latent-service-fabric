"""Recheck a transferred candidate without launching the transferred executable."""
from __future__ import annotations

import os
from pathlib import Path
import platform
import re
import sys
import tempfile

from . import bundle, candidate_inputs as inputs, paths
from .common import decode, digest, encode, members, require, sha


def products(receipt: dict, platform: str) -> list[inputs.Product]:
    backend = receipt["backend"]
    guest = backend != "client"
    profile = receipt.get("profile")
    required = {"schemaVersion", "sourceCommit", "version", "backend", "language", "developerRun", "bundles",
                "trustedRootSha256", "linuxVerifierSha256", "helperSha256"}
    if guest:
        required.update({"runtimeRun", "releaseManifestSha256"})
    if inputs.workspace_script(platform, backend):
        required.add("workspaceScriptSha256")
    optional = set()
    if guest:
        if profile in ("standard", "site"):
            required.add("profile")
        else:
            optional.add("aggregatePeerSha256")
    members(receipt, required, optional)
    for key in ("developerRun", "runtimeRun") if guest else ("developerRun",):
        require(isinstance(receipt[key], str) and re.fullmatch(r"[1-9][0-9]{0,19}", receipt[key]),
                "numeric-candidate-run-required")
    bundles = receipt["bundles"]
    require(isinstance(bundles, dict), "candidate-bundle-list-required")
    selected = inputs.selection(platform, backend, receipt["language"], guest and "clients" in bundles,
                                profile=profile)
    require(set(bundles) == {item.directory for item in selected}, "different-candidate-bundle-set")
    return selected


def review(directory: Path, selection: str, approved_file: Path, verifier: Path, commit: str, roots: bytes) -> dict:
    """The starter, approved policies, selection digest and local verifier are independent inputs."""
    require(sys.version_info >= (3, 13) and platform.machine().lower() in {"amd64", "x86_64"},
            "python-3-13-and-x86-64-required")
    directory = paths.absolute(directory.absolute())
    paths.private_root(directory)
    approved_file = paths.absolute(approved_file.absolute())
    verifier = paths.absolute(verifier.absolute())
    require(all(not path.resolve(strict=True).is_relative_to(directory.resolve(strict=True))
                for path in (approved_file, verifier)), "independent-policy-and-verifier-required")
    receipt = inputs.read_receipt(directory, selection)
    roles = products(receipt, sys.platform)
    native = receipt["backend"] != "client"
    approved = inputs.policies(approved_file, commit, runtime=native)
    version = approved["developer"]["version"]
    require(receipt["sourceCommit"] == commit and receipt["version"] == version, "different-candidate-source")
    policies = {"developer": "developer"}
    if native:
        policies["native"] = "runtime"
    for name, role in policies.items():
        require(decode(paths.read(directory, name + "-policy.json", 16384)) == approved[role],
                "different-candidate-policy")
    require(digest(roots) == receipt["trustedRootSha256"]
            and paths.read(directory, "trusted_root.jsonl", 262144) == roots, "candidate-trust-root-changed")
    inputs.verify_extras(directory, receipt, sys.platform)
    require(paths.digest_file(directory, "gh-linux", 134217728)[0] == sha(receipt["linuxVerifierSha256"]),
            "candidate-linux-verifier-changed")
    if os.name != "nt":
        with paths.opened(directory, "gh-linux") as fd:
            require(os.fstat(fd).st_mode & 0o7777 == 0o700, "candidate-linux-verifier-permissions")

    verifier_sha, _ = paths.digest_file(verifier.parent, verifier.name, 134217728)
    # Never ask an executable or a trust file from the transferred directory
    # to establish its own authority. These temporary files have no login.
    with tempfile.TemporaryDirectory(prefix="lsf-candidate-review-") as name:
        trust = Path(name).absolute()
        paths.write_new(trust / "trusted_root.jsonl", roots)
        paths.write_new(trust / "developer-policy.json", encode(approved["developer"]))
        authority = inputs.Authority(verifier, verifier_sha, trust / "trusted_root.jsonl", version,
                                     developer_policy=trust / "developer-policy.json")
        if native:
            identity = authority.runtime(directory / "native", approved["runtime"])
            require(identity == receipt["releaseManifestSha256"], "selected-runtime-changed")
        for role in roles:
            manifest = authority.authenticate(directory / role.directory, role)
            require(manifest["archive"]["sha256"] == receipt["bundles"][role.directory], "selected-bundle-changed")
            if role.directory in {"linux", "windows"}:
                helper = next(item for item in manifest["files"] if item["path"] == "helper.pyz")
                require(helper["sha256"] == receipt["helperSha256"], "different-selected-helpers")
            if role == roles[0]:
                frontend = directory / "frontend"
                bundle.executable_tree(frontend, manifest)
                bundle.verify_cache(frontend, manifest)
    return {**receipt, "selectionSha256": selection, "verifiedOffline": True}
