"""Descriptor-anchored paths; installation never repairs arbitrary trees."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
import errno
import hashlib
import os
from pathlib import Path
import stat
import time

from .common import InstallError, require

MAX_FILE = 536_870_912


def absolute(path: Path) -> Path:
    require(path.is_absolute() and ".." not in path.parts, "absolute-nontraversing-path-required")
    require(len(str(path).encode()) <= 4096, "path-byte-limit")
    return path


def no_acl(descriptor: int) -> None:
    for name in ("system.posix_acl_access", "system.posix_acl_default"):
        try:
            value = os.getxattr(descriptor, name)
        except OSError as error:
            require(error.errno == errno.ENODATA, "acl-inspection-failed")
        else:
            require(not value, "extended-acl-not-supported")


def directory_policy(descriptor: int, owners: set[int]) -> None:
    metadata = os.fstat(descriptor)
    require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid in owners, "unsafe-directory-owner")
    sticky_root = metadata.st_uid == 0 and metadata.st_mode & stat.S_ISVTX
    require(not metadata.st_mode & 0o022 or sticky_root, "unsafe-directory-permissions")
    no_acl(descriptor)


@contextmanager
def directory(path: Path, owners: set[int] | None = None):
    absolute(path)
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        if owners is not None:
            directory_policy(descriptor, owners)
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                            dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if owners is not None:
                directory_policy(descriptor, owners)
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def regular(path: Path, maximum: int = MAX_FILE, *, owners: set[int] | None = None,
            private: bool = False, trusted_gid: int | None = None):
    with directory(absolute(path).parent, owners) as parent:
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                             dir_fd=parent)
    try:
        before = os.fstat(descriptor)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "regular-single-link-file-required")
        require(0 <= before.st_size <= maximum, "file-byte-limit")
        if owners is not None:
            require(before.st_uid in owners and not before.st_mode & 0o022, "unsafe-file-owner-or-mode")
            no_acl(descriptor)
        if private:
            require(not before.st_mode & 0o7137, "private-file-required")
            group = os.getegid() if trusted_gid is None else trusted_gid
            require(not before.st_mode & 0o040 or before.st_gid == group, "private-file-group")
        yield descriptor
        after = os.fstat(descriptor)
        fields = ("st_dev", "st_ino", "st_uid", "st_gid", "st_mode", "st_nlink", "st_size",
                  "st_mtime_ns", "st_ctime_ns")
        require(all(getattr(before, field) == getattr(after, field) for field in fields),
                "file-changed-during-read")
    finally:
        os.close(descriptor)


def read(path: Path, maximum: int = 1_048_576, **options) -> bytes:
    with regular(path, maximum, **options) as descriptor:
        data = bytearray()
        while True:
            block = os.read(descriptor, min(65536, maximum + 1 - len(data)))
            if not block:
                return bytes(data)
            data.extend(block)
            require(len(data) <= maximum, "file-byte-limit")


def digest_fd(descriptor: int, maximum: int = MAX_FILE, *, deadline: float | None = None) -> tuple[str, int]:
    os.lseek(descriptor, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    total = 0
    while True:
        require(deadline is None or time.monotonic() < deadline, "file-read-time-bound")
        block = os.read(descriptor, 65536)
        if not block:
            break
        total += len(block)
        require(total <= maximum, "file-byte-limit")
        digest.update(block)
    os.lseek(descriptor, 0, os.SEEK_SET)
    return digest.hexdigest(), total


def digest(path: Path, maximum: int = MAX_FILE) -> str:
    with regular(path, maximum) as descriptor:
        return digest_fd(descriptor, maximum)[0]


def mkdir(path: Path, mode: int, identity: tuple[int, int], *, owners: set[int]) -> bool:
    with directory(absolute(path).parent, owners) as parent:
        try:
            os.mkdir(path.name, mode, dir_fd=parent)
        except FileExistsError:
            created = False
        else:
            created = True
        child = os.open(path.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                        dir_fd=parent)
        try:
            if created:
                if os.geteuid() == 0:
                    os.fchown(child, *identity)
                os.fchmod(child, mode)
                os.fsync(parent)
            metadata = os.fstat(child)
            require((metadata.st_uid, metadata.st_gid, stat.S_IMODE(metadata.st_mode)) ==
                    (*identity, mode), "existing-directory-identity-or-mode")
            no_acl(child)
        finally:
            os.close(child)
    return created


def create(path: Path, data: bytes, mode: int = 0o600,
           identity: tuple[int, int] | None = None) -> None:
    owners = {0, os.geteuid(), identity[0]} if identity is not None else {0, os.geteuid()}
    with directory(absolute(path).parent, owners) as parent:
        descriptor = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             mode, dir_fd=parent)
        try:
            if identity is not None and os.geteuid() == 0:
                os.fchown(descriptor, *identity)
            os.fchmod(descriptor, mode)
            with os.fdopen(os.dup(descriptor), "wb") as stream:
                stream.write(data)
                stream.flush()
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.fsync(parent)


def replace(path: Path, data: bytes, mode: int = 0o600, identity: tuple[int, int] | None = None) -> None:
    import secrets
    temporary = path.with_name(".replace-" + secrets.token_hex(16))
    create(temporary, data, mode, identity)
    with directory(path.parent, {0, os.geteuid()}) as parent:
        os.replace(temporary.name, path.name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)


def persistent_fingerprint(descriptor: int) -> str | None:
    """Bind the same open directory to its filesystem and generation.

    WSL2 and removable Linux storage can get different major/minor numbers
    on a later boot. Linux export handles include a filesystem-specific
    inode generation. Never infer continuity from an inode alone.
    """
    import ctypes
    fsid = getattr(os.fstatvfs(descriptor), 'f_fsid', 0)
    if not fsid:
        return None
    get_handle = getattr(ctypes.CDLL(None), 'name_to_handle_at', None)
    if get_handle is None:
        return None

    class Handle(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint), ('kind', ctypes.c_int), ('value', ctypes.c_ubyte * 128)]

    mount_id = ctypes.c_int()
    handle = Handle(size=128)
    get_handle.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.POINTER(Handle),
                           ctypes.POINTER(ctypes.c_int), ctypes.c_int]
    get_handle.restype = ctypes.c_int
    # AT_EMPTY_PATH asks the kernel about the descriptor already checked
    # by directory(). No path lookup, mount traversal or open_by_handle.
    if get_handle(descriptor, b'', ctypes.byref(handle), ctypes.byref(mount_id), 0x1000):
        return None
    if not 0 < handle.size <= 128:
        return None
    prefix = f'lsf-directory-v1:{fsid}:{handle.kind}:'.encode('ascii')
    return hashlib.sha256(prefix + bytes(handle.value[:handle.size])).hexdigest()


def identity(path: Path, owners: set[int] | None = None) -> dict:
    with directory(path, owners or {0, os.geteuid()}) as descriptor:
        metadata = os.fstat(descriptor)
        fingerprint = persistent_fingerprint(descriptor)
    result = {"device": metadata.st_dev, "inode": metadata.st_ino, "uid": metadata.st_uid}
    if fingerprint:
        result["filesystemHandle"] = fingerprint
    return result


def same_root(path: Path, owners: set[int], expected: dict) -> bool:
    current = identity(path, owners)
    if not isinstance(expected, dict):
        return False
    if 'filesystemHandle' not in expected:
        # Legacy receipts and non-exportable filesystems still require
        # exact device identity. A failed handle lookup cannot downgrade it.
        current.pop('filesystemHandle', None)
        return current == expected
    return ('filesystemHandle' in current and isinstance(expected.get('device'), int)
            and {**current, 'device': expected['device']} == expected)


@contextmanager
def lock(path: Path, timeout: float = 10, *, create: bool = True):
    import fcntl
    with directory(path.parent, {0, os.geteuid()}) as parent:
        flags = os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
        descriptor = os.open(path.name, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                             0o600, dir_fd=parent)
    try:
        metadata = os.fstat(descriptor)
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1
                and metadata.st_uid == os.geteuid() and stat.S_IMODE(metadata.st_mode) == 0o600,
                "unsafe-installation-lock")
        no_acl(descriptor)
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                require(time.monotonic() < deadline, "installation-busy")
                time.sleep(0.05)
        yield descriptor
    finally:
        os.close(descriptor)


def remove_tree(path: Path, *, maximum: int = 100_000, owner_files: tuple[str, ...] = (),
                before_remove: Callable[[], None] | None = None) -> None:
    """Validate the entire tree first. Cache slots may retain an owner until their contents are gone."""
    count = 0
    links = {}
    with directory(path.parent, {0, os.geteuid()}) as parent:
        root = os.open(path.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                       dir_fd=parent)
        try:
            device = os.fstat(root).st_dev

            def visit(descriptor: int, depth: int, deleting: bool) -> None:
                nonlocal count
                require(depth <= 64, "purge-depth-limit")
                names = os.listdir(descriptor)
                if deleting and depth == 1 and owner_files:
                    # In a cache root, each direct subdirectory is an independently owned slot.
                    # Retire its direct receipts last, including after an interrupted prior pass.
                    names.sort(key=lambda name: owner_files.index(name) + 1 if name in owner_files else 0)
                for name in names:
                    count += 1
                    require(count <= maximum, "purge-entry-limit")
                    metadata = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                    require(metadata.st_dev == device, "purge-mount-boundary")
                    if stat.S_ISDIR(metadata.st_mode):
                        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                        dir_fd=descriptor)
                        try:
                            opened = os.fstat(child)
                            require((opened.st_dev, opened.st_ino) == (metadata.st_dev, metadata.st_ino),
                                    "purge-directory-changed")
                            visit(child, depth + 1, deleting)
                        finally:
                            os.close(child)
                        if deleting:
                            os.rmdir(name, dir_fd=descriptor)
                    else:
                        require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink >= 1, "purge-unexpected-file-type")
                        key = metadata.st_dev, metadata.st_ino
                        identity = (metadata.st_uid, metadata.st_gid, metadata.st_mode, metadata.st_size, metadata.st_mtime_ns)
                        if deleting:
                            require(key in links and links[key]["remaining"] == metadata.st_nlink
                                    and links[key]["identity"] == identity, "purge-hardlink-set-changed")
                            if depth == 1 and name in owner_files:
                                os.fsync(descriptor)
                            os.unlink(name, dir_fd=descriptor)
                            links[key]["remaining"] -= 1
                        else:
                            record = links.setdefault(key, {"count": 0, "remaining": metadata.st_nlink, "identity": identity})
                            require(record["remaining"] == metadata.st_nlink and record["identity"] == identity,
                                    "purge-hardlink-set-changed")
                            record["count"] += 1
                if deleting:
                    os.fsync(descriptor)

            visit(root, 0, False)
            require(all(record["count"] == record["remaining"] for record in links.values()),
                    "purge-hardlink-outside-owned-root")
            if before_remove is not None:
                before_remove()
            count = 0
            visit(root, 0, True)
            require(all(record["remaining"] == 0 for record in links.values()), "purge-hardlink-set-changed")
        finally:
            os.close(root)
        os.rmdir(path.name, dir_fd=parent)
        os.fsync(parent)
