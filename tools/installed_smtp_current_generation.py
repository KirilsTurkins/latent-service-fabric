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


def observe(action, client, node, target, peer, process):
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
    seen = {'action': action, 'before': before, 'greetingBytesSentBeforeSignal': 0, 'peerAttempt': initial['attempt']}
    if action == 'unchanged-reload':
        read_control(seen, client, node, target, until)
    return seen


def read_control(seen, client, node, target, until):
    event = node.line(until)
    require(event['schemaVersion'] == 'latent.standalone.status.v1' and event['event'] == 'stream-control',
            'installed-current-provider-control-event')
    control = event['control']
    require(isinstance(control, dict), 'installed-current-provider-observation-unavailable-' + str(event['failureCode']))
    seen.update(operationResult=event['operationResult'], failureCode=event['failureCode'],
                control={name: control[name] for name in ('operation', 'outcome', 'configuredGeneration',
                         'installedBindingGeneration', 'bindingPublicationPending', 'executionPermission', 'failureCode')})
    seen['after'] = usage(client, target)


def complete(row, client, node, target):
    seen = row['providerControl']
    until = min(client.deadline, time.monotonic() + 35)
    if seen['action'] == 'publish-current':
        # The existing publication may wait for active work. The original SMTP
        # invocation has finished on its own socket before we collect its status.
        read_control(seen, client, node, target, until)
    control = seen['control']
    require(control['configuredGeneration'] == control['installedBindingGeneration'] == 1
            and not control['bindingPublicationPending'] and not control['executionPermission']
            and seen['greetingBytesSentBeforeSignal'] == 0, 'installed-current-provider-original-generation')
    if seen['action'] == 'unchanged-reload':
        require(seen['operationResult'] == 'rejected-or-unconfirmed' and seen['failureCode'] == 'StateConflict'
                and control['operation'] == 'observe' and control['outcome'] == 'sampled-not-authority'
                and seen['before'] == seen['after'], 'installed-current-provider-repeated-epoch')
    else:
        require(seen['operationResult'] == 'observed' and seen['failureCode'] is None
                and control['operation'] == 'publish-bindings' and control['failureCode'] is None
                and control['outcome'] == 'installed-generation-bindings-published',
                'installed-current-provider-publication')
        # A confirmed binding publication and physical socket retirement have separate owners.
        latest = seen['after']
        while any(latest.values()):
            remaining = until - time.monotonic()
            require(remaining > 0, 'installed-current-provider-retirement')
            time.sleep(min(0.01, remaining))
            latest = usage(client, target)
            seen['lastUsage'] = latest
        require(time.monotonic() <= until, 'installed-current-provider-retirement')
