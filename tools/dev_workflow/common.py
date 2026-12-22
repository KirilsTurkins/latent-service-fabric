"""Closed documents, static diagnostics and finite controller budgets."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time

def timing(stage, started, *, payload=0, reused=0):
    """Opt-in stage counters. Never include a path, command line, credential or application value."""
    if os.environ.get('LSF_TIMINGS') == '1':
        print('lsf.timing', stage, round((time.monotonic() - started) * 1000), payload, reused,
              file=sys.stderr, flush=True)


def work_units(name, count, size):
    """Report only a fixed metric label, the item count and logical bytes."""
    if os.environ.get('LSF_TIMINGS') == '1':
        print('lsf.work', name, count, size, file=sys.stderr, flush=True)


MAX_DOCUMENT = 262144
MAX_FILES = 2048
MAX_FILE = 16 * 1024 * 1024
MAX_SNAPSHOT = 64 * 1024 * 1024
MAX_LOG = 256 * 1024
MAX_WORKSPACES = 8
MAX_REVISIONS = 4
MAX_DEPLOY_SECONDS = 300
MAX_START_SECONDS = 180
PROTOCOL = "latent.dev.protocol.v1"
REVISION_BINDING = b"latent.dev.helper.expected-host.v1"
HOST_ABI = "lsf-host-abi-phase3-v5"
TRANSACTION_HOST_ABI = "lsf-host-abi-phase4-v1"
GUEST_HOST_ABIS = frozenset({HOST_ABI, TRANSACTION_HOST_ABI})


def guest_host_abi(value: object) -> str:
    require(isinstance(value, str) and value in GUEST_HOST_ABIS, "incompatible-host-abi")
    return value


class DevError(ValueError):
    def __init__(self, code: str, *, uncertain: bool = False, diagnostics: list | None = None, link_diagnostic: dict | None = None):
        self.code = code
        self.uncertain = uncertain
        self.diagnostics = diagnostics or []
        self.link_diagnostic = link_diagnostic
        super().__init__(code)

    def link_fields(self) -> dict:
        return {"linkDiagnostic": self.link_diagnostic} if self.link_diagnostic is not None else {}


def require(condition: object, code: str) -> None:
    if not condition:
        raise DevError(code)


def members(value: object, required: set[str], optional: set[str] | None = None) -> dict:
    require(isinstance(value, dict), "document-object-required")
    require(required <= value.keys() <= required | (optional or set()), "unknown-or-missing-field")
    return value


def validate_link_diagnostic(value: dict) -> dict:
    members(value, {"kind", "interface", "hostAbiProfile"})
    require(isinstance(value["kind"], str) and value["kind"] in {
        "unsupported-import", "missing-declared-import", "undeclared-import",
        "missing-declared-export", "undeclared-export"}, "link-diagnostic-kind")
    require(isinstance(value["hostAbiProfile"], str) and re.fullmatch(
        r"lsf-host-abi-phase[1-9][0-9]{0,2}-v[1-9][0-9]{0,2}", value["hostAbiProfile"]), "link-diagnostic-profile")
    name = value["interface"]
    ident = r"[A-Za-z][A-Za-z0-9-]*"
    version = r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
    require(isinstance(name, str) and len(name) <= 192 and ".." not in name and
            re.fullmatch(rf"{ident}:{ident}/{ident}(?:@{version})?", name), "link-diagnostic-interface")
    return value


def _object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate-field")
        result[key] = value
    return result


def decode(raw: bytes, maximum: int = MAX_DOCUMENT, *, maximum_items: int = 32768):
    require(0 < len(raw) <= maximum, "document-byte-limit")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(DevError("nonfinite-number")))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise DevError("invalid-json") from error
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 24 and count <= maximum_items, "document-complexity-limit")
        if isinstance(item, dict):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
    return value


def encode(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode()


def digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def sha(value: str) -> str:
    require(isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value), "invalid-sha256")
    return value


def identifier(value: str) -> str:
    require(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", value), "invalid-identifier")
    return value


def integer(value: int, minimum: int, maximum: int) -> int:
    require(type(value) is int and minimum <= value <= maximum, "integer-out-of-range")
    return value
