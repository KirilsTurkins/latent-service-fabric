"""Bounded resumable transfer of explicit offline installer inputs; never execute them."""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import time

from . import paths, state
from .common import MAX_REVISIONS, decode, digest, encode, members, require, sha

CHUNK = 1024 * 1024
MAX_CHUNK = 8 * CHUNK
# The captured .NET NativeAOT compiler is larger than the Rust/C bundles.
# Transfers still admit one bounded bundle plus its verifier and trust inputs.
MAX_ASSET = 1024 * 1024 * 1024
MAX_TOTAL = MAX_ASSET + 128 * 1024 * 1024
MAX_FILES = 16
MAX_SETS = 3


def manifest(value: dict) -> dict:
    members(value, {"schemaVersion", "files", "identity"}, {'domain'})
    captured = 'domain' in value
    if captured:
        from .captured_inputs import DOMAIN, METADATA, ARCHIVE, MAX_REFERENCES
        from tools.application_dependencies import MAX_CLOSURE_BYTES, MAX_LOCK
        require(value['domain'] == DOMAIN, 'offline-input-domain')
    require(value["schemaVersion"] == "latent.dev.inputs.v1", "offline-input-schema")
    require(isinstance(value["files"], list) and 0 < len(value["files"]) <= MAX_FILES, "offline-input-file-limit")
    names, total = set(), 0
    for entry in value["files"]:
        members(entry, {"path", "sha256", "size", "executable"})
        name = paths.relative(entry["path"])
        require(len(name.split("/")) == 2 and name.split("/")[0] in {"release", "trust"}, "offline-input-path")
        require(paths.alias(name) not in names, "offline-input-alias")
        names.add(paths.alias(name))
        require(type(entry["size"]) is int and 0 < entry["size"] <= MAX_ASSET and type(entry["executable"]) is bool,
                "offline-input-size-limit")
        sha(entry["sha256"])
        total += entry["size"]
    require(total <= MAX_TOTAL, "offline-input-total-limit")
    if captured:
        require({entry['path'] for entry in value['files']} == {METADATA, ARCHIVE}
                and all(entry['executable'] is False for entry in value['files']), 'captured-input-transfer-inventory')
        require(total <= MAX_CLOSURE_BYTES + MAX_LOCK + MAX_REFERENCES * 1024 + 10240,
                'captured-input-transfer-byte-limit')
    require(digest(encode({key: item for key, item in value.items() if key != "identity"})) == sha(value["identity"]),
            "offline-input-identity")
    return value


def directory(root: Path, identity: str, domain: str | None = None) -> Path:
    if domain is not None:
        from .captured_inputs import DOMAIN
        require(domain == DOMAIN, 'offline-input-domain')
    return root / ('captures' if domain is not None else 'assets') / sha(identity)[7:]


def progress(destination: Path, value: dict) -> dict:
    complete = (destination / "complete.json").exists()
    received = {}
    if not complete:
        for entry in value["files"]:
            name = entry["path"]
            if os.path.lexists(destination / name):
                checksum, size = paths.digest_file(destination, name, entry["size"])
                received[name] = {"size": size, "sha256": checksum}
    return {"identity": value["identity"], "complete": complete,
            "maxChunkBytes": MAX_CHUNK, "received": received}


def resume_plan(observation: dict, record: dict) -> tuple[int, dict]:
    members(observation, {"identity", "complete"}, {"maxChunkBytes", "received"})
    require(observation["identity"] == record["identity"] and type(observation["complete"]) is bool,
            "offline-input-response-identity")
    # Older helpers send neither field and accept 1 MiB exact replays.
    chunk = observation.get("maxChunkBytes", CHUNK)
    require(type(chunk) is int and CHUNK <= chunk <= MAX_CHUNK, "offline-input-chunk-limit")
    received = observation.get("received", {})
    entries = {item["path"]: item for item in record["files"]}
    require(isinstance(received, dict) and received.keys() <= entries.keys()
            and not (received and observation["complete"]), "offline-input-resume-inventory")
    for name, prefix in received.items():
        members(prefix, {"size", "sha256"})
        require(type(prefix["size"]) is int and 0 <= prefix["size"] <= entries[name]["size"],
                "offline-input-resume-size")
        sha(prefix["sha256"])
    return chunk, received


