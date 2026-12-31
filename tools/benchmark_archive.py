"""Path checks and bounded tar extraction shared by benchmark archives."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
from typing import BinaryIO, NoReturn

MAX_ARCHIVE_FILES = 5_000
MAX_ARCHIVE_BYTES = 1_073_741_824


def fail(message: str) -> NoReturn:
    raise ValueError(message)


def require_regular_file(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except OSError as error:
        fail(f"{label} is missing: {path} ({error})")
    if not stat.S_ISREG(metadata.st_mode) or path.is_symlink():
        fail(f"{label} must be a regular, non-link file: {path}")
    if metadata.st_nlink != 1:
        fail(f"{label} must not be a hard link: {path}")


def require_directory(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except OSError as error:
        fail(f"{label} is missing: {path} ({error})")
    if not stat.S_ISDIR(metadata.st_mode) or path.is_symlink():
        fail(f"{label} must be a directory, not a link: {path}")


def absolute_path(path: Path) -> Path:
    """Make a lexical absolute path without following a symbolic link."""

    return Path(os.path.abspath(path))


def reject_symlinked_components(path: Path, label: str) -> None:
    """Reject a path whose existing lexical components contain a link."""

    if not path.is_absolute():
        fail(f"{label} must be absolute before checking path components: {path}")
    current = Path(path.anchor)
    for component in path.parts[1:]:
        current /= component
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            continue
        except OSError as error:
            fail(f"cannot inspect {label} path component {current}: {error}")
        if stat.S_ISLNK(metadata.st_mode):
            fail(f"{label} must not contain a symbolic-link path component: {current}")


def existing_directory_path(path: Path, label: str) -> Path:
    result = absolute_path(path)
    reject_symlinked_components(result, label)
    require_directory(result, label)
    return result


def existing_regular_file_path(path: Path, label: str) -> Path:
    result = absolute_path(path)
    reject_symlinked_components(result, label)
    require_regular_file(result, label)
    return result


def absent_output_path(path: Path) -> Path:
    result = absolute_path(path)
    reject_symlinked_components(result, "output directory")
    try:
        result.lstat()
    except FileNotFoundError:
        return result
    except OSError as error:
        fail(f"cannot inspect output directory {result}: {error}")
    fail(f"output directory must not already exist: {result}")


def regular_files(root: Path, label: str) -> list[Path]:
    """Return every file below *root* after rejecting links and special files."""

    require_directory(root, label)
    files: list[Path] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        require_directory(directory, label)
        try:
            children = sorted(directory.iterdir(), key=lambda entry: entry.name)
        except OSError as error:
            fail(f"cannot list {label} directory {directory}: {error}")
        for child in children:
            try:
                metadata = child.lstat()
            except OSError as error:
                fail(f"cannot inspect {label} entry {child}: {error}")
            if stat.S_ISDIR(metadata.st_mode):
                if child.is_symlink():
                    fail(f"{label} contains a directory link: {child}")
                pending.append(child)
            elif stat.S_ISREG(metadata.st_mode):
                require_regular_file(child, label)
                files.append(child)
            else:
                fail(f"{label} contains a non-regular entry: {child}")
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _safe_relative_path(value: str, label: str) -> str:
    _require("\\" not in value and "\x00" not in value, f"{label} has an unsafe path")
    candidate = value[2:] if value.startswith("./") else value
    _require(candidate and not candidate.startswith("/"), f"{label} has an absolute or empty path")
    _require(re.match(r"^[A-Za-z]:", candidate) is None, f"{label} has a drive-qualified path")
    parts = candidate.split("/")
    _require(all(part not in {"", ".", ".."} for part in parts), f"{label} has traversal or empty segments")
    posix = PurePosixPath(candidate)
    _require(not posix.is_absolute() and ".." not in posix.parts, f"{label} escapes the archive root")
    return "/".join(parts)


def _tar_member_relative(member: tarfile.TarInfo, label: str) -> str | None:
    if member.name in {"", ".", "./"}:
        _require(member.isdir(), f"{label} root member must be a directory")
        return None
    return _safe_relative_path(member.name, label)


def extract_tar_stream(stream: BinaryIO, destination: Path, label: str, *,
                       maximum_bytes: int | None = None,
                       maximum_files: int | None = None) -> set[str]:
    """Safely extract a tar stream and return its regular-file paths.

    Check each member before opening its destination. The codec, Docker
    and Kubernetes callers select larger explicit limits for their inputs.
    Reject links, devices, duplicate names and traversal in every profile.
    """

    if maximum_bytes is None:
        maximum_bytes = MAX_ARCHIVE_BYTES
    else:
        _require(type(maximum_bytes) is int and maximum_bytes in (1_073_741_824, 2_147_483_648),
                 f"{label} invalid explicit extraction limit")
    if maximum_files is None:
        maximum_files = MAX_ARCHIVE_FILES
    else:
        _require(type(maximum_files) is int and maximum_files in (5_000, 6_000, 8_000),
                 f"{label} invalid explicit member limit")
    _require(not destination.exists(), f"{label} destination already exists: {destination}")
    destination.mkdir(parents=True)
    root = destination.resolve()
    seen_members: set[str] = set()
    files: set[str] = set()
    extracted_bytes = 0
    member_count = 0
    try:
        with tarfile.open(fileobj=stream, mode="r|") as archive:
            for member in archive:
                member_count += 1
                _require(member_count <= maximum_files, f"{label} exceeds {maximum_files} members")
                _require(
                    not member.issym() and not member.islnk(),
                    f"{label} contains a prohibited link: {member.name!r}",
                )
                _require(
                    member.isdir() or member.isfile(),
                    f"{label} contains a prohibited non-regular member: {member.name!r}",
                )
                relative = _tar_member_relative(member, label)
                if relative is None:
                    continue
                _require(relative not in seen_members, f"{label} contains duplicate path {relative!r}")
                seen_members.add(relative)
                destination_path = root.joinpath(*relative.split("/"))
                _require(
                    destination_path.resolve().is_relative_to(root),
                    f"{label} member escapes extraction root: {relative!r}",
                )
                if member.isdir():
                    destination_path.mkdir(parents=True, exist_ok=False)
                    continue
                _require(member.size >= 0, f"{label} member has an invalid size: {relative!r}")
                extracted_bytes += member.size
                _require(
                    extracted_bytes <= maximum_bytes,
                    f"{label} exceeds the {maximum_bytes}-byte extraction limit",
                )
                destination_path.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                _require(source is not None, f"{label} cannot read member {relative!r}")
                with source, destination_path.open("xb") as output:
                    while chunk := source.read(1024 * 1024):
                        output.write(chunk)
                require_regular_file(destination_path, f"{label} extracted member {relative}")
                files.add(relative)
    except (OSError, tarfile.TarError) as error:
        raise ValueError(f"cannot extract {label}: {error}") from error
    return files
