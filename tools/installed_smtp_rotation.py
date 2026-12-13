"""Rotate the original protected node while its ordinary SMTP client is connected."""
import json
import os
import signal
import time

from tools import outbound_stream_operator as stream
from tools.phase2_operator_process import read_json, require, write_json
from tools.rust_capsule_node import finish_call, start_call


def signal_control(node, request):
    require(not node.closed and not node.owner.exited(), 'installed-rotation-original-node')
    os.kill(node.owner.process.pid, request)


def control_result(node, client, operation, output):
    record = node.line(min(client.deadline, time.monotonic() + 30))
    require(record.get('schemaVersion') == 'latent.standalone.status.v1'
            and record.get('event') == 'stream-control' and record.get('operationResult') == 'observed'
            and record.get('failureCode') is None, 'installed-rotation-control-result')
    status = record['control']
    write_json(output / ('control-' + operation + '.json'), {key: status.get(key) for key in (
        'operation', 'outcome', 'configuredGeneration', 'installedBindingGeneration', 'bindingPublicationPending',
        'executionPermission', 'unavailableBindingPlans', 'failureCode')})
    require(status['operation'] == operation and status['configuredGeneration'] == 2
            and status['executionPermission'] is False, 'installed-rotation-controlled-generation')
    if operation == 'reload' and status['bindingPublicationPending']:
        require(status['outcome'] == 'installed-generation-binding-publication-unconfirmed'
                and status['installedBindingGeneration'] == 1 and status['failureCode'] in ('Unavailable', 'PermissionDenied'),
                'installed-rotation-previous-binding-fenced')
    else:
        require(status['outcome'] == 'installed-generation-bindings-published'
                and status['installedBindingGeneration'] == 2 and status['bindingPublicationPending'] is False
                and status['failureCode'] is None, 'installed-rotation-binding-generation')
    return status


def original_stream_operations(client, activation, start_millis=None, end_millis=None, *, operations=stream.OPERATIONS, max_pages=24, page_size=32, live_sample=False, record_limit=None):
    """Read one activation from a frozen tenant journal, optionally by wall-clock interval."""
    require((start_millis is None) == (end_millis is None), 'stream-journal-interval')
    require(type(live_sample) is bool and (not live_sample or start_millis is not None),
            'stream-journal-live-sample-interval')
    require(type(max_pages) is int and 1 <= max_pages <= 48, 'stream-journal-page-bound')
    require(type(page_size) is int and 1 <= page_size <= 128, 'stream-journal-page-size')
    if record_limit is not None:
        require(type(record_limit) is int and 1 <= record_limit <= 16384, 'stream-journal-retained-bound')
    args = ('audit', 'query', '--scope', 'tenant', '--page-size', str(page_size))
    if start_millis is not None:
        args += ('--from-unix-millis', str(start_millis), '--to-unix-millis', str(end_millis))
    token = None
    snapshot = None
    seen = set()
    events = []
    scanned = 0
    # In a full scan each continuation must consume at least one original record.
    page_limit = max_pages if record_limit is None else record_limit + 1
    for page_number in range(1, page_limit + 1):
        extra = ('--page-token', token) if token is not None else ()
        if live_sample:
            response = client.call(*args, *extra, codes=(0, 4))
            if response['category'] != 'success':
                error = response['error'] or {}
                require(response['category'] == 'platform-failure' and response['outcomeKnown'] is True
                        and response['requestDispatched'] is True and error.get('code') == 'resource-exhausted'
                        and error.get('details') == [{'kind': 'audit-journal', 'fields': {'reason': 'audit-busy'}}],
                        'stream-journal-unexpected-live-query-failure')
                # A writer owns the journal. Nothing in this incomplete snapshot witnesses a pending operation.
                return None
        else:
            response = client.call(*args, *extra)
        page = response['data']
        coverage = page['coverage']
        current = (coverage['epoch'], coverage['retainedFloor'], coverage['highWatermark'])
        if snapshot is None:
            snapshot = current
        require(current == snapshot, 'stream-journal-cursor-snapshot')
        for record in page['records']:
            payload = record['data']
            value = payload.get('attempt') or payload.get('outcome') or {}
            identity = (value.get('identities') or {}).get('capability') or {}
            operation = identity.get('operation')
            if (identity.get('rootActivation') != activation or identity.get('capability') != stream.CAPABILITY
                    or operation not in operations):
                continue
            # The wire service emits a closed outcome and reason. Keep only the
            # correlation fields, never request inputs, endpoint data or payloads.
            event = {'sequence': record['sequence'], 'operation': operation}
            if 'attempt' in payload:
                event['kind'] = 'attempt'
            else:
                event.update(kind='outcome', attemptSequence=value['attemptSequence'],
                             result=value['result'], reason=value['reason'])
            events.append(event)
        token = page['page']['nextPageToken']
        if record_limit is not None:
            floor, high = int(coverage['retainedFloor']), int(coverage['highWatermark'])
            span = high - floor + 1
            count = int(coverage['scanned'])
            require(floor >= 1 and 0 <= span <= record_limit
                    and len(page['records']) <= count <= span - scanned, 'stream-journal-retained-coverage')
            scanned += count
            if token is None:
                require(scanned == span, 'stream-journal-truncated-snapshot')
            else:
                require(count > 0 and scanned < span and coverage['stop'] in (
                    'AUDIT_PAGE_STOP_RECORD_LIMIT', 'AUDIT_PAGE_STOP_BYTE_LIMIT', 'AUDIT_PAGE_STOP_SCAN_LIMIT'),
                    'stream-journal-cursor-progress')
        if token is None:
            require(coverage['stop'] == 'AUDIT_PAGE_STOP_END', 'stream-journal-incomplete')
            result = {'events': events, 'scopeUnknownOutcomes': int(coverage['unknownOutcomes'])}
            if record_limit is not None:
                result['coverage'] = {'pages': page_number, 'scanned': scanned, 'retainedFloor': floor,
                                      'highWatermark': high, 'recordLimit': record_limit}
            return result
        require(isinstance(token, str) and 0 < len(token) <= 256 and token not in seen, 'stream-journal-repeated-cursor')
        seen.add(token)
    require(False, 'installed-smtp-original-operation-page-limit')


