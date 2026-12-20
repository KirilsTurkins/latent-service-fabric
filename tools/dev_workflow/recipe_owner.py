"""Use the authenticated guest's own unpacker, without installing it in the helper."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from . import paths, tool_inventory
from .common import decode, digest, require


def loader(tools: Path, descriptor: dict, working: Path):
    """Call only after tool_inventory.check. Import an exact, private source copy."""
    language = descriptor['language']
    require(language in ('rust', 'go', 'typescript', 'java', 'dotnet'), 'unsupported-recipe-owner')
    name = 'dev_guest_tools' if language == 'rust' else 'dev_managed_tools'
    relative = f'recipe/tools/{name}.py'
    selected = descriptor['build']['inventory']
    raw = paths.read(tools, selected['path'], tool_inventory.MAX_DOCUMENT)
    require(digest(raw) == selected['sha256'], 'guest-tool-inventory-digest')
    items = decode(raw, tool_inventory.MAX_DOCUMENT)['files']
    entry = next((item for item in items if item['path'] == relative), None)
    require(entry is not None, 'guest-unpacker-not-installed')
    code = paths.read(tools, relative, 1024**2)
    require((digest(code), len(code)) == (entry['sha256'], entry['size']), 'guest-unpacker-changed')
    source = working / (name + '.py')
    paths.write_new(source, code)
    spec = importlib.util.spec_from_file_location('lsf_installed_' + name, source)
    require(spec and spec.loader, 'guest-unpacker-unavailable')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
