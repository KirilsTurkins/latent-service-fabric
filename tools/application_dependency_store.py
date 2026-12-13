"""Bounded, content-addressed application inputs; cache presence confers no trust."""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile
import zipfile

from tools.build_snapshot import canonical, digest, is_reparse

MAX_OBJECT = 64 * 1024 * 1024
MAX_FILES = 8192
MAX_EXPANDED = 256 * 1024 * 1024
SHA = re.compile(r"sha256:[0-9a-f]{64}\Z")
DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?\Z", re.I)


class DependencyError(ValueError):
    """A static diagnostic, safe to put in public failed-stage evidence."""


def _path_name(value: str, *, archive_only: bool) -> str:
    if (not isinstance(value, str) or not 0 < len(value) <= 512 or "\\" in value
            or value.startswith("/") or len(value.split("/")) > 32):
        raise DependencyError("dependency-path-invalid")
    # A tilde is accepted only while inventorying an opt-in archive; every
    # selected output is checked again with the unchanged portable grammar.
    pattern = (r"[A-Za-z0-9_!$@+.,() \[\]~-]{1,128}" if archive_only
               else r"[A-Za-z0-9_!$@+.,() \[\]-]{1,128}")
    for part in value.split("/"):
        # '$' and '!' are literal filename characters (JVM nested classes and
        # Go module testdata, respectively). Consumers use file APIs/argument
        # vectors; names never become shell source or substituted templates.
        if (not re.fullmatch(pattern, part) or part in {".", ".."}
                or part.endswith((".", " ")) or DEVICE.fullmatch(part)):
            raise DependencyError("dependency-path-invalid")
    return value


def path_name(value: str) -> str:
    return _path_name(value, archive_only=False)


def _archive_only_path_name(value: str) -> str:
    return _path_name(value, archive_only=True)


def regular_path(path: Path) -> Path:
    path = path.absolute()
    for parent in (*reversed(path.parents), path):
        try:
            linked = is_reparse(parent)
        except FileNotFoundError:
            continue
        if linked:
            raise DependencyError("dependency-link-denied")
    return path


def read_bytes(path: Path, maximum: int = MAX_OBJECT) -> bytes:
    path = regular_path(path)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
        raise DependencyError("dependency-object-limit")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(fd)
        if (not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened)
                or before.st_size != opened.st_size or before.st_mtime_ns != opened.st_mtime_ns):
            raise DependencyError("dependency-input-mutated")
        # A tiny source object should not allocate MAX_OBJECT bytes. Keep
        # one extra byte to detect growth even if the file shrinks again.
        data = stream.read(before.st_size + 1)
        after = os.fstat(stream.fileno())
    if (len(data) > maximum or len(data) != before.st_size
            or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)):
        raise DependencyError("dependency-input-mutated")
    return data


class Store:
    def __init__(self, root: Path, *, create: bool = True):
        self.root = regular_path(root)
        if create:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _object_name(self, identity: str) -> Path:
        if not isinstance(identity, str) or not SHA.fullmatch(identity):
            raise DependencyError("dependency-digest-invalid")
        return self.root / identity[7:9] / identity[9:]

    def path(self, identity: str) -> Path:
        return regular_path(self._object_name(identity))

    def put(self, data: bytes) -> dict:
        if len(data) > MAX_OBJECT:
            raise DependencyError("dependency-object-limit")
        identity = digest(data)
        target = self.path(identity)
        if target.exists():
            # A verified immutable object needs no new fsync/temp/link cycle.
            # Do not treat its filename alone as content verification.
            if self.get(identity, len(data)) != data:
                raise DependencyError("dependency-cache-collision")
            return {"digest": identity, "size": len(data)}
        target.parent.mkdir(mode=0o700, exist_ok=True)
        # Atomic create, never replace. Concurrent writers can only agree on the
        # exact content addressed bytes. A poisoned existing object fails.
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".capture-", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            try:
                os.link(temporary, target)
            except FileExistsError:
                pass
            if self.get(identity, len(data)) != data:
                raise DependencyError("dependency-cache-collision")
        finally:
            temporary.unlink(missing_ok=True)
        return {"digest": identity, "size": len(data)}

    def get(self, digest: str, size: int) -> bytes:
        if type(size) is not int or not 0 <= size <= MAX_OBJECT:
            raise DependencyError("dependency-object-limit")
        try:
            # read_bytes checks the complete path on each open, including
            # after an earlier read of the same content-addressed object.
            data = read_bytes(self._object_name(digest))
        except FileNotFoundError:
            raise DependencyError("dependency-artifact-missing-resolve-explicitly") from None
        if len(data) != size or "sha256:" + hashlib.sha256(data).hexdigest() != digest:
            raise DependencyError("dependency-artifact-integrity")
        return data


