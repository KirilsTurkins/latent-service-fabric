"""One foreground session for a compact application on a disposable node."""
from __future__ import annotations

import base64
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import socket
import time

from . import (build_client, candidate_setup, candidate_workspace, cli, compact_project as project,
               compact_recovery, compact_revisions,
               compact_store as store, compact_tests, foreground, paths, state, tool_install)
from .common import DevError, MAX_DEPLOY_SECONDS, decode, digest, encode, require, timing

PROVIDER_FREE = ('c', 'rust')
SESSION = 'session.json'


def admission(view):
    if view.spec.profile != 'standard' or getattr(view, 'access', None):
        return 'signed-fixture'
    return 'trusted-local' if view.spec.language in PROVIDER_FREE else 'signed-fixture'


def decisions(view, installation, *, execute, provision):
    scope = store.approval_scope(view, installation)
    backend = installation['backend']
    choices = []
    if provision:
        choices.append(store.Decision('distribution', 'Import the verified private WSL2 distribution',
                                      {'helper': installation['helper'], 'selection': installation['receipt']}))
    remote = backend in ('ssh', 'devcontainer')
    if remote:
        choices.append(store.Decision('remote', 'Contact the configured SSH host and transfer private project inputs',
                                      {'host': installation['sshDigest'], 'helper': installation['helper']}))
    choices.append(store.Decision('workspace',
        f'Install and retire disposable {backend} workspaces for this project'
        + (' with private Linux users' if backend == 'wsl2' else ''),
        {k: scope[k] for k in ('backend', 'helper', 'remote', 'runtime', 'toolkit')}))
    action = (f'Assemble static files for {view.spec.service} without a guest compiler' if view.spec.profile == 'site'
              else f'Build {view.spec.service} with the verified {view.spec.language} recipe')
    choices.append(store.Decision('build', action, scope))
    if execute:
        policy = admission(view)
        text = ('Create expiring signed test fixtures for reviewed builds' if policy == 'signed-fixture'
                else 'Allow provider-free trusted-local tests')
        choices.append(store.Decision('fixture', text + ' on a private loopback node', {**scope, 'admission': policy}))
    if execute and getattr(view, 'access', None):
        choices.append(view.access.decision(view, installation))
    if execute and view.spec.template == 'counter':
        from .compact_state import storage
        choices.append(storage(view, installation))
    return choices


def port():
    with socket.socket() as sock:
        if os.name == 'nt':
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def arguments(view, operation=None, values=None, fixture=None):
    """Only allow ordinary request/reply calls. A transaction has a separate owner."""
    require(view.spec.profile == 'standard', 'use an explicit transaction query or command')
    operations = {c['function']: c for c in reversed(view.cases) if not compact_tests.automatic(c)}
    declared = [m.name for m in view.surface.methods] if view.surface else list(operations)
    require(operation in declared or (operation is None and len(declared) == 1),
            'select a public operation with --operation')
    name = operation or declared[0]
    case = operations.get(name)
    if not case:
        require(view.surface and (not view.surface.operation(name).args or values or fixture is not None),
                'provide arguments for the selected operation, it has no example case')
        case = {'function': name, 'contract': view.surface.contract, 'service': view.spec.service,
                'mediaType': 'application/vnd.latent.wit-values.v1+json'}
    require(not (values and fixture is not None), 'choose arguments or --input')
    params, _ = (view.surface.operation(case['function']).types if view.surface else
                 compact_tests.SIGNATURES[view.spec.template])
    if fixture is not None:
        fixture = fixture.absolute()
        args = decode(paths.read(fixture.parent, fixture.name, 1048576), 1048576)
    elif values:
        require(len(params) == len(values), 'wrong argument count, see lsf inspect')
        args = []
        for value, expected in zip(values, params):
            if expected is str:
                args.append(value)
            elif expected is bool:
                require(value in ('true', 'false'), 'use true or false')
                args.append(value == 'true')
            else:
                require(value.isascii() and value.isdecimal() and len(value) <= 10, 'expected a WIT unsigned integer')
                args.append(int(value))
    else:
        args = decode(view.files[case['input']]) if 'input' in case else []
    require(type(args) is list and len(args) == len(params)
            and all(compact_tests.check_type(x, t) for x, t in zip(args, params)), 'invalid operation arguments')
    return {**{k: case[k] for k in ('function', 'service', 'contract', 'mediaType')},
            'input': base64.b64encode(compact_tests.payload(args)).decode()}


