"""Private provider selection for disposable nodes. Application intent alone grants nothing."""
from __future__ import annotations

from dataclasses import dataclass, replace
import time

from . import compact_requirements as req, compact_store as store, compact_tests, scenarios, state
from .common import decode, digest, encode, members, require

RECORD = 'provider-choices.json'


def register(sub):
    group = sub.add_parser('access', help='compare requested, imported and granted capabilities')
    actions = group.add_subparsers(dest='action', required=True)
    for name in ('plan', 'status', 'request', 'bind', 'revoke'):
        cmd = actions.add_parser(name)
        if name == 'bind':
            cmd.add_argument('--allow', action='append', choices=req.PROFILES, default=[])
            cmd.add_argument('--deny', action='append', choices=req.PROFILES, default=[])
            cmd.add_argument('--http-port', type=int, help='loopback fixture on the development backend')
            cmd.add_argument('--http-status', type=int, default=200)
        if name == 'revoke':
            cmd.add_argument('capability', choices=['all', *req.PROFILES], default='all', nargs='?')
        if name in ('bind', 'revoke'):
            cmd.add_argument('--apply', action='store_true')


def intent(view):
    owner = decode(view.files['app/capsule-project.json'])
    return {'service': view.spec.service, 'language': view.spec.language, 'toolkit': view.pins.manifest,
            'limits': owner['limits'], 'requirements': [{
                'name': n.name, 'contract': n.contract, 'operation': req.PROFILES[n.name][2],
                'profile': req.PROFILES[n.name][1], 'optional': n.optional, 'scope': n.value()}
                for n in view.spec.access]}


def summary(need):
    data = need.value()
    if need.name == 'http':
        return ' '.join((data['method'], data['destination'], data['path']))
    if need.name == 'call':
        return ' '.join(data.values())
    return ', '.join(data)


@dataclass(frozen=True)
class Plan:
    choices: dict
    fixtures: dict
    missing: tuple
    scope: str

    def request(self, view):
        request = {**intent(view), 'bindings': self.choices, 'lifecycle': 'private revision until stopped or expired'}
        if 'localService' in self.fixtures:
            prefix = self.fixtures['localService']['project']
            request['provider'] = {**self.fixtures['localService'],
                'language': decode(view.files[prefix + '/latent.project.json'])['language'],
                'interface': digest(view.files[prefix + '/app/wit/world.wit']),
                'limits': decode(view.files[prefix + '/app/capsule-project.json'])['limits']}
        return request

    def decision(self, view, installation):
        descriptions = []
        for n in view.spec.access:
            entry = self.choices.get(n.name, {})
            link = ' on 127.0.0.1:' + str(entry['port']) if 'port' in entry else ''
            descriptions.append(entry.get('effect', 'missing') + ' ' + n.name + ' ' + summary(n) + link)
        ceiling = intent(view)['limits']
        text = f"Review {view.spec.service} on the private {installation['backend']} node until expiry. "
        text += '. '.join(descriptions)
        text += f". Max {ceiling['logBytes']} log bytes, {ceiling['outboundRequests']} requests, {ceiling['childCalls']} calls"
        if 'localService' in self.fixtures:
            provider = self.request(view)['provider']
            text += (f". Publish {provider['service']} as {provider['deployment']} with {provider['limits']['memoryBytes']} bytes,"
                     f" 65536 bytes each way and {provider.get('timeoutMillis', 5000)} ms per call")
        return store.Decision('access', text, {**self.request(view), 'backend': installation['backend'],
            'remote': installation.get('sshDigest'), 'helper': installation['helper'], 'runtime': view.pins.runtime,
            'recipe': view.recipe, 'graph': view.pins.dependencies})

    def ready(self):
        require(not self.missing, 'required access missing or denied for ' + ', '.join(self.missing)
                + ', use lsf access plan and lsf access bind')

    def check_imports(self, view, imported):
        require(isinstance(imported, list) and all(isinstance(item, str) for item in imported),
                'invalid build import report')
        required = {need.contract for need in view.spec.access if not need.optional}
        require(required <= set(imported), 'source does not import all required capabilities, review lsf access status')
        controlled = {item[0] for item in req.PROFILES.values()}
        requested = {n.contract for n in view.spec.access}
        require(not (controlled.intersection(imported) - requested), 'unexpected capability, declare access explicitly')


def stored(home):
    return state.load(home, RECORD) if (home / RECORD).is_file() else {}


def profile(view, choices, *, child=None):
    fixtures = {}
    missing = []
    grants, denied = set(), set()
    require(isinstance(choices, dict) and set(choices) <= {n.name for n in view.spec.access},
            'different application access, run lsf access bind')
    for need in view.spec.access:
        selection = choices.get(need.name)
        if selection:
            members(selection, {'effect'}, {'port', 'status'} if need.name == 'http' else set())
            require(selection['effect'] in ('allow', 'deny'), 'invalid development provider selection')
        if not need.optional and (not selection or selection['effect'] != 'allow'):
            missing.append(need.name)
        if not selection:
            continue
        if need.name == 'log':
            fixtures['log'] = req.levels(need.value())
        elif need.name == 'secrets':
            fixtures['secrets'] = req.secret_fixture.validate({'references': [{'name': v} for v in need.values]})
        elif need.name == 'http':
            fixtures['http'] = req.http(need.value(), selection['port'], status=selection['status'])
        elif need.name == 'call':
            if not child:
                missing.append('workspace callee')
                continue
            fixtures['localService'] = req.local_service_fixture.validate(child)
        grants.add(need.contract)
        if selection['effect'] == 'deny':
            denied.add(need.contract)
    return Plan(choices, fixtures, tuple(missing), digest(encode(intent(view)))), grants, denied


