"""Source closure and declarations for guest-local Node events and byte transforms."""
from __future__ import annotations

import json
from tools.rust_capsule_project import digest, read_file, write_json

PROFILE = 'lsf-node-byte-transforms-v1'
ROOT = 'tools/typescript_guest/'
PINS = ROOT + 'stream-sources.json'
DECLARATIONS = {name: 'sdk/typescript-guest/runtime/' + name.replace('/', '-') + '.d.ts'
                for name in ('events', 'stream', 'stream/promises')}
RECIPE = (ROOT + 'stream_profile.py', ROOT + 'stream_builtin.mjs', ROOT + 'stream_ticks.mjs',
          ROOT + 'byte_transforms.mjs',
          PINS, *DECLARATIONS.values())
NOTICES = 'sdk/typescript-guest/runtime/node-stream-notices.txt'
RECIPE += (NOTICES,)
RECEIPT = 'typescript-streams-selection.json'
MODULES = tuple('node:' + name for name in DECLARATIONS)
# Projects captured before the standalone Readable class retain their public types.
PRE_READABLE_DECLARATION = 'sha256:56df3375682d5490b1dab719fc7f6016f3d57d3c8a36821a91bcad3c63ff3939'
PRE_LEGACY_DECLARATION = 'sha256:cebba5fbff227491b0e424559c72d5ca55c2956a4e3a44e4b841ec389cf0d7a1'
PRIOR_DECLARATIONS = (PRE_READABLE_DECLARATION, PRE_LEGACY_DECLARATION)


def declarations(generated_dirs, paths, root, vendor):
    for name, file in DECLARATIONS.items():
        raw = read_file(root / file)
        if name == 'stream' and (vendor / file).is_file():
            captured = read_file(vendor / file)
            if digest(captured) in PRIOR_DECLARATIONS:
                raw = captured
        filename = name.replace('/', '-') + '-runtime.d.ts'
        for directory in generated_dirs:
            (directory / filename).write_bytes(raw)
        paths[name] = paths['node:' + name] = ['./generated/' + filename]


def selection(observed, root, *, captured_stream=None):
    modules = observed.get('standardStreamsModules', [])
    if (not isinstance(modules, list) or not all(item in MODULES for item in modules)
            or modules != sorted(set(modules))):
        raise ValueError('typescript-streams-module-set')
    fields = {key for key in observed if key.startswith('standardStreams')}
    if not modules:
        if fields:
            raise ValueError('typescript-unused-streams-profile')
        return None
    pins = json.loads(read_file(root / PINS))
    expected = {'events/events.js': pins['events/events.js']} if modules == ['node:events'] else pins
    if (fields != {'standardStreamsModules', 'standardStreamsProfile', 'standardStreamsSources'} or
            observed['standardStreamsProfile'] != PROFILE or observed['standardStreamsSources'] != expected):
        raise ValueError('typescript-streams-selected-source-drift')
    captured = {}
    if captured_stream is not None:
        if captured_stream not in PRIOR_DECLARATIONS or modules == ['node:events']:
            raise ValueError('typescript-streams-captured-declaration-identity')
        captured['capturedStreamDeclaration'] = captured_stream
    return {'schemaVersion': 'latent.typescript.streams-selection.v1', 'profile': PROFILE, 'modules': modules, **captured,
            'frontendSources': expected, 'thirdPartyNotices': read_file(root / NOTICES).decode('utf-8'),
            'compilerSources': {name: digest(read_file(root / name)) for name in RECIPE},
            'scheduling': 'activation-microtask', 'maximumPendingNextTicks': 256,
            'maximumNextTicksPerTurn': 64, 'maximumBufferedBytesPerDirection': 65536,
            'maximumQueueRecordsPerDirection': 64, 'maximumLifecycleRecordsPerActivation': 64, 'authority': 'none'}


def save(observed, root, work, output):
    receipt = selection(observed, root)
    if receipt is None:
        return
    names = ('events',) if receipt['modules'] == ['node:events'] else DECLARATIONS
    for name in names:
        file = DECLARATIONS[name]
        captured = read_file(work / 'vendor/lsf' / file)
        if captured != read_file(root / file):
            if name != 'stream' or digest(captured) not in PRIOR_DECLARATIONS:
                raise ValueError('typescript-captured-streams-declaration-drift')
            receipt['capturedStreamDeclaration'] = digest(captured)
    write_json(output / RECEIPT, receipt)


def retain(compiled, output, root):
    path = compiled / RECEIPT
    if not path.exists():
        return (), []
    raw = read_file(path, 65536)
    actual = json.loads(raw)
    expected = selection({'standardStreamsProfile': actual.get('profile'),
                          'standardStreamsModules': actual.get('modules'),
                          'standardStreamsSources': actual.get('frontendSources')}, root,
                         captured_stream=actual.get('capturedStreamDeclaration'))
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError('typescript-streams-retained-selection-drift')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.streams-selection.v1+json'),), [
        {'name': 'typescript-standard-streams', 'digest': digest(raw), 'size': len(raw)}]
