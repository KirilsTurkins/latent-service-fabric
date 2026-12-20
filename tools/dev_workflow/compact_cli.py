"""The human-facing LSF command. Legacy latent-dev keeps its result schema."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import sys

from . import (cli, compact_edit, compact_model as model, compact_project as project,
               compact_recovery, compact_session as session, compact_store as store, compact_tests, paths, state)
from .common import DevError, decode, encode, require
from . import public_options

LANGUAGES = ('rust', 'c', 'typescript', 'go', 'java', 'dotnet')


def add_environment(item):
    modes = item.add_mutually_exclusive_group()
    modes.add_argument('--native', action='store_true', help='run native Rust or Go unit tests with separate consent')
    modes.add_argument('--portable', action='store_true', help='check the built component locally without node admission')


def parser():
    command = public_options.Parser(prog='lsf', description='Build and run small LSF applications.')
    command.add_argument('--json', action='store_true', help='machine-readable results, no prompts')
    command.add_argument('--no-prompt', action='store_true')
    command.add_argument('--project', type=Path, default=Path.cwd(), help='directory inside the application')
    command.add_argument('--state-root', type=Path, help='private per-user installation directory')
    command.add_argument('--approve', action='append', default=[], metavar='SCOPE=IDENTITY',
                         help='one exact decision from lsf review --json')
    from . import compact_workspace
    compact_workspace.options(command)
    sub = command.add_subparsers(dest='command', required=True)
    compact_workspace.register(sub, LANGUAGES)
    from . import compact_web
    compact_web.register(sub)
    from . import compact_ci
    compact_ci.register(sub)
    from . import compact_api, compact_client, compact_editor
    from . import compact_access, compact_library, compact_state
    compact_access.register(sub)
    compact_state.register(sub)
    compact_library.register(sub)
    compact_editor.register(sub)
    compact_client.register(sub)
    compact_api.register(sub)
    for name in ('new', 'init'):
        new = sub.add_parser(name, help='create a small project' if name == 'new' else 'preview adding LSF here')
        new.add_argument('name', nargs=None if name == 'new' else '?')
        new.add_argument('--lang', choices=LANGUAGES)
        new.add_argument('--template', default='greeting', choices=(*model.STANDARD, 'blank', 'task-delay', *model.TRANSACTIONS))
        new.add_argument('--draft', help='named Order Draft, for example alice')
        new.add_argument('--operation', help='blank service operation (default echo)')
        new.add_argument('--package', help='blank service identity, for example shop:billing')
        new.add_argument('--source', default='src')
        if name == 'init':
            new.add_argument('--adopt', action='store_true', help='use the existing handler and tests instead of a sample')
            new.add_argument('--apply', action='store_true')
    migration = sub.add_parser('migrate', help='preview conversion of the current beta project')
    migration.add_argument('--to', type=Path)
    migration.add_argument('--apply', action='store_true')
    migration.add_argument('--in-place', action='store_true', help='keep an exact private backup and reuse this checkout')
    migration.add_argument('--undo', action='store_true', help='restore an in-place migration with no later edits')
    restore = sub.add_parser('restore', help='check the pinned toolkit or import an authenticated selection')
    restore.add_argument('--inputs', type=Path)
    restore.add_argument('--receipt', type=Path, help='protected receipt from the authenticated downloader')
    restore.add_argument('--verifier', type=Path)
    restore.add_argument('--frontend-manifest', help=argparse.SUPPRESS)
    restore.add_argument('--ssh-backend', type=Path)
    restore.add_argument('--offline', action='store_true')
    restore.add_argument('--frozen', action='store_true', help='require exact committed pins (the default)')
    restore.add_argument('--libraries', type=Path, help='independently reviewed library transfer')
    restore.add_argument('--registry', type=Path, help='explicit HTTPS library mirror policy')
    sub.add_parser('version', help='show the current installed toolkits')
    sub.add_parser('doctor', help='show local host requirements without installing or starting anything')
    for name in ('lock', 'update', 'rollback'):
        item = sub.add_parser(name, help='preview a lock change')
        item.add_argument('--apply', action='store_true')
        if name == 'lock':
            item.add_argument('--check', action='store_true')
        else:
            item.add_argument('--offline', action='store_true')
        if name == 'update':
            item.add_argument('--online', action='store_true', help='allow staged library resolution to use registries')
            item.add_argument('--stage', action='store_true', help='prepare a separate toolkit without editing the project')
    for name, description in (
        ('inspect', 'display the effective project, inputs and defaults'),
        ('validate', 'validate the project and its frozen tools'),
        ('review', 'list requested approvals without granting them'),
        ('status', 'read the local operation journal'),
        ('logs', 'inspect the last operations without exposing private logs'),
        ('recover', 'query the workspace after an interruption'),
        ('stop', 'stop the owned node and retain data'),
        ('clean', 'retire owned disposable workspaces'),
    ):
        item = sub.add_parser(name, help=description)
        if name == 'review':
            add_environment(item)
        if name == 'inspect':
            item.add_argument('--wit', action='store_true')
            item.add_argument('--export', type=Path, help='write expanded inputs outside the project')
            item.add_argument('--include-private', action='store_true', help='include private library bytes in the export')
    pack = sub.add_parser('package', help='transfer a previously observed build without rebuilding or signing')
    pack.add_argument('--out', type=Path, required=True)
    pack.add_argument('--frozen', action='store_true')
    pack.add_argument('--offline', action='store_true')
    pack.add_argument('--unchecked', action='store_true', help='export a build without passing tests for inspection only')
    for name, description in (('build', 'build a frozen project'), ('run', 'run a sample on a private node'),
                              ('watch', 'rebuild on save, Ctrl+C to stop'),
                              ('test', 'run application and runtime tests'), ('invoke', 'call with typed arguments')):
        item = sub.add_parser(name, help=description)
        item.add_argument('--frozen', action='store_true', help='require checked-in pins (the default)')
        item.add_argument('--offline', action='store_true', help='use local verified inputs only')
        if name == 'run':
            item.add_argument('--watch', action='store_true')
        if name in ('watch', 'run'):
            item.add_argument('--build-only', action='store_true')
        if name in ('run', 'invoke', 'watch'):
            item.add_argument('--operation')
            item.add_argument('--input', type=Path)
            item.add_argument('values', nargs='*')
        if name == 'test':
            item.add_argument('--list', action='store_true')
            add_environment(item)
            item.add_argument('--raw', action='store_true', help='include bounded typed replies in JSON')
            item.add_argument('names', nargs='*')
    return command


class Terminal:
    def __init__(self, args):
        self.machine = args.json
        self.interactive = not (args.json or args.no_prompt) and sys.stdin.isatty() and sys.stderr.isatty()
        self.approved = set(args.approve)
        require(all(re.fullmatch('[a-z-]+=sha256:[0-9a-f]{64}', value) for value in self.approved),
                'approval needs a scope and full decision identity from lsf review --json')

    def ask(self, decision):
        if decision['scope'] + '=' + decision['identity'] in self.approved:
            return True
        if not self.interactive:
            return False
        print(decision['description'] + '? [y/N] ', file=sys.stderr, end='', flush=True)
        return sys.stdin.readline().strip().lower() in ('y', 'yes')

    def progress(self, action):
        if not self.machine:
            print('  ' + action.capitalize(), file=sys.stderr, flush=True)


def doctor(root):
    supported = platform.machine().lower() in ('x86_64', 'amd64') and sys.platform in ('linux', 'win32')
    return {'supported': supported, 'system': sys.platform, 'architecture': platform.machine(),
            'frontendPython': platform.python_version(), 'helperPython': '3.13 (Linux x86_64)',
            'backend': 'wsl2' if os.name == 'nt' else 'linux', 'freeBytes': shutil.disk_usage(
                next(p for p in (root, *root.parents) if p.is_dir())).free,
            'githubCli': shutil.which('gh') is not None, 'remote': 'optional, requires an explicit SSH configuration',
            'next': 'lsf new hello --lang java' if supported else 'use a supported x86_64 Windows or Linux host'}


def selections(root):
    result = []
    if root.is_dir():
        paths.private_root(root)
        for file in sorted(root.glob('current-*.json')):
            link = paths.relative(state.load(root, file.name)['selection'])
            require('/' not in link and link.startswith('kit-'), 'invalid toolkit selector')
            record = state.load(root, link)
            result.append({k: record[k] for k in ('language', 'source', 'version', 'profile', 'backend', 'bundle')})
    return {'format': 1, 'toolkits': result, 'languages': list(LANGUAGES)}


def describe(view, installation):
    owner = decode(view.files['app/capsule-project.json'])
    return {'service': view.spec.service, 'language': view.spec.language, 'version': view.spec.version,
            'source': view.spec.source, 'testFile': view.spec.tests, 'profile': view.spec.profile,
            'template': view.spec.template, 'contract': owner['world'], 'limits': owner['limits'],
            'backend': installation['backend'], 'admission': session.admission(view),
            'requests': view.access.request(view)['requirements'] if view.access else [],
            'resources': [vars(entry) for entry in view.spec.resources], 'grants': None, 'execution': None,
            'runtimeImports': re.findall(r'(?m)^\s*import\s+([^;]+);', view.files['app/wit/world.wit'].decode()),
            'origins': view.origins, 'entry': view.entries[0] if len(view.entries) == 1 else view.spec.source, 'artifacts': view.descriptor['artifacts'],
            'pins': vars(view.pins), 'recipe': view.recipe, 'inputs': view.authored, 'identity': view.identity,
            'operations': sorted({case['function'] for case in view.cases}),
            'cases': [{'name': c['id'], 'origin': 'runtime' if compact_tests.automatic(c) else view.spec.tests}
                      for c in view.cases], 'next': 'lsf state plan' if view.spec.template == 'counter' else
                              'lsf run' if view.spec.profile == 'standard' else 'lsf build'}


def scaffold(args, root):
    where = args.project.absolute()
    name = model.label(args.name or where.name)
    if not args.lang:
        return {'languages': list(LANGUAGES), 'next': f'lsf {args.command} {name} --lang java'}
    if getattr(args, 'draft', None):
        require(args.template == 'order-draft', 'use --draft with the Order Draft template')
    if args.template == 'order-draft':
        from .order_draft import names
        draft = args.draft or 'demo'
        spec = model.Spec(names(args.lang, draft)[0], args.lang, args.template, source=args.source, draft=draft)
    elif args.template == 'blank':
        from . import compact_api
        spec = compact_api.blank(args, name)
    else:
        require(not args.operation and not args.package, 'use --template blank or lsf api name')
        spec = model.Spec(name, args.lang, args.template, source=args.source)
    spec.render()
    require(root.is_dir(), 'no verified toolkit installed, run lsf restore')
    kit = store.select(root, spec)
    files = kit.scaffold(spec)
    project.expand(spec, kit, files)
    if args.command == 'init':
        return compact_edit.adoption(root, where, kit, spec, commit=args.apply, adopt=args.adopt)
    project.create(where / name, files)
    return {'service': spec.service, 'language': spec.language, 'files': sorted(files),
            'next': 'cd ' + name + '  then  lsf ' + ('state plan' if spec.template == 'counter' else
                    'run' if spec.profile == 'standard' else 'build')}


def status(args, root, directory, terminal):
    home = store.project_home(root, directory)
    current = session.load(home)
    result = {'stage': current.get('stage', 'new'), 'uncertain': compact_recovery.unresolved(current)}
    if (home / compact_edit.JOURNAL).exists():
        journal = state.load(home, compact_edit.JOURNAL)
        if journal.get('pending'):
            result['unfinishedEdit'] = journal
    if not current:
        return result
    counter_recovery = None
    for role in ('active', 'pending', 'retiring'):
        item = current.get(role)
        if item:
            if item.get('original'):
                from .counter_transactions import name as operation_name
                counter_recovery = 'lsf state recover ' + operation_name(item['original'])
                result['uncertain'] = True
            result[role] = {k: item[k] for k in ('workspace', 'port', 'admission', 'identity', 'deployment', 'expires')
                            if k in item}
    from . import compact_watch
    if args.command == 'stop' and compact_watch.request_stop(home):
        return {'stage': 'stop requested', 'next': 'lsf status'}
    if args.command in ('status', 'logs'):
        if (home / compact_watch.WATCH).exists():
            result['watch'] = state.load(home, compact_watch.WATCH)
        action = counter_recovery or ('lsf recover' if result['uncertain'] else 'lsf run')
        return {**result, 'lastFailure': current.get('failedAt'), 'next': action}
    if args.command == 'recover' and counter_recovery:
        raise DevError('use ' + counter_recovery, uncertain=True)
    clean = args.command == 'clean'
    with state.lock(home):
        require(current == session.load(home), 'workspace changed, inspect status again')
        if clean:
            require(not any((current.get(role) or {}).get('persistent') for role in ('active', 'pending', 'retiring')),
                    'retained state is protected, use lsf state remove after reviewing the data owner')
            require(not result['uncertain'], 'inspect unresolved operations before cleanup')
            store.Decision('clean', 'Remove the listed disposable nodes, tool copies and local data', result).confirm(
                home, ask=terminal.ask, check=lambda: require(current == session.load(home), 'state changed'), duration=1)
        for role in ('pending', 'retiring', 'active'):
            item = current.get(role)
            if not item:
                continue
            name = item['workspace']
            require(name.startswith('test-'), 'cannot touch a retained workspace')
            if clean:
                session.compact_revisions.remove(root, item, reap_host=True)
                current[role] = None
                state.atomic(home, session.SESSION, current)
            elif item.get('installed'):
                workspace, connection = session.compact_revisions.open_workspace(root, item)
                if args.command == 'recover':
                    try:
                        result[role]['operation'] = compact_recovery.inspect(workspace, connection)
                    except DevError as error:
                        raise DevError(error.code, uncertain=True) from None
                else:
                    observed = connection.call('down', {}, timeout=180)
                    result[role]['nodeState'] = observed.get('state', 'unknown')
        if args.command == 'recover':
            current.update(uncertain=False, stage='inspected')
            state.atomic(home, session.SESSION, current)
            result.update(stage='inspected', uncertain=False)
        if clean:
            state.atomic(home, session.SESSION, {})
            return {'stage': 'removed', 'next': 'lsf run'}
    return result


def dispatch(args, terminal):
    command = args.command
    root = (args.state_root or cli.default_root()).absolute()
    if command in ('init', 'migrate') and args.state_root:
        require(not root.is_relative_to(args.project.absolute()), 'choose a private store outside the project')
    if command == 'client':
        from . import compact_client
        return compact_client.dispatch(args, cli._root(root), terminal)
    if command == 'version':
        return selections(root)
    if command == 'doctor':
        return doctor(root)
    if command == 'restore' and (args.receipt or args.inputs):
        require(args.receipt and args.inputs, 'supply both the trusted installer receipt and its inputs')
        receipt = args.receipt.absolute()
        record = decode(paths.read(receipt.parent, receipt.name, 16384))
        from .toolkit_versions import ensure_store
        return store.register(ensure_store(root), args.inputs.absolute(), record,
                              verifier=args.verifier, ssh=args.ssh_backend, frontend_manifest=args.frontend_manifest)
    if command == 'migrate':
        from . import compact_migration
        return compact_migration.migrate(args.project, root, destination=args.to, apply=args.apply,
                                          in_place=args.in_place, undo=args.undo)
    if command in ('new', 'init'):
        return scaffold(args, root)
    from . import compact_workspace
    from . import compact_web
    if command == 'web' and args.action in ('new', 'init'):
        return compact_web.create(args, root)
    if command == 'workspace' and args.action == 'new':
        return compact_workspace.new(args, root)
    directory = model.discover(args.project)
    require(not root.is_relative_to(directory), 'choose a private store outside the project')
    if command in ('update', 'rollback'):
        from . import compact_upgrade
        return compact_upgrade.dispatch(args, root, directory, terminal)
    if getattr(args, 'portable', False):
        require(not compact_web.detect(directory) and not compact_workspace.detect(directory),
                'portable tests need a standalone capsule')
        require(not getattr(args, 'list', False), 'use lsf test --list to see all project tests')
    if command == 'workspace' or compact_workspace.detect(directory):
        return compact_workspace.dispatch(args, root, directory, terminal)
    require(not (args.member or args.affected or args.all_members), 'member selection requires a workspace')
    if command == 'web' or compact_web.detect(directory):
        return compact_web.dispatch(args, root, directory, terminal)
    if command == 'state' and args.action == 'effects':
        from .compact_effects import select
        return select(root, directory, args)
    if command == 'state' and args.action == 'enable':
        from .compact_state import enable
        return enable(root, directory, args)
    if command == 'watch' or getattr(args, 'watch', False):
        from .compact_watch import Watch
        return Watch(root, directory, terminal, args).run()
    if getattr(args, 'build_only', False):
        command = 'build'
    if command in ('status', 'stop', 'logs', 'clean', 'recover'):
        return status(args, root, directory, terminal)
    if command == 'lock' and not args.check:
        return compact_edit.update_lock(root, directory, action=command, commit=args.apply)
    spec, pins = project.manifest(directory)
    installation = store.lookup(root, spec, pins)
    if command == 'library':
        from . import compact_library
        return compact_library.dispatch(args, root, directory, spec, pins, installation, terminal)
    if command == 'restore' and (args.libraries or args.registry):
        from . import compact_library
        compact_library.restore(root, directory, spec, pins, source=args.libraries,
                                registry=args.registry, offline=args.offline)
    view = project.resolve(directory, root)
    return application(args, terminal, root, directory, view, installation, command)


def application(args, terminal, root, directory, view, installation, command, *, controller_class=session.Session,
                boundary=None, check_inputs=None):
    """Run a fully selected member or standalone application using the same execution path."""
    from . import compact_api
    if command == 'access':
        from . import compact_access
        return compact_access.dispatch(args, root, directory, view, installation)
    if command == 'api':
        return compact_api.dispatch(args, terminal, view, installation, directory, root)
    if command == 'editor':
        from . import compact_editor
        return compact_editor.dispatch(args, view, directory, root, installation=installation,
                                       terminal=terminal, check=check_inputs)
    if command in ('validate', 'inspect', 'restore', 'lock'):
        compact_api.validate(view, installation)
    if command == 'restore':
        store.pin(root, directory, installation)
    if getattr(args, 'offline', False):
        require(installation['backend'] in ('linux', 'wsl2'), 'offline mode refuses remote backends')
    extra = None
    if command in ('test', 'review') and getattr(args, 'portable', False):
        from . import compact_portable
        extra = compact_portable.decision(view, installation)
    elif command in ('test', 'review') and getattr(args, 'native', False) and not getattr(args, 'list', False):
        from . import compact_native
        extra = compact_native.decision(view, installation)
    if command in ('review', 'inspect', 'validate', 'restore', 'lock') or getattr(args, 'list', False):
        result = describe(view, installation)
        if view.access:
            from . import compact_access
            result['access'] = compact_access.observe(view, store.project_home(root, directory), installation)['access']
        if view.libraries:
            result['libraries'] = view.libraries.summary()
        if view.surface:
            result.update(compact_api.summary(view))
        if getattr(args, 'wit', False):
            result['wit'] = view.files['app/wit/world.wit'].decode()
        if getattr(args, 'export', None):
            path = args.export.absolute()
            require(not path.is_relative_to(boundary or directory) and not path.is_relative_to(root),
                    'choose a new export outside the project and installation')
            require(not view.libraries or view.pins.library_origin == 'public' or args.include_private,
                    'add --include-private to export application-owned libraries to a trusted directory')
            view.export(path)
        if command == 'review':
            home = store.project_home(root, directory)
            provision = installation['backend'] == 'wsl2' and not (root / 'wsl.json').exists()
            choices = session.decisions(view, installation, execute=extra is None, provision=provision)
            if extra:
                choices.append(extra)
            result['decisions'] = [dict(d.request(home), approved=d.granted(home)) for d in choices]
        return result
    if command == 'ci':
        from . import compact_ci
        return compact_ci.dispatch(args, terminal, root, directory, view, installation)
    if command == 'package':
        from . import compact_package
        owner = controller_class(root, directory, view, ask=terminal.ask, progress=terminal.progress, execute=False)
        return compact_package.dispatch(args, root, directory, view, installation, terminal,
                                        boundary=boundary, check=owner.check_inputs)
    if command == 'state' or view.spec.template == 'counter':
        from . import compact_state
        return compact_state.dispatch(args, root, directory, view, installation, terminal, command)
    payload = session.arguments(view, args.operation, args.values, args.input) if command in ('run', 'invoke') else None
    names = getattr(args, 'names', [])
    require(not set(names) - {c['id'] for c in view.cases}, 'unknown test, run lsf test --list')
    terminal.progress(f'{view.spec.service} on {installation["backend"]} ({session.admission(view)})')
    if extra:
        require(extra.scope != 'native' or not names, 'native unit tests run the full package, omit scenario names')
        command = extra.scope
    controller = controller_class(root, directory, view, ask=terminal.ask, progress=terminal.progress,
                                 execute=command != 'build' and extra is None)
    controller.raw = getattr(args, 'raw', False)
    if controller.raw:
        require(not view.access, 'fixture values stay private, omit --raw')
        require(args.json and command in ('test', 'portable') and installation.get('frontendManifest'),
                'use lsf test --raw --json with the installed command')
    if extra:
        controller.decisions.append(extra)
    return controller.run(command, payload=payload, selection=names)


def human(result):
    if result.get('transfer') and 'fileCount' in result:
        print('Unsigned transfer', result['transfer'], result['fileCount'], 'files', result['bytes'], 'bytes')
        print('Checks', result['checks']['status'])
    if 'site' in result and 'routes' in result:
        from . import compact_web
        compact_web.show(result)
    if 'members' in result and 'workspace' in result:
        from .compact_workspace import show
        show(result)
        return
    if 'code' in result:
        print(result['code'].replace('-', ' ') if re.fullmatch('[a-z-]+', result['code']) else result['code'])
        if 'request' in result:
            print('  ' + result['request']['description'])
    for k in ('service', 'language', 'source', 'editor', 'profile', 'backend', 'admission', 'contract', 'stage',
              'system', 'architecture', 'frontendPython', 'helperPython', 'remote', 'lastFailure', 'outcome', 'commandId', 'attemptId'):
        if result.get(k):
            print(k[0].upper() + k[1:], str(result[k]))
    if 'count' in result:
        print('Current count', result['count'])
    if 'previousSources' in result:
        print('Existing code and tests remain at', result['previousSources'], 'and', result['previousTests'])
        print('The counter has a new application contract. Port your business rules before deployment.')
    if 'destinations' in result:
        for item in result['destinations']:
            print(item['kind'], item['provider'], item['binding'], item['attempts'], 'attempts over', item['ageMillis'], 'ms')
        print('No delivery grants are active. Recovery finds the original command. Delivery may repeat.')
    if 'mutation' in result:
        mutation = result['mutation']
        print('Operation', mutation['name'], 'adds', mutation['delta'],
              'with rejection' if mutation['reject'] else '', 'if empty' if mutation['empty'] else '')
    if 'disposition' in result:
        print('Operation', result['operation'], result['disposition'])
    if 'storage' in result:
        print('Protected local storage', result['storage']['description'])
    if result.get('grants'):
        print('Requested grants', ', '.join(result['grants']))
    for problem in result.get('incompatibilities', []):
        print('Source incompatible', problem)
    if result.get('origins'):
        for field in ('source', 'template', 'tenant', 'version', 'tests', 'api', 'recipe', 'backend'):
            print('  ', field, 'from', result['origins'][field])
    if result.get('limits'):
        print('Limits', ', '.join(k + '=' + str(v) for k, v in result['limits'].items() if v))
    for row in result.get('resources', ()):
        print('  ', row['path'], row['media'], 'from', row['source'])
    for row in result.get('access', ()):
        print('  ', row['name'], 'optional' if row['optional'] else 'required', row['scope'], row['status'],
              'import', row['imported'] if row['imported'] is not None else 'unobserved',
              'provider', row['provider'] or 'unobserved')
    if 'bindings' in result:
        for name in sorted(set(result['previous']) | set(result['bindings'])):
            print('  ', name, result['previous'].get(name, 'unset'), '->', result['bindings'].get(name, 'revoked'))
        print('Retire', result['retire'])
    if 'operatorRequest' in result:
        for row in result['operatorRequest']['requirements']:
            print('  ', row['contract'], row['operation'], row['scope'], row['profile'])
    if result.get('libraries'):
        lib = result['libraries']
        print('Library inputs', lib['origin'], lib['bytes'], 'bytes in', lib['objects'], 'objects')
        for label in ('direct', 'added', 'removed', 'resources', 'executables'):
            if lib.get(label):
                print(' ', label.capitalize(), ', '.join(lib[label]))
        for row in lib['packages']:
            print(' ', row['name'], row.get('version') or '', row.get('license') or 'license unknown')
        if lib['selection']:
            print('  Native selection', lib['selection'])
        print('  Keep an independent mirror or transfer for a cold clone. No executable or runtime grant is included.')
    if 'watch' in result:
        print('Watch', result['watch']['stage'], result['watch'].get('endpoint', ''))
    for diagnostic in result.get('diagnostics', ()):
        print(f"{diagnostic['path']}:{diagnostic['line']}:{diagnostic['column']} {diagnostic['message']}")
    if 'previousFiles' in result:
        print(result['previousFiles'], 'files ->', len(result['files']), 'and', result['previousBytes'],
              'bytes ->', result['bytes'], 'bytes')
        print('Keep the original. Rebuild and review the new package identity before deployment.')
    for k in ('files', 'languages', 'operations', 'runtimeImports'):
        if result.get(k):
            print(k[0].upper() + k[1:], ', '.join(result[k]))
    for k in ('active', 'pending', 'retiring'):
        if result.get(k):
            item = result[k]
            print(k.capitalize(), item['workspace'], item.get('nodeState', ''), '127.0.0.1', item['port'])
            if item.get('operation'):
                op = item['operation']
                title = 'Recovered operation' if op['state'] == 'recovered' else 'No pending operation'
                if op.get('id') and op['state'] != 'recovered':
                    title += '. Last recorded operation'
                print(title, *(op[k] for k in ('dependency', 'kind', 'id', 'category') if k in op))
    for row in result.get('toolkits', []):
        print(row['language'], row['profile'], row['version'], row['backend'])
    for row in result.get('cases', []):
        print('  ', row['name'], '(' + row['origin'] + ')')
    for row in result.get('decisions', []):
        print('  ', 'Approved' if row.get('approved') else 'Needs approval', row['description'])
    for item in result.get('toolkitChanges', []):
        print('  ', item['member'], item['from'], '->', item['to'], item['backend'], item['state'])
        for name, changes in item['changes'].items():
            if 'from' in changes:
                print('    ', name, 'changed')
            else:
                print('    ', name, len(changes), 'changes')
        print('    Review the exact inputs with --json')
    for key, change in result.get('changes', {}).items():
        print('  ', key, change['from'] or 'unset', '->', change['to'] or 'unset')
    if 'runtimeImports' in result:
        if result.get('origin'):
            print('Interface source', result['origin'])
        print('Runtime imports', ', '.join(result['runtimeImports']) or 'none')
    if 'previousContract' in result:
        print('Compared with', result['previousContract'])
    for signature in result.get('signatures', []):
        print('  ', signature)
    for operation, handler in result.get('handlers', {}).items():
        if operation != handler:
            print('  ', operation, 'uses', handler)
    if result.get('consumers'):
        print('Check tests', ', '.join(result['consumers']))
    if result.get('dependentMembers'):
        print('Called by', ', '.join(result['dependentMembers']))
    if 'comparison' in result:
        print('Compatibility', result['comparison']['classification'])
        for reason in result['comparison']['issues']:
            print('  ', reason['code'], str(reason.get('path', '')))
    if 'resolved' in result:
        print('Contract digest', result['resolved']['lock']['contractsDigest'])
    if 'wit' in result:
        print(result['wit'])
    if result.get('environment'):
        print('Environment', result['environment'])
        if result['environment'] == 'portable':
            print('Local Wasmtime test only. Run lsf test to check node admission and deployment.')
    for row in result.get('tests', []):
        print('  ', row['id'], row['status'], row.get('category', ''))
        if 'reproduce' in row:
            origin = row['origin'] + (':' + str(row['line']) if 'line' in row else '')
            print('    ', origin, 'expected', row['expected'], 'received', row['actual'])
            print('    ', row['reproduce'])
    if 'response' in result:
        for value in result['response']['values']:
            answer = value['ok'] if 'ok' in value else 'Application error: ' + str(value['err'])
            print(str(answer) if str(answer).isprintable() else ascii(answer))
    if result.get('next'):
        print('Next  ' + result['next'])


def normalize(argv):
    """Global options also work after a subcommand, before any literal --."""
    before, after = [], []
    items = iter(argv)
    for value in items:
        if value == '--':
            after.extend([value, *items])
            break
        if value in ('--json', '--no-prompt', '--affected', '--all'):
            before.append(value)
        elif value in ('--state-root', '--project', '--approve', '--member'):
            argument = next(items, None)
            if not argument or argument.startswith('--') or (value != '--approve' and value in before):
                raise public_options.Usage(message='Supply one value for ' + value)
            before.extend((value, argument))
        else:
            after.append(value)
    return before + after


def main(argv=None):
    raw = sys.argv[1:] if argv is None else argv
    try:
        args = parser().parse_args(normalize(raw))
    except public_options.Usage as error:
        result = error.result()
        if '--json' in public_options.split(raw)[0]:
            sys.stdout.buffer.write(encode({'schemaVersion': 'latent.app.result.v1',
                                           'command': error.command,
                                           **result}))
        else:
            print(result['error'] + '. Run ' + result['next'], file=sys.stderr)
        return error.code
    try:
        from .toolkit_versions import reader
        if args.command in ('doctor', 'version'):
            result = dispatch(args, Terminal(args))
        else:
            with reader((args.state_root or cli.default_root()).absolute()):
                result = dispatch(args, Terminal(args))
        status = 0 if result.get('passed', True) else 3
        if args.command in ('run', 'invoke', 'test', 'build'):
            result.setdefault('next', 'lsf test' if not status else 'lsf inspect')
    except DevError as exc:
        status = 5 if exc.uncertain else 4 if hasattr(exc, 'request') else 2
        code = exc.code
        next_step = 'lsf recover' if exc.uncertain else 'lsf inspect'
        if args.command == 'state' and args.action == 'add' and getattr(args, 'apply', False) and exc.uncertain:
            next_step = 'lsf state recover ' + args.name
        elif 'installation-root-substitution' in code:
            next_step = 'Restore the original distribution and storage mount. Keep the existing data and installation receipt.'
        elif args.command == 'client':
            next_step = 'lsf client lookup --key KEY --credential PATH' if exc.uncertain else 'lsf client inspect'
        elif args.command in ('update', 'rollback'):
            next_step = 'lsf ' + args.command + ' --json'
        elif hasattr(exc, 'request'):
            next_step = ('Review the build tool request and approve this command again for the same source'
                         if exc.request['scope'] == 'build-tools' else 'lsf review --json')
            if exc.request['scope'] in ('portable', 'native'):
                next_step = 'lsf review --' + exc.request['scope'] + ' --json'
        elif args.command == 'recover' and re.fullmatch('use lsf state recover [a-z][a-z0-9-]{0,47}', code):
            next_step = code[4:]
        elif exc.uncertain:
            next_step = 'Free this workspace port and run lsf recover' if code == 'loopback-port-in-use' else 'lsf recover'
        elif 'access' in code or 'capabilit' in code:
            next_step = 'lsf access plan'
        elif 'libraries missing' in code:
            next_step = 'lsf library restore --from PACK'
        elif 'library inputs changed' in code:
            next_step = 'lsf library resolve'
        elif code == 'toolkit-busy':
            next_step = 'Wait for the other install or restore to finish and retry.'
        elif 'toolkit' in code or 'selection absent' in code or 'tools missing' in code:
            next_step = 'lsf restore'
        elif code in (state.WORKSPACE_LIMIT, state.WSL_LIMIT):
            next_step = 'All workspace slots are in use. ' + state.CAPACITY_HELP
        elif code == 'loopback-port-in-use':
            next_step = 'Another process is using this workspace port. Retry when the port is free. Your data is retained.'
        elif 'workspace' in code or 'node' in code or 'port' in code:
            next_step = 'lsf status'
        result = {'code': code, 'uncertain': exc.uncertain, 'next': next_step}
        if hasattr(exc, 'request'):
            result['request'] = exc.request
        if exc.diagnostics:
            result['diagnostics'] = exc.diagnostics
    except KeyboardInterrupt:
        status, result = 130, {'code': 'interrupted', 'next': 'lsf recover'}
    except (OSError, KeyError, TypeError, ValueError):
        status, result = 2, {'code': 'invalid-or-unavailable-input', 'next': 'lsf doctor'}
    if args.json:
        sys.stdout.buffer.write(encode({'schemaVersion': 'latent.app.result.v1', 'command': args.command,
                                       'ok': status == 0, **result}))
    else:
        human(result)
    return status
