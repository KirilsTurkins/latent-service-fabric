"""Install one private transaction node. Boot, publication, grants and data are separate choices."""
from __future__ import annotations

import time

from . import compact_revisions, compact_session as session, compact_store as store, foreground, state
from .common import DevError, decode, digest, encode, require


def register(commands):
    group = commands.add_parser('state', help='inspect, run or recover a retained local counter')
    actions = group.add_subparsers(dest='action', required=True)
    effects = actions.add_parser('effects', help='preview inspected aggregate or Order Draft destinations')
    from pathlib import Path
    effects.add_argument('--event-inspection', type=Path)
    effects.add_argument('--http-inspection', type=Path)
    effects.add_argument('--clear', action='store_true')
    effects.add_argument('--apply', action='store_true')
    effects.add_argument('--offline', action='store_true')
    transition = actions.add_parser('enable', help='preview opting an existing capsule into a counter contract')
    transition.add_argument('--apply', action='store_true')
    transition.add_argument('--schema', help='optional authored counter schema TOML within the project')
    transition.add_argument('--offline', action='store_true')
    for action in ('plan', 'start', 'read', 'add', 'recover', 'remove'):
        command = actions.add_parser(action)
        command.add_argument('--offline', action='store_true')
        if action in ('add', 'recover'):
            command.add_argument('name', help='a stable name for this single operation')
        if action == 'add':
            command.add_argument('delta', type=int, nargs='?', default=1)
            command.add_argument('--reject', action='store_true', help='exercise a durable business rejection')
            command.add_argument('--only-if-empty', action='store_true')
        if action in ('remove', 'add'):
            command.add_argument('--apply', action='store_true')


def storage(view, installation):
    binding = decode(view.files['app/transaction-binding.json'])
    return store.Decision('storage',
        'Retain the counter and recovery log in a private local store across stops and rebuilds',
        {'service': view.spec.service, 'namespace': binding['namespace'], 'schema': binding['stateSchema'],
         'installation': installation['receipt'], 'backend': installation['backend'], 'dispatch': []})


def remove(root, home, view, installation, apply, terminal):
    with state.lock(home):
        current = session.load(home)
        items = [current[k] for k in ('active', 'pending') if current.get(k)]
        require(len(items) == 1 and items[0].get('persistent') and not current.get('retiring'),
                'select a single retained counter')
        item = items[0]
        require(not current.get('uncertain') and not item.get('original'), 'recover outstanding work before removal')
        require(item['persistent'] == storage(view, installation).inputs, 'counter owner or schema changed')
        decision = store.Decision('remove-state', 'Permanently remove this local counter, results and recovery log',
                                  {'workspace': item['workspace'], 'storage': item['persistent']})
        if not apply:
            return {'stage': 'retained', 'decisions': [decision.request(home)], 'next': 'lsf state remove --apply'}
        decision.confirm(home, ask=terminal.ask, check=lambda: require(current == session.load(home), 'state changed'),
                         duration=1)
        compact_revisions.remove(root, item)
        state.atomic(home, session.SESSION, {})
        return {'stage': 'local counter removed'}