def rotation_read_outcome(client, activation, start_millis, end_millis, *, prior_unknown=0):
    """Match the original stream read and its durable conclusion within the reload interval."""
    observed = original_stream_operations(client, activation, start_millis, end_millis)
    reads = [event for event in observed['events'] if event['operation'] == 'read']
    attempts = [event['sequence'] for event in reads if event['kind'] == 'attempt']
    outcomes = [event for event in reads if event['kind'] == 'outcome']
    require(len(attempts) == len(outcomes) == 1 and outcomes[0]['attemptSequence'] == attempts[0],
            'installed-rotation-original-read-journal')
    outcome = outcomes[0]
    # The original read can be fenced before dispatch or become uncertain after dispatch.
    allowed = {('AUDIT_OPERATION_RESULT_NOT_STARTED', 'not-started'): 0,
               ('AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain'): 1}
    pair = outcome['result'], outcome['reason']
    # The journal's coverage count spans the entire retained scope, including
    # the earlier generation. Only the correlated outcome is new in this interval.
    require(pair in allowed and observed['scopeUnknownOutcomes'] == prior_unknown + allowed[pair],
            'installed-rotation-original-read-conclusion')
    return {'attemptSequence': attempts[0], 'result': pair[0], 'reason': pair[1],
            'unknownOutcomes': allowed[pair]}


def pending_rotation(client, node, config, node_binary, target, selector, peers, advance, output, operator, arguments):
    original = read_json(config)['providers']['outboundStreams']
    identity = original['identity']
    limits = original['configuration']['limits']
    require(identity['epoch'] == 1 and limits['absoluteTimeoutMillis'] == 5000,
            'installed-rotation-original-generation')
    record = config.parent / 'rotation-input.json'
    candidate = config.parent / 'rotation-candidate.json'
    write_json(record, {'formatVersion': 1, 'provider': {key: identity[key] for key in ('id', 'tenant', 'service')},
                        'expectedEpoch': 1, 'newEpoch': 2, 'limits': {**limits, 'absoluteTimeoutMillis': 4800}})
    prepared = operator('prepare-rotation', '--node', node_binary, '--base-config', config,
                        '--rotation-record', record, '--output', candidate, '--development-profile')
    require(prepared['executionPermission'] is False, 'installed-rotation-only-prepared')
    inspection = {}

    def rotate():
        from tools.sdk_runtime_costs import session_memory
        scope = operator('inspect', *arguments, '--deployment', target['name'], '--tenant-only')
        tenant = scope['tenantUsage']
        counters = tenant['counters']
        require(scope['nodeUsage'] is None and tenant['scope'] == 'tenant' and not tenant['unavailable']
                and not any(key.startswith(('broker_', 'closed_', 'stream_')) for key in counters)
                and int(counters['session_limit']) == int(counters['occupied_session_slots'])
                == int(counters['runtime_roots']) == 1, 'installed-rotation-held-tenant-inspection')
        inspection.update(scope=tenant['scope'], nodeUsage=scope['nodeUsage'], sessionMemory=session_memory(counters),
                          occupied=int(counters['occupied_session_slots']), roots=int(counters['runtime_roots']))
        os.replace(candidate, config)
        signal_control(node, signal.SIGHUP)

    key = 'smtp-rotated-while-connected'
    result, held, start_millis = _held_greeting(
        client, target, selector, peers, advance, output / 'held-peer.json', limits, key, rotate)
    status = control_result(node, client, 'reload', output)
    row = {**_interrupted_read(client, key, result, held, start_millis, 0),
           'sourceEpoch': 1, 'replacementEpoch': status['configuredGeneration'], 'tenantInspection': inspection,
           'installedBindingGeneration': status['installedBindingGeneration'],
           'bindingPublicationPending': status['bindingPublicationPending'], 'bindingOutcome': status['outcome']}
    write_json(output / 'rotated-while-connected.json', row)
    return status['provider'], row


