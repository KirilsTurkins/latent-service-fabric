"""Select the SDK-owned Node hash/HMAC/KDF modules and explicit entropy authority."""
import json
from tools.rust_capsule_project import digest, read_file, write_json
from tools.typescript_guest import entropy_profile

DIRECTORY = 'tools/typescript_guest/'
DECLARATION = 'sdk/typescript-guest/runtime/crypto.d.ts'
NOTICES = 'sdk/typescript-guest/runtime/node-crypto-notices.txt'
PINS = DIRECTORY + 'crypto-sources.json'
RECIPE = (DIRECTORY + 'crypto_profile.py', DIRECTORY + 'node_crypto.mjs', DIRECTORY + 'crypto_builtin.mjs',
          PINS, DECLARATION, NOTICES)
RECEIPT = 'typescript-crypto-selection.json'


def declarations(directories, paths, root):
    raw = read_file(root / DECLARATION)
    for directory in directories:
        (directory / 'crypto-runtime.d.ts').write_bytes(raw)
    paths['node:crypto'] = paths['crypto'] = ['./generated/crypto-runtime.d.ts']


def receipt(root, with_entropy):
    pins = json.loads(read_file(root / PINS))
    return {'schemaVersion': 'latent.typescript.crypto-selection.v1', 'release': pins['release'],
            'integrity': pins['integrity'], 'originalSources': pins['files'],
            'thirdPartyNotices': read_file(root / NOTICES).decode('utf-8'),
            'randomCapability': entropy_profile.INTERFACE if with_entropy else None,
            'compilerSources': {key: digest(read_file(root / key)) for key in RECIPE}}


def save(observed, root, work, output, declared):
    fields = {key: value for key, value in observed.items() if key.startswith('standardCrypto')}
    selected = 'lsf-owned-node-crypto:node:crypto' in observed.get('inputs', {})
    if not fields and not selected:
        return
    with_entropy = declared['standardEntropyProfile'] == entropy_profile.PROFILE
    expected = receipt(root, with_entropy)
    if not selected or fields != {'standardCryptoSources': expected['originalSources'], 'standardCryptoEntropy': with_entropy}:
        raise ValueError('typescript-crypto-selected-source-drift')
    if read_file(work / 'vendor/lsf' / DECLARATION) != read_file(root / DECLARATION):
        raise ValueError('typescript-crypto-captured-declarations')
    write_json(output / RECEIPT, expected)


def retain(compiled, output, root):
    if not (compiled / RECEIPT).is_file():
        return (), []
    raw = read_file(compiled / RECEIPT, 65536)
    selected = json.loads(raw)
    if selected != receipt(root, selected.get('randomCapability') is not None):
        raise ValueError('typescript-crypto-retained-source-drift')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.crypto-selection.v1+json'),), [
        {'name': 'typescript-standard-crypto', 'digest': digest(raw), 'size': len(raw)}]
