"""Own only the disposable loopback JetStream directory created for this test workspace."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import sys

from tools import dev_packaged_transaction_peer as peer
from . import aggregate_prepare as prepare, assets, paths, state
from .common import digest, encode, require

DIRECTORY = "aggregate-peer-private"
OWNER = "aggregate-peer-owner.json"
LIMIT = 256
FIXED = {
    "nats-server": 32 * 1024**2, "ca.pem": 32768, "credential": 64, "operator-secret": 64,
    "nats.conf": 16384, "tls/server.pem": 16384, "tls/key.pem": 16384, "tls/ca.der": 16384,
}
DOCUMENTS = {"scope.json", "hosts.json", "review.json", "namespace.json", "grant.json", "discarded.json", "read.json"}


def _identity(directory: Path):
    paths.private_root(directory)
    meta = directory.stat()
    return {"device": meta.st_dev, "inode": meta.st_ino}


def _fixed(directory: Path):
    return {name: paths.digest_file(directory, name, maximum)[0] for name, maximum in FIXED.items()}


def install(root, selection, identity):
    require(sys.platform == "linux", "aggregate-peer-linux-helper-required")
    # The transfer is content addressed. A caller never supplies a remote path or binary.
    source = assets.directory(root, identity)
    require(identity == prepare.archive_manifest()["identity"]
            and state.load(source, "complete.json") == prepare.archive_manifest(),
            "complete-aggregate-peer-transfer-required")
    raw = paths.read(source, prepare.PEER, prepare.ARCHIVE_SIZE)
    require(len(raw) == prepare.ARCHIVE_SIZE and digest(raw) == peer.ARCHIVE == prepare.ARCHIVE,
            "reviewed-aggregate-peer-archive-required")
    directory = root / DIRECTORY
    require(not os.path.lexists(directory) and not os.path.lexists(root / OWNER),
            "aggregate-fixture-already-selected")
    paths.new_directory(directory)
    owner = {"purpose": "disposable-aggregate", "workspace": root.name, **_identity(directory),
             "selection": selection, "phase": "configuring"}
    state.atomic(root, OWNER, owner)
    peer.install(directory, raw)
    return directory, owner


def configured(root, owner, profile, node):
    directory = root / DIRECTORY
    value = {**owner, "phase": "configured", "files": _fixed(directory), "profile": profile,
             "events": digest(encode(node["providers"]["events"]))}
    state.atomic(root, OWNER, value)


def _owner(root):
    directory = root / DIRECTORY
    owner = state.load(root, OWNER)
    require(root.name.startswith("test-") and owner.get("purpose") == "disposable-aggregate"
            and owner.get("workspace") == root.name
            and all(owner.get(name) == value for name, value in _identity(directory).items()),
            "aggregate-peer-owner-required")
    return owner


def checked(root, selection, node):
    owner = _owner(root)
    directory = root / DIRECTORY
    require(owner.get("phase") == "configured" and owner["selection"] == selection
            and owner["files"] == _fixed(directory)
            and owner["events"] == digest(encode(node["providers"]["events"])),
            "aggregate-peer-or-installation-changed")
    # Refuse foreign nested storage before letting the server open it.
    _inventory(directory)
    return directory, owner["profile"]


def _stream_entry(parts, is_dir):
    base = ["store", "jetstream", "$G", "streams", "DURABLE"]
    if len(parts) <= len(base):
        return is_dir and parts == base[:len(parts)]
    if parts[:len(base)] != base:
        return False
    tail = parts[len(base):]
    if is_dir:
        return tail in (["msgs"], ["obs"])
    return tail in (["meta.inf"], ["meta.sum"], ["msgs", "index.db"]) or (
        len(tail) == 2 and tail[0] == "msgs" and re.fullmatch(r"[1-9][0-9]{0,8}\.(blk|idx|fss)", tail[1]))


def _inventory(directory):
    device = directory.stat().st_dev
    result = {}
    total = 0

    def visit(path):
        nonlocal total
        with os.scandir(path) as entries:
            for entry in entries:
                name = (path / entry.name).relative_to(directory).as_posix()
                parts = name.split("/")
                require(len(result) < LIMIT and len(parts) <= 16, "aggregate-peer-file-limit")
                info = entry.stat(follow_symlinks=False)
                require(info.st_dev == device and info.st_uid == os.geteuid(),
                        "aggregate-peer-storage-owner-required")
                is_dir = stat.S_ISDIR(info.st_mode)
                temporary = len(parts) == 1 and re.fullmatch("pending-[a-f0-9]{32}", name)
                if parts[0] != "store":
                    require((name == "tls" if is_dir else name in FIXED or name in DOCUMENTS or temporary),
                            "foreign-aggregate-peer-file")
                else:
                    require(_stream_entry(parts, is_dir), "foreign-aggregate-peer-storage")
                # Removing children changes their parent directory's timestamps.
                result[name] = [info.st_ino] if is_dir else [
                    info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
                if is_dir:
                    visit(path / entry.name)
                else:
                    paths.regular(info)
                    if name in FIXED:
                        require(info.st_size <= FIXED[name] and not info.st_mode & 0o077,
                                "private-aggregate-peer-file-required")
                    total += info.st_size
                    require(total <= 64 * 1024**2, "aggregate-peer-storage-limit")
    visit(directory)
    return result


def purge_plan(root, previous=None):
    """Check a complete owner first. A retry may see a subset of its original entries."""
    directory = root / DIRECTORY
    exists = os.path.lexists(directory)
    if not exists and not os.path.lexists(root / OWNER):
        return None
    require(sys.platform == "linux", "aggregate-peer-linux-helper-required")
    if not exists:
        # The directory removal was durable before the owner was unlinked.
        owner = digest(encode(state.load(root, OWNER)))
        require(previous is not None and previous["owner"] == owner, "aggregate-peer-owner-required")
        return {"owner": owner, "entries": None}
    owner = _owner(root)
    require(owner.get("phase") in {"configuring", "configured"}, "unknown-aggregate-peer-state")
    result = {"owner": digest(encode(owner)), "entries": _inventory(directory)}
    if previous is not None:
        # The owner digest also binds the selected directory device and inode.
        require(previous["owner"] == result["owner"] and isinstance(previous["entries"], dict)
                and all(previous["entries"].get(key) == value for key, value in result["entries"].items()),
                "aggregate-peer-changed-before-purge")
    if owner["phase"] == "configured":
        for name, maximum in FIXED.items():
            if previous is None or name in result["entries"]:
                require(paths.digest_file(directory, name, maximum)[0] == owner["files"][name],
                        "aggregate-peer-changed-before-purge")
    return result


def purge(root, plan):
    from tools.native_runtime.files import remove_tree
    require(purge_plan(root, plan) == plan, "aggregate-peer-changed-before-purge")
    if plan is None:
        return []
    if plan["entries"] is not None:
        remove_tree(root / DIRECTORY, maximum=LIMIT)
    require(purge_plan(root, plan) == {"owner": plan["owner"], "entries": None},
            "aggregate-peer-changed-before-purge")
    with paths.directory(root) as descriptor:
        os.unlink(OWNER, dir_fd=descriptor)
        os.fsync(descriptor)
    return [DIRECTORY]
