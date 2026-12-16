"""Verify the exact roles in a Development candidate before making it available."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tools.dev_workflow import bundle, paths
from tools.dev_workflow.common import HOST_ABI, TRANSACTION_HOST_ABI, decode, digest, members, require
from tools.native_runtime import verify

LANGUAGES = ("rust", "c", "typescript", "go", "java", "dotnet")
LINUX = "linux-x86_64"
WINDOWS = "windows-x86_64"
WSL = "linux-x86_64-wsl-rootfs"
DEVELOPMENT = "refs/heads/development"
PEER_NAME = "nats-server-v2.14.6-linux-amd64.tar.gz"
PEER_SHA256 = "sha256:61c3d55f69f61ec616b75782250936445f2819e9e5f2ae6159b10a31abd2200c"
PEER_BYTES = 6874606
# Only these reviewed source blocks may become executable setup inputs.
# Regenerate neither pin as a side effect of building the site or the starter.
WORKSPACE_SCRIPTS = {
    "setup-lsf-workspace.sh": "sha256:078b87e5c6605851594ec6006bd40d5cf18cdc7fb451b453b5bfefeda690b6f7",
    "setup-lsf-workspace.ps1": "sha256:6798a9b05dc86321cab2ca9700d4b0a40fba656081fac0280b87de7697c97041",
}


def workspace_script(platform: str, backend: str) -> str | None:
    # The generated container has its own command shortcut. A client-only
    # installation has no node or workspace at all.
    if backend in {"client", "devcontainer"}:
        return None
    require(platform in {"linux", "win32"} and backend in {"linux", "ssh", "wsl2"},
            "unsupported-workspace-script")
    return "setup-lsf-workspace.ps1" if platform == "win32" else "setup-lsf-workspace.sh"


@dataclass(frozen=True)
class Product:
    directory: str
    artifact: str
    target: str
    language: str | None = None


def selection(platform: str, backend: str, language: str | None, clients: bool) -> list[Product]:
    require(platform in ("win32", "linux"), "supported-frontend-required")
    supported = {"win32": {"wsl2", "ssh", "devcontainer"}, "linux": {"linux", "ssh", "client", "devcontainer"}}
    require(backend in supported[platform], "backend-unavailable-for-frontend")
    products = [Product("windows", "developer-windows", WINDOWS)] if platform == "win32" else []
    if platform == "linux" or backend == "devcontainer":
        products.append(Product("linux", "developer-linux", LINUX))
    if backend == "wsl2":
        products.append(Product("wsl", "developer-wsl", WSL))
    if backend == "client":
        require(not clients and language is None, "client-only-needs-no-guest-tools")
    else:
        require(language in LANGUAGES, "choose-transaction-guest-language")
        products.append(Product(f"{language}-transaction", f"developer-{language}-transaction-tools", LINUX, language))
    if clients or backend == "client":
        require(platform == "linux" or backend == "devcontainer", "external-clients-require-linux")
        products.append(Product("clients", "developer-external-clients", LINUX))
    return products


def policies(path: Path, commit: str, *, runtime: bool) -> dict:
    approved = decode(paths.read(path.parent, path.name, 16384))
    members(approved, {"developer", "runtime"} if runtime else {"developer"}, set() if runtime else {"runtime"})
    version = verify.version(approved["developer"]["version"])
    developer = bundle.policy(approved["developer"], version, allow_candidate=True)
    require(developer["sourceCommit"] == commit and developer["sourceRef"] == DEVELOPMENT,
            "starter-and-developer-policy-must-match")
    if "runtime" in approved:
        native = verify.publisher_policy(approved["runtime"], version, allow_candidate=True)
        require(native["sourceCommit"] == commit and native["sourceRef"] == DEVELOPMENT
                and native["purpose"] == "candidate", "matching-development-test-policy-required")
    return approved


def verify_role(product: Product, selected: dict) -> None:
    entries = {item["path"]: item for item in selected["files"]}
    if product.language:
        language = product.language
        require(selected["hostAbi"] == TRANSACTION_HOST_ABI
                and all(f"templates/{language}/{name}/template.json" in entries
                        for name in ("transactional-aggregate", "order-draft"))
                and "guest-tools.json" in entries and "templates.json" in entries,
                "transaction-compiler-and-both-templates-required")
    elif product.directory == "clients":
        require(selected["hostAbi"] == TRANSACTION_HOST_ABI and "external-clients.json" in entries,
                "external-client-candidate-required")
    elif product.target == WSL:
        require(selected["hostAbi"] == HOST_ABI and {"rootfs-inventory.json", "rootfs.tar"} <= entries.keys(),
                "wsl-root-image-required")
    else:
        executable = "bin/latent-dev.exe" if product.target == WINDOWS else "bin/latent-dev"
        require(selected["hostAbi"] == HOST_ABI and entries.get(executable, {}).get("executable") is True
                and "helper.pyz" in entries, "verified-frontend-and-helper-required")


@dataclass(frozen=True)
class Authority:
    verifier: Path
    verifier_digest: str
    roots: Path
    version: str

    def authenticate(self, directory: Path, product: Product) -> dict:
        selected = bundle.authenticate(directory, directory.parent / "developer-policy.json", self.roots,
                                       self.verifier, self.verifier_digest, target=product.target,
                                       version=self.version, allow_candidate=True)
        verify_role(product, selected)
        archive = selected["archive"]
        require({item.name for item in directory.iterdir()} ==
                {"developer-bundle.json", "SHA256SUMS", "attestation.json", archive["name"]},
                "unexpected-developer-distribution-file")
        require(paths.digest_file(directory, archive["name"], bundle.MAX_BUNDLE)
                == (archive["sha256"], archive["size"]), "developer-archive-digest")
        return selected

    def runtime(self, directory: Path, policy: dict) -> str:
        # The Windows frontend cannot open a Linux installation. Authenticate
        # its inputs here, then let the selected Linux installer admit them.
        checksums = paths.read(directory, "SHA256SUMS", 8192)
        attestation = paths.read(directory, "SHA256SUMS.sigstore.json", 1048576)
        bundle.verify_inventory(checksums, attestation, policy, self.roots, self.verifier, self.verifier_digest)
        expected = verify.signed_checksums(checksums, self.version)
        require({item.name for item in directory.iterdir()} ==
                set(expected) | {"SHA256SUMS", "SHA256SUMS.sigstore.json"}, "unexpected-native-distribution-file")
        raw = paths.read(directory, "release.json", 1048576)
        identity = digest(raw)
        require(identity == "sha256:" + expected["release.json"], "signed-native-manifest-mismatch")
        metadata = verify.manifest(decode(raw, 1048576), self.version)
        require(metadata["sourceCommit"] == policy["sourceCommit"]
                and metadata.get("developmentTest") == verify.DEVELOPMENT_TEST
                and verify.transaction_engine(metadata["engine"]), "transaction-development-node-required")
        for entry in (metadata["archive"], metadata["bootstrap"]):
            name = entry["name"]
            require(entry["sha256"] == expected[name]
                    and paths.digest_file(directory, name, bundle.MAX_BUNDLE)
                    == ("sha256:" + expected[name], entry["size"]), "native-distribution-digest")
        return identity
