"""Read the same immutable resource objects used by the package assembler from ordinary Node code."""
import base64
import json

from tools.rust_capsule_project import digest, read_file, read_json, write_json

PROFILE = 'lsf-node-packaged-fs-v1'
MODULE = 'tools/typescript_guest/node_fs.mjs'
DECLARATION = 'sdk/typescript-guest/runtime/fs.d.ts'
RECIPE = ('tools/typescript_guest/fs_profile.py', MODULE, DECLARATION)
RECEIPT = 'typescript-fs-selection.json'


def install(selection, output):
    # The bundler can open only this compiler output. Host paths and the source
    # manifest never become runtime lookup inputs.
    objects = list(selection.objects)
    indices = {name: index for index, name in enumerate(objects)}
    payload = {'files': [[row['path'], indices[row['object']], row['size']] for row in selection.rows],
               'objects': [base64.b64encode(selection.objects[name]).decode('ascii') for name in objects]}
    module = ('export default ' + json.dumps(payload, ensure_ascii=True, separators=(',', ':')) + ';\n').encode()
    (output / 'packaged-fs.mjs').write_bytes(module)
    return {'profile': PROFILE, 'moduleDigest': digest(module), 'bytes': selection.total_bytes,
            'files': {row['path']: row['digest'] for row in selection.rows}}


def declarations(directories, paths, root):
    for directory in directories:
        (directory / 'fs-runtime.d.ts').write_bytes(read_file(root / DECLARATION))
    paths['fs'] = paths['node:fs'] = ['./generated/fs-runtime.d.ts']


def save(observed, expected, root, work, output):
    selected = 'lsf-owned-node-fs:node:fs' in observed.get('inputs', {})
    table = 'lsf-owned-node-fs:lsf-internal:packaged-files' in observed.get('inputs', {})
    if not selected and not table and 'standardFsDigest' not in observed:
        return
    if not selected or not table or expected is None or observed.get('standardFsDigest') != expected['moduleDigest']:
        raise ValueError('typescript-packaged-fs-module-identity')
    if read_file(work / 'vendor/lsf' / DECLARATION) != read_file(root / DECLARATION):
        raise ValueError('typescript-packaged-fs-captured-declarations')
    write_json(output / RECEIPT, {'schemaVersion': 'latent.typescript.packaged-fs-selection.v1', **expected,
                                 'sources': {name: digest(read_file(root / name)) for name in RECIPE}})


def retain(compiled, output, root, selected):
    if not (compiled / RECEIPT).is_file():
        return (), []
    raw = read_file(compiled / RECEIPT, 131072)
    item = read_json(compiled / RECEIPT)
    if (selected is None or item['profile'] != PROFILE or item['bytes'] != selected.total_bytes
            or item['files'] != {row['path']: row['digest'] for row in selected.rows}
            or item['sources'] != {name: digest(read_file(root / name)) for name in RECIPE}):
        raise ValueError('typescript-packaged-fs-retained-selection')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.packaged-fs.v1+json'),), [
        {'name': 'typescript-packaged-fs', 'digest': digest(raw), 'size': len(raw)}]
