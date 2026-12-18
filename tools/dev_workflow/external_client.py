"""Install one authenticated application SDK with an explicit native operation profile."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

from tools.native_runtime import verify
from tools.native_runtime.common import InstallError

from . import bundle, installed_runtime as runtime_check, paths
from .common import DevError, TRANSACTION_HOST_ABI, decode, digest, encode, members, require, sha
from .transaction_binding import HOST_ABI_DIGEST

INDEX = "external-clients.json"
CONTRACT = "sdk/profile/transaction-client-contract.json"
LANGUAGES = ("c", "dotnet", "go", "java", "rust", "typescript")
PROFILE = {"profile": "latent.client.transaction.v1", "wireProfile": "lsf-transaction-v1",
           "hostAbiDigest": HOST_ABI_DIGEST,
           "preparationProfileDigest": "sha256:d0fceebe9557033bf43538cb7cc3642d11bbcd89ffc92547a0f6473d6f386557"}
OPERATIONS = ("InvokeCommand", "Query", "LookupCommand", "LookupCommit", "GetEffect", "ListEffectHistory",
              "CancelCommand", "MutateNamespace", "InspectNamespace", "SelectEntity", "MutateState",
              "PlanEffectMutation", "GetStateOperationReceipt", "InspectDispatcher", "ControlDispatcher",
              "GetDispatcherOperation")
MAX_ENTRY = 64 * 1024 * 1024
MAX_SDK = 256 * 1024 * 1024


def contract(raw: bytes) -> dict:
    value = decode(raw)
    require(isinstance(value, dict) and value.get("schemaVersion") == "latent.transaction-client.models.v1"
            and all(value.get(key) == item for key, item in PROFILE.items())
            and isinstance(value.get("operations"), list)
            and all(isinstance(op, dict) for op in value["operations"])
            and [op.get("name") for op in value["operations"]] == list(OPERATIONS),
            "unsupported-transaction-client-contract")
    return {**PROFILE, "contractSha256": digest(raw)}


def runtime_profile(path: Path, expected_digest: str, selected: dict) -> dict:
    # The caller selects an independently verified release.json. Re-read the
    # bytes and validate the native manifest before extracting any SDK.
    raw = paths.read(path.parent, path.name, bundle.MAX_MANIFEST)
    require(digest(raw) == sha(expected_digest), "selected-runtime-manifest-changed")
    return describe_runtime(decode(raw, bundle.MAX_MANIFEST), expected_digest, selected)


def describe_runtime(value: dict, expected_digest: str, selected: dict) -> dict:
    try:
        verify.manifest(value, value["version"])
        engine = verify.transaction_engine(value["engine"])
    except (InstallError, KeyError, TypeError, AttributeError, ValueError) as error:
        raise DevError("invalid-client-runtime-manifest") from error
    require(engine and engine["hostAbiProfile"] == TRANSACTION_HOST_ABI
            and engine["hostAbiDigest"] == selected["hostAbiDigest"],
            "external-client-runtime-abi-mismatch")
    row = next((entry for entry in value["files"] if entry["path"] == CONTRACT), None)
    require(row and "sha256:" + row["sha256"] == selected["contractSha256"],
            "external-client-runtime-contract-mismatch")
    return {"sourceCommit": value["sourceCommit"], "archiveSha256": "sha256:" + value["archive"]["sha256"],
            "version": value["version"], "manifestSha256": expected_digest}


def installed_runtime(layout, current: Path) -> dict:
    """Linux helper only. Verify the selected install without sending any private node data."""
    from tools.native_runtime import checks, files, lifecycle

    installation = runtime_check.inspect(layout, current, error="current-client-runtime-required")
    metadata, node = installation.metadata, installation.node
    require(isinstance(node.get("state"), dict) and node["state"].get("formatVersion") == 2
            and node.get("budgetProfile", {}).get("mode") == "phase4",
            "transaction-client-requires-stateful-workspace")
    require(verify.abi_profile(current, node, metadata["engine"]) == TRANSACTION_HOST_ABI
            and any(row["path"] == CONTRACT for row in metadata["files"]),
            "installed-transaction-client-profile-unavailable")
    profile = contract(files.read(current / CONTRACT, 1048576))
    result = describe_runtime(metadata, installation.manifest_sha256, profile)
    lifecycle.require_settled_installation(layout)
    require(checks.current(layout) == current, "client-runtime-changed")
    return {"profile": profile, "runtime": result}


def observed_runtime(observation, selected, expected_digest: str | None) -> dict:
    members(observation, {"profile", "runtime"})
    require(observation["profile"] == selected, "external-client-runtime-contract-mismatch")
    runtime = members(observation["runtime"], {"version", "sourceCommit", "manifestSha256", "archiveSha256"})
    require(isinstance(runtime["sourceCommit"], str) and verify.SOURCE.fullmatch(runtime["sourceCommit"])
            and isinstance(runtime["version"], str) and verify.VERSION.fullmatch(runtime["version"]),
            "invalid-client-runtime-identity")
    sha(runtime["archiveSha256"])
    actual = sha(runtime["manifestSha256"])
    if expected_digest is not None:
        require(actual == sha(expected_digest), "selected-runtime-manifest-changed")
    return runtime


def index_entry(selected: dict) -> dict:
    require(selected["hostAbi"] == TRANSACTION_HOST_ABI and selected["target"] == "linux-x86_64",
            "transaction-client-target-required")
    entry = next((record for record in selected["files"] if record["path"] == INDEX), None)
    require(entry is not None, "external-client-bundle-required")
    return entry


def inventory(files, language):
    prefix = "clients/" + language + "/"
    entries = [item for item in files if item["path"].startswith(prefix) or item["path"] in {
        CONTRACT, "licenses/LSF.txt", "licenses/LSF-NOTICE.txt", "sbom.spdx.json"}]
    require(any(row["path"].startswith(prefix) for row in entries)
            and all(not row["executable"] and row["size"] <= MAX_ENTRY for row in entries)
            and sum(row["size"] for row in entries) <= MAX_SDK, "external-client-payload-limit")
    return sorted(entries, key=lambda row: row["path"])


def read_entry(cache: Path, row: dict):
    raw = paths.read(cache, row["path"], row["size"])
    require((digest(raw), len(raw)) == (row["sha256"], row["size"]), "external-client-cache-changed")
    return raw


def select(cache, selected, index_sha256, language):
    row = index_entry(selected)
    require(row["sha256"] == sha(index_sha256) and row["size"] <= 65536, "client-index-pin-mismatch")
    index = members(decode(read_entry(cache, row)), {"schemaVersion", "sourceCommit", "version", "profile", "clients"})
    require(index["schemaVersion"] == "latent.dev.external-clients.v1"
            and index["sourceCommit"] == selected["sourceCommit"] and index["version"] == selected["version"],
            "external-client-identity")
    clients = members(index["clients"], set(LANGUAGES))
    require(language in LANGUAGES, "external-client-language")
    entries = inventory(selected["files"], language)
    require(sha(clients[language]) == digest(encode(entries)), "external-client-inventory-changed")
    descriptor = next((item for item in entries if item["path"] == CONTRACT), None)
    require(descriptor is not None, "external-client-contract-required")
    profile = contract(read_entry(cache, descriptor))
    require(profile == index["profile"], "external-client-profile-mismatch")
    return entries, profile


def install_download(root: Path, args, *, observe=None, consume=None) -> dict:
    """Authenticate just the selected clients. Leave the download and persistent cache untouched."""
    from . import candidate_inputs as inputs

    require(sys.platform == "linux", "client-download-needs-linux-frontend")
    require(args.selection_sha256 is not None and args.index_sha256 is None,
            "client-inputs-require-selection-instead-of-index")
    directory = paths.absolute(args.inputs.absolute())
    paths.private_root(directory)
    if consume is None:
        destination = paths.absolute(args.destination.absolute())
        require(not destination.is_relative_to(directory) and not directory.is_relative_to(destination),
                "external-client-destination-outside-inputs")
    receipt = inputs.read_receipt(directory, args.selection_sha256)
    require(isinstance(receipt.get("bundles"), dict) and "clients" in receipt["bundles"],
            "download-with-clients-required")
    # The client product is independent of the guest and its setup script.
    # A client-only download has neither, and older signed downloads can
    # contain both SDKs without a script. Only the Linux client is read here.
    members(receipt, {"schemaVersion", "sourceCommit", "version", "backend", "language", "developerRun",
                      "helperSha256", "trustedRootSha256", "linuxVerifierSha256", "bundles"},
            {"runtimeRun", "releaseManifestSha256", "workspaceScriptSha256", "aggregatePeerSha256", "profile"})
    product = inputs.CLIENTS
    expected = sha(receipt["bundles"][product.directory])
    roots = paths.read(directory, "trusted_root.jsonl", 262144)
    require(digest(roots) == sha(receipt["trustedRootSha256"]), "candidate-trust-root-changed")
    verifier = directory / "gh-linux"
    identity = sha(receipt["linuxVerifierSha256"])
    require(paths.digest_file(directory, verifier.name, 134217728)[0] == identity, "candidate-linux-verifier-changed")
    with paths.opened(directory, verifier.name) as fd:
        require(os.fstat(fd).st_mode & 0o7777 == 0o700, "candidate-linux-verifier-permissions")
    try:
        version = verify.version(receipt["version"])
    except InstallError as error:
        raise DevError(str(error)) from None
    policy = bundle.policy(decode(paths.read(directory, "developer-policy.json", 16384)), version, allow_candidate=True)
    require(policy["sourceRef"] == inputs.DEVELOPMENT and policy["sourceCommit"] == receipt["sourceCommit"],
            "candidate-policy-changed")
    with tempfile.TemporaryDirectory(prefix="lsf-client-") as name:
        work = Path(name).absolute()
        paths.write_new(work / "trusted_root.jsonl", roots)
        paths.write_new(work / "developer-policy.json", encode(policy))
        authority = inputs.Authority(verifier, identity, work / "trusted_root.jsonl", version,
                                     developer_policy=work / "developer-policy.json")
        source = directory / product.directory
        selected = authority.authenticate(source, product)
        require(selected["archive"]["sha256"] == expected, "selected-bundle-changed")
        cache = work / "clients"
        bundle.extract(source, selected, cache)
        if consume is not None:
            return consume(cache, selected)
        return install(root, cache, selected, args, observe=observe, verified_index=index_entry(selected)["sha256"])


def install(root: Path, cache: Path, selected: dict, args, *, observe=None, verified_index=None) -> dict:
    pin = args.index_sha256 if verified_index is None else verified_index
    entries, profile = select(cache, selected, pin, args.language)
    if observe is not None:
        require(args.runtime_manifest is None, "one-client-runtime-selection-required")
        runtime = observed_runtime(observe(), profile, args.runtime_sha256)
    else:
        require(args.runtime_manifest is not None and args.runtime_sha256 is not None,
                "verified-runtime-manifest-digest-required")
        runtime = runtime_profile(args.runtime_manifest.absolute(), args.runtime_sha256, profile)
    destination = paths.absolute(args.destination.absolute())
    require(not destination.is_relative_to(root) and not root.is_relative_to(destination),
            "external-client-destination-outside-state")
    paths.relative(destination.name)
    result = {"schemaVersion": "latent.dev.external-client-selection.v1", "language": args.language,
              "profile": profile, "runtime": runtime, "sourceCommit": selected["sourceCommit"],
              "bundle": selected["archive"]["sha256"], "indexSha256": pin,
              "clientSha256": digest(encode(entries)), "version": selected["version"]}
    with paths.directory(destination.parent):
        output = paths.filesystem_path(destination)
        require(not os.path.lexists(output), "fresh-client-destination-required")
        with tempfile.TemporaryDirectory(prefix=".client-", dir=output.parent) as stage:
            product = destination.parent / Path(stage).name / "product"
            paths.new_directory(product)
            for entry in entries:
                target = product / entry["path"]
                paths.filesystem_path(target.parent).mkdir(parents=True, exist_ok=True)
                paths.write_new(target, read_entry(cache, entry))
            paths.write_new(product / "client-selection.json", encode(result))
            paths.publish_directory(product, destination, "fresh-client-destination-required")
    return result
