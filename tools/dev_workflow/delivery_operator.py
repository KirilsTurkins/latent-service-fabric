"""Review immutable operator plans. A write is dispatched once, with its own durable journal."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from . import delivery_policy as policy, effects, handoff_files as files, paths, state
from .client import successful
from .common import digest, encode, identifier, require
from .journal import Journal

PLAN = 'plan.json'


def store(root, label, create=False):
    paths.private_root(root)
    directory = root / ('delivery-' + identifier(label))
    if create:
        paths.new_directory(directory)
    paths.private_root(directory)
    return directory


def snapshot(client, name):
    result = client.call('deployment', 'get', name, '--operation-snapshot')
    require(result['outcomeKnown'] and result['category'] in ('success', 'not-found'),
            'deployment-snapshot-unavailable')
    data = result['data']
    current = data['deployment']
    require((current is not None) == (result['category'] == 'success')
            and data['stateVersion'].isdecimal() and data['routeGeneration'].isdecimal(),
            'inconsistent-deployment-snapshot')
    if current:
        require(current['manifest']['metadata']['name'] == name, 'wrong-deployment')
    return {'stateVersion': data['stateVersion'], 'routeGeneration': data['routeGeneration'],
            'generation': current['generation'] if current else '0',
            'active': current['manifest'] if current else None}


def namespace(cli, values, before, proposal):
    from . import transaction_binding
    number = values['incarnation']
    require(type(number) is int and 0 < number < 2**64, 'select an existing namespace with --incarnation')
    binding = transaction_binding.validate(paths.read(Path(values['artifact']), 'application/transaction-binding.json'),
        capsule=proposal['spec']['service'], deployment=proposal['metadata']['name'])
    data = successful(cli.call('state', 'inspect', '--namespace', binding['namespace'], '--incarnation', str(number),
                               '--authorization-publication', before['spec']['publication']))['namespace']
    view = data['view']
    owner = view['namespace']
    require(owner['tenant'] == proposal['metadata']['tenant'] and owner['namespace'] == binding['namespace']
            and int(owner['incarnation']) == number and view['stateSchema'] == binding['stateSchema']
            and data['status'] == 'NAMESPACE_STATUS_ACTIVE', 'review-state-migration-with-the-state-operator')
    return {'namespace': owner, 'schema': view['stateSchema'], 'engine': data['engineProfileDigest'],
            'policy': data['namespacePolicyDigest'], 'generation': data['generation']}


def make(args, home, *, restore=None):
    values, trusted, data, proposed, proof = policy.select(args, home)
    cli, _ = policy.connection(values, home, data['service'])
    deployment = proposed['metadata']['name']
    target = snapshot(cli, deployment)
    before = target['active']
    service = data['service']
    if before:
        require(before['metadata'] == proposed['metadata'] and before['spec']['service'] == service,
                'different-service-at-deployment')
    persistent = None
    if values['transaction']:
        # A namespace migration or schema conversion requires its own state operator.
        # Neither an upgrade nor a rollback is permission to restore historical data.
        require(before and before['spec']['grants'] == proposed['spec']['grants'],
                'review-state-namespace-and-grants-with-the-state-operator')
        persistent = namespace(cli, values, before, proposed)
    else:
        require(values['incarnation'] is None, 'stateless-deployment-has-no-namespace')
    return {'storage': persistent, 'schemaVersion': 'latent.application.plan.v1', 'values': values, 'source': data['revision'],
            'receipt': trusted['identity'], 'package': data['package'], 'service': service,
            'deployment': proposed, 'language': data['language'], 'runtime': data['runtime'],
            'requested': data['requested'], 'authority': proof, 'target': target, 'rollback': restore,
            'separateStaticPublication': bool(data['sitePackage'])}


def brief(plan):
    target = plan['target']
    proposal = plan['deployment']
    old = target['active']
    before = old['spec'] if old else {}
    desired = proposal['spec']
    return {'service': plan['service'], 'deployment': proposal['metadata']['name'],
            'previousComponent': before.get('release'), 'previousPublication': before.get('publication'),
            'expectedGeneration': target['generation'], 'expectedStateVersion': target['stateVersion'],
            'expectedRouteGeneration': target['routeGeneration'], 'package': plan['package']['packageDigest'],
            'component': plan['package']['componentDigest'], 'publisher': plan['authority']['publisher'],
            'builder': plan['authority']['builder'], 'signature': plan['authority']['signatureDigest'],
            'routeBefore': before.get('route'), 'routeAfter': desired['route'], 'requested': plan['requested'],
            'grantsChanged': before.get('grants', []) != desired['grants'], 'grants': desired['grants'],
            'limits': desired['resources'], 'runtime': plan['runtime'], 'rollbackOf': plan['rollback'],
            'storage': plan['storage'], 'state': 'preserve the current namespace and every committed command' if plan['values']['transaction']
                     else 'stateless',
            'staticPublication': 'separate route-set review' if plan['separateStaticPublication'] else 'none',
            'reversal': 'review the prior signed artifact at the new generation' if old else 'no previous deployment',
            'isolatedTest': bool(plan['values']['test_node'])}


def active(cli, plan, record):
    latest = snapshot(cli, record['deployment'])
    manifest = latest['active']
    require(latest['generation'] == record['generation'] and manifest and
            manifest['metadata'] == plan['deployment']['metadata'] and
            manifest['spec']['publication'] == record['publication'] and
            manifest['spec']['release'] == record['componentDigest'] == plan['package']['componentDigest']
            and manifest['spec']['service'] == plan['service'], 'deployment-receipt-no-longer-current')
    routes = successful(cli.call('route', 'get'))['snapshot']
    selected = [s for s in routes['services'] if s['routeId'] == record['deployment']]
    require(len(selected) == 1 and len(selected[0]['revisions']) == 1, 'inspect-active-routes')
    revision = selected[0]['revisions'][0]
    require(selected[0]['service'] == plan['service'] and selected[0]['tenant'] == manifest['metadata']['tenant']
            and revision['releaseDigest'] == record['componentDigest']
            and revision['weight'] == plan['deployment']['spec']['route']['weight']
            and routes['generation'] == latest['routeGeneration'], 'wrong-active-route')
    return {**record, 'revision': revision['revisionId'], 'stage': 'deployed'}


def journal(home, plan):
    return Journal(home, plan['values']['configIdentity'], plan['deployment']['metadata']['tenant'],
                   settle=lambda operation, result: effects.settle(home, operation, result))


def check_target(home, plan):
    fresh = make(SimpleNamespace(**plan['values']), home, restore=plan['rollback'])
    require(fresh == plan, 'stale-plan-review-target-artifact-grants-or-trust-again')


def prepare(root, label, args, restore=None):
    plan = make(args, root, restore=restore)
    if restore:
        require(plan['target']['generation'] == restore['expectedGeneration']
                and plan['target']['active']['spec']['publication'] == restore['current'],
                'changed-during-rollback-review')
    home = store(root, label, create=True)
    state.atomic(home, PLAN, plan)
    return {'stage': 'planned', 'plan': label, **brief(plan), 'next': f'lsf delivery apply {label} --apply'}


def rollback(root, label, previous, new):
    now, old = store(root, label), store(root, previous)
    current = state.load(now, PLAN)
    source = state.load(old, PLAN)
    require(source['storage'] == current['storage'] and source['service'] == current['service'] and
            source['values']['configIdentity'] == current['values']['configIdentity'] and
            source['values']['transaction'] == current['values']['transaction'], 'different-rollback-target')
    changed = state.load(now, 'last-deployment.json')
    restored = state.load(old, 'last-deployment.json')
    before = current['target']['active']
    require(before and before['spec']['publication'] == restored['publication']
            and before['spec']['release'] == restored['componentDigest'] and
            current['target']['generation'] == restored['generation'], 'rollback-needs-the-prior-verified-release')
    client, _ = policy.connection(current['values'], now, current['service'])
    active(client, current, changed)
    args = SimpleNamespace(**source['values'])
    args.cli = current['values']['cli']
    args.policy = current['values']['policy']
    return prepare(root, new, args, restore={'from': label, 'to': previous, 'current': changed['publication'],
        'expectedGeneration': changed['generation'], 'priorPublication': restored['publication'],
        'priorReceipt': source['receipt']})


def perform(root, name, *, recover=False, apply=False):
    home = store(root, name)
    with state.lock(home):
        plan = state.load(home, PLAN)
        operations = journal(home, plan)
        cli, _ = policy.connection(plan['values'], home, plan['service'])
        if recover:
            if operations.read()['pending']:
                successful(operations.recover(cli.lookup))
            if (home / 'last-deployment.json').exists():
                return active(cli, plan, state.load(home, 'last-deployment.json'))
            if (home / 'last-publication.json').exists():
                return {'stage': 'published', **state.load(home, 'last-publication.json'),
                        'next': f'lsf delivery apply {name} --apply'}
            return {'stage': 'inspected', 'history': operations.read()['history']}
        require(not operations.read()['pending'], 'inspect-original-operation-first')
        if (home / 'last-deployment.json').exists():
            return active(cli, plan, state.load(home, 'last-deployment.json'))
        check_target(home, plan)
        if not apply:
            return {'stage': 'review', **brief(plan), 'next': f'lsf delivery apply {name} --apply'}
        prior = operations.read()['history']
        require(all(row['category'] == 'success' for row in prior), 'review-rejected-operation-in-a-new-plan')
        target = plan['target']
        parameters = plan['values']
        artifact = Path(parameters['artifact'])
        intent = {'source': plan['source'], 'componentDigest': plan['package']['componentDigest'],
                  'publicationInput': plan['receipt'], 'expectedGeneration': '0'}
        if plan['rollback']:
            restore = plan['rollback']
            require(not prior and restore['priorReceipt'] == plan['receipt'], 'different-rollback-package')
            # The previous publication already exists. A second publish with
            # generation zero is not a rollback. Apply will recheck eligibility.
            publication = restore['priorPublication']
        elif not (home / 'last-publication.json').exists():
            require(not prior, 'missing-original-publication')
            successful(operations.execute('release', intent, lambda op: cli.control(plan['language'],
                'release', 'publish-package', artifact / 'application/package', '--evidence',
                Path(parameters['evidence']) / 'index.json', '--operation-id', op, '--expected-generation', '0')))
        if not plan['rollback']:
            confirmed = state.load(home, 'last-publication.json')
            require(confirmed['publicationInput'] == plan['receipt'] and confirmed['source'] == plan['source'],
                    'different-publication-confirmed')
            publication = confirmed['publication']
        observed = successful(cli.call('release', 'get', '--publication', publication))
        release = observed['release']
        require(release['publication'] == {'id': publication, 'tenant': plan['deployment']['metadata']['tenant']}
                and release['service'] == plan['service'] and release['admitted'] is True
                and release['packageDigest'] == plan['package']['packageDigest']
                and release['digest'] == plan['package']['componentDigest'], 'publication-no-longer-available')
        check_target(home, plan)
        proposed = plan['deployment']
        frozen = encode({**proposed, 'spec': {**proposed['spec'], 'publication': publication}})
        request = {**intent, 'deployment': proposed['metadata']['name'], 'deploymentInput': digest(frozen),
                   'publication': publication, 'expectedGeneration': target['generation'],
                   'expectedStateVersion': target['stateVersion']}
        successful(operations.execute('deployment', request, lambda op: cli.control(plan['language'],
            'deployment', 'apply', '-', '--operation-id', op, '--expected-generation', target['generation'],
            '--expected-state-version', target['stateVersion'], stdin=frozen)))
        return active(cli, plan, state.load(home, 'last-deployment.json'))
