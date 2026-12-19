"""Finite transfer of passive language service inputs without host paths or launch commands."""
from __future__ import annotations

import base64

from . import paths
from .common import MAX_FILE, MAX_SNAPSHOT, decode, digest, encode, require

MAX_ENTRIES = 1100
MAX_BYTES = MAX_SNAPSHOT


def permitted(language, path):
    if language == 'c':
        return path in ('bindings/probe.h', 'bindings/probe_aliases.h') or (
            path.startswith('inputs/') and path.endswith(('.h', '.inc')))
    if language == 'java':
        return path.startswith('generated/dev/latent/') and path.endswith('.java') or (
            path.endswith('.jar') and ('/' not in path or path.startswith('reviewed/')))
    if language == 'typescript':
        return path.startswith(('generated/', 'node_modules/')) and path.endswith(('.d.ts', '.d.mts', '.d.cts'))
    if language == 'dotnet':
        return path.startswith(('lsf/', 'generated/')) and path.endswith('.cs') or (
            path.startswith('references/') and path.endswith('.dll'))
    if language == 'go':
        return (path.startswith(('module/', 'runtime/')) and not path.startswith('module/export_')
                and (path.endswith('.go') or path in ('module/go.mod', 'runtime/go.mod')))
    return False


def pack(language, data):
    values = {}
    total = 0
    for path in sorted(data.rglob('*')):
        name = path.relative_to(data).as_posix()
        if not permitted(language, name):
            continue
        raw = paths.read(data, paths.relative(name), MAX_FILE)
        total += len(raw)
        require(total <= MAX_BYTES // 2 and len(values) < MAX_ENTRIES, 'editor-input-limit')
        values[name] = base64.b64encode(raw).decode()
    require(values, 'no-editor-inputs-generated')
    return encode(values)


def verify(language, data, identity):
    require(digest(data) == identity, 'editor-transfer-changed')
    values = decode(data, MAX_BYTES)
    require(0 < len(values) <= MAX_ENTRIES, 'editor-input-count')
    result, seen = {}, set()
    for path, value in values.items():
        name = paths.relative(path)
        require(permitted(language, name) and paths.alias(name) not in seen and isinstance(value, str),
                'unrecognized-editor-input')
        seen.add(paths.alias(name))
        raw = base64.b64decode(value, validate=True)
        require(len(raw) <= MAX_FILE, 'editor-input-too-large')
        result['prepared/' + name] = raw
    return result
