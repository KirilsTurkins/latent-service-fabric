"""Expand a captured managed compiler into one private, bounded build attempt."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat
import zipfile

from tools.dev_workflow import paths
from tools.dev_workflow.common import decode, digest, encode, members, require, sha

MAX_FILES = 32768
MAX_BYTES = 3 * 1024**3
MAX_FILE = 512 * 1024**2
MAX_DOCUMENT = 16 * 1024**2


def manifest(value: dict) -> dict:
    members(value, {"schemaVersion", "files", "identity"})
    require(value["schemaVersion"] == "latent.dev.managed-tools.v1", "managed-tool-schema")
    require(isinstance(value["files"], list) and 0 < len(value["files"]) <= MAX_FILES, "managed-tool-file-limit")
    names, total = set(), 0
    for entry in value["files"]:
        members(entry, {"path", "size", "sha256", "executable"})
        name = paths.relative(entry["path"])
        require(paths.alias(name) not in names, "managed-tool-alias")
        names.add(paths.alias(name))
        sha(entry["sha256"])
        require(type(entry["size"]) is int and 0 <= entry["size"] <= MAX_FILE
                and type(entry["executable"]) is bool, "managed-tool-size-or-mode")
        total += entry["size"]
    require(total <= MAX_BYTES, "managed-tool-expanded-limit")
    require(not any(paths.alias("/".join(entry["path"].split("/")[:n])) in names
        for entry in value["files"] for n in range(1, len(entry["path"].split("/")))), "managed-tool-parent-collision")
    require(value["identity"] == digest(encode({k: v for k, v in value.items() if k != "identity"})), "managed-tool-identity")
    return value


def unpack(sdk: Path, destination: Path, check, *, include=None) -> Path:
    require(not destination.exists(), "managed-tool-staging-must-be-fresh")
    value = manifest(decode(paths.read(sdk, "managed-inputs.json", MAX_DOCUMENT), MAX_DOCUMENT,
                            maximum_items=MAX_FILES * 5 + 8))
    destination.mkdir(mode=0o700)
    with paths.opened(sdk, "managed.zip") as descriptor, os.fdopen(os.dup(descriptor), "rb") as source:
        with zipfile.ZipFile(source) as archive:
            entries = archive.infolist()
            require(len(entries) == len(value["files"]), "managed-tool-archive-count")
            for actual, expected in zip(entries, value["files"], strict=True):
                check()
                mode = actual.external_attr >> 16
                require(actual.filename == expected["path"] and actual.file_size == expected["size"]
                    and stat.S_ISREG(mode) and not actual.flag_bits & 1, "managed-tool-archive-entry")
                # Language services only need selected verified SDK files (e.g. javac, no Gradle or WASI).
                if include is not None and not include(expected["path"]):
                    continue
                target = destination / expected["path"]
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                checksum, copied = hashlib.sha256(), 0
                with archive.open(actual) as incoming, target.open("xb") as output:
                    while raw := incoming.read(1024 * 1024):
                        check()
                        copied += len(raw)
                        require(copied <= expected["size"], "managed-tool-expanded-limit")
                        checksum.update(raw)
                        output.write(raw)
                require(copied == expected["size"] and "sha256:" + checksum.hexdigest() == expected["sha256"],
                        "managed-tool-file-digest")
                target.chmod(0o700 if expected["executable"] else 0o600)
    return destination


def diagnostics(output: Path, language: str) -> None:
    """Forward only bounded source locations mapped by the maintained recipe."""
    import sys
    if language == "typescript":
        try:
            _typescript_diagnostics(output)
        except (ValueError, OSError, TypeError, KeyError, RecursionError):
            # Missing/malformed diagnostic metadata cannot replace the original
            # compiler failure or turn it into a successful adapter result.
            return
        return
    if language == "go":
        if not (output / "diagnostic-files.json").exists():
            return
        mapping = decode(paths.read(output, "diagnostic-files.json", 256 * 1024))
        retained = 0
        for path in sorted((output / "logs").glob("*-component-build.*.txt")):
            for line in paths.read(path.parent, path.name, 4 * 1024 * 1024).splitlines():
                if len(line) > 16384:
                    continue
                for origin, requested in mapping.items():
                    prefix = (origin + ":").encode()
                    if line.startswith(prefix):
                        raw = (requested + ":").encode() + line[len(prefix):] + b"\n"
                        retained += len(raw)
                        if retained > 128 * 1024:
                            return
                        sys.stderr.buffer.write(raw)
                        break
        return
    if not (output / "diagnostic-source.json").exists():
        return
    mapping = decode(paths.read(output, "diagnostic-source.json", 16384))
    prefix = (mapping["capturedSource"] + "/").encode()
    replacement = (mapping["requestedSource"] + "/").encode()
    logs = sorted((output / "compiler-logs").glob("*-java-to-c.log")) if language == "java" else sorted(
        (output / "logs").glob("*-typecheck.*.txt" if language == "typescript" else "*-native-aot.*.txt"))
    retained = 0
    for path in logs:
        for line in paths.read(path.parent, path.name, 4 * 1024 * 1024).splitlines():
            if language == "typescript" and line.startswith(b"src/"):
                line = prefix + line[4:]
            if len(line) > 16384 or prefix not in line:
                continue
            raw = line.replace(prefix, replacement).strip() + b"\n"
            retained += len(raw)
            if retained > 128 * 1024:
                return
            sys.stderr.buffer.write(raw)


def _typescript_diagnostics(output: Path) -> None:
    """Only original captured source locations, never stack traces or snippets."""
    import sys
    from tools.dev_workflow import diagnostics as reader

    if not (output / "diagnostic-source.json").exists():
        return
    mapping = decode(paths.read(output, "diagnostic-source.json", 16384))
    members(mapping, {"capturedSource", "requestedSource"})
    require(all(type(mapping[key]) is str and Path(mapping[key]).is_absolute()
                for key in mapping), "typescript-diagnostic-source")
    captured, requested = Path(mapping["capturedSource"]), Path(mapping["requestedSource"])
    inventory = decode(paths.read(output, "source-inputs.json", MAX_DOCUMENT), MAX_DOCUMENT,
                       maximum_items=MAX_FILES * 4)
    require(type(inventory) is dict and 0 < len(inventory) <= MAX_FILES, "typescript-diagnostic-inputs")
    inputs = {paths.relative(name[4:]) for name in inventory if name.startswith("src/")}
    require(bool(inputs), "typescript-diagnostic-inputs")
    logs = sorted({path for pattern in ("*-bundle.*.txt", "*-typecheck.*.txt")
                   for path in (output / "logs").glob(pattern)})
    require(len(logs) <= 4, "typescript-diagnostic-log-count")
    values, seen = [], set()
    for path in logs:
        rows = []
        for line in paths.read(path.parent, path.name, 4 * 1024 * 1024).decode("utf-8", errors="replace").splitlines()[:4096]:
            if len(line) > 16384:
                continue
            line = reader.ANSI.sub("", line).strip()
            match = reader.PARENS.fullmatch(line) or reader.COLON.fullmatch(line)
            if match and match.group(6):
                rows.append(line)
        for value in reader.collect(b"", "\n".join(rows).encode("utf-8"), captured, captured.parent, inputs):
            value["message"] = reader.clean(value["message"].replace(str(captured), str(requested)))
            key = tuple(value.values())
            if key not in seen and len(values) < reader.MAX_DIAGNOSTICS:
                values.append(value)
                seen.add(key)
    retained = 0
    for line in reader.editor_lines(reader.for_host(values, requested), compiler=True):
        raw = (line + "\n").encode("utf-8")
        retained += len(raw)
        if retained > 128 * 1024:
            return
        sys.stderr.buffer.write(raw)