def _interrupted_read(client, key, result, held, started, prior_unknown):
    data = result['response']['data']
    require(data['activationId'] == key, 'installed-rotation-original-activation')
    read_outcome = rotation_read_outcome(client, key, started, time.time_ns() // 1_000_000, prior_unknown=prior_unknown)
    consumption = data['consumption']
    row = {'activation': key, 'value': result['decoded'], 'exitCode': result['exitCode'],
           'errorCode': (result['response'].get('error') or {}).get('code'), 'consumption': consumption,
           **held, 'readAudit': read_outcome}
    require(result['processReaped'] and result['response']['outcomeKnown'] and row['exitCode'] == 0
            and row['value'] == ['published-smtp-error'] and row['errorCode'] is None
            and int(consumption['outboundRequests']) == 1,
            'installed-rotation-signed-original-outcome')
    return row


def pending_revocation(client, config, target, selector, peers, advance, output, revoke, prior_unknown):
    limits = read_json(config)['providers']['outboundStreams']['configuration']['limits']
    key = 'smtp-revoked-while-connected'
    result, held, started = _held_greeting(
        client, target, selector, peers, advance, output / 'held-revoke-peer.json', limits, key, revoke)
    row = _interrupted_read(client, key, result, held, started, prior_unknown)
    write_json(output / 'revoked-while-connected.json', row)
    return row


def pending_runtime(usage):
    """Sample both scopes while the only admitted tenant session holds its read."""
    tenant = usage['tenantUsage']['counters']
    node = usage['nodeUsage']['counters']
    require(not usage['tenantUsage']['unavailable'] and int(tenant['session_limit']) == 1
            and int(tenant['occupied_session_slots']) == int(tenant['runtime_roots']) == int(node['runtime_roots']) == 1,
            'installed-smtp-live-runtime-root')
    # The tenant and node counters are consecutive samples, not an atomic snapshot.
    capacities = ('tasks', 'executors', 'queued_work', 'waits', 'timers', 'results', 'native_owners')
    observed = {}
    for kind in capacities:
        key = 'runtime_' + kind
        current = int(tenant[key])
        peak = int(tenant[key + '_max_root_peak'])
        require(0 <= current <= peak, 'installed-smtp-live-runtime-peak')
        observed[kind] = {'tenant': current, 'peak': peak, 'node': int(node[key])}
    return {'roots': 1, 'reservations': observed}


def _held_greeting(client, target, selector, peers, advance, receipt, limits, activation, interrupt):
    peer, alternate = peers
    before, other = peer.attempts, alternate.attempts
    peer.scenario = 'greeting'
    start_millis = time.time_ns() // 1_000_000
    process = start_call(client, target, 'go-standard-network', 'run',
                         [0, json.dumps({'address': '127.0.0.1:' + str(peer.port)})], activation)
    try:
        until = min(client.deadline, time.monotonic() + 30)
        while not peer.observation()['barriers']:
            require(not process.owner.exited() and time.monotonic() < until, 'installed-smtp-live-connection-barrier')
            process.drain()
            advance(selector, peers, 0.005)
        barrier, = peer.observation()['barriers']
        require(barrier['kind'] == 'greeting' and barrier['priorReplyBytes'] == 0
                and barrier['attempt'] == before + 1 and peer.attempts == before + 1
                and alternate.attempts == other, 'installed-smtp-live-original-wire')
        opened = time.monotonic()
        # Accepting TCP establishes the connection before the client necessarily asks for its greeting.
        # Hold the peer silent until the installed provider also owns the original pending operation.
        pending_deadline = min(until, opened + limits['idleTimeoutMillis'] / 1000)
        while True:
            sample = client.call('capability', 'list', '--deployment', target['name'], '--provider', stream.PROFILE,
                                 '--contract-prefix', stream.CAPABILITY, '--include-node-usage', '--page-size', '1')['data']
            usage = sample['nodeUsage']
            require(not usage['unavailable'] and not process.owner.exited() and not peer.failure
                    and time.monotonic() < pending_deadline, 'installed-smtp-live-pending-operation-deadline')
            counters = usage['counters']
            if int(counters['stream_connections']) == 1 and int(counters['stream_pending_operations']) == 1:
                require(int(counters['stream_owners']) > 0, 'installed-smtp-live-live-provider-owner')
                runtime = pending_runtime(sample)
                break
            process.drain()
            advance(selector, peers, 0.005)
        interrupt()
        while not any(e['kind'] == 'client-send-eof' and e['attempt'] == before + 1 for e in peer.events):
            require(time.monotonic() < until and not peer.failure, 'installed-smtp-live-original-connection-eof')
            process.drain()
            advance(selector, peers, 0.005)
        elapsed = (time.monotonic() - opened) * 1000
        peer.release(barrier['attempt'], barrier['sequence'], 'close')
        while not process.owner.exited():
            require(time.monotonic() < until, 'installed-smtp-live-signed-call-deadline')
            process.drain()
            advance(selector, peers, 0.005)
        result = finish_call(client, process)
    finally:
        peer.scenario = 'mutation'
        process.close()
        write_json(receipt, {
            'events': [e for e in peer.events if e['attempt'] == before + 1],
            'failure': peer.failure, 'expired': peer.expired, 'rejected': peer.rejected,
            'peerContacts': [peer.attempts - before, alternate.attempts - other]})
    contacts = [peer.attempts - before, alternate.attempts - other]
    require(contacts == [1, 0] and elapsed < limits['idleTimeoutMillis']
            and not peer.clients and not peer.failure, 'installed-smtp-original-connection-closed')
    held = {'peerContacts': contacts, 'originalPeerEof': True, 'heldGreetingBytes': barrier['priorReplyBytes'],
            'pendingRuntime': runtime,
            'observedOwners': int(counters['stream_owners']), 'observedPendingOperations': int(counters['stream_pending_operations']),
            'observedConnections': int(counters['stream_connections']), 'elapsedMillis': round(elapsed, 2)}
    return result, held, start_millis


def pin_restart_endpoint(config, endpoint):
    """Reopen the original private control endpoint after the node was reaped."""
    host, _, port = endpoint.partition(':')
    original = read_json(config)
    require(original['bind'] == '127.0.0.1:0' and host == '127.0.0.1' and port.isascii() and port.isdecimal()
            and 0 < int(port) <= 65535, 'installed-restart-loopback-endpoint')
    pinned = config.with_name('restart-node.json')
    write_json(pinned, {**original, 'bind': endpoint})
    os.replace(pinned, config)


def stop_with_pending_read(client, node, config, target, selector, peers, advance, output):
    from tools import go_node_stop_probe
    from tools.phase2_operator_process import stopped_record

    limits = read_json(config)['providers']['outboundStreams']['configuration']['limits']
    key = 'smtp-stopped-while-connected'
    row, held, started = _held_greeting(
        client, target, selector, peers, advance, output / 'held-stop-peer.json', limits, key,
        lambda: signal_control(node, signal.SIGTERM))
    client.node = None
    # SIGTERM was sent once while the original read was pending. Await the
    # same process without sending another stop or retrying the signed call.
    try:
        completed = node.complete(min(client.deadline, time.monotonic() + 10))
        require(completed.returncode == 0, 'installed-smtp-live-stop-exit')
    finally:
        node.close()
    stopped = stopped_record(node)
    receipt = {**held, 'activation': key, 'startedAt': started, 'endedAt': time.time_ns() // 1_000_000,
               'nodeProcess': stopped['processId'], 'shutdown': go_node_stop_probe.shutdown(stopped),
               'call': go_node_stop_probe.interrupted(row)}
    write_json(output / 'stopped-while-connected.json', receipt)
    return receipt


def adopt_generation(operator, arguments, specification, descriptor):
    original = read_json(specification)
    before = original['provider']
    replacement = {key: descriptor[key] for key in before}
    require(replacement['configurationEpoch'] == '2' and replacement['configurationDigest'] != before['configurationDigest']
            and all(before[key] == replacement[key] for key in ('id', 'tenant', 'service', 'capability', 'profile')),
            'installed-rotation-same-provider-new-generation')
    path = specification.with_name('observed-provider.json')
    write_json(path, replacement)
    adopted = operator('adopt', *arguments, '--provider-record', path)
    require(adopted['executionPermission'] is False and adopted['provider'] == replacement
            and adopted['outcome'] == 'descriptor-adopted-binding-grant-still-required',
            'installed-rotation-adopt-without-authority')
    updated = specification.with_name('next-smtp-specification.json')
    write_json(updated, {**original, 'provider': replacement})
    os.replace(updated, specification)
