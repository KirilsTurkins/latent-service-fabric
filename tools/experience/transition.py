"""Exercise an application upgrade between independently authenticated SDKs.

The beta.0 setup tool predates the compact launcher. Its verified input
directory is registered by the installed app frontend, outside the checkout.
No beta.0 frontend is asked to parse a compact lock.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from tools.dev_workflow.common import digest, encode, require
from . import invocations, journey, measure

REPO = 'KirilsTurkins/latent-service-fabric'
TAG = '0.1.0-beta.0'
RELEASE = 'dbf87d65216ff4a3718fef11d8f2034b8cfec86c'
SOURCE = 'f87e92303dc9e8c8e3fc59211eca8fec0e42f29a'
SETUP = '4380e205fc4236fea6b20b665d49d1d2c5d63cfbb0bb9e7bf26d16f334803c7f'


def predecessor(app, destination):
    # Approved independently of any repository a developer happens to open.
    policies = {key: {'purpose': 'candidate', 'repository': REPO, 'schemaVersion': 'latent.native-publisher-policy.v1',
        'sourceCommit': SOURCE, 'sourceRef': 'refs/heads/development', 'version': TAG,
        'workflow': '.github/workflows/' + workflow + '.yml'}
        for key, workflow in (('developer', 'developer-tools'), ('runtime', 'native-runtime'))}
    destination.mkdir(mode=0o700)
    path = destination / 'get-lsf-candidate.pyz'
    subprocess.run(['gh', 'release', 'download', TAG, '--repo', REPO, '--pattern', 'dev-setup-' + path.name,
                    '--output', path], check=True, timeout=180, cwd=destination, env=app.env)
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 4194304 and
            hashlib.sha256(path.read_bytes()).hexdigest() == SETUP, 'wrong beta.0 installer')
    approved = destination / 'approved.json'
    approved.write_bytes(encode(policies))
    result = subprocess.run([sys.executable, '-I', '-B', path, '--policies', approved, '--release-commit', RELEASE,
        '--backend', 'linux', '--language', 'c', '--profile', 'standard', '--output', destination / 'inputs'],
        check=True, timeout=1200, cwd=destination, env=app.env, stdout=subprocess.PIPE)
    receipt = json.loads(result.stdout)
    require(receipt['version'] == TAG and receipt['sourceCommit'] == SOURCE and receipt['releaseCommit'] == RELEASE,
            'wrong beta.0 release selection')
    (destination / 'verified.json').write_bytes(encode(receipt))


def frontend(app, folder):
    """Reuse the installed frontend after the launcher authenticates its full tree."""
    pins = app.call(folder / 'hello', 'inspect')['pins']
    require(pins['source'] == app.source and pins['language'] == 'c', 'unexpected current installation')
    records = [json.loads(p.read_bytes()) for p in app.store.glob('installed-*.json')]
    record, = (r for r in records if r['selection']['language'] == 'c' and
        r['selection']['profile'] == 'standard' and r['selection']['sourceCommit'] == app.source)
    require(re.fullmatch(r'distribution-[a-f0-9]{64}', record['folder']), 'invalid installation directory')
    directory = app.store / record['folder'] / 'inputs/frontend'
    inventory = json.loads((directory / 'verified-bundle.json').read_bytes())
    require(digest(encode(inventory)) == record['manifest'] and inventory['sourceCommit'] == app.source,
            'different frontend inventory')
    selected, = (f for f in inventory['files'] if f['path'] == 'bin/latent-dev' and f['executable'])
    binary = directory / 'bin/latent-dev'
    require(not binary.is_symlink() and digest(binary.read_bytes()) == selected['sha256'],
            'different installed frontend')
    return binary


def setup(app, folder):
    before = measure.storage(app.store.parent)
    start = time.monotonic()
    destination = folder.parent / 'previous-toolkit'
    predecessor(app, destination)
    safe = {k: v for k, v in app.env.items() if k not in ('GH_TOKEN', 'GITHUB_TOKEN')}
    old = invocations.Commands(frontend(app, folder), safe, folder, SOURCE, 'linux',
                               state=app.store.with_name('lsf-' + SOURCE[:16]))
    old.prefix = ['app']
    old.call(folder, 'restore', '--inputs', destination / 'inputs', '--receipt', destination / 'verified.json')
    report = {'before': before, 'secondVersion': measure.storage(app.store.parent),
              'separateAssets': measure.storage(destination), 'prepareMillis': measure.elapsed(start)}
    return old, report


def exercise(app, old, folder):
    project, sibling = folder / 'prior', folder / 'sibling'
    for name in ('prior', 'sibling'):
        old.call(folder, 'new', name, '--lang', 'c')
    history = measure.Project(project, cases=len(old.call(project, 'inspect')['cases']))
    second = measure.Project(sibling, cases=len(old.call(sibling, 'inspect')['cases']))
    original = (project / 'lsf.lock').read_bytes()
    require(original == (sibling / 'lsf.lock').read_bytes(), 'project identity leaked into SDK lock')
    invocations.reply(old.call(project, 'run', 'Previous', '--offline', approve=journey.TEST), 'Hello, Previous!')
    journey.stop(old, project)
    before = measure.storage(app.store.parent)
    changes = app.call(project, 'update', '--stage', '--offline')
    require(changes['stage'] == 'staged' and not changes['changed'], 'upgrade stage altered selection')
    require(len(changes['toolkitChanges']) == 1 and changes['toolkitChanges'][0]['from'] == TAG,
            'upgrade review omitted the prior version')
    declined = app.call(project, 'update', '--apply', '--offline', expect=4)
    require(declined['request']['scope'] == 'update', 'unexpected change during decline')
    history.capture('declined')
    # A real compiler failure after staging must leave the previous version usable.
    source = project / 'src/main.c'
    healthy = source.read_bytes()
    source.write_bytes(healthy + b'\n#error upgrade-must-keep-the-old-lock\n')
    refused = app.call(project, 'update', '--apply', '--offline', approve=('update', *journey.TEST), expect=2)
    require(refused.get('diagnostics') and (project / 'lsf.lock').read_bytes() == original,
            'failed trial did not retain the old selection')
    history.capture('failed-upgrade', changed={'src/main.c'}, clean=False)
    source.write_bytes(healthy)
    history.capture('repair')
    upgraded = app.call(project, 'update', '--apply', '--offline', approve=('update', *journey.TEST))
    require(upgraded['changed'] and upgraded['checks'] == ['node scenarios'], 'upgrade tests missing')
    history.commit('upgrade', {'lsf.lock'})
    noop = app.call(project, 'update', '--offline')
    require(not noop['changed'], 'same version rewrote the project')
    history.capture('no-op')
    invocations.reply(app.call(project, 'run', 'Current', '--offline', approve=journey.TEST), 'Hello, Current!')
    journey.stop(app, project)
    invocations.reply(old.call(sibling, 'run', 'Sibling', '--offline', approve=journey.TEST), 'Hello, Sibling!')
    second.capture('offline-on-previous')
    journey.stop(old, sibling)
    restored = app.call(project, 'rollback', '--apply', '--offline', approve=('rollback', *journey.TEST))
    require(restored['changed'] and restored['checks'] == ['node scenarios'] and
            (project / 'lsf.lock').read_bytes() == original, 'rollback did not restore the checked bytes')
    history.commit('rollback', {'lsf.lock'})
    invocations.reply(old.call(project, 'run', 'Back', '--offline', approve=journey.TEST), 'Hello, Back!')
    journey.stop(old, project)
    history.capture('stopped')
    return {'project': history.report(), 'sibling': second.report(), 'staged': before,
            'after': measure.storage(app.store.parent), 'priorCommands': old.rows}


def run(app, folder):
    old, report = setup(app, folder)
    report.update(exercise(app, old, folder))
    return report