def load(home):
    return state.load(home, SESSION) if (home / SESSION).exists() else {}


def stopped(status, *, allow_idle=False):
    """A refused first start can leave an installed workspace without a child to reap."""
    idle = (allow_idle and status.get('dataRetained') is True
            and 'reaped' not in status and 'pid' not in status)
    return status.get('state') == 'stopped' and (status.get('reaped') is True or idle)


def expected_workspace(root, item, installation):
    """Check local ownership and build the complete expected backend status."""
    name = item['workspace']
    require(name.startswith('test-') and item['selection'] == installation['receipt'], 'workspace selection changed')
    ws, connection = compact_revisions.open_workspace(root, item)
    require(not (ws / 'purged.json').exists() and state.setup_stage(ws) == 'complete',
            'workspace no longer available, inspect lsf status')
    args = store.options(installation, workspace=name, port=item['port'], reopen=True)
    config = connection.config
    require(config['helperSha256'] == installation['helper']
            and (config['kind'] == installation['backend'] or
                 (config['kind'], installation['backend']) == ('ssh', 'devcontainer')), 'different backend')
    if config['kind'] == 'ssh':
        require(digest(encode(config)) == installation['sshDigest'], 'remote configuration has changed')
    intent = candidate_workspace.intent(ws, config, args)
    require(intent['claim'] == state.load(ws, state.CANDIDATE_SETUP)['claim'], 'unexpected workspace owner')
    compiler = tool_install.selection(state.load(ws, 'tool-selection.json'))
    claim = digest(encode(connection.context)) if item.get('host') else intent['claim']
    require(compiler['bundle'] == installation['bundle'][7:], 'workspace installation changed')
    expected = {'tools': compiler, 'compilerManifestSha256': installation['manifest'],
                'releaseManifestSha256': installation['origin']['runtime'], 'bind': '127.0.0.1:' + str(item['port'])}
    return ws, connection, claim, expected


def verify_workspace(root, item, installation, *, command=None):
    """Reopen by exact reservation, WSL owner, runtime, helper and compiler."""
    ws, connection, claim, expected = expected_workspace(root, item, installation)
    if command is not None and connection.config['kind'] in ('linux', 'wsl2'):
        from . import helper_channel
        backend = connection.backend if item.get('host') else connection
        command.enter_context(helper_channel.connect(backend))
    installed = connection.call('status', {'candidateSetup': claim}, timeout=180)
    require(installed == expected, 'workspace installation changed')
    return ws, connection


def purge(root, workspace):
    args = cli.parser().parse_args(['--state-root', str(root), 'dev', 'purge', '--workspace', workspace,
                                    '--confirm-workspace', workspace])
    cli.dispatch(args)