class Entries:
    def __init__(self, name_validator=path_name):
        self.name_validator = name_validator
        self.files: dict[str, bytes] = {}
        self.spellings: dict[str, str] = {}
        self.directories: set[str] = set()
        self.headers: set[str] = set()
        self.expanded = 0
        self.count = 0

    def add(self, name: str, data: bytes | None):
        name = self.name_validator(name)
        if name in self.headers:
            raise DependencyError("dependency-path-collision")
        self.headers.add(name)
        self.count += 1
        if self.count > MAX_FILES:
            raise DependencyError("dependency-entry-limit")
        for length in range(1, len(name.split("/")) + 1):
            prefix = "/".join(name.split("/")[:length])
            if self.spellings.setdefault(prefix.casefold(), prefix) != prefix:
                raise DependencyError("dependency-path-collision")
            if length < len(name.split("/")):
                if prefix in self.files:
                    raise DependencyError("dependency-path-collision")
                self.directories.add(prefix)
        if name in self.files or data is not None and name in self.directories:
            raise DependencyError("dependency-path-collision")
        if data is None:
            self.directories.add(name)
            return
        self.expanded += len(data)
        if len(data) > MAX_OBJECT or self.expanded > MAX_EXPANDED:
            raise DependencyError("dependency-expanded-byte-limit")
        self.files[name] = data


def directory_files(root: Path, *, exclude: tuple[str, ...] = ()) -> dict[str, bytes]:
    root = regular_path(root)
    entries = Entries()
    pending = [root]
    while pending:
        parent = pending.pop()
        for path in sorted(parent.iterdir()):
            if parent == root and path.name in exclude:
                continue
            regular_path(path)
            name = path.relative_to(root).as_posix()
            if path.is_dir():
                entries.add(name, None)
                pending.append(path)
            else:
                entries.add(name, read_bytes(path))
    return dict(sorted(entries.files.items()))


