"""Exercise the Linux client selection on a clean host with no compiler or node."""
from pathlib import Path
import tomllib

from . import measure
from tools.dev_workflow.common import require

LANGUAGES = ('c', 'typescript', 'go', 'rust', 'dotnet', 'java')
ROLES = ['linux', 'clients']


def sample(directory, language, selection, source):
    lock = directory / 'lsf-client.lock'
    pin = tomllib.loads(lock.read_text('utf-8'))
    require(pin['source'] == source and pin['language'] == language and pin['service'] == 'order-draft' and
            pin['contract'] == selection['contract'] == 'examples:order-draft/api@1.0.0' and
            pin['bundle'] == selection['bundle'] and pin['version'] == selection['version'] and
            selection['operations'] == ['query', 'edit', 'lookup'], 'wrong client profile')
    entry = selection['source']
    require(set(p.name for p in directory.iterdir()) == {lock.name, entry} and (directory / entry).is_file(),
            'client generated something other than a source and lock')
    git = measure.Project(directory, starter=False, author=(entry,))
    clean = git.capture('inspect')
    require(clean['files'] == 2 and clean['json'] == clean['wit'] == 0, 'client project overhead')
    return git


def run(app, projects):
    require(app.backend == 'client', 'client-only host required')
    plan = app.call(projects, 'restore', '--backend', 'client', '--plan')
    require(plan['roles'] == ROLES and not plan['localReceipt'] and plan['downloadBytes'] > 0,
            'client must select only the Linux frontend and external SDKs')
    report = {'mode': 'client', 'roles': ROLES, 'projects': {}}
    for index, language in enumerate(LANGUAGES):
        folder = projects / ('orders-' + language)
        created = app.call(projects, 'client', 'new', folder.name, '--lang', language,
                           approve=('download',) if index == 0 else (), label='create-' + language)
        require(created['language'] == language and not created['preview'] and
                bool(app.rows[-1]['downloadBytes']) == (index == 0), 'unexpected client downloads')
        selected = app.call(folder, 'client', 'inspect')
        git = sample(folder, language, selected, app.source)
        review = app.call(folder, 'client', 'update')
        require(review['preview'] and not review['changes'], 'client selected an unexpected update')
        cloned = git.clone(projects / ('clone-' + language))
        require(app.call(cloned, 'client', 'inspect') == selected, 'relocated client drift')
        git.capture('update-preview')
        report['projects'][language] = git.report()
    host = projects / 'existing'
    host.mkdir()
    original = host / 'main.go'
    original.write_bytes(b'package main\n')
    preview = app.call(host, 'client', 'add', '--lang', 'go')
    child = host / 'lsf-client'
    require(preview['preview'] and not child.exists(), 'client add changed existing files before approval')
    app.call(host, 'client', 'add', '--lang', 'go', '--apply')
    app.call(child, 'client', 'remove', '--apply')
    require(not list(child.iterdir()) and original.read_bytes() == b'package main\n', 'client removal changed host sources')
    app.call(projects, 'cache', 'block', '--source', app.source, '--apply')
    app.call(projects / 'orders-go', 'client', 'inspect', expect=2)
    app.call(projects, 'cache', 'unblock', '--source', app.source, '--apply')
    app.call(projects / 'orders-go', 'client', 'inspect')
    pack = projects.parent / 'offline-clients'
    sent = app.call(projects, 'offline', 'pack', '--backend', 'client', '--output', pack)
    proof = app.call(projects, 'offline', 'verify', '--backend', 'client', '--from', pack)
    require(proof['verified'] and proof['bytes'] == sent['bytes'] and
            not (pack / 'native').exists() and not (Path.home() / '.lsf-dev').exists()
            and not any(app.store.glob('test-*')), 'client-only transfer or isolation failure')
    report['offlineBytes'] = proof['bytes']
    return report
