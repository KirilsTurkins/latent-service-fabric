"""Return stable, one-based Unicode locations within the selected checkout only."""
from __future__ import annotations

import re

from . import diagnostics, paths
from .common import DevError


def column(line, reported, language):
    if line.isascii():
        return reported
    offset = max(0, reported - 1)
    if language in ('go', 'c'):
        return 1 + len(line.encode()[:offset].decode('utf-8', 'ignore'))
    if language in ('typescript', 'dotnet'):
        return 1 + len(line.encode('utf-16-le')[:2 * offset].decode('utf-16-le', 'ignore'))
    return 1 + min(offset, len(line))


def remap(original, generated, value):
    """Align the unchanged prefix and suffix around a rewritten import specifier."""
    if original == generated:
        return value
    left = 0
    while left < min(len(original), len(generated)) and original[left] == generated[left]:
        left += 1
    right = 0
    while right < min(len(original), len(generated)) - left and original[-1-right] == generated[-1-right]:
        right += 1
    if value <= left + 1:
        return value
    if right and value > len(generated) - right:
        return value - len(generated) + len(original)
    return left + 1


def definition(view, generated, number, message):
    """A bridge error can point to the sole corresponding handler, never a guessed SDK file."""
    if not generated or not 1 <= number <= len(generated):
        return None
    names = set(re.findall(r'\b[A-Za-z_]\w*(?=\s*\()', generated[number - 1]))
    mentioned = set(re.findall(r'\b[A-Za-z_]\w*', message))
    candidates = []
    declaration = re.compile(r'\b(?:pub\s+fn|func|void|bool|Result<[^>]+>|(?:public|private)\s+static\s+\w+)'
                             r'\s+([A-Za-z_]\w*)\s*\(')
    for name, raw in view.originals.items():
        for i, line in enumerate(raw.decode().splitlines(), 1):
            match = declaration.search(line)
            if match and match[1] in names:
                candidates.append((match[1] in mentioned, name, i, 1 + match.start(1)))
    picked = [row for row in candidates if row[0]] or candidates
    return picked[0][1:] if len(picked) == 1 else None


def locate(view, value):
    generated_path = value['path'].removeprefix('app/')
    if not generated_path.startswith('src/'):
        return None
    relative = generated_path[4:]
    target = view.spec.source + '/' + relative
    if relative in view.originals and relative.startswith('api/'):
        target = relative
    physical = view.files.get('app/' + generated_path)
    if physical is None:
        return None
    generated = physical.decode().split('\n')
    number = value['line']
    raw = view.originals.get(target)
    if raw is None:
        return definition(view, generated, number, value['message'])
    lines = raw.decode().split('\n')
    lang, kind = view.spec.language, view.spec.template
    adjusted = number
    if lang == 'c' and kind in ('word-count', 'shipping') and relative == 'main.c':
        adjusted -= 1
    if lang == 'dotnet' and getattr(view, 'nullable', 'enable') != 'enable':
        adjusted -= 1
    if lang == 'rust' and kind == 'counter' and relative == 'lib.rs' and physical.endswith(raw):
        adjusted -= physical[:-len(raw)].count(b'\n')
        if adjusted < 1:
            return definition(view, generated, number, value['message'])
    if not 1 <= adjusted <= len(lines):
        return definition(view, generated, number, value['message'])
    line = lines[adjusted - 1]
    if lang == 'c' and kind == 'greeting' and b'#include "lsf/handler.h"' in raw:
        # The C adapter applies a logical #line directive around the embedded header.
        source = line
    elif 1 <= number <= len(generated):
        source = generated[number - 1]
    else:
        return None
    position = remap(line, source, column(source, value['column'], lang))
    return target, adjusted, position


def translate(view, directory, values):
    result = []
    for row in values:
        selected = locate(view, row)
        if selected is None:
            continue
        target, number, position = selected
        try:
            if paths.read(directory, target) != view.originals[target]:
                continue  # The editor already moved to another revision.
        except (OSError, DevError):
            continue
        result.append({**{k: row[k] for k in ('message', 'severity', 'code')},
                       'path': target, 'line': number, 'column': position})
    return diagnostics.validate(result)