def verify_prefix(descriptor: int, prefix: dict, check) -> int:
    checksum = hashlib.sha256()
    remaining = prefix["size"]
    while remaining:
        check()
        data = os.read(descriptor, min(CHUNK, remaining))
        require(data, "offline-input-changed-during-transfer")
        checksum.update(data)
        remaining -= len(data)
    require("sha256:" + checksum.hexdigest() == prefix["sha256"], "offline-input-conflicting-replay")
    return prefix["size"]


def receive(root: Path, operation: str, arguments: dict) -> dict:
    if operation == "asset-begin":
        value = manifest(arguments)
        cache = root / ('captures' if arguments.get('domain') is not None else 'assets')
        if not cache.exists():
            paths.new_directory(cache)
        destination = directory(root, value["identity"], value.get('domain'))
        if not destination.exists():
            require(sum(1 for _ in cache.iterdir()) < (MAX_REVISIONS if 'domain' in value else MAX_SETS),
                    "offline-input-cache-full-purge-workspace-explicitly")
            paths.new_directory(destination)
            state.atomic(destination, "transfer.json", value)
        else:
            require(state.load(destination, "transfer.json") == value, "partial-or-different-offline-input")
        return progress(destination, value)
    members(arguments, {"identity"}, {"path", "offset", "bytes", 'domain'})
    destination = directory(root, arguments["identity"], arguments.get('domain'))
    value = manifest(state.load(destination, "transfer.json"))
    require(value.get('domain') == arguments.get('domain'), 'offline-input-domain')
    if operation == "asset-finish":
        members(arguments, {"identity"}, {'domain'})
        for entry in value["files"]:
            require(paths.digest_file(destination, entry["path"], MAX_ASSET) == (entry["sha256"], entry["size"]),
                    "offline-input-content-mismatch")
            if os.name != "nt":
                with paths.opened(destination, entry["path"]) as descriptor:
                    os.fchmod(descriptor, 0o700 if entry["executable"] else 0o600)
        state.atomic(destination, "complete.json", value)
        return {"identity": value["identity"], "directory": str(destination), "complete": True}
    require(operation == "asset-chunk", "offline-input-operation")
    members(arguments, {"identity", "path", "offset", "bytes"}, {'domain'})
    entry = next((entry for entry in value["files"] if entry["path"] == arguments["path"]), None)
    require(entry is not None and type(arguments["offset"]) is int and arguments["offset"] >= 0, "offline-input-chunk-path")
    require(isinstance(arguments["bytes"], str) and len(arguments["bytes"]) <= (MAX_CHUNK + 2) // 3 * 4, "offline-input-chunk-limit")
    raw = base64.b64decode(arguments["bytes"], validate=True)
    offset = arguments["offset"]
    require(0 < len(raw) <= MAX_CHUNK and offset + len(raw) <= entry["size"], "offline-input-chunk-limit")
    parent = destination / entry["path"].split("/")[0]
    if not parent.exists():
        paths.new_directory(parent)
    path = destination / entry["path"]
    if not path.exists():
        require(offset == 0 and not (destination / "complete.json").exists(), "offline-input-gap-or-committed")
        paths.write_new(path, b"")
    # The workspace controller lock serializes chunks. Repeating exactly the same
    # transferred bytes is idempotent; a build/publication/invocation never is.
    with paths.opened(parent, path.name) as descriptor:
        size = os.fstat(descriptor).st_size
        require(size <= entry["size"] and offset <= size, "offline-input-chunk-gap")
        if offset < size or (destination / "complete.json").exists():
            os.lseek(descriptor, offset, os.SEEK_SET)
            require(offset + len(raw) <= size and os.read(descriptor, len(raw)) == raw, "offline-input-conflicting-replay")
            return {"identity": value["identity"], "path": entry["path"], "offset": offset + len(raw)}
    with paths.directory(parent) as anchored:
        descriptor = os.open(path.name, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, dir_fd=anchored)
        with os.fdopen(descriptor, "ab") as stream:
            paths.regular(os.fstat(stream.fileno()))
            require(os.fstat(stream.fileno()).st_size == offset, "offline-input-changed-before-append")
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    return {"identity": value["identity"], "path": entry["path"], "offset": offset + len(raw)}


def transfer(connection, sources: dict[str, Path], *, domain: str | None = None) -> dict:
    require(0 < len(sources) <= MAX_FILES, "offline-input-file-limit")
    deadline = time.monotonic() + 900
    def check():
        require(time.monotonic() < deadline, "offline-input-transfer-deadline")
    def call(operation, arguments, timeout=30):
        check()
        if domain is not None:
            arguments = {**arguments, 'domain': domain}
            operation = operation.replace('asset-', 'capture-', 1)
        return connection.call(operation, arguments, timeout=min(timeout, deadline - time.monotonic()))
    entries = []
    for name, path in sorted(sources.items()):
        checksum, size = paths.digest_file(path.parent, path.name, MAX_ASSET, check=check)
        entries.append({"path": name, "sha256": checksum, "size": size, "executable": name == "trust/gh"})
    record = {"schemaVersion": "latent.dev.inputs.v1", "files": entries}
    if domain is not None:
        record['domain'] = domain
    record["identity"] = digest(encode(record))
    manifest(record)
    observation = call("asset-begin", record, timeout=90)
    chunk, received = resume_plan(observation, record)
    if not observation["complete"]:
        for entry in entries:
            path = sources[entry["path"]]
            prefix = received.get(entry["path"])
            with paths.opened(path.parent, path.name) as descriptor:
                require(os.fstat(descriptor).st_size == entry["size"], "offline-input-changed-during-transfer")
                offset = verify_prefix(descriptor, prefix, check) if prefix is not None else 0
                while raw := os.read(descriptor, chunk):
                    require(offset + len(raw) <= entry["size"], "offline-input-changed-during-transfer")
                    response = call("asset-chunk", {"identity": record["identity"], "path": entry["path"],
                        "offset": offset, "bytes": base64.b64encode(raw).decode()})
                    offset += len(raw)
                    require(response == {"identity": record["identity"], "path": entry["path"], "offset": offset},
                            "offline-input-response-identity")
                require(offset == entry["size"], "offline-input-changed-during-transfer")
    completed = call("asset-finish", {"identity": record["identity"]}, timeout=90)
    require(completed["identity"] == record["identity"] and completed["complete"] is True, "offline-input-transfer-unconfirmed")
    guest = completed["directory"]
    require(isinstance(guest, str) and guest.startswith("/") and ".." not in guest.split("/"), "offline-input-backend-path")
    return completed


INSTALL_OPTIONS = frozenset({"upgrade", "resume", "approveCompilerSha256"})


def install_options(value: dict) -> dict:
    from tools.native_runtime.verify import SHA256

    for key in ("upgrade", "resume"):
        require(type(value.get(key, False)) is bool, f"explicit-installer-{key}-required")
    if "approveCompilerSha256" in value:
        compiler = value["approveCompilerSha256"]
        require(value.get("upgrade") is True and isinstance(compiler, str) and SHA256.fullmatch(compiler),
                "compiler-approval-must-match-exact-upgrade-release")
    return {key: value[key] for key in INSTALL_OPTIONS if key in value}


def install_inputs(connection, value: dict) -> dict:
    from tools.native_runtime.verify import TARGET, version
    members(value, {"schemaVersion", "releaseDirectory", "version", "publisherPolicy", "trustedRoot", "verifier",
                   "verifierSha256", "profile", "allowCandidate", "consent", "port"}, {"trustPolicy"} | INSTALL_OPTIONS)
    require(value["schemaVersion"] == "latent.dev.install-inputs.v1" and value["consent"] is True,
            "explicit-offline-install-inputs-required")
    options = install_options(value)
    selected_version = version(value["version"])
    release = paths.absolute(Path(value["releaseDirectory"]))
    sources = {"release/" + name: release / name for name in (
        "release.json", "lsf-install.pyz", "SHA256SUMS", "SHA256SUMS.sigstore.json", f"lsf-{selected_version}-{TARGET}.tar.gz")}
    for key, name in (("publisherPolicy", "publisher-policy.json"), ("trustedRoot", "trusted_root.jsonl"), ("verifier", "gh")):
        sources["trust/" + name] = paths.absolute(Path(value[key]))
    if value.get("trustPolicy"):
        sources["trust/capsule-policy.json"] = paths.absolute(Path(value["trustPolicy"]))
    require(paths.digest_file(sources["trust/gh"].parent, sources["trust/gh"].name, MAX_ASSET)[0] == sha(value["verifierSha256"]),
            "independent-linux-verifier-digest-mismatch")
    guest = transfer(connection, sources)["directory"]
    result = {key: value[key] for key in ("version", "profile", "allowCandidate", "consent", "port")}
    result.update(releaseDirectory=guest + "/release", publisherPolicy=guest + "/trust/publisher-policy.json",
                  trustedRoot=guest + "/trust/trusted_root.jsonl", verifier=guest + "/trust/gh")
    if "trustPolicy" in value:
        result["trustPolicy"] = guest + "/trust/capsule-policy.json"
    result.update(options)
    return result
