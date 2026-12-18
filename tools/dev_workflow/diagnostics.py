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