def archive_files(data: bytes, kind: str, *, selected_prefixes: tuple[str, ...] | None = None) -> dict[str, bytes]:
    if len(data) > MAX_OBJECT:
        raise DependencyError("dependency-object-limit")
    if selected_prefixes is not None:
        if (not isinstance(selected_prefixes, tuple) or not 0 < len(selected_prefixes) <= 64
                or any(path_name(prefix) != prefix for prefix in selected_prefixes)):
            raise DependencyError("dependency-archive-selection-invalid")
        folded = [prefix.casefold() for prefix in selected_prefixes]
        if len(set(folded)) != len(folded) or any(
                left != right and right.startswith(left + "/") for left in folded for right in folded):
            raise DependencyError("dependency-archive-selection-invalid")
    entries = Entries(_archive_only_path_name if selected_prefixes is not None else path_name)
    try:
        if kind == "zip":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if len(archive.infolist()) > MAX_FILES:
                    raise DependencyError("dependency-entry-limit")
                seen = set()
                for entry in archive.infolist():
                    # ZipInfo normalizes backslashes on Windows. Inspect the
                    # original central-directory spelling before normalization.
                    name = entry.orig_filename.rstrip("/") if entry.is_dir() else entry.orig_filename
                    if name.casefold() in seen:
                        raise DependencyError("dependency-path-collision")
                    seen.add(name.casefold())
                    mode = entry.external_attr >> 16
                    # Some Unix ZIP writers use an all-bits-set mode for an
                    # empty DOS directory marker. It cannot describe a file or
                    # link: accept only the exact marker and retain all normal
                    # path, collision, entry-count and payload checks below.
                    if (entry.create_system == 3 and entry.external_attr == 0xffff0010
                            and entry.is_dir() and entry.file_size == 0):
                        mode = stat.S_IFDIR
                    if (entry.flag_bits & 1 or stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}
                            or entry.file_size > MAX_OBJECT):
                        raise DependencyError("dependency-archive-entry-denied")
                    if entry.is_dir():
                        if entry.file_size:
                            raise DependencyError("dependency-archive-entry-denied")
                        entries.add(name, None)
                    else:
                        # Check the declared total before decompression; read a
                        # bounded stream rather than ZipFile.read/extractall.
                        if entries.expanded + entry.file_size > MAX_EXPANDED:
                            raise DependencyError("dependency-expanded-byte-limit")
                        with archive.open(entry) as stream:
                            payload = stream.read(entry.file_size + 1)
                        if len(payload) != entry.file_size:
                            raise DependencyError("dependency-archive-length")
                        entries.add(name, payload)
        elif kind == "tar":
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
                for entry in archive:
                    if not (entry.isdir() or entry.isreg()) or entry.size > MAX_OBJECT:
                        raise DependencyError("dependency-archive-entry-denied")
                    if entry.isdir():
                        if entry.size:
                            raise DependencyError("dependency-archive-entry-denied")
                        entries.add(entry.name.rstrip("/"), None)
                    else:
                        if entries.expanded + entry.size > MAX_EXPANDED:
                            raise DependencyError("dependency-expanded-byte-limit")
                        stream = archive.extractfile(entry)
                        if stream is None:
                            raise DependencyError("dependency-archive-length")
                        with stream:
                            payload = stream.read(entry.size + 1)
                        if len(payload) != entry.size:
                            raise DependencyError("dependency-archive-length")
                        entries.add(entry.name, payload)
        else:
            raise DependencyError("dependency-archive-format")
    except (zipfile.BadZipFile, tarfile.TarError, RuntimeError, EOFError, OSError):
        raise DependencyError("dependency-archive-invalid") from None
    if selected_prefixes is not None:
        # The whole archive has already passed its normal type, collision,
        # count and expanded-size checks. Only portable selected paths escape.
        matched = {prefix: False for prefix in selected_prefixes}
        selected = {}
        for name, payload in entries.files.items():
            for prefix in selected_prefixes:
                if name == prefix or name.startswith(prefix + "/"):
                    path_name(name)
                    selected[name] = payload
                    matched[prefix] = True
                    break
        if not all(matched.values()):
            raise DependencyError("dependency-archive-selection-empty")
        return dict(sorted(selected.items()))
    return dict(sorted(entries.files.items()))


def captured_files(files: dict[str, bytes], store: Store) -> list[dict]:
    return [{"path": name, **store.put(data)} for name, data in sorted(files.items())]


def materialize(files: list[dict], destination: Path, store: Store):
    regular_path(destination)
    entries = Entries()
    for row in files:
        if set(row) != {"path", "digest", "size"}:
            raise DependencyError("dependency-file-inventory-invalid")
        entries.add(row["path"], store.get(row["digest"], row["size"]))
    # Empty selections still have an owned physical directory. Its existence and
    # exact inventory are rechecked just like a nonempty captured input tree.
    destination.mkdir(parents=True, exist_ok=True)
    for name, data in entries.files.items():
        path = regular_path(destination / name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)


def tree_identity(files: list[dict]) -> str:
    return digest(canonical(files))
