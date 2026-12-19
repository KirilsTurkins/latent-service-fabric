"""Bounded compiler locations mapped only to explicitly captured source files."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from . import paths
from .common import integer, members, require

MAX_DIAGNOSTICS = 32
BUILD_START = "LSF build-start"
BUILD_END = "LSF build-end"
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
COLON = re.compile(r"^(.*?):([0-9]+)(?::([0-9]+))?:\s*(?:(error|warning|note|fatal error)(?:\s+([A-Za-z0-9_-]+))?:\s*)?(.*)$")
PARENS = re.compile(r"^(.*?)\(([0-9]+),([0-9]+)\):\s*(error|warning)\s*([A-Za-z0-9_-]*):\s*(.*)$")


def clean(value: str) -> str:
    return "".join(" " if ord(character) < 32 or 127 <= ord(character) <= 159
                   or "\u2028" <= character <= "\u202e" or "\u2066" <= character <= "\u2069"
                   or "\ud800" <= character <= "\udfff" else character
                   for character in ANSI.sub("", value))[:1024]


def cargo_locations(diagnostic):
    """Read primary locations without forwarding explanations, child records or source excerpts."""
    if not isinstance(diagnostic, dict) or not isinstance(diagnostic.get("spans"), list):
        return
    message, level = diagnostic.get("message"), diagnostic.get("level")
    if not isinstance(message, str) or level not in ("error", "warning", "note"):
        return
    code = diagnostic.get("code")
    code = code.get("code") if isinstance(code, dict) else ""
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,80}", code):
        code = ""
    summary = clean(message[:4096]).strip()
    for span in diagnostic["spans"][:32]:
        if not isinstance(span, dict) or span.get("is_primary") is not True:
            continue
        name, line, column = span.get("file_name"), span.get("line_start"), span.get("column_start")
        if (not isinstance(name, str) or not name or len(name) > 1024 or not name.isprintable()
                or len(name.encode("utf-8")) > 1024 or type(line) is not int or type(column) is not int
                or not (1 <= line <= 10000000 and 1 <= column <= 10000000)):
            continue
        label = span.get("label")
        label = clean(label[:4096]).strip() if isinstance(label, str) else ""
        text = summary
        if label and label != summary:
            # Leave space for the actual types even if the top-level summary is verbose.
            text = f"{summary[:480]} ({label[:541]})" if summary else label
        if text:
            yield name, line, column, level, code, text


def validate(values: list) -> list:
    require(isinstance(values, list) and len(values) <= MAX_DIAGNOSTICS, "compiler-diagnostic-count")
    for value in values:
        members(value, {"path", "line", "column", "severity", "code", "message"})
        paths.relative(value["path"])
        for name in ("line", "column"):
            integer(value[name], 1, 10000000)
        require(value["severity"] in {"error", "warning", "note"}, "compiler-diagnostic-severity")
        require(isinstance(value["code"], str) and re.fullmatch(r"[A-Za-z0-9_-]{0,80}", value["code"]), "compiler-diagnostic-code")
        require(isinstance(value["message"], str) and value["message"] == clean(value["message"]), "compiler-diagnostic-message")
    return values


def collect(stdout: bytes, stderr: bytes, source: Path, working: Path, inputs: set[str]) -> list:
    result, seen = [], set()
    aliases = {paths.alias(name): name for name in inputs}

    def add(name, line, column, severity, code, message):
        if len(result) >= MAX_DIAGNOSTICS or not isinstance(name, str) or not isinstance(message, str):
            return
        candidate = Path(name)
        if not candidate.is_absolute():
            candidate = working / candidate
        candidate = Path(os.path.normpath(candidate))
        if not candidate.is_relative_to(source):
            return
        relative = aliases.get(paths.alias(candidate.relative_to(source).as_posix()))
        if relative is None or type(line) is not int or type(column) is not int or not (1 <= line <= 10000000 and 1 <= column <= 10000000):
            return
        diagnostic = {"path": relative, "line": line, "column": column, "severity": "error" if severity == "fatal error" else severity,
                      "code": code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{0,80}", code) else "",
                      "message": clean(message)}
        if diagnostic["severity"] not in {"error", "warning", "note"}:
            diagnostic["severity"] = "error"
        key = tuple(diagnostic.values())
        if key not in seen:
            seen.add(key)
            result.append(diagnostic)

    for raw in (stderr, stdout):
        for line in raw.decode("utf-8", errors="replace").splitlines()[:4096]:
            if len(line) > 16384:
                continue
            if line.startswith("{"):
                try:
                    document = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(document, dict):
                    continue
                diagnostic = document.get("message", {}) if document.get("reason") == "compiler-message" else document
                for location in cargo_locations(diagnostic):
                    add(*location)
                continue
            match = PARENS.fullmatch(ANSI.sub("", line)) or COLON.fullmatch(ANSI.sub("", line))
            if match:
                name, row, column, level, code, message = match.groups()
                add(name, int(row), int(column or "1"), level or "error", code or "", message)
    return validate(result)


def for_host(values: list, source: Path) -> list:
    return [{**value, "hostPath": str(source / value["path"])} for value in validate(values)]


def editor_lines(values: list, *, compiler: bool = False) -> list[str]:
    require(type(compiler) is bool, "compiler-diagnostic-renderer-mode")
    result = []
    for value in values:
        record = {key: entry for key, entry in value.items() if key != "hostPath"}
        validate([record])
        path = value.get("hostPath")
        require(isinstance(path, str) and all(ord(character) >= 32 for character in path), "editor-diagnostic-path")
        if compiler:
            code = " " + value["code"] if value["code"] else ""
            result.append(f"{path}:{value['line']}:{value['column']}: {value['severity']}{code}: {value['message']}")
        else:
            severity = "info" if value["severity"] == "note" else value["severity"]
            result.append(f"LSF {path}:{value['line']}:{value['column']}: {severity} {value['code']}: {value['message']}")
    return result


def from_capture(output: Path, language: str):
    """Project relative and absolute compiler locations through the recorded input set."""
    from .common import decode

    require(language in ("typescript", "c"), "unsupported source map")
    if not (output / "diagnostic-source.json").exists():
        return
    MAX_FILES, MAX_DOCUMENT = 32768, 16 * 1024**2
    mapping = decode(paths.read(output, "diagnostic-source.json", 16384))
    members(mapping, {"capturedSource", "requestedSource"})
    require(all(type(mapping[key]) is str and Path(mapping[key]).is_absolute()
                for key in mapping), "compiler-diagnostic-source")
    captured, requested = Path(mapping["capturedSource"]), Path(mapping["requestedSource"])
    inventory = decode(paths.read(output, "source-inputs.json", MAX_DOCUMENT), MAX_DOCUMENT,
                       maximum_items=MAX_FILES * 4)
    require(type(inventory) is dict and 0 < len(inventory) <= MAX_FILES, "compiler-diagnostic-inputs")
    if language == "typescript":
        inputs = {paths.relative(name[4:]) for name in inventory if name.startswith("src/")}
        patterns, working = ("*-bundle.*.txt", "*-typecheck.*.txt"), captured.parent
    else:
        inputs = {paths.relative(name) for name in inventory if name.endswith((".c", ".h", ".inc"))}
        patterns, working = ("*-zig.stderr.txt",), captured
    require(bool(inputs), "compiler-diagnostic-inputs")
    logs = sorted({path for pattern in patterns
                   for path in (output / "logs").glob(pattern)})
    require(len(logs) <= (4 if language == "typescript" else 64), "compiler-diagnostic-log-count")
    values, seen = [], set()
    for path in logs:
        rows = []
        for line in paths.read(path.parent, path.name, 4 * 1024 * 1024).decode("utf-8", errors="replace").splitlines()[:4096]:
            if len(line) > 16384:
                continue
            line = ANSI.sub("", line).strip()
            match = PARENS.fullmatch(line) or COLON.fullmatch(line)
            if match and match.group(6):
                rows.append(line)
        for value in collect(b"", "\n".join(rows).encode("utf-8"), captured, working, inputs):
            value["message"] = clean(value["message"].replace(str(captured), str(requested)))
            key = tuple(value.values())
            if key not in seen and len(values) < MAX_DIAGNOSTICS:
                values.append(value)
                seen.add(key)
    retained = 0
    for line in editor_lines(for_host(values, requested), compiler=True):
        raw = (line + "\n").encode("utf-8")
        retained += len(raw)
        if retained > 128 * 1024:
            return
        yield raw


def forward_capture(output: Path, language: str) -> None:
    import sys
    try:
        for record in from_capture(output, language):
            sys.stderr.buffer.write(record)
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        # A malformed map cannot replace the original compiler failure.
        return
