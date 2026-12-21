"""Run a job from an uploaded probe archive outside all source checkouts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time

from tools import compact_budget as budget
from tools.dev_workflow.common import digest, require
from . import invocations, journey, measure, terminal


def repeat_apps(app, folder, report, language):
    before = len(app.rows)
    installed = measure.storage(app.store)
    source = folder / 'hello'
    pin = app.call(source, 'inspect')['pins']['bundle']
    helpers = Path.home() / '.lsf-dev'
    first = measure.guest_storage(helpers, pin)
    for number in range(3, 11):
        name = f'orders-{chr(96 + number)}'
        app.call(folder, 'new', name, '--lang', language)
        directory = folder / name
        info = app.call(directory, 'restore', '--offline', '--frozen')
        require(info['pins']['language'] == language and info['pins']['bundle'] == pin,
                'unexpected language or compiler bundle')
        invocations.reply(app.call(directory, 'run', 'Reuse', approve=journey.TEST), 'Hello, Reuse!')
        if number == 10:
            report['tenthHelper'] = measure.guest_storage(helpers, pin)
            require(report['tenthHelper']['bytes'] == first['bytes'], 'shared compiler contents changed')
        journey.stop(app, directory)
    report['helperBefore'] = first
    report['helperAfter'] = measure.guest_storage(helpers, pin)
    after = measure.storage(app.store)
    measure.unchanged_shared(installed, after, downloaded=sum(row['downloadBytes'] for row in app.rows[before:]))
    report['tenApplications'] = after
    cache = app.call(folder, 'cache', 'list')
    report['reclaimableBytes'] = cache['reclaimableBytes']
    app.call(folder, 'cache', 'prune', '--bundle', pin, '--apply', expect=2)
    require(app.call(source, 'restore', '--frozen', '--offline')['pins']['bundle'] == pin,
            'active pin removed during cleanup')
    app.call(folder, 'new', 'types', '--lang', 'typescript', approve=('download',))
    require(app.rows[-1]['downloadBytes'] > 0, 'different language was not fetched')
    report['secondLanguage'] = measure.storage(app.store)
    # A default that has not been used by a project can be explicitly
    # reclaimed. Rehydrate only from the locally authenticated archive.
    other = folder / 'types'
    key = app.call(other, 'inspect')['pins']['bundle']
    app.call(folder, 'cache', 'pin', '--bundle', key, '--apply')
    app.call(folder, 'cache', 'prune', '--bundle', key, '--apply', expect=2)
    app.call(folder, 'cache', 'unpin', '--bundle', key, '--apply')
    dropped = app.call(folder, 'cache', 'prune', '--bundle', key, '--apply')
    restored = app.call(other, 'restore', '--offline', '--frozen')
    require(dropped['reclaimedBytes'] > 0 and not app.rows[-1]['downloadBytes'] and
            restored['pins']['bundle'] == key, 'cache reclamation or local re-expansion failed')
    report['releasedBytes'] = dropped['reclaimedBytes']


def schedule(app, projects, language, report, *, part, support):
    if part in ('all', 'standard', 'transport'):
        report.update(journey.greeting(app, projects, language))
        require(len(app.rows[0]['prompts']) == 1 and len(app.rows[1]['prompts']) in (3, 4)
                and app.rows[0]['downloadBytes'] > 0, 'missing interactive preparation measurements')
        plan = app.call(projects / 'hello', 'restore', '--plan')
        roles = ({'windows', 'wsl'} if app.backend == 'wsl2' else {'linux'}) | {language, 'native'}
        require(plan['localReceipt'] and plan['downloadBytes'] == 0 and set(plan['roles']) == roles,
                'wrong default installation roles')
        report['roles'] = sorted(roles)
        if part != 'transport':
            for template in ('shipping', 'word-count', 'blank', *(('task-delay',) if language == 'dotnet' else ())):
                report[template] = journey.standard(app, projects, language, template)
            if app.backend == 'linux':
                from . import transfer
                if language in ('c', 'java'):
                    repeat_apps(app, projects, report, language)
                if language == 'c':
                    from . import composition, handoff, transition
                    report['toolkitUpgrade'] = transition.run(app, projects)
                    report['mixed'] = composition.mixed(app, projects)
                    report['handoff'] = handoff.build(app, projects)
                report['transfer'] = transfer.prepare(app, projects, language)
            if language == 'typescript' and app.backend in ('linux', 'wsl2'):
                from . import article, browser, composition
                report['access'] = article.scoped_request(app, projects, journey.TEST)
                report['site'] = composition.website(app, projects, False)
                observer = browser.prepare(support) if app.backend == 'wsl2' else None
                report['siteApi'] = composition.website(app, projects, True, observe=observer)
        journey.stop(app, projects / 'hello')
    if part in ('all', 'transaction'):
        report['transaction'] = journey.transactions(app, projects, language)
    if part == 'all' and app.backend == 'linux':
        from . import predecessor
        report['migration'] = predecessor.run(app, projects, language)


def run(args, support, selection_hash):
    raw = (support / 'selection.json').read_bytes()
    require(digest(raw) == selection_hash, 'candidate selection changed after qualification setup')
    plan = json.loads(raw)
    source = plan['sourceCommit']
    require(plan['consentProvisionAndInstall'] is True and plan['independentPolicyApproved'] is True,
            'candidate selection mismatch')
    selected = plan['candidateRuns']
    windows = os.name == 'nt'
    platform = 'windows' if windows else 'linux'
    verifier = support / ('gh.exe' if windows else 'gh')
    if not windows:
        if not verifier.exists():
            shutil.copyfile(support / 'gh-linux', verifier)
            verifier.chmod(0o700)
    require(digest(verifier.read_bytes()) == plan['verificationInputs']['verifierSha256'][platform],
            'changed verifier')
    if not windows:
        for tool in ('gcc', 'g++', 'clang', 'rustc', 'cargo', 'dotnet', 'javac', 'go', 'node'):
            require(not shutil.which(tool), 'unexpected host SDK in qualification OS')
    work, results = args.work.absolute(), args.output.absolute()
    require(not os.path.lexists(work) and not os.path.lexists(results), 'use fresh host schedule paths')
    work.mkdir(mode=0o700)
    results.mkdir(mode=0o700)
    projects = work / 'clean projects'
    projects.mkdir(mode=0o700)
    require(not any(os.path.lexists(p / '.git') for p in (work, *work.parents)), 'probe cannot run in a checkout')
    installed, env, setup = invocations.install(support, work)
    backend = 'client' if args.receive == 'client' else args.backend or ('wsl2' if windows else 'linux')
    remote = backend in journey.REMOTE
    require(remote == bool(args.ssh) and remote == (args.part == 'transport'), 'explicit transport required')
    store = work.parent / 'lsf-b' if args.part in ('performance', 'guests') else None
    app = invocations.Commands(installed, env, projects, source, backend, ssh=args.ssh,
                               state=work / 'remote-store' if remote else store)
    require(not app.store.exists(), 'a retained workspace cannot qualify a first use')
    report = {'source': source, 'conductor': plan['conductorSourceCommit'],
              'developerRun': selected['developer']['id'], 'nativeRun': selected['runtime']['id'],
              'version': plan['version'], 'language': args.language, 'backend': backend,
              'host': measure.host(), 'installation': setup, 'commands': app.rows, 'completed': False}
    started = time.monotonic()
    try:
        if args.part in ('performance', 'guests'):
            require(not args.receive and not remote, 'local performance schedule required')
            from . import performance
            performance.run(support, work, projects, app, verifier, args.language, report, guests=args.part == 'guests')
        elif args.receive == 'client':
            from . import clients
            report['received'] = clients.run(app, projects)
        elif args.receive:
            from . import transfer
            report['received'] = transfer.receive(app, projects, args.receive, args.language)
            if args.language == 'c' and args.receive == 'online':
                from . import operator
                report['delivery'] = operator.run(app, projects)
        else:
            schedule(app, projects, args.language, report, part=args.part, support=support)
        version = app.call(projects, 'version')
        for field in ('version', 'developerRun', 'nativeRun'):
            require(version[field] == report[field], 'unexpected ' + field)
        require(version['developerSource'] == source and version['channel'] == 'candidate',
                'wrong source or distribution channel')
        report['retained'] = measure.storage(app.store)
        report['completed'] = True
    finally:
        report['elapsedMillis'] = measure.elapsed(started)
        (results / 'application.json').write_text(json.dumps(report, sort_keys=True, indent=2) + '\n', 'utf-8')
    print('Installed schedule passed', backend, args.language, source)


def main(selection_hash):
    if sys.argv[1:2] == ['terminal']:
        return terminal.child(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--language', required=True, choices=sorted(budget.BASELINE))
    parser.add_argument('--part', choices=('standard', 'transaction', 'all', 'transport', 'performance', 'guests'), default='all')
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--backend', choices=('ssh', 'devcontainer'))
    parser.add_argument('--ssh', type=Path)
    parser.add_argument('--receive', choices=('online', 'offline', 'client'))
    args = parser.parse_args()
    run(args, Path(sys.argv[0]).resolve().parent, selection_hash)
