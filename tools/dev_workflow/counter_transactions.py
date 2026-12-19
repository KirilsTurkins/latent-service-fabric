"""Named commands on an authenticated development counter. Never replay a mutation."""
from __future__ import annotations

import base64
import os
import re
import time

from . import aggregate_namespace, build, helper, node_scenarios, node_tests, node_transaction_command as tx
from . import node_transaction_query as query, node_transaction_status as status, paths, scenarios, state
from . import transaction_binding, transaction_profile
from .common import decode, digest, encode, integer, members, require


def name(value):
    require(isinstance(value, str) and re.fullmatch('[a-z][a-z0-9-]{0,47}', value),
            'use a short lowercase operation name such as first-sale')
    return value


def receipt(root, operator, journal, folder, key):
    """Lookup the exact attempt under the current publication and original caller."""
    record = state.load(folder, key)
    pending = journal.read()['pending']
    if pending and pending['id'] == record['key']:
        require(pending['kind'] == 'transaction-command' and pending['intent'] == record['intent'],
                'original transaction scope changed')
        client, _ = transaction_profile.application_client(root, operator, original=pending['intent']['caller'])
        tx.recover(client, journal, pending)
    if 'attemptId' not in record:
        result = status.inspect(root, operator, journal, {'clientKey': record['key']})['transactionCommand']
        record.update(commandId=result['commandId'], attemptId=result['attemptId'])
        state.atomic(folder, key, record)
    else:
        intent = record['intent']
        client, _ = transaction_profile.application_client(root, operator, original=intent['caller'])
        operation = {'id': record['key'], 'tenant': journal.tenant, 'intent': intent}
        deployed = state.load(root, 'last-deployment.json')
        require(deployed['deployment'] == intent['route'] and 'examples/' + deployed['deployment'] == intent['service']
                and intent['namespace'] == state.load(folder, 'owner.json')['namespace'],
                'counter owner changed since this operation')
        selector = tx.lookup_selector(operation, authorization=deployed['publication'])
        selected = status._lookup(client, 'lookup', selector, '--attempt-id', record['attemptId'])
        result = status._command(tx.select_command(operation, selected.get('command')), record)
    require(not result['effectIds'], 'unexpected effects on a state-only command')
    return {'operation': record['name'], 'committed': result['applicationStateCommitted'],
            'disposition': result['disposition'].removeprefix('COMMAND_OUTCOME_').lower(),
            'recoveryMillis': result.get('remainingRecoveryMillis')}


def perform(root, saved, request):
    descriptor = saved['descriptor']
    require(descriptor.get('transactionProfile', {}).get('schemaVersion') == transaction_profile.COUNTER_PROFILE,
            'counter project required')
    source, accepted = build.accepted(root, saved)
    directory = root / 'counter'
    owner = state.load(directory, 'owner.json')
    creation = state.load(root, aggregate_namespace.RECEIPT)
    require(owner['schema'] == creation['stateSchema'] and owner['service'] == descriptor['service']
            and owner['namespace'] == creation['namespace']['namespace'], 'counter owner changed')
    operator, journal = helper.client(root, deadline=time.monotonic() + 230)
    method = request.get('method') if isinstance(request, dict) else None
    require(method in ('read', 'add', 'recover'), 'unknown counter action')
    if method == 'read':
        members(request, {'method'})
    else:
        operation = name(request.get('name'))
        key = 'command-' + operation + '.json'
        exists = os.path.lexists(directory / key)
        if method == 'recover':
            members(request, {'method', 'name'})
            require(exists, 'unknown operation, recovery never creates a command')
            return receipt(root, operator, journal, directory, key)
        members(request, {'method', 'name', 'delta', 'reject', 'empty', 'consent'})
        require(request['consent'] is True and type(request['reject']) is type(request['empty']) is bool,
                'confirm the exact counter mutation')
        integer(request['delta'], 0, 2**32 - 1)
        require(not exists, 'operation already recorded, use lsf state recover ' + operation)
        require(not journal.read()['pending'], 'recover the pending transaction first')
    deployed, revision, _ = node_tests.target(root, descriptor, accepted, operator, phase4=True)
    client, caller = transaction_profile.application_client(root, operator)
    transaction_profile.ensure_prepared(operator, deployed)
    artifacts = descriptor['artifacts']
    companion = paths.read(source, artifacts['transactionBinding'])
    node = state.load(root / 'runtime/config', 'node.json')
    manifest = decode(paths.read(source, artifacts['capsule']))
    cases = [case for page in descriptor['scenarios']
             for case in scenarios.validate(decode(paths.read(source, page)), 'node')['scenarios']]
    case = next(row for row in cases if row['function'] == ('query' if method == 'read' else 'update'))
    require(case['service'] == descriptor['service'], 'unknown counter service')
    transaction_binding.require_installation(case, descriptor['tenant'], deployed, node['state'], companion)
    budget = node_scenarios._selected_budget(manifest['execution']['limits'], case['timeoutMillis'], None)
    if method == 'read':
        reply = query.execute(root, client, case, b'[]', budget)
        require(reply['outcomeKnown'] and reply['category'] == 'success', 'counter query failed or was denied')
        data = reply['data']
        require(data['resolvedRevision']['publicationId'] == deployed['publication'], 'counter revision changed')
        values = decode(base64.b64decode(data['payload']['data'], validate=True))
        require(isinstance(values, list) and len(values) == 1 and isinstance(values[0].get('ok'), dict),
                'invalid counter query result')
        observed = values[0]['ok'].get('count')
        require(isinstance(observed, str) and observed.isdecimal() and 0 <= int(observed) < 2**64,
                'invalid counter value')
        return {'count': observed, 'fresh': True}
    scope = case['transactionCommand']
    require(scope['expectedEffectCount'] == 0, 'state-only commands cannot dispatch effects')
    if not request['empty']:
        scope.pop('expectedVersions', None)
    tx.validate(case)
    raw = encode([{'delta': request['delta'], 'reject': request['reject']}]).rstrip(b'\n')
    budget = node_scenarios.command_budget(budget, node, scope)

    def bind(original):
        require(original['intent']['inputSha256'] == digest(raw), 'counter command changed')
        # Committed before transport. A terminal failure never frees the name for reuse.
        state.atomic(directory, key, {'name': operation, 'intent': original['intent'], 'key': original['id']})

    tx.execute(root, client, journal, case, raw, budget, revision, caller=caller, record_identity=bind)
    return receipt(root, operator, journal, directory, key)
