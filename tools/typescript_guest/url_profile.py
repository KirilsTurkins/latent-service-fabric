"""Compiled URL and query-string selections from the pinned Node and guest engine."""
from __future__ import annotations

import json
from tools.rust_capsule_project import digest, read_file, write_json

DIRECTORY = 'tools/typescript_guest/'
DECLARATIONS = {name: 'sdk/typescript-guest/runtime/' + name + '.d.ts' for name in ('url', 'querystring')}
NOTICES = 'sdk/typescript-guest/runtime/node-url-notices.txt'
QUERY_FILES = ('node_querystring.mjs', 'url_codec.mjs')
URL_FILES = (*QUERY_FILES, 'node_url.mjs', 'url_punycode.mjs')
RECIPE = tuple(DIRECTORY + name for name in ('url_profile.py', 'url_builtin.mjs', *URL_FILES)) + tuple(DECLARATIONS.values()) + (NOTICES,)
RECEIPT = 'typescript-url-selection.json'


def declarations(directories, paths, root):
    for name, file in DECLARATIONS.items():
        filename = name + '-runtime.d.ts'
        raw = read_file(root / file)
        for directory in directories:
            (directory / filename).write_bytes(raw)
        paths[name] = paths['node:' + name] = ['./generated/' + filename]


def receipt(modules, root):
    if modules not in (['querystring'], ['querystring', 'url']):
        raise ValueError('typescript-url-module-selection')
    sources = URL_FILES if 'url' in modules else QUERY_FILES
    files = [DIRECTORY + name for name in (*sources, 'url_builtin.mjs')]
    files.extend(DECLARATIONS[name] for name in modules)
    return {'schemaVersion': 'latent.typescript.url-selection.v1', 'modules': modules,
            'sourceRelease': 'node@24.22.3', 'authority': 'none',
            'thirdPartyNotices': read_file(root / NOTICES).decode('utf-8'),
            'compilerSources': {name: digest(read_file(root / name)) for name in files}}


def save(observed, root, work, output):
    inputs = observed.get('inputs', {})
    modules = sorted(name for name in DECLARATIONS if 'lsf-owned-node-url:node:' + name in inputs)
    sources = observed.get('standardUrlSources')
    if not modules and sources is None:
        return
    selected = receipt(modules, root)
    if sources != sorted(URL_FILES if 'url' in modules else QUERY_FILES):
        raise ValueError('typescript-url-selected-source-drift')
    for name in modules:
        path = DECLARATIONS[name]
        if read_file(work / 'vendor/lsf' / path) != read_file(root / path):
            raise ValueError('typescript-captured-url-declaration-drift')
    write_json(output / RECEIPT, selected)


def retain(compiled, output, root):
    if not (compiled / RECEIPT).is_file():
        return (), []
    raw = read_file(compiled / RECEIPT, 65536)
    selected = json.loads(raw)
    if selected != receipt(selected['modules'], root):
        raise ValueError('typescript-url-retained-source-drift')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.url-selection.v1+json'),), [
        {'name': 'typescript-standard-url', 'digest': digest(raw), 'size': len(raw)}]
