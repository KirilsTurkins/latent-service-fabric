"""Broker-free transaction host for one owned development installation."""
from __future__ import annotations

import os
import time

from tools import dev_packaged_transaction_operator as operator

from . import aggregate_namespace, aggregate_operator, aggregate_prepare, build, compact_counter, helper
from . import paths, state, transaction_doctor
from .common import decode, digest, encode, members, require, sha


def identity(root, selection):
    saved = state.load(root, 'project.json')
    descriptor = saved['descriptor']
    source, receipt = build.accepted(root, saved)
    profile = compact_counter.profile(selection['language'])
    require(descriptor.get('transactionProfile') == profile and descriptor['language'] == selection['language']
            and descriptor['tenant'] == operator.TENANT and descriptor['service'] == operator.TENANT + '/' + descriptor['name'],
            'matching-installed-counter-profile-required')
    review = transaction_doctor.requirements(descriptor, source, receipt)
    require(not review['requiredDispatch'] and review['template'] == 'counter' and
            {op['function']: op['mode'] for op in review['operations']} ==
            {'query': 'fresh-query', 'scan': 'fresh-query', 'update': 'strict-command'}, 'state-only-transaction-required')
    binding = decode(paths.read(source, 'app/transaction-binding.json'))
    require(binding['namespace'] == 'counter-' + descriptor['name'], 'dedicated counter namespace required')
    return {'installation': selection['installation'], 'node': selection['node'], 'service': descriptor['service'],
            'language': selection['language'], 'schema': review['stateSchema'], 'namespace': binding['namespace'],
            'policies': profile['policies']}


def configure(root, layout, current, node, selection, owner, directory):
    require(not any(os.path.lexists(root / name) for name in ('lifecycle.json', 'last-publication.json',
            'last-deployment.json', 'test-signing', 'test-policy-receipts.json', aggregate_namespace.RECEIPT)),
            'new-state-only-installation-required')
    if not directory.exists():
        paths.new_directory(directory)
        state.atomic(directory, 'owner.json', owner)
    require(state.load(directory, 'owner.json') == owner, 'counter-owner-changed')
    if 'state' not in node:
        with state.lock(root, 'supervisor.lock'), state.lock(root / 'runtime', 'run.lock'):
            operator.initialize(root, layout, current, directory, None, selection['language'], counter=owner['service'])
    return {'service': owner['service'], 'schema': owner['schema'], 'namespace': owner['namespace'],
            'dispatch': [], 'caller': operator.USER, 'profile': compact_counter.profile(owner['language'])}


def perform(root, request):
    require(isinstance(request, dict) and request.get('consent') is True, 'explicit-counter-consent-required')
    step = request.get('step')
    if step == 'refresh':
        members(request, {'step', 'consent', 'schema', 'publication'})
    elif step == 'configure':
        members(request, {'step', 'consent', 'schema'})
    else:
        require(step in ('review', 'plan', 'grant', 'activate', 'create'), 'unknown-state-only-step')
        aggregate_prepare.validate(root.name, request)
    layout, current, node, selection = aggregate_operator.installed(root)
    client, journal = helper.client(root, deadline=time.monotonic() + 250)
    require(journal.read()['pending'] is None, 'recover-original-operation-before-state-setup')
    directory = root / 'counter'
    owner = identity(root, selection)
    if step == 'refresh':
        return refresh(root, layout, node, directory, request, owner)
    if step == 'configure':
        require(sha(request['schema']) == owner['schema'], 'counter-schema-changed')
        result = configure(root, layout, current, node, selection, owner, directory)
    else:
        require(state.load(directory, 'owner.json') == owner and 'events' not in node.get('providers', {}),
                'counter-identity-or-schema-changed-use-a-separate-installation')
        result = aggregate_operator.prepared(root, layout, current, node, directory,
            compact_counter.profile(owner['language']), selection, request, client, journal)
    return {'step': step, **result}


def refresh(root, layout, node, directory, request, owner):
    """Sign the new build before touching the stopped node or its operation set."""
    from pathlib import Path
    from . import node_test_signing, tool_install
    require(state.load(directory, 'owner.json') == owner and owner['schema'] == sha(request['schema'])
            and state.load(root, aggregate_namespace.RECEIPT)['stateSchema'] == owner['schema'],
            'counter identity or schema changed, use a separate installation and migrate explicitly')
    previous = state.load(root, 'last-deployment.json')
    require(previous['publication'] == request['publication'] and previous['deployment'] == owner['service'].split('/')[1],
            'counter deployment changed')
    life = state.load(root, 'lifecycle.json')
    require(life.get('reaped') and life['state'] == 'stopped' and node['supplyChain']['mode'] == 'enforced'
            and not node['state']['createIfMissing'], 'stop the existing counter before re-signing')
    saved = state.load(root, 'project.json')
    descriptor = saved['descriptor']
    _, accepted = build.accepted(root, saved)
    with state.lock(root, 'supervisor.lock'), state.lock(root / 'runtime', 'run.lock'):
        if not node['state']['operations']:
            # A crash after the config switch must resume this exact receipt.
            prior = state.load(directory, 'previous.json')
            require(prior['publication'] == request['publication'], 'counter rotation changed')
            slot = node_test_signing.location(root, node)
            signed = node_test_signing.selected(slot, accepted)
        else:
            grant = state.load(directory, 'grant.json')
            scope = state.load(directory, 'scope.json')
            require(grant['publication'] == previous['publication'] and digest(encode(scope)) == grant['scopeSha256']
                    and node['state']['operations'] == scope['operations'], 'previous counter grants changed')
            import secrets
            slot = directory / ('fixture-' + secrets.token_hex(12))
            paths.new_directory(slot)
            tool_root = Path(tool_install.selected_root(root, descriptor))
            before = node_test_signing.location(root, node)
            current = state.load(before, 'test-signing-receipt.json')
            raw = paths.read(before, 'test-signing/policy.json')
            require(digest(raw) == current['policySha256'], 'prior counter trust changed')
            generation = state.load(before / 'test-signing', 'policy.json')['generation'] + 1
            signed = node_test_signing.prepare(root, descriptor, tool_root, slot=slot, generation=generation)
            state.atomic(directory, 'previous.json', grant)
            node['supplyChain']['policyFile'] = str(slot / 'test-signing/policy.json')
            node['state']['operations'] = []
            state.atomic(layout.node.parent, layout.node.name, node)
        if (directory / 'grant.json').exists():
            require(state.load(directory, 'previous.json') == state.load(directory, 'grant.json'),
                    'counter grant changed during rotation')
            (directory / 'grant.json').unlink()
    return {'step': 'refresh', 'expiresAtUnixSeconds': signed['expiresAtUnixSeconds'], 'retained': True}
