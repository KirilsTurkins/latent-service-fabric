"""Small web projects. Browser output and API code have separate build identities."""
from __future__ import annotations

import os
import secrets
import time

from . import (compact_edit as edit, compact_model as model, compact_project as project, compact_session as session,
               compact_store as store, compact_watch as watch, paths, state, web_capture, web_project, web_session)
from .common import DevError, integer, require

CHANGE = 'web-refresh.json'


def register(sub):
    web = sub.add_parser('web', help='Serve a site with an optional TypeScript API on local LSF ingress')
    actions = web.add_subparsers(dest='action', required=True)
    for name in ('new', 'init', 'plan', 'serve', 'refresh', 'status', 'recover'):
        parser = actions.add_parser(name, allow_abbrev=False)
        if name == 'new':
            parser.add_argument('name')
        if name == 'init':
            parser.add_argument('--name')
            parser.add_argument('--site', help='existing public output relative to the project')
        if name in ('new', 'init'):
            parser.add_argument('--api', action='store_true', help='include the local status API')
        if name in ('init', 'refresh', 'recover'):
            parser.add_argument('--apply', action='store_true')
        if name in ('plan', 'serve', 'recover'):
            parser.add_argument('--port', type=int)


def detect(directory):
    raw = paths.read(directory, model.MANIFEST, model.MAX_MANIFEST)
    return 'site' in model.parse(raw, model.MANIFEST)


def create(args, root):
    where = args.project.absolute()
    if args.action == 'new':
        name = model.label(args.name)
        destination = where / name
        require(not root.is_relative_to(destination), 'keep installed tools outside the site')
        site, files = web_project.starter(root, name, api=args.api)
        project.create(destination, files)
        applied = True
    else:
        destination = where
        require(not root.is_relative_to(where), 'keep installed tools outside the site')
        output = web_capture.discover(where, args.site)
        site, files = web_project.starter(root, args.name or where.name, output, existing=True, api=args.api)
        require(not os.path.lexists(where / 'latent.project.json'), 'use a separate directory for the website')
        from . import author_tree
        author_tree.boundary(where)
        author_tree.visible(where, files)
        public = web_capture.assets(where / output)
        require(site.entry[1:] in public, 'missing entry document')
        for path in files:
            require(edit.inspect_path(where, path) is None, f'{path} already exists')
        if args.api:
            require(not os.path.lexists(where / 'api'), 'api/ already exists, preserve it and create an API project in a separate directory')
        applied = args.apply
        if applied:
            edit.apply(where, store.project_home(root, where, create=True),
                       {path: (None, raw) for path, raw in files.items()}, action='web-init', recoverable=True)
    return {'site': site.package, **site.plan(), 'directory': str(destination), 'applied': applied,
            'files': sorted(files), 'configurationBytes': sum(len(files[k]) for k in (model.MANIFEST, model.LOCK)),
            'next': ('lsf web plan' if args.action == 'init' else f'cd {site.name} && lsf web serve')
                    if applied else 'lsf web init --apply'}


def load(root, directory):
    home = store.project_home(root, directory)
    index = int(home.name[-6:], 16)
    return web_project.Application.load(root, directory, fixture_port=18000 + index % 10000)


def refresh(home, owner, terminal):
    with state.lock(home):
        lease = state.load(home, watch.WATCH)
        require(lease.get('running') and lease.get('stage') in ('ready', 'retained')
                and lease.get('webPort') == owner.port, 'start lsf web serve first')
        require(not session.load(home).get('uncertain'), 'stop and inspect the original route set before continuing')
        require(lease['serving'] != owner.view.identity, 'this revision is already serving')
        owner.approve()
        request = {'generation': lease['generation'], 'prior': lease['serving'], 'revision': owner.view.identity,
                   'id': secrets.token_hex(16), 'expires': int(time.time()) + 300}
        state.atomic(home, CHANGE, request)
    return {'stage': 'approved', 'revision': request['revision'], 'next': 'lsf web status'}


