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


def pending_rotation(client, node, config, node_binary, target, selector, peers, advance, output):
    original = read_json(config)['providers']['outboundStreams']
    identity = original['identity']
    limits = original['configuration']['limits']
    require(identity['epoch'] == 1 and limits['absoluteTimeoutMillis'] == 5000,
            'installed-rotation-original-generation')
    record = config.parent / 'rotation-input.json'
    candidate = config.parent / 'rotation-candidate.json'
    write_json(record, {'formatVersion': 1, 'provider': {key: identity[key] for key in ('id', 'tenant', 'service')},
                        'expectedEpoch': 1, 'newEpoch': 2, 'limits': {**limits, 'absoluteTimeoutMillis': 4800}})
    prepared = stream.prepare_rotation_configuration(config, record, candidate, node_binary, development_profile=True)
    require(prepared['executionPermission'] is False, 'installed-rotation-only-prepared')
    peer, alternate = peers
    before, other = peer.attempts, alternate.attempts
    peer.scenario = 'greeting'
    process = start_call(client, target, 'go-standard-network', 'run',
                         [0, json.dumps({'address': '127.0.0.1:' + str(peer.port)})], 'smtp-rotated-while-connected')
    try:
        until = min(client.deadline, time.monotonic() + 30)
        while not peer.observation()['barriers']:
            require(not process.owner.exited() and time.monotonic() < until, 'installed-rotation-connection-barrier')
            process.drain()
            advance(selector, peers, 0.005)
        barrier, = peer.observation()['barriers']
        require(barrier['kind'] == 'greeting' and barrier['priorReplyBytes'] == 0
                and barrier['attempt'] == before + 1 and peer.attempts == before + 1
                and alternate.attempts == other, 'installed-rotation-original-wire')
        opened = time.monotonic()
        usage = client.call('capability', 'list', '--deployment', target['name'], '--provider', stream.PROFILE,
                            '--contract-prefix', stream.CAPABILITY, '--include-node-usage', '--page-size', '1')['data']['nodeUsage']
        require(not usage['unavailable'] and int(usage['counters']['stream_owners']) > 0,
                'installed-rotation-live-provider-owner')
        os.replace(candidate, config)
        signal_control(node, signal.SIGHUP)
        while not any(e['kind'] == 'client-send-eof' and e['attempt'] == before + 1 for e in peer.events):
            require(time.monotonic() < until and not peer.failure, 'installed-rotation-original-connection-eof')
            process.drain()
            advance(selector, peers, 0.005)
        elapsed = (time.monotonic() - opened) * 1000
        peer.release(barrier['attempt'], barrier['sequence'], 'close')
        status = control_result(node, client, 'reload', output)
        while not process.owner.exited():
            require(time.monotonic() < until, 'installed-rotation-signed-call-deadline')
            process.drain()
            advance(selector, peers, 0.005)
        result = finish_call(client, process)
    finally:
        peer.scenario = 'mutation'
        process.close()
        write_json(output / 'held-peer.json', {
            'events': [e for e in peer.events if e['attempt'] == before + 1],
            'failure': peer.failure, 'expired': peer.expired, 'rejected': peer.rejected,
            'peerContacts': [peer.attempts - before, alternate.attempts - other]})
    consumption = result['response']['data']['consumption']
    row = {'value': result['decoded'], 'exitCode': result['exitCode'],
           'errorCode': (result['response'].get('error') or {}).get('code'), 'consumption': consumption,
           'peerContacts': [peer.attempts - before, alternate.attempts - other],
           'originalPeerEof': True, 'heldGreetingBytes': barrier['priorReplyBytes'],
           'observedOwners': int(usage['counters']['stream_owners']), 'elapsedMillis': round(elapsed, 2),
           'sourceEpoch': 1, 'replacementEpoch': status['configuredGeneration'],
           'installedBindingGeneration': status['installedBindingGeneration'],
           'bindingPublicationPending': status['bindingPublicationPending'], 'bindingOutcome': status['outcome']}
    write_json(output / 'rotated-while-connected.json', row)
    require(result['processReaped'] and result['response']['outcomeKnown'] and row['exitCode'] == 0
            and row['value'] == ['published-smtp-error'] and row['errorCode'] is None
            and row['peerContacts'] == [1, 0] and int(consumption['outboundRequests']) == 1
            and elapsed < limits['idleTimeoutMillis'] and not peer.clients and not peer.failure,
            'installed-rotation-signed-original-outcome')
    return status['provider'], row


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
