"""Validate a guest-tools manifest without traversing the installed toolchain."""
import re

from . import paths
from .common import HOST_ABI, digest, encode, guest_host_abi, members, require, sha

MAX_DOCUMENT = 2 * 1024 * 1024
MAX_FILES = 4096
MAX_BYTES = 2 * 1024**3


def validate(value: dict, language: str, owner: int, host: str, *, host_abi: str = HOST_ABI) -> dict:
    guest_host_abi(host_abi)
    members(value, {"schemaVersion", "language", "ownerIssue", "sourceCommit", "hostAbi", "host", "files", "identity"})
    require(value["schemaVersion"] == "latent.dev.guest-tools.v1" and value["language"] == language
            and value["ownerIssue"] == owner and value["host"] == host
            and value["hostAbi"] == host_abi,
            "guest-tool-inventory-owner-or-target")
    require(isinstance(value["sourceCommit"], str) and re.fullmatch(r"[a-f0-9]{40}", value["sourceCommit"]),
            "guest-tool-inventory-source")
    require(isinstance(value["files"], list) and 0 < len(value["files"]) <= MAX_FILES, "guest-tool-inventory-limit")
    names, total = set(), 0
    for entry in value["files"]:
        members(entry, {"path", "sha256", "size"})
        name = paths.relative(entry["path"])
        require(paths.alias(name) not in names, "guest-tool-inventory-alias")
        names.add(paths.alias(name))
        sha(entry["sha256"])
        require(type(entry["size"]) is int and 0 <= entry["size"] <= 1024**3, "guest-tool-file-limit")
        total += entry["size"]
    require(total <= MAX_BYTES, "guest-tool-byte-limit")
    require(value["identity"] == digest(encode({key: item for key, item in value.items() if key != "identity"})),
            "guest-tool-inventory-identity")
    return value
