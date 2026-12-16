"""Offline GitHub/Sigstore verification using independently provisioned trust."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import tempfile

from .common import document, encode, execute, require
from . import files

TARGET = "x86_64-unknown-linux-gnu"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
SOURCE = re.compile(r"[0-9a-f]{40}\Z")
REPOSITORY = "KirilsTurkins/latent-service-fabric"
ISSUER = "https://token.actions.githubusercontent.com"
RELEASE_WORKFLOW = ".github/workflows/native-runtime-release.yml"
CANDIDATE_WORKFLOW = ".github/workflows/native-runtime.yml"
PREDICATE = "https://slsa.dev/provenance/v1"
PLATFORM = {"osId": "ubuntu", "osVersion": "24.04", "minimumKernel": "6.8",
            "minimumGlibc": "2.39", "cpuFeatures": ["sse2"], "pythonMinimum": "3.12"}
DEVELOPMENT_TEST = {"formatVersion": 1, "purpose": "disposable-development-tests",
                    "features": ["latentd/development-test-node"], "fixtures": ["guest-clock-v1"]}
TRANSACTION_ABI = "lsf-host-abi-phase4-v1"
TRANSACTION_STORE = {"engine": "redb", "format": "latent.transaction-store.v2",
                     "durability": "immediate", "filesystem": "ext4"}
TRANSACTION_ABI_PATH = "wit/host-abi-phase4-v1.json"
TRANSACTION_SCHEMAS = {
    "schemas/transaction-api.schema.json",
    "schemas/transaction-binding.schema.json",
    "schemas/transaction-durable-record.schema.json",
}
COUNTER_FILES = {"examples/counter/" + name for name in (
    "capsule.json", "compatibility-report.json", "component.rs", "component.wasm", "contracts.json",
    "deployment.json", "package-source.json", "state-schema.json", "transaction-binding.json",
    "transaction-profile.json", "wit/world.wit", "wit/deps/intents/package.wit", "wit/deps/state/package.wit",
    "wit-lock.json", "Cargo.lock", "sbom.spdx.json",
)}
ANGULAR_CONTRACT = "config/angular-renderer.json"
REQUIRED = {"bin/latent", "bin/latentd", "bin/latent-aot-compiler", "lsf-install.pyz",
            "systemd/lsf.service", "config/local-experimental-v1.json",
            "config/external-capsule-v1.json", "LICENSE", "NOTICE", "INSTALL.md",
            "sbom.spdx.json", "build-provenance.json", "release-source.json",
            "examples/echo/echo-capsule.wasm", "examples/echo/capsule.json",
            "examples/echo/contracts.json", "examples/echo/deployment.json", "examples/echo/input.json",
            "examples/echo/wit/echo.wit", "examples/echo/wit/context.wit", "examples/echo/wit/log.wit"}


def version(value: str) -> str:
    require(isinstance(value, str) and len(value) <= 80 and VERSION.fullmatch(value), "invalid-version")
    return value


def upgrade_version(value: str) -> bool:
    """Reserve this package suffix for candidate-only VM transition checks."""
    return re.search(r"[.-]vm-pair\.[a-f0-9]{16}\.[a-f0-9]{16}\Z", value) is not None


def relative(value: str) -> str:
    require(isinstance(value, str) and 0 < len(value) <= 240, "archive-path-limit")
    require(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", part)
                for part in value.split("/")), "unsafe-archive-path")
    require(len(value.split("/")) <= 12, "archive-path-depth")
    return value


def transaction_engine(value: dict) -> dict | None:
    if "transactionState" not in value:
        return None
    profile = value["transactionState"]
    require(isinstance(profile, dict) and set(profile) == {
        "hostAbiProfile", "hostAbiDigest", "abiFileSha256", "store"
    }, "invalid-transaction-runtime-profile")
    require(profile["hostAbiProfile"] == TRANSACTION_ABI
            and isinstance(profile["hostAbiDigest"], str)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", profile["hostAbiDigest"])
            and isinstance(profile["abiFileSha256"], str)
            and SHA256.fullmatch(profile["abiFileSha256"]), "invalid-transaction-runtime-abi")
    store = profile["store"]
    require(isinstance(store, dict) and set(store) == set(TRANSACTION_STORE) | {"engineVersion"}
            and all(store.get(key) == item for key, item in TRANSACTION_STORE.items())
            and isinstance(store["engineVersion"], str)
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", store["engineVersion"]),
            "unsupported-transaction-store-profile")
    return profile


def abi_profile(root: Path, node: dict, engine: dict) -> str:
    if node.get("state") is None:
        return engine["hostAbiProfile"]
    profile = transaction_engine(engine)
    require(profile is not None, "selected-release-does-not-admit-transaction-state")
    abi_bytes = files.read(root / TRANSACTION_ABI_PATH, 65536)
    require(hashlib.sha256(abi_bytes).hexdigest() == profile["abiFileSha256"],
            "transaction-runtime-abi-file-mismatch")
    abi = document(abi_bytes, 65536)
    require(abi.get("id") == profile["hostAbiProfile"] and abi.get("digest") == profile["hostAbiDigest"]
            and abi.get("wasmtimeVersion") == engine["wasmtimeVersion"], "transaction-runtime-abi-mismatch")
    return profile["hostAbiProfile"]


def require_storage_profile(data_root: Path, node: dict) -> None:
    if node.get("state") is not None:
        return
    with files.directory(data_root, {0, os.geteuid()}) as data:
        try:
            os.stat("state", dir_fd=data, follow_symlinks=False)
        except FileNotFoundError:
            return
    require(False, "existing-transaction-storage-requires-state-configuration")


def manifest(value: dict, selected: str) -> dict:
    require(set(value) - {"developmentTest"} == {"schemaVersion", "version", "sourceCommit", "target", "toolchain",
                           "engine", "platform", "compatibility", "archive", "bootstrap", "files"},
            "release-manifest-members")
    if "developmentTest" in value:
        fixture = value["developmentTest"]
        require(isinstance(fixture, dict) and type(fixture.get("formatVersion")) is int
                and fixture == DEVELOPMENT_TEST, "development-test-candidate-profile")
    require(value["schemaVersion"] == "latent.native-release.v1" and value["version"] == version(selected),
            "release-version-mismatch")
    require(isinstance(value["sourceCommit"], str) and SOURCE.fullmatch(value["sourceCommit"]),
            "release-source-identity")
    require(value["target"] == TARGET and value["platform"] == PLATFORM, "unsupported-release-platform")
    require(set(value["toolchain"]) == {"rust", "lockSha256"}
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value["toolchain"]["rust"])
            and SHA256.fullmatch(value["toolchain"]["lockSha256"]), "release-toolchain-identity")
    engine = value["engine"]
    require(set(engine) - {"transactionState"} == {"wasmtimeVersion", "hostAbiProfile", "compilerSha256", "dynamicDependencies"}
            and isinstance(engine["wasmtimeVersion"], str) and isinstance(engine["hostAbiProfile"], str)
            and SHA256.fullmatch(engine["compilerSha256"]), "release-engine-identity")
    transaction = transaction_engine(engine)
    require(isinstance(engine["dynamicDependencies"], list)
        and set(engine["dynamicDependencies"]) <= {"libc.so.6", "libgcc_s.so.1", "libm.so.6",
                                                       "libpthread.so.0", "libdl.so.2", "librt.so.1", "ld-linux-x86-64.so.2"},
            "unsupported-dynamic-dependency")
    compatibility = value["compatibility"]
    require(set(compatibility) == {"installerFormat", "nodeConfigFormat", "migration", "upgradeFrom"}
            and compatibility["installerFormat"] == 1 and compatibility["nodeConfigFormat"] == 1
            and compatibility["migration"] == "none", "unsupported-release-format")
    require(isinstance(compatibility["upgradeFrom"], list) and len(compatibility["upgradeFrom"]) <= 16,
            "upgrade-policy-limit")
    for predecessor in compatibility["upgradeFrom"]:
        require(set(predecessor) == {"version", "sourceCommit", "archiveSha256"}, "upgrade-policy-members")
        version(predecessor["version"])
        require(SOURCE.fullmatch(predecessor["sourceCommit"]) and SHA256.fullmatch(predecessor["archiveSha256"]),
                "upgrade-policy-identity")
    for key, name in (("archive", f"lsf-{selected}-{TARGET}.tar.gz"), ("bootstrap", "lsf-install.pyz")):
        entry = value[key]
        require(set(entry) == {"name", "size", "sha256"} and entry["name"] == name
                and type(entry["size"]) is int and 0 < entry["size"] <= files.MAX_FILE
                and SHA256.fullmatch(entry["sha256"]), "release-artifact-identity")
    entries = value["files"]
    require(isinstance(entries, list) and len(REQUIRED) <= len(entries) <= 4096, "release-inventory-limit")
    names = set()
    total = 0
    for entry in entries:
        require(set(entry) == {"path", "size", "sha256", "mode"}, "release-file-members")
        name = relative(entry["path"])
        require(name not in names, "duplicate-release-file")
        names.add(name)
        require(type(entry["size"]) is int and 0 <= entry["size"] <= files.MAX_FILE
                and SHA256.fullmatch(entry["sha256"]), "release-file-identity")
        require(entry["mode"] == (0o755 if name in {"bin/latent", "bin/latentd", "bin/latent-aot-compiler"}
                                  else 0o644), "release-file-mode")
        total += entry["size"]
    require(total <= 1_073_741_824 and REQUIRED <= names, "release-inventory-incomplete-or-large")
    # Older authenticated bundles have no counter. A partial example must never
    # select the legacy stateless-only qualification path.
    if any(name.startswith("examples/counter/") for name in names):
        require(transaction is not None and COUNTER_FILES <= names, "incomplete-transaction-counter-example")
    if transaction is not None:
        require(TRANSACTION_SCHEMAS | {TRANSACTION_ABI_PATH} <= names,
                "transaction-runtime-files-missing")
        abi = next(entry for entry in entries if entry["path"] == TRANSACTION_ABI_PATH)
        require(abi["sha256"] == transaction["abiFileSha256"], "transaction-runtime-abi-file-mismatch")
    require(not any("/".join(name.split("/")[:depth]) in names for name in names
                    for depth in range(1, len(name.split("/")))), "release-path-conflict")
    compiler = next(entry for entry in entries if entry["path"] == "bin/latent-aot-compiler")
    bootstrap = next(entry for entry in entries if entry["path"] == "lsf-install.pyz")
    require(compiler["sha256"] == engine["compilerSha256"]
            and bootstrap["sha256"] == value["bootstrap"]["sha256"]
            and bootstrap["size"] == value["bootstrap"]["size"], "release-tool-identity-mismatch")
    return value


def publisher_policy(value: dict, selected: str, allow_candidate: bool = False) -> dict:
    require(set(value) == {"schemaVersion", "repository", "workflow", "sourceRef", "sourceCommit", "version", "purpose"},
            "publisher-policy-members")
    require(value["schemaVersion"] == "latent.native-publisher-policy.v1" and value["repository"] == REPOSITORY
            and value["version"] == version(selected) and isinstance(value["sourceCommit"], str)
            and SOURCE.fullmatch(value["sourceCommit"]), "publisher-policy-exact-source-required")
    if value["purpose"] == "release":
        require(not upgrade_version(selected), "upgrade-test-artifact-is-not-a-release")
        require(value["workflow"] == RELEASE_WORKFLOW and value["sourceRef"] == "refs/tags/" + selected,
                "publisher-policy-release-workflow-and-tag-required")
    else:
        require(allow_candidate and value["purpose"] == "candidate" and value["workflow"] == CANDIDATE_WORKFLOW
                and isinstance(value["sourceRef"], str) and len(value["sourceRef"]) <= 240
                and re.fullmatch(r"refs/heads/[A-Za-z0-9][A-Za-z0-9._/-]*", value["sourceRef"])
                and ".." not in value["sourceRef"] and "//" not in value["sourceRef"],
                "candidate-is-not-a-release-explicit-test-policy-required")
    return value


def publisher_id(policy: dict) -> str:
    identity = {name: policy[name] for name in ("repository", "workflow", "purpose")}
    return hashlib.sha256(encode({**identity, "issuer": ISSUER})).hexdigest()


def development_publisher(metadata: dict, policy: dict) -> None:
    require(not upgrade_version(metadata["version"]) or policy["purpose"] == "candidate",
            "upgrade-test-artifact-is-not-a-release")
    require("developmentTest" not in metadata or policy["purpose"] == "candidate",
            "development-test-artifact-is-not-a-release")


def verification_command(verifier: str, checksums: Path, attestation: Path, roots: Path, policy: dict) -> list[str]:
    return [verifier, "attestation", "verify", str(checksums), "--bundle", str(attestation),
            "--custom-trusted-root", str(roots), "--repo", REPOSITORY, "--hostname", "github.com",
            "--cert-identity", f"https://github.com/{REPOSITORY}/{policy['workflow']}@{policy['sourceRef']}",
            "--cert-oidc-issuer", ISSUER, "--source-ref", policy["sourceRef"],
            "--source-digest", policy["sourceCommit"], "--signer-digest", policy["sourceCommit"],
            "--deny-self-hosted-runners", "--predicate-type", PREDICATE, "--digest-alg", "sha256", "--format", "json"]


@dataclass(frozen=True)
class PublisherTrust:
    policy: Path
    roots: Path
    verifier: Path = Path("/usr/bin/gh")
    allow_candidate: bool = False


def authenticate(checksums: bytes, attestation: bytes, trust: PublisherTrust, policy: dict) -> dict:
    require(0 < len(checksums) <= 8192 and 0 < len(attestation) <= 1_048_576, "attestation-input-limit")
    roots = files.read(trust.roots, 262144, owners={0, os.geteuid()})
    with files.regular(trust.verifier, 134_217_728, owners={0, os.geteuid()}) as verifier_fd:
        verifier_sha256, _size = files.digest_fd(verifier_fd)
        require(os.fstat(verifier_fd).st_mode & 0o111, "independently-provisioned-gh-executable-required")
        with tempfile.TemporaryDirectory(prefix="lsf-verify-") as temporary:
            root = Path(temporary)
            environment = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": temporary,
                           "GH_CONFIG_DIR": str(root / "gh"), "GH_HOST": "github.com", "NO_COLOR": "1",
                           "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
            verifier_name = f"/proc/self/fd/{verifier_fd}"
            status, observed = execute([verifier_name, "--version"], pass_fds=(verifier_fd,),
                                       environment=environment, maximum=4096)
            match = re.match(rb"gh version ([0-9]+)\.([0-9]+)\.([0-9]+)\b", observed)
            require(status == 0 and match and tuple(int(part) for part in match.groups()) >= (2, 96, 0),
                    "independently-provisioned-gh-2.96.0-or-newer-required")
            for name, data in (("SHA256SUMS", checksums), ("attestation.json", attestation), ("trusted_root.jsonl", roots)):
                files.create(root / name, data)
            command = verification_command(verifier_name, root / "SHA256SUMS", root / "attestation.json",
                                           root / "trusted_root.jsonl", policy)
            status, _output = execute(command, pass_fds=(verifier_fd,), environment=environment,
                                      timeout=60, maximum=2_097_152)
            require(status == 0, "publisher-attestation-rejected-check-independent-root-and-exact-identity-policy")
    return {"method": "github-artifact-attestation", "policy": policy,
            "issuer": ISSUER, "predicateType": PREDICATE, "githubHostedRunnerRequired": True,
            "verifierVersion": ".".join(part.decode() for part in match.groups()),
            "verifierSha256": verifier_sha256, "trustedRootSha256": hashlib.sha256(roots).hexdigest(),
            "attestationSha256": hashlib.sha256(attestation).hexdigest(),
            "checksumsSha256": hashlib.sha256(checksums).hexdigest()}


@dataclass(frozen=True)
class VerifiedRelease:
    metadata: dict
    archive_fd: int
    publisher: str
    checksums: bytes
    attestation: bytes
    authentication: dict
    manifest_sha256: str


def signed_checksums(sums: bytes, selected: str) -> dict[str, str]:
    """Parse only the closed, signed set of native distribution files."""
    try:
        lines = sums.decode("ascii").splitlines(keepends=True)
    except UnicodeDecodeError:
        lines = []
    expected_names = {"release.json", "lsf-install.pyz", f"lsf-{selected}-{TARGET}.tar.gz"}
    expected = {}
    for line in lines:
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9.+_-]+)\n", line)
        require(match is not None and match[2] in expected_names and match[2] not in expected,
                "signed-checksum-format")
        expected[match[2]] = match[1]
    require(set(expected) == expected_names, "signed-checksum-inventory")
    return expected


@contextmanager
def release(root: Path, selected: str, trust: PublisherTrust):
    version(selected)
    files.absolute(root)
    for path in (trust.policy, trust.roots, trust.verifier):
        require(not files.absolute(path).is_relative_to(root), "publisher-trust-must-be-provisioned-separately-from-bundle")
    policy = publisher_policy(document(files.read(trust.policy, 8192, owners={0, os.geteuid()})),
                              selected, trust.allow_candidate)
    sums = files.read(root / "SHA256SUMS", 8192)
    attestation = files.read(root / "SHA256SUMS.sigstore.json", 1_048_576)
    authentication = authenticate(sums, attestation, trust, policy)
    expected = signed_checksums(sums, selected)
    with ExitStack() as opened:
        descriptors = {}
        for name in sorted(expected):
            descriptor = opened.enter_context(files.regular(root / name))
            actual, _size = files.digest_fd(descriptor)
            require(actual == expected[name], "signed-artifact-digest-mismatch")
            descriptors[name] = descriptor
        data = os.read(descriptors["release.json"], 1_048_577)
        # The installed profile and every downstream client selection use the
        # exact release bytes covered by the signed inventory.
        require(hashlib.sha256(data).hexdigest() == expected["release.json"], "signed-artifact-digest-mismatch")
        metadata = manifest(document(data), selected)
        development_publisher(metadata, policy)
        require(metadata["sourceCommit"] == policy["sourceCommit"], "attested-release-source-mismatch")
        for entry in (metadata["archive"], metadata["bootstrap"]):
            require(entry["sha256"] == expected[entry["name"]]
                    and os.fstat(descriptors[entry["name"]]).st_size == entry["size"],
                    "manifest-artifact-mismatch")
        yield VerifiedRelease(metadata, descriptors[metadata["archive"]["name"]], publisher_id(policy),
                              sums, attestation, authentication, "sha256:" + expected["release.json"])
