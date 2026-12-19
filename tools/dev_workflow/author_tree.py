"""Check prospective project files without launching Git, hooks or project programs."""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import os

from . import paths
from .common import require


def repository(directory: Path):
    """Stop at a checkout, submodule or worktree. Never follow a gitdir pointer."""
    for depth, item in enumerate((directory, *directory.parents)):
        require(depth < 65, 'select a shallower project directory')
        if os.path.lexists(item / '.git'):
            return item
    return directory


def boundary(directory: Path):
    from .compact_model import MANIFEST, LOCK, LEGACY
    if os.path.lexists(directory / '.git'):
        return
    for level, parent in enumerate(directory.parents):
        require(level < 64, 'project search too deep')
        require(not any(os.path.lexists(parent / name) for name in (MANIFEST, LOCK, *LEGACY)),
                'another application owns this directory, choose a sibling or use lsf workspace add')
        if os.path.lexists(parent / '.git'):
            break


def match(parts, pattern):
    """Git globs are relative to the rule's directory. A single * never crosses a slash."""
    if '/' not in pattern:
        return fnmatchcase(parts[-1], pattern)
    positions = {0}
    pieces = pattern.split('/')
    for index, piece in enumerate(pieces):
        if not positions:
            return False
        if piece == '**':
            # A trailing "/**" covers the contents, not the directory itself.
            start = min(positions) + int(index == len(pieces) - 1)
            positions = set(range(start, len(parts) + 1))
        else:
            positions = {n + 1 for n in positions if n < len(parts) and fnmatchcase(parts[n], piece)}
    return len(parts) in positions


def rules(folder, name):
    if not os.path.lexists(folder / name):
        return ()
    raw = paths.read(folder, name, 65536).decode('utf-8-sig')
    entries = []
    for line, text in enumerate(raw.splitlines(), 1):
        text = text.rstrip()
        if not text or text.startswith('#'):
            continue
        negative = text.startswith('!')
        text = text[1:] if negative else text
        pattern = paths.alias(text.strip('/').replace('\\ ', ' ').replace('\\!', '!').replace('\\#', '#'))
        if pattern:
            entries.append((pattern, text.startswith('/'), text.endswith('/'), negative, line))
    require(len(entries) <= 4096, f'{name}: too many ignore patterns to review automatically')
    return entries


def visible(directory: Path, names):
    """Inspect repository-local rules along each destination, including ignored ancestors."""
    parent = directory if directory.is_dir() else directory.parent
    root = repository(parent)
    cached, checked = {}, set()
    metadata = root / '.git'
    if os.path.lexists(metadata) and metadata.is_dir():
        with paths.directory(metadata):
            local = rules(root, '.git/info/exclude')
    else:
        local = ()
    for name in sorted(names):
        target = directory / paths.relative(name)
        parts = target.relative_to(root).parts
        current = root
        for index, part in enumerate(parts):
            if current not in cached:
                inherited = [(r, '.git/info/exclude') for r in local] if current == root else []
                cached[current] = inherited + [(r, '.gitignore') for r in rules(current, '.gitignore')]
            current /= part
            if current in checked:
                continue
            checked.add(current)
            hidden = None
            for base in range(index + 1):
                owner = root.joinpath(*parts[:base])
                relative = tuple(map(paths.alias, parts[base:index+1]))
                for (pattern, anchored, folders, negative, line), origin in cached[owner]:
                    if (folders and current == target) or (anchored and '/' not in pattern and len(relative) != 1):
                        continue
                    if match(relative, pattern):
                        hidden = None if negative else (owner / origin, line)
            if hidden is not None:
                source, line = hidden
                require(False, f'{source.relative_to(root).as_posix()}:{line} hides '
                        f'{current.relative_to(root).as_posix()}, adjust that rule or choose a separate directory')
