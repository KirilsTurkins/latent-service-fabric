"""Private durable state and cross-process exclusion; no PID-file adoption."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import secrets
import time

from . import paths
from .common import MAX_DOCUMENT, MAX_WORKSPACES, decode, encode, identifier, members, require, sha


def atomic(root: Path, name: str, value: dict) -> None:
    paths.relative(name)
    require("/" not in name, "state-file-must-be-direct-child")
    paths.private_root(root)
    raw = encode(value)
    require(len(raw) <= MAX_DOCUMENT, "state-byte-limit")
    temporary = root / ("pending-" + secrets.token_hex(16))
    paths.write_new(temporary, raw)
    try:
        with paths.directory(root):
            if (root / name).exists():
                paths.read(root, name, MAX_DOCUMENT)
            # Windows scanners may briefly hold a non-delete-sharing handle.
            # Retry only this atomic local rename, before any external mutation.
            deadline = time.monotonic() + 1
            while True:
                try:
                    os.replace(temporary, root / name)
                    break
                except OSError as error:
                    if os.name != "nt" or error.winerror not in {5, 32, 33} or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
            if os.name != "nt":
                with paths.directory(root) as descriptor:
                    os.fsync(descriptor)
    finally:
        if temporary.exists():
            temporary.unlink()


@contextmanager
def lock(root: Path, name: str = "controller.lock", *, timeout: float = 0, create: bool = True):
    paths.private_root(root)
    paths.relative(name)
    require("/" not in name, "lock-must-be-direct-child")
    path = root / name
    if create:
        try:
            paths.write_new(path, b"0")
        except FileExistsError:
            pass
    with paths.directory(root) as anchor:
        if os.name == 'nt':
            from .windows import open_file
            descriptor = open_file(path, lock=True)
        else:
            descriptor = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=anchor)
    try:
        info = os.fstat(descriptor)
        paths.regular(info)
        # The native lifecycle creates an empty flock file. Windows byte
        # locks and controller files may have a single marker byte.
        require(info.st_size <= 1, 'invalid-coordination-file')
        require(0 <= timeout <= 1, "controller-lock-wait-limit")
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN} or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        yield
    finally:
        os.close(descriptor)


def load(root: Path, name: str) -> dict:
    paths.private_root(root)
    return decode(paths.read(root, name, MAX_DOCUMENT))


CACHE_PURGE = "cache-purge.json"


def purge_pending(root: Path) -> bool:
    return os.path.lexists(root / CACHE_PURGE)


def helper_purged(root: Path) -> bool:
    """Only final cleanup writes this exact helper lifecycle, including on older installations."""
    path = root / "lifecycle.json"
    if purge_pending(root) or not path.exists():
        return False
    paths.private_root(root)
    expected = encode({"state": "purged", "dataRetained": False, "reaped": True})
    if path.lstat().st_size != len(expected):
        return False
    return paths.read(root, path.name, len(expected)) == expected


WORKSPACE_LIMIT = "workspace-count-limit"
WSL_LIMIT = "wsl-workspace-count-limit"
CAPACITY_HELP = ("In an unused disposable project, run lsf status, lsf stop and lsf clean. "
                 "Then retry here. Stopping alone keeps the workspace.")
CANDIDATE_PENDING = "candidate-setup-pending-inspect-status-and-resume"
CANDIDATE_SETUP = "candidate-setup.json"
CANDIDATE_CONFLICT = "new-backend-workspace-required-inspect-existing-status"


def setup_stage(workspace: Path) -> str | None:
    if not os.path.lexists(workspace / CANDIDATE_SETUP) or os.path.lexists(workspace / "purged.json"):
        return None
    record = members(load(workspace, CANDIDATE_SETUP), {"claim", "stage"})
    sha(record["claim"])
    require(record["stage"] in ("pending", "complete", "conflict"), "candidate-setup-record-invalid")
    return record["stage"]


def setup_pending(workspace: Path) -> bool:
    return setup_stage(workspace) == "pending"


def unallocated(workspace: Path) -> bool:
    """Only a definite rejection with no backend or other contents releases a slot."""
    if setup_stage(workspace) != "conflict":
        return False
    allowed = {"owner.json", "controller.lock", CANDIDATE_SETUP}
    if workspace.parent.name == "revisions" and (workspace / "revision.json").exists():
        revision = load(workspace, "revision.json")
        if (revision.get("workspace") != workspace.name
                or revision.get("claim") != load(workspace, CANDIDATE_SETUP)["claim"]):
            return False
        allowed.add("revision.json")
    return all(item.name in allowed and not item.is_symlink() and item.is_file() for item in workspace.iterdir())


def _occupies_slot(root: Path) -> bool:
    # Frontend receipts and Linux helper lifecycles live in separate registries.
    # An unreadable or partial record is never proof of completed retirement.
    if not root.is_dir() or not (root / "owner.json").exists():
        return False
    try:
        if (root / "purged.json").exists():
            receipt = load(root, "purged.json")
            return not (isinstance(receipt, dict) and receipt.get("workspace") == root.name
                        and receipt.get("state") == "purged")
        return not helper_purged(root) and not unallocated(root)
    except (OSError, ValueError):
        return True


def occupied(root: Path) -> int:
    count = 0
    for item in root.iterdir():
        require(not item.is_symlink() and not item.is_junction(), "unexpected-workspace-registry-link")
        if _occupies_slot(item):
            count += 1
    return count


def require_capacity(root: Path) -> None:
    require(occupied(root) < MAX_WORKSPACES, WORKSPACE_LIMIT)


def _create_workspace(root: Path, name: str, **selection) -> None:
    require_capacity(root)
    path = root / name
    paths.new_directory(path)
    atomic(path, "owner.json", {"schemaVersion": "latent.dev.owner.v1", "id": name,
                               "nonce": secrets.token_hex(16), **selection})


def new_workspace(root: Path, name: str) -> Path:
    """Allocate a fresh frontend name even if another command won during verification."""
    identifier(name)
    paths.private_root(root)
    with lock(root, "registry.lock"):
        require(not os.path.lexists(root / name), "new-workspace-required-inspect-existing-status")
        _create_workspace(root, name)
    return root / name


def reserve(root: Path, name: str, claim: str, *, resume: bool, confirmed: bool) -> Path:
    """Check and allocate under the same registry lock as ordinary workspace creation."""
    identifier(name)
    paths.private_root(root)
    with lock(root, "registry.lock", timeout=1):
        if os.path.lexists(root / name):
            require(resume, CANDIDATE_CONFLICT)
            existing = workspace(root, name)
            require(load(existing, "owner.json").get("candidateClaim") == claim, CANDIDATE_CONFLICT)
            return existing
        require(not confirmed, "confirmed-candidate-workspace-missing")
        _create_workspace(root, name, candidateClaim=claim)
        return root / name


def workspace(root: Path, name: str, *, create: bool = False) -> Path:
    identifier(name)
    paths.private_root(root)
    path = root / name
    if create and not path.exists():
        new_workspace(root, name)
    paths.private_root(path)
    if create:
        require(setup_stage(path) != "conflict", CANDIDATE_CONFLICT)
    owner = load(path, "owner.json")
    require(owner.get("schemaVersion") == "latent.dev.owner.v1" and owner.get("id") == name, "workspace-owner-mismatch")
    return path
