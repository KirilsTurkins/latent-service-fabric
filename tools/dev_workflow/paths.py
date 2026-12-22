"""Exact-byte source inputs; no symlinks, reparse points or portable aliases."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path, PurePosixPath
import stat
import unicodedata

from .common import DevError, MAX_FILE, require, work_units

FORBIDDEN = {".git", ".latent", ".devcontainer", ".ssh", ".aws", ".azure", ".env", "node_modules", "target", "__pycache__"}
RESERVED = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(10)), *(f"lpt{n}" for n in range(10))}


def relative(value: str) -> str:
    require(isinstance(value, str) and 0 < len(value.encode("utf-8")) <= 1024, "source-path-limit")
    require(not any(ord(c) < 32 or c in '\\:<>"|?*' for c in value), "unsafe-source-path")
    parts = value.split("/")
    require(len(parts) <= 32 and all(part not in {"", ".", ".."} for part in parts), "source-path-traversal")
    require(all(not part.endswith((".", " ")) and len(part.encode("utf-8")) <= 240 for part in parts),
            "source-path-alias")
    require(all(part.split(".")[0].casefold() not in RESERVED for part in parts), "reserved-source-path")
    require(not PurePosixPath(value).is_absolute(), "absolute-source-path")
    return value


def alias(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def excluded(value: str, exclusions: tuple[str, ...] = ()) -> bool:
    return (any(alias(part) in FORBIDDEN or alias(part).startswith(".env.") for part in value.split("/"))
            or any(alias(value) == alias(name) or alias(value).startswith(alias(name) + "/")
                   for name in exclusions))


def regular(metadata) -> None:
    # An atomic replacement can unlink the file after open but before fstat.
    # Keep rejecting that retired reader, with the same source-change reason
    # used after a guarded read; a live hardlink remains an unsafe input.
    require(not (stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 0),
            "source-changed-during-read")
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1, "single-link-regular-file-required")
    require(not getattr(metadata, "st_file_attributes", 0) & 0x400, "reparse-point-rejected")


def absolute(path: Path) -> Path:
    require(path.is_absolute() and ".." not in path.parts, "absolute-owned-path-required")
    require(len(str(path)) <= 32700, "absolute-path-limit")
    return path


def filesystem_path(path: Path) -> Path:
    """Spell an already selected local path for Win32 filesystem operations."""
    if os.name != "nt":
        return path
    name = str(absolute(path))
    require(not name.startswith("\\\\"), "network-state-path-unsupported")
    return Path("\\\\?\\" + name)


@contextmanager
def directory(path: Path):
    """Anchor ancestors for the lifetime of a read, including Windows renames."""
    absolute(path)
    if os.name == "nt":
        from .windows import anchored_directory
        with anchored_directory(path) as anchor:
            yield anchor
    else:
        descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            for part in path.parts[1:]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            yield descriptor
        finally:
            os.close(descriptor)


@contextmanager
def opened(root: Path, name: str):
    relative(name)
    path = absolute(root) / name
    with directory(path.parent) as parent:
        if os.name == "nt":
            from .windows import open_file
            descriptor = open_file(path)
        else:
            # Open through the held parent, never re-resolve its pathname.
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                                 dir_fd=parent)
        try:
            regular(os.fstat(descriptor))
            yield descriptor
        finally:
            os.close(descriptor)


def read(root: Path, name: str, maximum: int = MAX_FILE) -> bytes:
    try:
        with opened(root, name) as descriptor:
            before = os.fstat(descriptor)
            require(before.st_size <= maximum, "file-byte-limit")
            chunks = []
            used = 0
            while True:
                chunk = os.read(descriptor, min(65536, maximum + 1 - used))
                if not chunk:
                    break
                used += len(chunk)
                require(used <= maximum, "file-byte-limit")
                chunks.append(chunk)
            after = os.fstat(descriptor)
            require((before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                    (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "source-changed-during-read")
            return b"".join(chunks)
    except OSError as error:
        raise DevError("source-file-unavailable-or-unsafe") from error


def _blocks(descriptor: int, expected: int):
    """Stream regular files through one bounded buffer, consumed before reuse."""
    block = 1024 * 1024
    if expected < block:
        # Keep the second read for EOF even for empty and short inputs.
        remaining = expected
        while raw := os.read(descriptor, max(1, remaining + 1)):
            yield raw
            remaining -= len(raw)
            if remaining < 0:
                return
    else:
        import io
        memory = memoryview(bytearray(block))
        with io.FileIO(descriptor, 'rb', closefd=False) as reader:
            while length := reader.readinto(memory):
                yield memory[:length]


def digest_file(root: Path, name: str, maximum: int = MAX_FILE, *, check=None) -> tuple[str, int]:
    import hashlib
    if check is not None:
        check()
    with opened(root, name) as descriptor:
        before = os.fstat(descriptor)
        require(before.st_size <= maximum, "file-byte-limit")
        checksum, size = hashlib.sha256(), 0
        for raw in _blocks(descriptor, before.st_size):
            if check is not None:
                check()
            size += len(raw)
            require(size <= maximum, "file-byte-limit")
            checksum.update(raw)
        after = os.fstat(descriptor)
        if check is not None:
            check()
        require((before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                (after.st_size, after.st_mtime_ns, after.st_ctime_ns) and size == before.st_size,
                "source-changed-during-read")
        return "sha256:" + checksum.hexdigest(), size


def reuse_file(root, entry, target, check):
    """Only import declared compiler bytes into the new private attempt."""
    import hashlib
    # The Windows protected opener reports a generic refusal for an absent
    # file. The no-follow open is still mandatory after this early miss.
    if os.name == 'nt' and not os.path.lexists(root / relative(entry['path'])):
        return False
    from contextlib import ExitStack
    with ExitStack() as stack:
        try:
            descriptor = stack.enter_context(opened(root, entry['path']))
        except FileNotFoundError:
            return False
        with target.open('xb') as output:
            before = os.fstat(descriptor)
            size = 0
            checksum = hashlib.sha256()
            if before.st_size == entry['size']:
                for raw in _blocks(descriptor, before.st_size):
                    check()
                    size += len(raw)
                    if size > entry['size']:
                        break
                    checksum.update(raw)
                    output.write(raw)
                if size == entry['size'] and 'sha256:' + checksum.hexdigest() == entry['sha256']:
                    return True
    target.unlink()
    return False


def previous_kit(part):
    selected = os.environ.get("LSF_VERIFIED_KIT_INPUTS")
    return absolute(Path(selected)) / part if selected else None


def verify_files(root, entries, limit, error, *, check=None):
    """Hash every file. Only independent large inputs use worker threads.

    Keep per-file no-follow traversal, before/after checks and size ceilings.
    Cancellation and source observers belong to the controller thread, which
    also handles the small files and joins every worker before returning.
    """
    def verify(entry, observe):
        require(digest_file(root, entry["path"], limit, check=observe) == (entry["sha256"], entry["size"]), error)

    threshold = 2 * 1024**2
    total = sum(item["size"] for item in entries)
    if total < 32 * 1024**2:
        for entry in entries:
            verify(entry, check)
        work_units("verified-files", len(entries), total)
        return
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_EXCEPTION
    from threading import Event
    stopped = Event()

    def active():
        require(not stopped.is_set(), "verification-cancelled")

    large = sorted((entry for entry in entries if entry["size"] >= threshold), key=lambda entry: -entry["size"])
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="lsf-verify") as pool:
        pending = [pool.submit(verify, entry, active) for entry in large]
        try:
            for entry in entries:
                if entry["size"] < threshold:
                    verify(entry, check)
            while pending:
                if check:
                    check()
                done, pending = wait(pending, timeout=0.025, return_when=FIRST_EXCEPTION)
                for future in done:
                    future.result()
        finally:
            stopped.set()
            for future in pending:
                future.cancel()
    if check:
        check()
    work_units("verified-files", len(entries), total)


def new_directory(path: Path) -> None:
    absolute(path)
    with directory(path.parent):
        # Python 3.13 maps 0700 to a private DACL on Windows, including at creation.
        filesystem_path(path).mkdir(mode=0o700)


def publish_directory(source: Path, destination: Path, conflict: str) -> None:
    """Expose one complete private directory on the same filesystem, without replacement."""
    private_root(source)
    rename_new(source, destination, conflict)


def rename_new(source: Path, destination: Path, conflict: str) -> None:
    """Rename one reviewed entry while holding both parent directories."""
    relative(source.name)
    relative(destination.name)
    with directory(source.parent) as src, directory(destination.parent) as dst:
        if os.name == "nt":
            import time
            # A scanner may still hold a descendant open without delete sharing.
            # Only retry this local rename. Windows rename never replaces a target.
            deadline = time.monotonic() + 1
            while True:
                require(not os.path.lexists(filesystem_path(destination)), conflict)
                try:
                    os.rename(filesystem_path(source), filesystem_path(destination))
                    return
                except FileExistsError as error:
                    raise DevError(conflict) from error
                except OSError as error:
                    if getattr(error, "winerror", None) not in {5, 32, 33} or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)

        # A plain POSIX rename can replace an empty directory created by
        # another caller after our preflight. Use the held Linux parent FDs.
        import ctypes
        import errno
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        no_replace = 1  # RENAME_NOREPLACE
        if rename(src, os.fsencode(source.name), dst, os.fsencode(destination.name), no_replace):
            code = ctypes.get_errno()
            require(code not in (errno.EEXIST, errno.ENOTEMPTY), conflict)
            raise OSError(code, os.strerror(code))


def write_new(path: Path, raw: bytes) -> None:
    with directory(absolute(path).parent):
        descriptor = os.open(filesystem_path(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())


def private_root(path: Path) -> None:
    with directory(absolute(path)):
        if os.name == "nt":
            from .windows import check_private
            check_private(path)
        else:
            metadata = path.stat()
            require(metadata.st_uid == os.geteuid() and not metadata.st_mode & 0o077,
                    "private-state-directory-required")


@contextmanager
def held_paths(root: Path, names: list[str]):
    with ExitStack() as stack:
        handles = {name: stack.enter_context(opened(root, name)) for name in names}
        yield handles
