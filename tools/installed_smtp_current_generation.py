"""Observe a signed SMTP session while its original provider generation remains installed."""
import os
import signal
import time

from tools import outbound_stream_operator as stream
from tools.phase2_operator_process import require


def usage(client, target):
    value = client.call('capability', 'list', '--deployment', target['name'], '--provider', stream.PROFILE,
                        '--contract-prefix', stream.CAPABILITY, '--include-node-usage', '--page-size', '1')['data']['nodeUsage']
    require(not value['unavailable'], 'installed-current-provider-usage')
    return {name: int(value['counters']['stream_' + name]) for name in ('connections', 'pending_operations', 'owners')}


def observe(action, client, node, target, peer, drive_peers, process):
    # The listener has accepted this socket, but its greeting is still queued.
    # Only the caller drives the peer's selector, so no peer thread can send it here.
    connection, = peer.clients
    initial = peer.clients[connection]
    require(initial['commands'] == 0 and initial['output'] == b'220 loopback.invalid SMTP\r\n',
            'installed-current-provider-original-greeting')
    until = min(client.deadline, initial['idle'])
    while True:
        before = usage(client, target)
        require(not process.owner.exited() and time.monotonic() < until, 'installed-current-provider-pending-read')
        if before['connections'] == before['pending_operations'] == 1 and before['owners'] > 0:
            break
        process.drain()
    request = {'unchanged-reload': signal.SIGHUP, 'publish-current': signal.SIGUSR1}[action]
    require(not node.closed and not node.owner.exited(), 'installed-current-provider-original-node')
    os.kill(node.owner.process.pid, request)
    if action == 'publish-current':
        # A catalogue refresh can wait for an in-flight call. Let the original
        # application finish on its socket while the original node publishes.
        until = min(client.deadline, time.monotonic() + 35)
        while True:
            node.drain()
            if b'\\n' in node.buffers[0]:
                break
            require(not node.owner.exited() and time.monotonic() < until, 'installed-current-provider-publish-deadline')
            process.drain()
            drive_peers(0.005)
    event = node.line(until)
    require(event['schemaVersion'] == 'latent.standalone.status.v1' and event['event'] == 'stream-control',
            'installed-current-provider-control-event')
    control = event['control']
    after = usage(client, target)
    return {'action': action, 'operationResult': event['operationResult'], 'failureCode': event['failureCode'],
            'control': {name: control[name] for name in ('operation', 'outcome', 'configuredGeneration',
                        'installedBindingGeneration', 'bindingPublicationPending', 'executionPermission', 'failureCode')},
            'before': before, 'after': after, 'greetingBytesSentBeforeSignal': 0, 'peerAttempt': initial['attempt']}


def verify(row):
    seen = row['providerControl']
    control = seen['control']
    require(control['configuredGeneration'] == control['installedBindingGeneration'] == 1
            and not control['bindingPublicationPending'] and not control['executionPermission']
            and seen['greetingBytesSentBeforeSignal'] == 0,
            'installed-current-provider-original-generation-and-owners')
    if seen['action'] == 'unchanged-reload':
        require(seen['operationResult'] == 'rejected-or-unconfirmed' and seen['failureCode'] == 'StateConflict'
                and control['operation'] == 'observe' and seen['before'] == seen['after'], 'installed-current-provider-repeated-epoch')
    else:
        require(seen['operationResult'] == 'observed' and seen['failureCode'] is None
                and control['operation'] == 'publish-bindings', 'installed-current-provider-publication')