class Session:
    def __init__(self, root: Path, directory: Path, view: project.View, *, ask, progress, execute=True):
        self.root, self.directory, self.view = root, directory, view
        self.installation = store.lookup(root, view.spec, view.pins)
        if view.surface:
            from . import compact_api
            compact_api.validate(view, self.installation)
        self.home = store.project_home(root, directory, create=True)
        self.ask, self.progress = ask, progress
        self.execute = execute
        self.provision = self.installation['backend'] == 'wsl2' and not (root / 'wsl.json').exists()
        self.decisions = decisions(view, self.installation, execute=execute, provision=self.provision)
        self.timings = {}
        self.unchanged = None
        self.node_started = False
        self.command = None
        self.resume_helper = None

    def check_inputs(self):
        require(store.project_home(self.root, self.directory) == self.home and
                store.lookup(self.root, self.view.spec, self.view.pins) == self.installation,
                'project location or toolkit changed during review')
        record, _ = project.observe(self.directory, self.view.spec, self.view.pins, self.root)
        require(record['identity'] == self.view.authored, 'source changed, review the current revision')

    def check(self):
        self.check_inputs()
        require(self.unchanged is None or self.unchanged(), 'guest-build-superseded')
        require(all(d.granted(self.home) for d in self.decisions), 'approval expired, run lsf review')

    def approve(self):
        if self.view.access:
            from .compact_requirements import incompatible
            conflicts = incompatible(self.view)
            require(not conflicts, 'source-incompatible access: ' + ', '.join(conflicts))
            if self.execute:
                self.view.access.ready()
        for d in self.decisions:
            d.confirm(self.home, ask=self.ask, check=self.check_inputs, duration=3600 if d.scope in ('fixture', 'access', 'portable') else 86400)
        self.check()

    def save(self, stage=None, **changes):
        if stage:
            self.data['stage'] = stage
        self.data.update(changes)
        state.atomic(self.home, SESSION, self.data)

    @contextmanager
    def step(self, action):
        self.progress(action)
        self.save(action)
        started = time.monotonic()
        try:
            yield
        finally:
            self.timings[action] = round((time.monotonic() - started) * 1000)
            timing(action, started)

    def needs_fresh(self, item):
        if item and item.get('persistent'):
            require(self.view.spec.template == 'counter' and item['selection'] == self.installation['receipt'],
                    'retained state requires its original toolkit, migrate before changing its identity')
            return False
        if not item or item['selection'] != self.installation['receipt']:
            return True
        if not item.get('configured'):
            return False
        return (item['admission'] != admission(self.view) or item.get('identity') != self.view.identity
                or item['admission'] == 'signed-fixture' and time.time() + 60 >= item['expires'])

    def prepare(self):
        active, pending = self.data.get('active'), self.data.get('pending')
        if self.data.get('retiring'):
            self.retire()
        if pending and compact_revisions.unallocated(self.root, pending):
            self.save(pending=None)
            pending = None
        if pending and self.needs_fresh(pending):
            require(pending.get('installed'), 'unfinished setup, run lsf recover on the original project')
            self.save(retiring=pending, pending=None)
            self.retire()
            pending = None
        if not pending and not self.needs_fresh(active):
            item = active
        else:
            if not pending:
                pending = {'workspace': store.allocate(), 'selection': self.installation['receipt'],
                           'port': port(), 'admission': admission(self.view)}
                from . import shared_sources
                if self.view.spec.profile == 'site' or shared_sources.reference(self.root, self.view.pins) is not None:
                    pending['revision'] = True
                self.save('reserved', pending=pending)
            item = pending
        if not item.get('installed'):
            try:
                self.install(item)
            except DevError as error:
                if (not error.uncertain and self.data.get('pending') is item
                        and error.code in (state.WORKSPACE_LIMIT, state.WSL_LIMIT, state.CANDIDATE_CONFLICT)
                        and compact_revisions.unallocated(self.root, item, refused=True)):
                    self.save(pending=None)
                raise
        with self.step('verify'), ExitStack() as verification:
            # Compilers run in their own process. Retire the verified status
            # helper first so its working set does not overlap the build.
            separate = self.command is not None and not self.built(item)
            self.ws, self.connection = verify_workspace(
                self.root, item, self.installation, command=verification if separate else self.command)
            backend = getattr(self.connection, 'backend', self.connection)
            live = getattr(backend, 'channel', None) is not None
            self.resume_helper = backend if separate and live else None
            # Only offer inputs from the matching deployed revision. The
            # separate build still rechecks the owner and every reused byte.
            if (live and item.get('host') and active and item is not active and active.get('host') == item['host']
                    and active.get('selection') == item['selection'] and active.get('deployment')):
                self.connection.prior_tools = {k: active['build'][k] for k in ('buildKey', 'attempt')}
                self.connection.prior_tools['workspace'] = active['workspace']
        self.item = item

    def install(self, item):
        name = item['workspace']
        with self.step('provision'):
            if item.get('revision'):
                compact_revisions.install(self.root, self.installation, item, provision=self.provision,
                                          check=self.check, allocate_port=port)
            else:
                existing = os.path.lexists(self.root / name)
                complete = existing and state.setup_stage(state.workspace(self.root, name)) == 'complete'
                args = store.options(self.installation, workspace=name, port=item['port'],
                                     provision=self.provision, reopen=complete, resume=existing and not complete)
                plan = candidate_setup.preflight(args)
                require(digest(encode(plan.compiler)) == self.installation['manifest'] and
                        (not self.installation.get('sshDigest')
                         or self.installation['sshDigest'] == digest(encode(plan.config))),
                        'installer or backend changed since review')
                self.check()
                if complete:
                    candidate_setup.reopen(self.root, args, plan)
                else:
                    candidate_setup.install(self.root, args, plan)
                item['installed'] = True
            self.save('installed')

    def retire(self):
        old = self.data.get('retiring')
        if old:
            require(old['workspace'] != (self.data.get('active') or {}).get('workspace'), 'cannot remove an active revision')
            compact_revisions.remove(self.root, old)
            self.save(retiring=None)

    def run_compiler(self, source, shared):
        # The captured object domain and the private descriptor are part of
        # the snapshot. Hashing just the generated source files omits both.
        expected = None

        def remember(recipe, identity):
            nonlocal expected
            require(recipe == self.view.recipe and expected in (None, identity),
                    'private build inputs changed during review')
            expected = identity

        def invoke(approval=None):
            result = build_client.run(self.ws, self.connection, source, None, shared=shared,
                unchanged=self.unchanged, observe_identity=remember, executable_approval=approval)
            require(expected and result['recipe'] == self.view.recipe and result['source'] == expected
                    and result.get('executableApproval') == approval, 'compiler returned a different build')
            return result

        try:
            return invoke()
        except DevError as exc:
            tools = self.view.descriptor.get('dependencyInputs', {}).get('executableInputs')
            if not (tools and expected and not exc.uncertain and
                    exc.code == 'guest-build-failed-last-deployment-retained'):
                raise
            try:
                refused = self.connection.call('executable-approval-request', {}, timeout=180)
            except DevError:
                raise exc from None
        require(refused['executionApproved'] is False and refused['source'] == expected
                and refused['trustedRecipe'] == self.view.recipe, 'build tool request no longer matches')
        request = refused['request']
        from tools.build_snapshot import canonical
        require(request['identity'] == digest(canonical(request['specification'])), 'invalid build tool request')
        prompt = store.Decision('build-tools', 'Run these dependency tools in the isolated compiler for this '
            'revision only ' + ', '.join(tools), {'source': expected, 'recipe': self.view.recipe,
            'backend': self.installation['backend'], 'remote': self.installation.get('sshDigest'),
            'graph': self.view.pins.dependencies, 'request': request['identity'], 'tools': tools})
        prompt.confirm(self.home, ask=self.ask, check=self.check, duration=3600)
        self.check()
        return invoke(request['identity'])

    def built(self, item):
        return item.get('identity') == self.view.identity and item.get('build') and item.get('configured')

    def compile(self):
        view = self.view
        self.check()
        if self.built(self.item):
            return self.item['build']
        with self.step('build'), view.private(self.root) as source, state.lock(self.ws):
            self.check()
            state.atomic(self.ws, 'trust.json', {'project': str(source), 'recipe': view.recipe})
            try:
                from . import shared_sources
                result = self.run_compiler(source, shared_sources.reference(self.root, view.pins))
            except DevError as exc:
                exc.diagnostics = project.author_diagnostics(view, self.directory, exc.diagnostics)
                raise
            finally:
                state.atomic(self.ws, 'trust.json', {'expired': True})
            self.check()
            build = {key: result[key] for key in ('attempt', 'buildKey', 'source', 'recipe', 'artifacts')}
            if 'transfer' in result:
                build['transfer'] = result['transfer']
            if result.get('diagnostics'):
                build['diagnostics'] = project.author_diagnostics(view, self.directory, result['diagnostics'])
            self.item.update(identity=view.identity, build=build)
            if view.access:
                summary = self.connection.call('test', {'expectedProject': {
                    'recipe': view.recipe, 'source': build['source']}, 'imports': True}, timeout=180)
                require(summary['component'] == build['artifacts']['component'], 'component changed after build')
                self.item['imports'] = summary['imports']
                self.save('inspected')
                view.access.check_imports(view, summary['imports'])
            self.save('built')
            return build

    def start_node(self):
        up = self.connection.call('up', {}, timeout=195)
        self.node_started = True
        require(up['readiness']['authenticated'] and up['readiness']['activationReady'], 'node not ready')

    def activate(self):
        backend = getattr(self.connection, 'backend', self.connection)
        # Only the verified session handshake advertises the extended prepare
        # and deploy fields. A previous toolkit rejects either before execution.
        session = getattr(backend, 'channel', None) is not None
        if not self.item.get('configured'):
            with self.step('prepare'), state.lock(self.ws):
                self.check()
                preparation = {'consent': True, 'admission': self.item['admission']}
                if (session and self.view.spec.profile == 'standard' and not self.view.access
                        and self.view.spec.template != 'task-delay'):
                    preparation['foreground'] = True
                if self.view.access and self.view.access.fixtures:
                    preparation['fixtures'] = dict(self.view.access.fixtures)
                    if self.item.get('provider'):
                        child = preparation['fixtures']['localService']
                        preparation['fixtures']['localService'] = {**child, 'providerReceipt': self.item['provider']}
                if self.view.spec.template == 'task-delay':
                    preparation['fixtures'] = decode(self.view.files['app/task-delay-fixtures.json'])
                result = self.connection.call('prepare-test', preparation, timeout=105)
                require(result['admission'] == self.item['admission'], 'wrong admission policy')
                if self.item['admission'] == 'signed-fixture':
                    require(result['signing']['source'] == self.item['build']['source'], 'wrong signed source')
                    self.item['expires'] = result['signing']['expiresAtUnixSeconds']
                self.item['configured'] = True
                self.save('prepared')
        self.check()
        with self.step('start'):
            self.start_node()
        with self.step('deploy'), state.lock(self.ws):
            self.check()
            previous = self.item.get('deployment')
            reuse = (previous and self.item.get('identity') == self.view.identity and not self.view.access
                     and self.view.spec.profile == 'standard' and session)
            arguments = {'reuseOperation': previous['operation']} if reuse else {}
            deploy = self.connection.call('deploy', arguments, timeout=MAX_DEPLOY_SECONDS + 15)
            require(deploy['buildKey'] == self.item['build']['buildKey']
                    and deploy['componentDigest'] == self.item['build']['artifacts']['component'],
                    'different deployment, inspect the operation')
            self.item['deployment'] = {k: deploy[k] for k in ('operation', 'generation', 'publication', 'componentDigest')}
            self.save('deployed')

    def test(self, selection):
        with self.step('test'), state.lock(self.ws):
            self.check()
            arguments = {'environment': 'node', 'selection': selection or [],
                         'expectedProject': {'recipe': self.view.recipe, 'source': self.item['build']['source']}}
            if self.view.spec.profile == 'standard' and not self.view.access and self.installation.get('frontendManifest'):
                arguments['compareValues'] = 'raw' if getattr(self, 'raw', False) else 'errors'
            result = self.connection.call('test', arguments, timeout=315)
            if self.view.access:
                access = result['identity']['access']
                require(access['publication'] == self.item['deployment']['publication'], 'grants observed on another build')
                self.item['access'] = access
                self.save()
                if not selection and result['passed']:
                    for need in self.view.spec.access:
                        if not need.optional:
                            require(access['grants'].get(need.contract, {}).get('effect') == 'allow',
                                    'required capability denied on this publication')
            return compact_tests.explain(self.view, result)

    def prepare_invocation(self):
        # A normal run makes one call. Applying runtime policies must never
        # replay the user's suite or make its previous expected values a gate.
        with self.step('grants'), state.lock(self.ws):
            self.check()
            expected = {'recipe': self.view.recipe, 'source': self.item['build']['source']}
            access = self.connection.call('test', {'expectedProject': expected, 'prepareInvocation': True},
                                          timeout=165)
            require(access['publication'] == self.item['deployment']['publication'] and
                    access['revision']['releaseDigest'] == self.item['build']['artifacts']['component'],
                    'grants observed on another build')
            if self.view.access:
                for need in self.view.spec.access:
                    if not need.optional:
                        require(access['grants'].get(need.contract, {}).get('effect') == 'allow',
                                'required capability denied on this publication')
                self.item['access'] = access
            self.item['deployment']['generation'] = access['generation']
            self.save('ready')

    def invoke(self, payload):
        with self.step('invoke'), state.lock(self.ws):
            self.check()
            if self.item['admission'] == 'signed-fixture':
                payload = {**payload, 'applicationBuild': self.item['build']['buildKey']}
            answer = self.connection.call('invoke', payload, timeout=160)
            require(answer['outcomeKnown'], 'unknown invocation result')
            if answer['category'] not in ('success', 'declared-error'):
                raise DevError('invocation-' + answer['category'])
            data = answer['data']
            require(data['resolvedRevision']['releaseDigest'] == self.item['build']['artifacts']['component'],
                    'reply came from a different revision')
            if self.view.access and 'secrets' in self.view.access.fixtures:
                return {'category': answer['category'], 'activation': data['activationId'],
                        'values': ['Response withheld for a secret-enabled fixture. Check a public result with lsf test.']}
            result = data if answer['category'] == 'success' else data['declaredError']
            return {'category': answer['category'], 'activation': data['activationId'],
                    'values': decode(base64.b64decode(result['payload']['data'], validate=True), 1048576)}

    def record_checks(self, suite, passed, count):
        self.item['tests'] = {'revision': self.view.identity, 'suite': suite, 'count': count,
                              'selection': {'build': (self.item.get('build') or {}).get('buildKey'),
                                            'site': self.item.get('package')},
                              'status': 'passed' if passed else 'failed'}
        self.save()

    def promote(self):
        self.check()
        previous = self.data.get('active')
        if self.data.get('pending'):
            self.save('checked', active=self.item, pending=None, retiring=previous)
        self.retire()

    def run(self, command, *, payload=None, selection=None):
        require(not self.execute or self.view.spec.profile == 'standard',
                'use the stateful workflow with an explicit namespace')
        with state.lock(self.home), ExitStack() as steps:
            self.command = steps if command in ('run', 'invoke', 'test') else None
            self.data = load(self.home)
            state.atomic(self.home, 'pin.json', {k: self.installation[k] for k in (
                'language', 'profile', 'bundle', 'version', 'backend')})
            require(not compact_recovery.unresolved(self.data),
                    'inspect the previous operation with lsf recover')
            self.approve()
            try:
                self.prepare()
                result = {'service': self.view.spec.service, 'workspace': self.item['workspace'],
                          'backend': self.installation['backend'], 'timingsMillis': self.timings}
                with foreground.lease(self.connection) as alive, ExitStack() as runtime:
                    result['build'] = self.compile()
                    if self.resume_helper is not None:
                        from . import helper_channel
                        alive()
                        runtime.enter_context(helper_channel.connect(self.resume_helper))
                    if command == 'portable':
                        from . import compact_portable
                        with self.step('portable'), state.lock(self.ws):
                            result.update(compact_portable.exercise(self, result['build'], selection or []))
                            self.save('tested-portable', passed=result['passed'])
                            return result
                    if command == 'native':
                        from . import compact_native
                        with self.step('native'), state.lock(self.ws):
                            self.check()
                            payload = compact_native.request(self.view, result['build'])
                            result.update(self.connection.call('test', payload, timeout=300))
                            self.save('tested-native', passed=result['passed'])
                            return result
                    if not self.execute:
                        return result
                    alive()
                    with state.lock(self.ws, 'foreground.lock'):
                        try:
                            self.activate()
                            alive()
                            if command == 'test':
                                self.record_checks('node', False, 0)
                                report = self.test(selection)
                                self.record_checks('node', report['passed'] and not selection, len(report['results']))
                                result.update(passed=report['passed'], tests=report['results'], environment='node')
                            elif command in ('run', 'invoke'):
                                if self.item['admission'] == 'signed-fixture':
                                    self.prepare_invocation()
                                result['response'] = self.invoke(payload)
                                result['passed'] = result['response']['category'] == 'success'
                            if result['passed']:
                                self.promote()
                        finally:
                            self.progress('stop')
                            stopping = time.monotonic()
                            down = self.connection.call('down', {}, timeout=180)
                            timing('stop', stopping)
                            require(stopped(down, allow_idle=not self.node_started), 'node shutdown unconfirmed')
                self.save('stopped', passed=result['passed'])
                return result
            except (DevError, KeyboardInterrupt, OSError, KeyError, TypeError, ValueError) as error:
                uncertain = getattr(error, 'uncertain', self.data.get('stage') in ('deploy', 'invoke', 'test'))
                self.save('uncertain' if uncertain else 'failed', failedAt=self.data.get('stage'), uncertain=uncertain)
                raise
