"""Send authenticated SDK references instead of shipping their bytes every edit."""
from __future__ import annotations

from pathlib import Path

from . import bundle, paths, project, snapshot, tool_install
from .common import MAX_DOCUMENT, decode, digest, encode, members, require, sha


def reference(store: Path, pins):
    slot = store / 'bundles' / pins.bundle[7:]
    index = bundle.cached(slot)
    require(digest(encode(index)) == pins.manifest, 'selected-SDK-manifest-changed')
    prefix = f'templates/{pins.language}/_sdk/'
    if not any(row['path'].startswith(prefix) for row in index['files']):
        return None  # The beta.0 helper requires a full transfer.
    template = 'transactional-aggregate' if pins.template == 'counter' else pins.template
    return {'template': template, 'preset': pins.preset, 'manifest': pins.manifest, 'bundle': pins.bundle}


def restore(root: Path, reference, descriptor: dict, record: dict, content: dict) -> int:
    members(reference, {'template', 'preset', 'manifest', 'bundle'})
    template = paths.relative(reference['template'])
    require('/' not in template and not any(project.shared_source(name) for name in content), 'SDK-reference-overlap')
    selected, identity = tool_install.inspect(root)
    require(selected['bundle'] == sha(reference['bundle'])[7:] and identity == sha(reference['manifest']),
            'SDK-reference-changed')
    slot = Path(tool_install.selected_root(root, descriptor))
    base = f'templates/{selected["language"]}/{template}/'
    entries = {item['path']: item for item in bundle.cached(slot)['files']}
    preset = entries.get(base + 'template.json')
    require(preset and preset['sha256'] == sha(reference['preset']), 'SDK-reference-template-mismatch')
    raw = paths.read(slot, base + 'template.json', MAX_DOCUMENT)
    require(digest(raw) == preset['sha256'], 'SDK-reference-template-changed')
    data = decode(raw)
    require(data['project']['template'] == descriptor['template'], 'SDK-reference-recipe-mismatch')
    snapshot.validate(data['snapshot'])
    needed = {row['path']: row for row in record['files'] if project.shared_source(row['path'])}
    original = {row['path']: row for row in data['snapshot']['files'] if project.shared_source(row['path'])}
    if 'callee' in descriptor.get('inputRoots', ()):
        # Workspace edges use the same template, language and SDK. The
        # provider is a leaf with no additional platform dependencies.
        original.update({'callee/' + name: {**row, 'path': 'callee/' + name} for name, row in original.items()})
    # Additional application imports use an authenticated package at its
    # standard dependency path. Never accept arbitrary aliases or hashes.
    for name in needed.keys() - original.keys():
        require(name.startswith('app/wit/deps/') and name.endswith('/package.wit') and name.count('/') == 4,
                'SDK-reference-membership-changed')
        source = 'app/vendor/lsf/wit/platform/' + name.removeprefix('app/wit/deps/')
        require(source in original, 'SDK-reference-package-absent')
        original[name] = {**original[source], 'path': name}
    require(needed and needed == original, 'SDK-reference-membership-changed')
    total = 0
    for name, row in needed.items():
        path = project.shared_object(slot / base, row)
        entry = entries.get(path.relative_to(slot).as_posix())
        require(entry and not entry['executable'] and (entry['sha256'], entry['size']) == (row['sha256'], row['size']),
                'SDK-reference-not-in-toolkit')
        content[name] = paths.read(path.parent, path.name, row['size'])
        total += len(content[name])
    snapshot.verify_contents(record, content)
    return total
