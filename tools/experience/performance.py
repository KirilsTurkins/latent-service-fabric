"""Same-runner installed release/candidate comparison, isolated per language."""
from __future__ import annotations

import os
import subprocess
import time

from tools.dev_workflow.common import digest, require
from . import invocations, journey, resources

RELEASE = "0.1.0-beta.1"
BASE_SOURCE = "a698aa1e92ce23fed6dbc3adcf15567f5a2408e7"
WHEEL = "latent_service_fabric-0.1.0b1-py3-none-any.whl"
WHEEL_HASH = "314bbf8c7ee48c8a120430ff1985866b547a2f5d0a4b73c91f2cce25e8b029bf"


def prepare_reference(support):
    folder = support / 'reference'
    folder.mkdir()
    subprocess.run(['gh', 'release', 'download', RELEASE, '--repo', 'KirilsTurkins/latent-service-fabric',
                    '--pattern', WHEEL, '--dir', folder], timeout=120, check=True)
    require(digest((folder / WHEEL).read_bytes()) == 'sha256:' + WHEEL_HASH, 'wrong beta.1 launcher')
    (folder / 'install.txt').write_text(WHEEL + ' --hash=sha256:' + WHEEL_HASH + '\n', 'ascii')


PAIRS = 5


def marker(directory):
    source = next(path for path in sorted((directory / 'src').rglob('*')) if path.is_file()
                  and not path.name.endswith('_test.go') and b'Hello, ' in path.read_bytes())
    original = source.read_bytes()
    stamp = source.stat()
    changed = original.replace(b'Hello, ', b'Howdy, ', 1)
    require(original != changed and len(original) == len(changed), 'missing greeting handler')
    with source.open('wb') as stream:
        stream.write(changed)
        stream.flush()
        os.fsync(stream.fileno())
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    return time.monotonic_ns()


def checked(app, directory, name, cold, index):
    with resources.Usage(app, cold['workspace']) as usage:
        command = 'invoke' if name == 'invoke' else 'run'
        payload = f'Guest{index}{name}'
        started = marker(directory) if name == 'edit' else time.monotonic_ns()
        value = app.call(directory, command, '--offline', payload, label=name, approve=journey.TEST,
                         env={key: v for key, v in app.env.items() if key != 'GH_TOKEN'})
        elapsed = time.monotonic_ns() - started
        invocations.reply(value, ('Howdy, ' if name == 'edit' else 'Hello, ') + payload + '!')
    step = app.rows[-1]
    require(not step['downloadBytes'] and not step['status'], 'online or unsuccessful trial')
    built = step['temporarySnapshots'] > 0 and 'build' in step['stagesMillis']
    same = value['build']['buildKey'] == cold['build']['buildKey']
    component = value['build']['artifacts']['component']
    original = cold['build']['artifacts']['component']
    if name == 'edit':
        require(not same and original != component and built, 'changed source did not build and serve new output')
    else:
        require(same and original == component and not step['temporarySnapshots'] and 'build' not in step['stagesMillis']
                and value['workspace'] == cold['workspace'], 'unchanged command rebuilt the application')
    return {'elapsedNs': elapsed, 'usage': usage.summary, 'stages': step, 'componentChanged': component != original}


def arm(app, parent, language, index):
    # Both arms have matching names and input bytes. Keep installation,
    # initial compilation and explicit cleanup outside the timed interval.
    project = f'greet-{chr(97 + index)}'
    directory = parent / project
    require(not directory.exists(), 'new project required for each pair')
    app.call(parent, 'new', project, '--lang', language, approve=('download',))
    setup = app.rows[-1]
    cold = app.call(directory, 'run', '--offline', 'First', approve=journey.TEST, label='initial')
    invocations.reply(cold, 'Hello, First!')
    initial = app.rows[-1]
    description = app.call(directory, 'inspect')
    require(description['language'] == language and description['pins']['source'] == app.source
            and description['backend'] == app.backend, 'wrong installed toolkit')
    result = {'create': setup, 'initial': initial}
    try:
        # Keep invocation startup separate. The backend is already installed
        # and a foreground command still owns its node through shutdown.
        for name in ('unchanged', 'invoke', 'edit'):
            result[name] = checked(app, directory, name, cold, index)
    finally:
        before = len(app.rows)
        journey.stop(app, directory)
        result['cleanup'] = app.rows[before:]
    return result


def run(support, work, projects, candidate, verifier, language, report, *, guests=False):
    base = work / 'release'
    base.mkdir(mode=0o700)
    cli, env, installed = invocations.install(support / 'reference', base, verifier=verifier)
    reference = invocations.Commands(cli, env, projects, BASE_SOURCE, candidate.backend, state=work.parent / 'lsf-a')
    require(not reference.store.exists(), 'clean reference store required')
    version = reference.call(projects, 'version')
    require(version['version'] == RELEASE and version['channel'] == 'release'
            and version['developerSource'] == BASE_SOURCE and version['developerRun'] == 50672585976
            and version['nativeRun'] == 50666272269, 'changed beta.1 installation')
    clients = {'reference': reference, 'candidate': candidate}
    folders = {side: projects / (side + ' Gäste') for side in clients}
    for folder in folders.values():
        folder.mkdir(mode=0o700)
    rows = []
    report['comparison'] = {'runner': digest(os.urandom(32)), 'referenceSource': BASE_SOURCE, 'referenceWheel': WHEEL_HASH,
                            'referenceInstallation': installed, 'trials': rows,
                            'candidateWheel': (support / 'install.txt').read_text('ascii').strip().split(':')[-1],
                            'driver': digest((support / 'experience.pyz').read_bytes())}
    if guests:
        require(candidate.backend == 'linux', 'guest comparison requires Linux')
        from . import draft_cost, guest_cost
        report['comparison']['guests'] = guest_cost.run(clients, folders, language)
        report['comparison']['orderDraft'] = draft_cost.run(support, clients, folders, language)
        return
    for pair in range(PAIRS):
        for side in list(clients)[::1 if pair % 2 == 0 else -1]:
            trial = arm(clients[side], folders[side], language, pair)
            rows.append({'pair': pair, 'side': side, **trial})
            print(language, pair, side, *(round(trial[n]['elapsedNs'] / 1e6)
                  for n in ('unchanged', 'invoke', 'edit')), flush=True)
