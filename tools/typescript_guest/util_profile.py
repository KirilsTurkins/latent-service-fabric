"""Authenticated inspect and format implementation for the activation engine."""
from tools.rust_capsule_project import digest, read_file, read_json, write_json

ENGINE = 'tools/typescript_guest/node-inspect-3.3.6.mjs'
ENGINE_DIGEST = 'sha256:b915aeee67b6879099861a3587da63336f281c70a12f6e229a1fce0a5caaf0eb'
DECLARATION = 'sdk/typescript-guest/runtime/util.d.ts'
NOTICES = 'sdk/typescript-guest/runtime/node-util-notices.txt'
ORIGINALS = 'sdk/typescript-guest/ports/node-inspect-extracted/sources.json'
RECIPE = (ENGINE, 'tools/typescript_guest/util_profile.py', DECLARATION, NOTICES, ORIGINALS,
          'sdk/typescript-guest/ports/node-inspect-extracted/regenerate.mjs')
RECEIPT = 'typescript-util-selection.json'


def declarations(directories, paths, root):
    for directory in directories:
        (directory / 'util-runtime.d.ts').write_bytes(read_file(root / DECLARATION))
    paths['util'] = paths['node:util'] = ['./generated/util-runtime.d.ts']


def receipt(root):
    sources = {name: digest(read_file(root / name)) for name in RECIPE}
    if sources[ENGINE] != ENGINE_DIGEST:
        raise ValueError('typescript-util-engine-drift')
    return {'schemaVersion': 'latent.typescript.util-selection.v1', 'upstream': read_json(root / ORIGINALS),
            'sources': sources, 'thirdPartyNotices': read_file(root / NOTICES).decode('utf-8')}


def save(observed, root, work, output):
    selected = 'lsf-owned-node-util:node:util' in observed.get('inputs', {})
    if not selected and 'standardUtilDigest' not in observed:
        return
    if not selected or observed.get('standardUtilDigest') != ENGINE_DIGEST:
        raise ValueError('typescript-util-selected-source')
    if read_file(work / 'vendor/lsf' / DECLARATION) != read_file(root / DECLARATION):
        raise ValueError('typescript-util-captured-declarations')
    write_json(output / RECEIPT, receipt(root))


def retain(compiled, output, root):
    if not (compiled / RECEIPT).is_file():
        return (), []
    raw = read_file(compiled / RECEIPT, 32768)
    if read_json(compiled / RECEIPT) != receipt(root):
        raise ValueError('typescript-util-retained-source')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.util-selection.v1+json'),), [
        {'name': 'typescript-standard-util', 'digest': digest(raw), 'size': len(raw)}]