class Counter(session.Session):
    def call(self, operation, arguments, timeout=330):
        self.check()
        return self.connection.call(operation, arguments, timeout=timeout)

    def operator(self, step, **kwargs):
        with self.step('counter-' + step):
            return self.call('prepare-test', {'counter': {'step': step, 'consent': True, **kwargs}})

    def checkpoint(self, marker, **updates):
        self.item.update(counter=marker, **updates)
        self.save('counter-' + marker)

    def stop(self):
        down = self.connection.call('down', {}, timeout=180)
        require(down['state'] == 'stopped' and down.get('dataRetained') is True
                and (down.get('reaped') or 'reaped' not in down and 'pid' not in down),
                'confirm clean stop and retained data')

    def up(self):
        result = self.call('up', {})
        require(result['readiness']['authenticated'], 'counter node not ready')

    def configure(self):
        item = self.item
        schema = item['persistent']['schema']
        if not item.get('counter'):
            self.operator('configure', schema=schema)
            self.checkpoint('configured')
        if item['counter'] == 'configured':
            info = self.call('prepare-test', {'consent': True, 'admission': 'signed-fixture'})
            require(info['signing']['source'] == item['build']['source'], 'different signed source')
            self.checkpoint('signed', expires=info['signing']['expiresAtUnixSeconds'], configured=True,
                            signed=self.view.identity)
        if item['counter'] == 'signed':
            self.call('install', {'prepareStateRoots': True})
            self.checkpoint('protected')
        if item['signed'] != self.view.identity or time.time() + 60 >= item['expires']:
            require(item['counter'] == 'ready', 'finish the original reviewed counter setup first')
            self.stop()
            info = self.operator('refresh', schema=schema, publication=item['publication'])
            self.checkpoint('protected', signed=self.view.identity, expires=info['expiresAtUnixSeconds'])

    def publish(self):
        item = self.item
        if item['counter'] == 'protected':
            self.up()
            result = self.call('deploy', {'publishOnly': True})
            require(result['componentDigest'] == item['build']['artifacts']['component'] and not result['deployed'],
                    'different counter publication')
            self.stop()
            self.checkpoint('published', publication=result['publication'])
        publication = item['publication']
        if item['counter'] == 'published':
            self.operator('review', publication=publication)
            self.checkpoint('reviewed')
        if item['counter'] == 'reviewed':
            self.up()
            proposal = self.operator('plan', publication=publication)
            plan = proposal['plan']
            require(not proposal['changesApplied'] and digest(encode(plan)) == proposal['reviewSha256']
                    and plan['namespace']['stateSchema'] == item['persistent']['schema']
                    and all(not any(k.startswith('deferred') for k in op) for op in plan['operations']),
                    'state scope changed, review before continuing')
            names = [entry['id'] for entry in plan['grants']]
            decision = store.Decision('state-access', 'Grant this signed counter access to its local state and '
                'required runtime services (' + ', '.join(names) + ')',
                {'publication': publication, 'schema': plan['namespace']['stateSchema'],
                 'grants': names, 'plan': proposal['reviewSha256'], 'workspace': item['workspace']})
            decision.confirm(self.home, ask=self.ask, check=self.check, duration=3600)
            self.operator('grant', publication=publication, reviewSha256=proposal['reviewSha256'])
            deployed = self.call('deploy', {})
            require(deployed['buildKey'] == item['build']['buildKey'] and deployed['publication'] == publication,
                    'counter deployment changed')
            self.stop()
            self.checkpoint('deployed', deployment=deployed, grants=names, namespace=plan['namespace'])
        if item['counter'] == 'deployed':
            self.operator('activate', publication=publication)
            self.checkpoint('ready' if item.get('created') else 'management')
        if item['counter'] == 'management':
            decision = store.Decision('namespace', 'Create the first local counter namespace with 64 keys, '
                '4 MiB of state and 64 retained results', {'workspace': item['workspace'],
                'service': self.view.spec.service, 'limits': item['namespace'], 'publication': publication})
            decision.confirm(self.home, ask=self.ask, check=self.check, duration=1800)
            self.up()
            result = self.operator('create', publication=publication)
            require(result['audited'] and result['stateSchema'] == item['persistent']['schema'],
                    'counter creation unconfirmed')
            self.stop()
            self.checkpoint('ready', created=result['operationId'])
        self.up()

    def execute_request(self, request):
        item = self.item
        if item.get('original'):
            require(request == {'method': 'recover', 'name': item['original']},
                    'recover the original operation with lsf state recover ' + item['original'])
        if request['method'] == 'add':
            item['original'] = request['name']
            self.save('original')
        expected = {k: item['build'][k] for k in ('recipe', 'source')}
        response = self.call('test', {'expectedProject': expected, 'counter': request})
        if request['method'] in ('recover', 'add'):
            require(response['operation'] == request['name'], 'counter recovery name changed')
            item.pop('original', None)
            self.save('settled', uncertain=False)
        return response

    def serve(self, request):
        with state.lock(self.home):
            self.data = session.load(self.home)
            owner = storage(self.view, self.installation).inputs
            for role in ('pending', 'active', 'retiring'):
                item = self.data.get(role) or {}
                require(not item.get('persistent') or item['persistent'] == owner, 'restore the original counter '
                        'identity and schema, then migrate into a separately reviewed installation')
                require(not item.get('original') or request == {'method': 'recover', 'name': item['original']},
                        'recover the original mutation first')
            self.approve()
            self.prepare()
            item = self.item
            item['persistent'] = owner
            self.save('reserved')
            state.atomic(self.home, 'pin.json', {k: self.installation[k] for k in (
                'language', 'profile', 'bundle', 'version', 'backend')})
            result = {'service': self.view.spec.service, 'workspace': item['workspace'],
                      'backend': self.installation['backend'], 'timingsMillis': self.timings}
            with foreground.lease(self.connection) as alive, state.lock(self.ws, 'foreground.lock'):
                if request['method'] != 'recover':
                    result['build'] = self.compile()
                    if not self.execute:
                        return result
                else:
                    require(item.get('created'), 'no durable operation exists for this project')
                alive()
                try:
                    if request['method'] != 'recover':
                        self.configure()
                        self.publish()
                        self.promote()
                    else:
                        self.up()
                    alive()
                    result.update(self.execute_request(request))
                    if getattr(self, 'checking', False):
                        self.record_checks('counter-read', True, 1)
                    result.update(stage='retained', grants=item['grants'], passed=True)
                except (DevError, KeyboardInterrupt, OSError) as exc:
                    self.save('interrupted', uncertain=bool(item.get('original')) or getattr(exc, 'uncertain', False))
                    raise
                finally:
                    self.stop()
                self.save('stopped', uncertain=False)
            return result


