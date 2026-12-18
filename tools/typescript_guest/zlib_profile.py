"""Capture the released DEFLATE engine and the SDK's Node byte-stream interface."""
from tools.rust_capsule_project import digest, read_file, read_json, write_json

DIRECTORY = 'tools/typescript_guest/'
ENGINE = DIRECTORY + 'pako-3.0.3.mjs'
ORIGINAL = 'sha256:45f37901f1d2ce7811d162bfaad7c622cd6c8de48c58e420244f17c76cc7c41d'
DECLARATION = 'sdk/typescript-guest/runtime/zlib.d.ts'
NOTICES = 'sdk/typescript-guest/runtime/node-zlib-notices.txt'
RECIPE = (ENGINE, DIRECTORY + 'node_zlib.mjs', DIRECTORY + 'zlib_profile.py', DECLARATION, NOTICES)
RECEIPT = 'typescript-zlib-selection.json'


def declarations(directories, paths, root):
    for directory in directories:
        (directory / 'zlib-runtime.d.ts').write_bytes(read_file(root / DECLARATION))
    paths['node:zlib'] = paths['zlib'] = ['./generated/zlib-runtime.d.ts']


def receipt(root):
    sources = {path: digest(read_file(root / path)) for path in RECIPE}
    if sources[ENGINE] != ORIGINAL:
        raise ValueError('typescript-zlib-original-source-drift')
    return {'schemaVersion': 'latent.typescript.zlib-selection.v1', 'release': 'pako@3.0.3',
            'upstreamCommit': 'd0101a9cf08e5260d962e47d1a095f530231e61d',
            'integrity': 'sha512-tmrebBBYI5FOw8QICGwJNqE8fotC8R+gwcxOvoFNv+GKehOI6Lc6YBolNcQNnC4v96l1wt7rh102ifD4kVeZAQ==',
            'sources': sources, 'thirdPartyNotices': read_file(root / NOTICES).decode('utf-8')}


def save(observed, root, work, output):
    inputs = observed.get('inputs', {})
    selected = 'lsf-owned-node-zlib:node:zlib' in inputs
    engine = 'lsf-owned-node-zlib:lsf-internal:zlib-engine' in inputs
    if not selected and not engine and 'standardZlibSource' not in observed:
        return
    if not selected or not engine or observed.get('standardZlibSource') != ORIGINAL.removeprefix('sha256:'):
        raise ValueError('typescript-zlib-selected-source-drift')
    if read_file(work / 'vendor/lsf' / DECLARATION) != read_file(root / DECLARATION):
        raise ValueError('typescript-zlib-captured-declarations')
    write_json(output / RECEIPT, receipt(root))


def retain(compiled, output, root):
    if not (compiled / RECEIPT).is_file():
        return (), []
    raw = read_file(compiled / RECEIPT, 32768)
    if read_json(compiled / RECEIPT) != receipt(root):
        raise ValueError('typescript-zlib-retained-source-drift')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.zlib-selection.v1+json'),), [
        {'name': 'typescript-standard-zlib', 'digest': digest(raw), 'size': len(raw)}]
