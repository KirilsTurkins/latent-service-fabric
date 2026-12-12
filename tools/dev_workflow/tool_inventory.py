"""Verify the installed companion files for a maintained language-owned build adapter."""
from pathlib import Path
import os
import stat

from . import paths
from .common import decode, digest, require
from .tool_manifest import MAX_BYTES, MAX_DOCUMENT, MAX_FILES, validate


def check(root: Path, descriptor: dict, host: str, *, observe=None) -> str | None:
    selected = descriptor["build"].get("inventory")
    if selected is None:
        return None
    raw = paths.read(root, selected["path"], MAX_DOCUMENT)
    require(digest(raw) == selected["sha256"], "guest-tool-inventory-digest")
    value = validate(decode(raw, MAX_DOCUMENT), descriptor["language"], descriptor["template"]["ownerIssue"], host,
                     host_abi=descriptor["hostAbi"])
    require(value["sourceCommit"] == descriptor["template"]["revision"], "guest-tool-template-revision-mismatch")
    files = {entry["path"]: entry for entry in value["files"]}
    directories = {"/".join(name.split("/")[:index]) for name in files for index in range(1, len(name.split("/")))}
    pending = {name.split("/")[0] for name in files}
    visited = 0
    while pending:
        if observe is not None:
            observe()
        name = pending.pop()
        visited += 1
        require(visited <= MAX_FILES * 8, "guest-tool-directory-limit")
        path = root / name
        metadata = path.lstat()
        require(not stat.S_ISLNK(metadata.st_mode) and not getattr(metadata, "st_file_attributes", 0) & 0x400,
                "guest-tool-link-rejected")
        if stat.S_ISDIR(metadata.st_mode):
            require(name in directories, "guest-tool-unrecorded-directory")
            with paths.directory(path) as anchor, os.scandir(anchor if os.name == "posix" else path) as entries:
                for entry in entries:
                    require(len(pending) + visited < MAX_FILES * 8, "guest-tool-directory-limit")
                    pending.add(name + "/" + entry.name)
        else:
            require(name in files, "guest-tool-unrecorded-file")
    for tool in descriptor["build"]["tools"]:
        require(tool["path"] in files and files[tool["path"]]["sha256"] == tool["sha256"], "recipe-tool-outside-inventory")
    for name, entry in files.items():
        require(paths.digest_file(root, name, 1024**3, check=observe) == (entry["sha256"], entry["size"]),
                "guest-tool-companion-modified")
    return value["identity"]