def dispatch(args, root, directory, view, installation, terminal, command):
    require(view.spec.template == 'counter', 'select the counter template for broker-free state')
    action = args.action if command == 'state' else command
    home = store.project_home(root, directory, create=True)
    if action == 'plan':
        return {'service': view.spec.service, 'storage': storage(view, installation).request(home),
                'operations': ['read', 'add', 'recover'], 'grants': list(view.descriptor['transactionProfile']['policies']),
                'dispatch': [], 'next': 'lsf state start'}
    if action == 'remove':
        return remove(root, home, view, installation, args.apply, terminal)
    require(action in ('start', 'read', 'run', 'build', 'test', 'add', 'recover'), 'use lsf state read or add')
    require(not getattr(args, 'values', ()) and not getattr(args, 'operation', None) and not getattr(args, 'input', None),
            'lsf run reads the counter, use lsf state add for a command')
    require(not getattr(args, 'native', False) and not getattr(args, 'names', []),
            'lsf test only queries existing state, select an explicit named mutation with lsf state add')
    request = {'method': 'read'}
    if action in ('add', 'recover'):
        from .counter_transactions import name
        request = {'method': action, 'name': name(args.name)}
    if action == 'add':
        require(0 <= args.delta < 2**32, 'delta must be a nonnegative u32')
        request.update(delta=args.delta, reject=args.reject, empty=args.only_if_empty)
        if not args.apply:
            return {'stage': 'preview', 'service': view.spec.service, 'mutation': request,
                    'next': 'repeat with --apply to submit this named command once'}
        request.update(consent=True)
    driver = Counter(root, directory, view, execute=action != 'build', ask=terminal.ask, progress=terminal.progress)
    driver.checking = action == 'test'
    return driver.serve(request)


def enable(root, directory, args):
    """Keep the original handlers, API and cases intact while switching the active contract."""
    from . import compact_edit, compact_languages, compact_model as model, compact_project as project, paths
    home = store.project_home(root, directory, create=True)
    old = model.Spec.load(paths.read(directory, model.MANIFEST))
    current = session.load(home)
    require(not current.get('pending') and not current.get('uncertain') and not current.get('retiring'),
            'recover the original operation before changing profiles')
    require(not (current.get('active') or {}).get('persistent'), 'state is already retained here')
    journal = state.load(home, compact_edit.JOURNAL) if (home / compact_edit.JOURNAL).exists() else {}
    resume = journal.get('pending') and journal.get('action') == 'enable-counter'
    backup = 'before-counter.json'
    if resume:
        original = state.load(home, backup)
        old = model.Spec.load(original['manifest'].encode())
        before = original['lock'].encode()
        raw = original['manifest'].encode()
    else:
        raw = paths.read(directory, model.MANIFEST)
        before = paths.read(directory, model.LOCK)
    pins = model.Pins.load(before, old)
    require(old.profile == 'standard' and old.tenant == 'examples' and not pins.dependencies,
            'the counter uses the examples tenant and an independent dependency selection, use a separate project')
    target = model.Spec(old.name, old.language, 'counter', source='counter', version=old.version,
                        tests='tests/counter.toml', state_schema=args.schema)
    target.render()
    require(old.source.split('/')[0] != target.source and old.tests != target.tests,
            'the counter destination overlaps existing application inputs')
    kit = store.select(root, target)
    require((kit.pins.version, kit.pins.source) == (pins.version, pins.source),
            'select matching transaction tools before enabling state')
    files = kit.scaffold(target)
    native = compact_languages.NATIVE.get(target.language, ())
    for name in native:
        require(compact_edit.inspect_path(directory, name) == files.get(name),
                f'{name} needs a separate native dependency review')
    if target.state_schema:
        files[target.state_schema] = paths.read(directory, target.state_schema)
    view = project.expand(target, kit, files)
    changes = {name: (None, data) for name, data in files.items()
               if name.startswith(target.source + '/') or name == target.tests}
    if not resume:
        require(not (directory / target.source).exists() and not (directory / target.tests).exists(),
                'choose an empty counter source directory and tests/counter.toml')
    changes[model.LOCK] = (before, files[model.LOCK])
    changes[model.MANIFEST] = (raw, files[model.MANIFEST])
    if args.apply:
        if not resume:
            state.atomic(home, backup, {'manifest': raw.decode(), 'lock': before.decode()})
        compact_edit.apply(directory, home, changes, action='enable-counter')
        require(project.manifest(directory) == (target, kit.pins), 'counter profile changed during conversion')
    return {'service': target.service, 'stage': 'enabled' if args.apply else 'compatibility plan',
            'files': sorted(changes), 'previousSources': old.source, 'previousTests': old.tests,
            'contract': decode(view.files['app/capsule-project.json'])['world'],
            'operations': ['query', 'update', 'scan'], 'dispatch': [],
            'next': 'lsf state plan' if args.apply else 'lsf state enable --apply'}
