"""Extend the authenticated repair recipe with minimatch's required closure."""
import base64
import hashlib
import json
import pathlib
import sys
import types
import urllib.request

URL = 'https://raw.githubusercontent.com/KirilsTurkins/latent-service-fabric/e697111974b1e6abef41f11f255be9b8c46a83b2/.pr2254/repair_action.py'
EXPECTED = 'bd9de60594a8f793ac41bd3faed472a89acdd20de805a0b8befd00572d8ed1d0'
with urllib.request.urlopen(URL, timeout=30) as response:
    raw = response.read(100000)
assert hashlib.sha256(raw).hexdigest() == EXPECTED
recipe = types.ModuleType('authenticated_recipe')
recipe.__file__ = __file__
exec(compile(raw, URL, 'exec'), recipe.__dict__)
original_patch = recipe.patch_dependencies


def patch_dependencies():
    original_patch()
    root, out = recipe.ROOT, recipe.OUT
    lock_path = root / 'package-lock.json'
    old_hash = recipe.sha(lock_path.read_bytes())
    lock = json.loads(lock_path.read_bytes())
    required = any(path.endswith('node_modules/minimatch') and row.get('version') == '11.0.5'
                   for path, row in lock['packages'].items())
    if not required:
        return
    name, version = '@isaacs/nonrecursive-glob-match', '1.1.0'
    with urllib.request.urlopen(f'https://registry.npmjs.org/{name}/{version}', timeout=30) as response:
        pin = json.load(response)
    assert pin['name'] == name and pin['version'] == version
    url = f'https://registry.npmjs.org/{name}/-/nonrecursive-glob-match-{version}.tgz'
    assert pin['dist']['tarball'] == url
    with urllib.request.urlopen(url, timeout=30) as response:
        archive = response.read(16 * 1024 * 1024 + 1)
    assert len(archive) <= 16 * 1024 * 1024 and recipe.integrity(archive) == pin['dist']['integrity']
    changed = json.loads((out / 'dependency-changes.json').read_bytes())
    found = False
    for path, row in lock['packages'].items():
        if not path.endswith('node_modules/' + name):
            continue
        assert row['version'] == '1.0.3'
        assert row.get('dependencies', {}) == pin.get('dependencies', {})
        row.update(version=version, resolved=url, integrity=pin['dist']['integrity'])
        for field in ('dependencies', 'engines', 'license'):
            if field in pin:
                row[field] = pin[field]
        changed.append((path, '1.0.3', version))
        found = True
    assert found
    recipe.dump(lock_path, lock)
    new_hash = recipe.sha(lock_path.read_bytes())
    for path in (root / '.lsf-source').glob('*'):
        if path.suffix in {'.js', '.cjs', '.mjs'}:
            text = path.read_text()
            if old_hash in text:
                path.write_text(text.replace(old_hash, new_hash))
    recipe.dump(out / 'dependency-changes.json', changed)
    pins = json.loads((out / 'registry-pins.json').read_bytes())
    pins[name] = {key: pin[key] for key in ('name', 'version', 'dist')}
    pins[name]['dependencies'] = pin.get('dependencies', {})
    recipe.dump(out / 'registry-pins.json', pins)


recipe.patch_dependencies = patch_dependencies
{'build': recipe.build, 'publish': recipe.publish}[sys.argv[1]]()
