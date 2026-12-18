"""Compiler-owned lexical POSIX paths and their package provenance."""
from __future__ import annotations

import json
from tools.rust_capsule_project import digest, read_file, write_json

PROFILE = 'lsf-node-posix-lexical-v1'
SOURCE = 'tools/typescript_guest/node_path.mjs'
DECLARATION = 'sdk/typescript-guest/runtime/path.d.ts'
RECIPE = ('tools/typescript_guest/path_profile.py', SOURCE, DECLARATION)
RECEIPT = 'typescript-path-selection.json'
ALIASES = ('path', 'node:path', 'path/posix', 'node:path/posix')


def declarations(directories, paths, root):
    raw = read_file(root / DECLARATION)
    for directory in directories:
        (directory / 'path-runtime.d.ts').write_bytes(raw)
    for name in ALIASES:
        paths[name] = ['./generated/path-runtime.d.ts']


def receipt(root):
    return {'schemaVersion': 'latent.typescript.path-selection.v1', 'profile': PROFILE,
            'sourceRelease': 'node@24.22.3/lib/path.js',
            'originalDigest': 'sha256:f05ab2a1f33102880bb8c5052cb0e634a001112883da897f3498492bef67f3f6',
            'compilerSources': {name: digest(read_file(root / name)) for name in RECIPE},
            'operations': ['basename', 'dirname', 'extname', 'isAbsolute', 'join', 'normalize', 'parse'],
            'maximumPathCodeUnits': 65536, 'maximumJoinParts': 256, 'authority': 'none'}


def save(observed, root, work, output):
    fields = {key: value for key, value in observed.items() if key.startswith('standardPath')}
    selected = 'lsf-owned-node-path:node:path' in observed.get('inputs', {})
    if not fields and not selected:
        return
    expected = receipt(root)
    if not selected or fields != {'standardPathProfile': PROFILE,
                                  'standardPathSourceDigest': expected['compilerSources'][SOURCE]}:
        raise ValueError('typescript-path-selected-source-drift')
    if read_file(work / 'vendor/lsf' / DECLARATION) != read_file(root / DECLARATION):
        raise ValueError('typescript-captured-path-declaration-drift')
    write_json(output / RECEIPT, expected)


def retain(compiled, output, root):
    path = compiled / RECEIPT
    if not path.exists():
        return (), []
    raw = read_file(path, 65536)
    if json.loads(raw) != receipt(root):
        raise ValueError('typescript-path-retained-selection-drift')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.path-selection.v1+json'),), [
        {'name': 'typescript-standard-path', 'digest': digest(raw), 'size': len(raw)}]
