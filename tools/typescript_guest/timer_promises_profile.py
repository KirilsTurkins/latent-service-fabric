"""Source identity for the activation engine's Node promise timers."""
from tools.rust_capsule_project import digest, read_file, read_json, write_json

ENGINE = 'tools/typescript_guest/node_timer_promises.mjs'
DECLARATION = 'sdk/typescript-guest/runtime/timers-promises.d.ts'
CALLBACK = 'tools/typescript_guest/node_timers.mjs'
TYPES = 'sdk/typescript-guest/runtime/timers.d.ts'
RECIPE = (ENGINE, DECLARATION, CALLBACK, TYPES, 'tools/typescript_guest/timer_promises_profile.py')
RECEIPT = 'typescript-timer-promises-selection.json'


def declarations(directories, paths, root):
    for directory in directories:
        (directory / 'timer-promises.d.ts').write_bytes(read_file(root / DECLARATION))
        (directory / 'timers.d.ts').write_bytes(read_file(root / TYPES))
    paths['timers'] = paths['node:timers'] = ['./generated/timers.d.ts']
    paths['timers/promises'] = paths['node:timers/promises'] = ['./generated/timer-promises.d.ts']


def receipt(root):
    sources = {path: digest(read_file(root / path))
               for path in (*RECIPE, 'tools/typescript_guest/node_immediate.mjs')}
    return {'schemaVersion': 'latent.typescript.timer-promises.v1', 'sources': sources,
            'maximumPendingIntervalReads': 1, 'maximumAccumulatedTicks': 64, 'backgroundWork': False}


def save(observed, root, work, output):
    selected = 'lsf-owned-timer-promises:node:timers/promises' in observed.get('inputs', {})
    callbacks = 'lsf-owned-timer-promises:node:timers' in observed.get('inputs', {})
    if not selected and not callbacks and not {'standardPromiseTimersDigest', 'standardCallbackTimersDigest'} & observed.keys():
        return
    original = receipt(root)
    if not selected or observed.get('standardPromiseTimersDigest') != original['sources'][ENGINE]:
        raise ValueError('typescript-timer-promises-source')
    if read_file(work / 'vendor/lsf' / DECLARATION) != read_file(root / DECLARATION):
        raise ValueError('typescript-timer-promises-declarations')
    if callbacks != ('standardCallbackTimersDigest' in observed):
        raise ValueError('typescript-callback-timers-selection')
    if callbacks and (observed['standardCallbackTimersDigest'] != original['sources'][CALLBACK]
                      or read_file(work / 'vendor/lsf' / TYPES) != read_file(root / TYPES)):
        raise ValueError('typescript-callback-timers-identity')
    write_json(output / RECEIPT, original)


def retain(compiled, output, root):
    if not (compiled / RECEIPT).is_file():
        return (), []
    raw = read_file(compiled / RECEIPT, 32768)
    if read_json(compiled / RECEIPT) != receipt(root):
        raise ValueError('typescript-timer-promises-identity')
    (output / RECEIPT).write_bytes(raw)
    return ((RECEIPT, 'asset', 'application/vnd.latent.typescript.timer-promises.v1+json'),), [
        {'name': 'typescript-standard-timer-promises', 'digest': digest(raw), 'size': len(raw)}]