def apply(view, choices, *, child=None):
    plan, grants, denied = profile(view, choices, child=child)
    files = view.files.copy()
    document = decode(files[compact_tests.SCENARIOS])
    for case in document['scenarios']:
        if 'http' in plan.fixtures:
            dest = next(n.value() for n in view.spec.access if n.name == 'http')
            url = 'http://127.0.0.1:' + str(plan.fixtures['http']['port']) + dest['path']
            values = decode(files[case['input']])
            files[case['input']] = compact_tests.payload([url if v == 'lsf+fixture://' + dest['destination']
                                                          else v for v in values])
        execution = case.setdefault('execution', {'grants': []})
        execution['grants'] = sorted(set(execution['grants']) | grants)
        if denied:
            execution['deniedCapabilities'] = sorted(set(execution.get('deniedCapabilities', [])) | denied)
    data = encode(scenarios.validate(document, 'node'))
    return replace(view, access=plan, cases=document['scenarios'], files={**files, compact_tests.SCENARIOS: data})


def selected(directory, root, view):
    home = store.project_home(root, directory)
    current = stored(home)
    choices = current['choices'] if current.get('scope') == digest(encode(intent(view))) else {}
    return apply(view, choices)


def options(view, args):
    active = view.access.choices if view.access else {}
    if args.action == 'revoke':
        return {} if args.capability == 'all' else {k: v for k, v in active.items() if k != args.capability}
    installed = dict(active)
    labels = args.allow + args.deny
    require(labels and len(set(labels)) == len(labels) and set(labels) <= {n.name for n in view.spec.access},
            'select each declared access once with --allow or --deny')
    require(('http' in labels) == bool(args.http_port) and ('http' in labels or args.http_status == 200),
            'select --http-port for the loopback HTTP fixture')
    for name in labels:
        installed[name] = {'effect': 'deny' if name in args.deny else 'allow'}
        if name == 'http':
            installed[name].update(port=args.http_port, status=args.http_status)
    return installed


def observe(view, home, installation):
    from . import compact_session as session
    data = session.load(home)
    rows = []
    prior = data.get('pending') or data.get('active') or {}
    current = prior if prior.get('identity') == view.identity else {}
    actual = current.get('access', {})
    now = time.time()
    decision = view.access.decision(view, installation) if view.access else None
    authorized = decision and decision.granted(home)
    for need in view.spec.access:
        selected = view.access.choices.get(need.name) or {}
        provider = actual.get('providers', {}).get(need.contract)
        grant = actual.get('grants', {}).get(need.contract)
        imported = current.get('imports')
        effect = selected.get('effect')
        status = 'unobserved'
        if req.incompatible(view) and need.name in ('http', 'call'):
            status = 'source-incompatible'
        elif not effect:
            status = 'missing'
        elif effect == 'deny':
            status = 'denied'
        elif imported is not None and need.contract not in imported:
            status = 'source-incompatible'
        elif now >= current.get('expires', float('inf')) or not authorized and grant:
            status = 'expired'
        elif grant and provider and authorized and grant['effect'] == effect and provider == req.PROFILES[need.name][1]:
            status = 'granted'
        rows.append({'name': need.name, 'optional': need.optional, 'scope': summary(need),
                     'selection': selected, 'status': status, 'imported': None if imported is None else need.contract in imported,
                     'provider': provider, 'effective': grant if status in ('granted', 'denied') else None})
    return {'access': rows, 'service': view.spec.service, 'publication': actual.get('publication'),
            'expires': current.get('expires'), 'stage': 'last verified local revision' if current else 'plan',
            'limits': intent(view)['limits'], 'incompatibilities': req.incompatible(view),
            'next': 'lsf access bind --help' if view.access and view.access.missing
            else 'lsf review'}


def retire(root, home):
    """Retire the exact disposable revisions carrying the old authority before changing it."""
    from . import compact_session as session, compact_revisions
    data = session.load(home)
    require(not data.get('uncertain') and data.get('stage') not in ('invoke', 'deploy', 'test'),
            'settle the original operation with lsf recover before changing access')
    for key in ('pending', 'retiring', 'active'):
        item = data.get(key)
        if not item:
            continue
        require(not item.get('persistent') and item['workspace'].startswith('test-'),
                'cannot change access to a retained installation')
        if item.get('installed'):
            compact_revisions.remove(root, item)
        data[key] = None
        state.atomic(home, session.SESSION, data)
    (home / 'approve-access.json').unlink(missing_ok=True)
    (home / 'approve-fixture.json').unlink(missing_ok=True)


def dispatch(args, root, directory, view, installation):
    home = store.project_home(root, directory, create=args.action in ('bind', 'revoke') and args.apply)
    if args.action in ('plan', 'status'):
        return observe(view, home, installation)
    if args.action == 'request':
        return {'stage': 'operator request', 'operatorRequest': intent(view), 'authorityInstalled': False,
                'next': 'Review the exact publication and target with the operator before deployment.'}
    require(view.access or args.action == 'revoke', 'declare the application need in lsf.toml first')
    before = stored(home)
    proposed = options(view, args)
    plan, _, _ = profile(view, proposed)
    if args.apply:
        with state.lock(home):
            from . import compact_project as project
            require(before == stored(home) and project.resolve(directory, root).identity == view.identity,
                    'application or provider choices changed')
            retire(root, home)
            state.atomic(home, RECORD, {'scope': plan.scope, 'choices': proposed})
    return {'stage': 'selected' if args.apply else 'preview', 'authorityInstalled': False,
            'previous': view.access.choices if view.access else {}, 'bindings': proposed,
            'requirements': intent(view)['requirements'], 'limits': intent(view)['limits'],
            'retire': 'disposable nodes with the previous grants',
            'next': 'lsf access status' if args.apply else 'review and repeat with --apply'}
