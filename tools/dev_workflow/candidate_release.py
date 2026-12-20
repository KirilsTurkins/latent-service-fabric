"""Fetch the original signed toolkit bundles through an independently verified release."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import tempfile

from . import bundle, candidate_inputs as inputs, paths
from .common import decode, digest, members, require
from tools.native_runtime import verify

SELECTION = "developer-selection.json"
SIGNATURE = "SHA256SUMS.sigstore.json"
STARTER = "get-lsf-candidate.pyz"
SCHEMA = "latent.developer-release-selection.v1"
PURPOSE = "controlled-development-toolkit"
MAX_SELECTION = 262144
MAX_STARTER = 2 * 1024 * 1024
# elastic/elasticsearch@87231ea6fefa1f43bbbc754dcad54c92c58f1a05, licenses/ELASTIC-LICENSE-2.0.txt
ELASTIC_2_0 = "48255018b41fc0e965b1115af7e6779bc218bb8a6747d561da800d5022622aa2"


def products(version: str) -> dict[str, inputs.Product]:
    # Use the same backend and profile selections as the installed controller.
    rows = inputs.selection("win32", "wsl2", "c", False) + inputs.selection("linux", "client", None, False)
    if has_launcher(version):
        rows.extend(inputs.selection("linux", "linux", "typescript", False, profile="site"))
    for profile in ("standard", "transaction"):
        for language in inputs.LANGUAGES:
            rows.extend(inputs.selection("linux", "linux", language, False, profile=profile))
    return {item.directory: item for item in rows}


def wheel_name(version: str) -> str:
    """Map the LSF prerelease number to the normalized Python distribution version."""
    version = verify.version(version)
    name = re.sub(r'-(alpha|beta|rc)\.(\d+)$',
                  lambda m: {'alpha': 'a', 'beta': 'b', 'rc': 'rc'}[m[1]] + m[2], version)
    require(re.fullmatch(r'\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?', name), 'unsupported-launcher-version')
    return 'latent_service_fabric-' + name + '-py3-none-any.whl'


def has_launcher(version: str) -> bool:
    # Preserve the already published selection format.
    if version.startswith('0.1.0-'):
        return bool(re.fullmatch(r'0\.1\.0-(?:beta\.[1-9][0-9]*|rc\.[0-9]+)', version))
    return bool(re.fullmatch(r'\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?', version))


def asset_name(role: str, name: str):
    return name if role == 'setup' and name.endswith('.whl') else f'dev-{role}-{name}'


def file_limits(version: str) -> dict[str, dict[str, int]]:
    """Every release name is derived locally. Never accept a path or glob from a selection."""
    entries = {
        "native": {"SHA256SUMS": 8192, SIGNATURE: 1048576, "release.json": 1048576,
                   "lsf-install.pyz": bundle.MAX_BUNDLE, f"lsf-{verify.version(version)}-{verify.TARGET}.tar.gz": bundle.MAX_BUNDLE},
        "setup": {"attestation.json": 1048576, STARTER: MAX_STARTER},
    }
    if has_launcher(version):
        entries['setup'][wheel_name(version)] = 4 * 1024 * 1024
    for key, product in products(version).items():
        if product.language:
            name = f"latent-dev-{product.target}-{key}-tools.zip"
        elif key == "clients":
            name = "latent-external-clients.zip"
        else:
            name = f"latent-dev-{product.target}.zip"
        entries[key] = {"SHA256SUMS": 8192, "attestation.json": 1048576,
                        "developer-bundle.json": bundle.MAX_MANIFEST, name: bundle.MAX_BUNDLE}
    return entries


def verifier_reference(pin: tuple[str, str]) -> dict:
    name, checksum = pin
    version = name.removeprefix("gh_").removesuffix("_linux_amd64.tar.gz")
    return {"version": version, "url": f"https://github.com/cli/cli/releases/download/v{version}/{name}",
            "sha256": checksum, "member": name.removesuffix(".tar.gz") + "/bin/gh"}


def terms(license_text: bytes, notice: bytes) -> dict:
    require(digest(license_text) == "sha256:" + ELASTIC_2_0 and b"Elastic License 2.0" in notice,
            "project-license-and-notice-required")
    return {"spdx": "Elastic-2.0", "sha256": ELASTIC_2_0, "noticeSha256": digest(notice)[7:]}


def check_selection(value: dict, approved: dict, project: dict, linux_pin: tuple[str, str]) -> None:
    version = approved["developer"]["version"]
    commit = approved["developer"]["sourceCommit"]
    require(isinstance(value, dict) and value.get("schemaVersion") == SCHEMA and value.get("purpose") == PURPOSE
            and value.get("version") == version and value.get("sourceCommit") == commit,
            "different-toolkit-release")
    members(value, {"schemaVersion", "purpose", "sourceCommit", "version", "developerRun", "nativeRun",
                    "qualificationRun", "license", "policies", "bundles", "linuxVerifier", "boundary"})
    policies = members(value["policies"], {"developer", "runtime"})
    require(all(policies[key] == expected for key, expected in approved.items()), "different-toolkit-policies")
    developer = bundle.policy(policies["developer"], version, allow_candidate=True)
    require(developer["sourceRef"] == inputs.DEVELOPMENT, "release-developer-policy-required")
    runtime = verify.publisher_policy(policies["runtime"], version, True)
    require(runtime["purpose"] == "candidate" and runtime["sourceRef"] == inputs.DEVELOPMENT
            and runtime["sourceCommit"] == commit, "release-test-node-policy-required")
    for key in ("developerRun", "nativeRun", "qualificationRun"):
        require(type(value.get(key)) is int and 0 < value[key] < 10**20, "qualified-toolkit-run-required")
    limits = file_limits(version)
    require(value["license"] == project, "different-toolkit-terms")
    require(value["linuxVerifier"] == verifier_reference(linux_pin), "different-toolkit-verifier")
    bundles = members(value["bundles"], set(limits))
    for role, expected in limits.items():
        group = members(bundles[role], {"policy", "files"})
        records = group["files"]
        require(group["policy"] == ("runtime" if role == "native" else "developer")
                and isinstance(records, list) and len(records) == len(expected), "different-toolkit-role")
        seen = set()
        for row in records:
            members(row, {"asset", "name", "sha256", "size"})
            name = row["name"]
            require(isinstance(name, str) and name in expected and name not in seen
                    and row["asset"] == asset_name(role, name) and type(row["size"]) is int
                    and 0 < row["size"] <= expected[name] and isinstance(row["sha256"], str)
                    and re.fullmatch("[0-9a-f]{64}", row["sha256"]), "invalid-toolkit-asset")
            seen.add(name)

def fetch(gh, root: Path, tag: str, catalog: dict, expected: dict[str, int]) -> None:
    arguments = []
    for name, size in expected.items():
        row = catalog.get(name, {})
        require(row.get("state") == "uploaded" and type(row.get("size")) is int
                and 0 < row["size"] <= size, "missing-or-oversized-release-file")
        arguments.extend(("--pattern", name))
    gh(root, "release", "download", tag, "--repo", bundle.REPOSITORY, "--dir", str(root), *arguments, timeout=900)
    require({item.name for item in root.iterdir()} == set(expected), "unexpected-release-files")


@dataclass(frozen=True)
class Release:
    index: dict
    catalog: dict
    identity: dict
    proof: bytes = b""

    def download(self, gh, directory: Path) -> None:
        rows = self.index["bundles"][directory.name]["files"]
        paths.new_directory(directory)
        fetch(gh, directory, self.index["version"], self.catalog, {row["asset"]: row["size"] for row in rows})
        for row in rows:
            require(paths.digest_file(directory, row["asset"], row["size"]) == ("sha256:" + row["sha256"], row["size"]),
                    "release-asset-mismatch")
            (directory / row["asset"]).rename(directory / row["name"])


def open_release(gh, authority: inputs.Authority, commit: str, approved: dict,
                 starter: Path, project: dict, linux_pin: tuple[str, str]) -> Release:
    """Verify the exact tag publisher before using any candidate record."""
    tag = authority.version
    policy = verify.publisher_policy({"schemaVersion": "latent.native-publisher-policy.v1",
        "repository": bundle.REPOSITORY, "version": tag, "sourceCommit": commit, "sourceRef": "refs/tags/" + tag,
        "purpose": "release", "workflow": verify.RELEASE_WORKFLOW}, tag)
    with tempfile.TemporaryDirectory(prefix=".release-", dir=authority.roots.parent) as temp:
        directory = Path(temp)
        maximum = 2 * 1024 * 1024
        metadata = decode(gh(directory, "release", "view", tag, "--repo", bundle.REPOSITORY,
                             "--json", "tagName,isDraft,assets"), maximum)
        members(metadata, {"assets", "tagName", "isDraft"})
        assets = metadata["assets"]
        require(metadata["isDraft"] is False and metadata["tagName"] == tag
                and isinstance(assets, list) and 0 < len(assets) <= 256, "published-toolkit-tag-required")
        require(all(isinstance(item, dict) and isinstance(item.get("name"), str) for item in assets),
                "release-asset-metadata-required")
        catalog = {item["name"]: item for item in assets}
        require(len(catalog) == len(assets), "duplicate-release-asset")
        fetch(gh, directory, tag, catalog, {SELECTION: MAX_SELECTION, SIGNATURE: 1048576})
        raw = paths.read(directory, SELECTION, MAX_SELECTION)
        proof = paths.read(directory, SIGNATURE, 1048576)
        bundle.verify_inventory(raw, proof, policy,
                                authority.roots, authority.verifier, authority.verifier_digest, subject=SELECTION)
        index = decode(raw, MAX_SELECTION)
        check_selection(index, approved, project, linux_pin)
        for group in index["bundles"].values():
            for record in group["files"]:
                asset = catalog.get(record["asset"], {})
                require(asset.get("state") == "uploaded" and type(asset.get("size")) is int
                        and asset["size"] == record["size"], "incomplete-toolkit-release")
        row = next(item for item in index["bundles"]["setup"]["files"] if item["name"] == STARTER)
        require(paths.digest_file(starter.parent, starter.name, MAX_STARTER) == ("sha256:" + row["sha256"], row["size"]),
                "different-release-starter")
    return Release(index, catalog, {"releaseCommit": commit, "developerSelectionSha256": digest(raw)}, proof)