class Server:
    def __init__(self, owner, terminal):
        self.home, self.terminal = owner.home, terminal
        self.generation = secrets.token_hex(16)
        self.live = None
        self.last = None

    def publish(self, stage, **detail):
        item = self.live.owner.item
        value = {'stage': stage, 'serving': item['identity'], 'endpoint': item['routes']['url'],
                 'webPort': item['webPort'], **detail}
        state.atomic(self.home, watch.WATCH, {'running': stage != 'stopped', 'generation': self.generation, **value})
        watch.event(self.terminal, **value)

    def advance(self):
        if not (self.home / CHANGE).exists():
            return
        request = state.load(self.home, CHANGE)
        if request['generation'] != self.generation or request['id'] == self.last:
            return
        self.last = request['id']
        with state.lock(self.home):
            current = self.live.owner
            try:
                require(request['prior'] == current.item['identity'] and request['expires'] >= time.time(),
                        'stale-web-refresh')
                application = load(current.root, current.directory)
                require(request['revision'] == application.view.identity, 'source changed, review a new web refresh')
                candidate = web_session.Owner(current.root, current.directory, application, current.port, self.terminal)
                candidate.ask = lambda _: False
                self.publish('preparing', revision=request['revision'])
                self.live = candidate.start(self.live)
            except (OSError, DevError, ValueError) as exc:
                if not self.live.started:
                    raise
                self.publish('retained', code=getattr(exc, 'code', 'refresh-failed'),
                             next='lsf web status')
            else:
                self.publish('ready', **{key: candidate.result()[key] for key in ('reusedApi', 'reusedSite')})

    def run(self, owner):
        with state.lock(self.home, 'watch.lock'):
            with state.lock(self.home):
                self.live = owner.start()
            try:
                self.publish('ready')
                while True:
                    if ((self.home / watch.STOP).exists() and
                            state.load(self.home, watch.STOP)['generation'] == self.generation):
                        break
                    self.live.alive()
                    require(time.time() < self.live.owner.item['expires'], 'website trust expired, review a new session')
                    self.advance()
                    time.sleep(0.35)
            except KeyboardInterrupt:
                pass
            finally:
                self.live.close()
                with state.lock(self.home):
                    current = session.load(self.home)
                    if current.get('stage') == 'serving':
                        state.atomic(self.home, session.SESSION, {**current, 'stage': 'stopped'})
                    self.publish('stopped')
        return {'stage': 'stopped', 'next': 'lsf web serve'}


def dispatch(args, root, directory, terminal):
    from . import compact_cli
    action = args.action if args.command == 'web' else args.command
    if action in ('status', 'stop', 'logs', 'clean'):
        return compact_cli.status(args, root, directory, terminal)
    require(action in ('plan', 'review', 'inspect', 'restore', 'build', 'test', 'run', 'serve', 'refresh', 'recover', 'package'),
            'use lsf web plan or lsf web serve for a website')
    require(not any(getattr(args, name, None) for name in (
        'native', 'list', 'values', 'watch', 'operation', 'input', 'names', 'build_only', 'raw', 'libraries', 'registry')),
        'use lsf web refresh --apply for reviewed website changes')
    home = store.project_home(root, directory)
    current = session.load(home)
    previous = current.get('active') or {}
    target = (current.get('pending') or previous) if action == 'recover' else previous
    port = getattr(args, 'port', None)
    if port is None:
        port = target.get('webPort', 30000 + int(home.name[-6:], 16) % 12000)
    integer(port, 1024, 65535)
    app = load(root, directory)
    require(not app.site.fixture or app.view.access.fixtures['http']['port'] != port, 'pick a different ingress port')
    installation = store.lookup(root, app.view.spec, app.view.pins)
    if action in ('plan', 'inspect', 'review', 'restore') or (action == 'refresh' and not args.apply):
        options = web_session.choices(app, installation, port, execute=True,
            provision=installation['backend'] == 'wsl2' and not (root / 'wsl.json').exists())
        return {**app.describe(previous), 'port': port, 'backend': installation['backend'],
                'decisions': [dict(d.request(home), approved=d.granted(home)) for d in options],
                'next': 'lsf web refresh --apply' if action == 'refresh' else 'lsf web serve'}
    owner = web_session.Owner(root, directory, app, port, terminal, execute=action != 'build')
    if action == 'package':
        from . import compact_package
        return compact_package.dispatch(args, root, directory, app.view, installation, terminal,
                                        check=owner.check_inputs)
    if action == 'refresh':
        return refresh(home, owner, terminal)
    if action in ('run', 'serve'):
        return Server(owner, terminal).run(owner)
    with state.lock(home, 'watch.lock'), state.lock(home):
        if action == 'recover':
            owner.data = current
            require(current == session.load(home), 'web session changed')
            owner.approve()
            return owner.recover(getattr(args, 'apply', False))
        live = owner.start()
        if live is None:
            return {**owner.result(), 'stage': 'built', 'next': 'lsf web serve'}
        try:
            owner.record_checks('web-ingress', owner.report['ready'], 3 if app.api_id else 2)
            return {**owner.result(), 'stage': 'tested', 'passed': owner.report['ready'], 'next': 'lsf web serve'}
        finally:
            live.close()
            owner.save('stopped')


def show(result):
    print('Site', result['site'], result.get('exposure', ''), result.get('port', ''))
    for row in result['routes']:
        print('  ', row['method'], row['path'], '->', row['handler'], ' fallback', row['fallback'],
              ', '.join(row['access']))
    if 'siteChanged' in result:
        print('  Assets', 'build' if result['siteChanged'] else 'reuse',
              ' API', 'build' if result['apiChanged'] else 'unchanged')
        print('  Public assets', result['assetBytes'], 'bytes. Handlers', result['handlerBytes'], 'bytes.')
    print('  LSF configuration', result['configurationBytes'], 'bytes')
