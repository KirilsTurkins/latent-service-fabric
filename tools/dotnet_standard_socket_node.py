"""Sign and run the original NativeAOT TCP client with a publication-scoped endpoint."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import hashlib
import select
import socket
import subprocess
import tempfile
from threading import Event
import time

from tools import c_thread_runtime_node
from tools.build_process_signals import owned_cancellation
from tools.dotnet_guest.runtime import CLOCK, NONBLOCKING, RANDOM, STREAM
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.phase2_operator_process import read_json, require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, finish_call, selected_revision, start_call
from tools.rust_standard_tcp_node import clock_and_seed_grants, installed, peer_reply, stream_operator


def limited_request(peers, expected_bytes):
    require(select.select(peers, [], [], 12)[0] == [peers[0]], 'dotnet-transfer-limit-original-peer')
    connection, _ = peers[0].accept()
    with connection, connection.makefile('rb') as request:
        connection.settimeout(8)
        received = request.read(expected_bytes + 1)
        expected = bytes((i * 17 + 31) & 255 for i in range(expected_bytes))
        require(received == expected, 'dotnet-transfer-limit-exact-prefix-and-eof')
    return {'requestBytes': len(received), 'sendEof': True, 'requestDigest': hashlib.sha256(received).hexdigest()}


def transfer_reply(peers, mode):
    require(select.select(peers, [], [], 12)[0] == [peers[0]], 'dotnet-transfer-original-peer')
    size = 3 * 16384 + 37
    expected = b'short' if mode == 'short' else bytes((i * 17 + 31) & 255 for i in range(size))
    reply = bytes((1, 0, 255)) if mode == 'short' else bytes(value ^ 0xa5 for value in expected)
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(8)
        with connection.makefile('rb') as request:
            require(request.read(len(expected) + 1) == expected, 'dotnet-transfer-original-bytes-and-send-eof')
        # Split the prefix, two complete windows, and the final suffix at the peer.
        cursor = 0
        for end in (1, 16387, 32774, len(reply)):
            if cursor < min(end, len(reply)):
                connection.sendall(reply[cursor:end])
                cursor = min(end, len(reply))
        connection.shutdown(socket.SHUT_WR)
    return {'requestBytes': len(expected), 'replyBytes': len(reply), 'sendEof': True,
            'requestDigest': hashlib.sha256(expected).hexdigest(), 'replyDigest': hashlib.sha256(reply).hexdigest()}


def split_reply(peers, first, release):
    require(select.select(peers, [], [], 12)[0] == [peers[0]], 'dotnet-tcp-original-peer')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(8)
        with connection.makefile('rb') as request:
            require(request.read(5) == b'ping', 'dotnet-tcp-send-eof-before-held-reply')
        connection.sendall(b'po')
        first.set()
        require(release.wait(8), 'dotnet-tcp-release-held-reply')
        connection.sendall(b'ng')
        connection.shutdown(socket.SHUT_WR)
    return {'request': b'ping'.hex(), 'sendEof': True, 'reply': b'pong'.hex(), 'replyChunks': [2, 2]}


def held_call(client, target, endpoint, activation, first, release):
    start = time.time_ns() // 1_000_000
    process = start_call(client, target, 'greeting', 'greet', [str(endpoint['port'])], activation)
    try:
        until = min(client.deadline, time.monotonic() + 20)
        while not first.wait(0.01):
            process.drain()
            require(not process.owner.exited() and time.monotonic() < until, 'dotnet-tcp-first-reply')
        while True:
            operations = original_stream_operations(client, activation, start, time.time_ns() // 1_000_000 + 1,
                                                    live_sample=True)
            events = operations['events'] if operations is not None else ()
            reads = [int(e['sequence']) for e in events if e['operation'] == 'read'
                     and e.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
            ended = {e['attemptSequence'] for e in events if e['kind'] == 'outcome'}
            pending = [e for e in events if e['operation'] in ('read', 'ready') and e['kind'] == 'attempt'
                       and e['sequence'] not in ended and reads and int(e['sequence']) > min(reads)]
            if pending:
                break
            process.drain()
            require(not process.owner.exited() and time.monotonic() < until, 'dotnet-tcp-pending-original-read')
            time.sleep(0.005)
        release.set()
        return finish_call(client, process), pending[0]
    finally:
        release.set()
        process.close()


def run(artifact, native, output):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    imports = read_json(artifact / 'capsule.json')['imports']
    require(len(imports) == 4 and {row['contract'] for row in imports} == {CLOCK, STREAM, NONBLOCKING, RANDOM}
            and all(row['optional'] is False for row in imports), 'dotnet-tcp-closed-public-imports')
    cases = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-dotnet-tcp-node-')))
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact],
                       check=True, capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=3)) for _ in range(2)]
        endpoints = [{'host': '127.0.0.1', 'port': p.getsockname()[1], 'transport': 'tcp'} for p in peers]
        config = installed(work / 'node', signed, native, endpoints, service, language='dotnet', nonblocking=True,
                           maximum_transfer_bytes=65536)
        client = RecordingClient(native / 'latent', work, owners.enter_context(owned_cancellation()),
            time.monotonic() + 240, evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        package = signed / manifest['metadata']['name']
        result = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'dotnet-tcp-publish', '--expected-generation', '0')
        publication = result['data']['operation']['publication']['id']
        require(result['outcomeKnown'] and result['data']['release']['digest'] == component['sha256'],
                'dotnet-tcp-original-signed-publication')
        clock, entropy = clock_and_seed_grants(client, node, publication, service, clock_policy='dotnet-tcp-clock')
        operator = stream_operator(work, client, node, native, service, publication, endpoints[0],
                                   'dotnet-tcp-destination', nonblocking=True, byte_ceiling=65536)
        target = deploy(client, artifact / 'deployment.json', publication, grants=[clock, entropy])

        def observe(label, endpoint, expected=None, peer=None):
            finished = Event()
            first, release = Event(), Event()
            activation = 'dotnet-tcp-' + label
            held = None
            argument = str(endpoint['port'])
            if label in ('numeric-connect', 'numeric-alternate'):
                argument = 'numeric-connect:' + argument
            elif label in ('address-list', 'address-list-alternate'):
                argument = 'address-list:' + argument
            elif label == 'name-connect' or label.startswith('lookup-'):
                argument = label + ':' + argument
            if label == 'limit':
                argument = 'limit:' + argument
                exchange = peer.submit(limited_request, peers, 65536)
            elif label in ('bulk', 'short'):
                argument = label + ':' + argument
                exchange = peer.submit(transfer_reply, peers, label)
            elif label == 'held-read':
                exchange = peer.submit(split_reply, peers, first, release)
            else:
                exchange = peer.submit(peer_reply, peers, 'echo', finished) if peer else None
            try:
                if label == 'held-read':
                    row, held = held_call(client, target, endpoint, activation, first, release)
                else:
                    row = call(client, target, 'greeting', 'greet', [argument], activation)
            finally:
                finished.set()
            result = row['response']
            use = result['data']['consumption']
            if expected is not None and row['decoded'] != [expected]:
                from tools.capsule_invocation_diagnostics import capture
                capture(client, row)
            if expected is None:
                require_denied_before_guest(row)
            else:
                require(row['processReaped'] and result['outcomeKnown'] and row['decoded'] == [expected]
                        and row['exitCode'] == (0 if 'ok' in expected else 3)
                        and result['data']['resolvedRevision'] == selected_revision(client, target)
                        and 0 < int(use['cpuFuel']) <= target['budget']['cpuFuel']
                        and 0 < int(use['peakMemoryBytes']) <= target['budget']['memoryBytes'],
                        'dotnet-tcp-typed-result-' + label)
            observed = exchange.result(timeout=8) if exchange else None
            require(int(use['outboundRequests']) == int(exchange is not None)
                    and not select.select(peers, [], [], 0.1)[0], 'dotnet-tcp-peer-and-charge-' + label)
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'dotnet-tcp-physical-retirement-' + label)
            cases.append({'case': label, 'value': row['decoded'], 'error': (result.get('error') or {}).get('code'),
                          'consumption': use, 'peer': observed})
            if held:
                cases[-1]['heldOperation'] = held

        observe('missing', endpoints[0])
        network = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[clock, network])
        observe('missing-runtime-entropy', endpoints[0])
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[clock, entropy, network])
        observe('alternate', endpoints[1], {'err': 'AccessDenied'})
        observe('lookup-literal', endpoints[0], {'ok': '127.0.0.1'})
        observe('lookup-localhost', endpoints[0], {'err': 'SocketError'})
        observe('name-connect', endpoints[0], {'err': 'SocketError'})
        observe('numeric-alternate', endpoints[1], {'err': 'AccessDenied'})
        observe('address-list-alternate', endpoints[1], {'err': 'AccessDenied'})
        with ThreadPoolExecutor(max_workers=1) as peer:
            observe('numeric-connect', endpoints[0], {'ok': 'pong'}, peer)
            observe('address-list', endpoints[0], {'ok': 'pong'}, peer)
            observe('echo', endpoints[0], {'ok': 'pong'}, peer)
            observe('held-read', endpoints[0], {'ok': 'pong'}, peer)
            journal = original_stream_operations(client, 'dotnet-tcp-held-read')
            reads = [e for e in journal['events'] if e['operation'] == 'read'
                     and e.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
            require(len(reads) >= 2 and journal['scopeUnknownOutcomes'] == 0, 'dotnet-tcp-distinct-physical-reads')
            pending = cases[-1]['heldOperation']
            settled = [e for e in journal['events'] if e.get('attemptSequence') == pending['sequence']
                       and e['operation'] == pending['operation']]
            require(len(settled) == 1 and settled[0]['result'] == 'AUDIT_OPERATION_RESULT_COMMITTED',
                    'dotnet-tcp-original-held-operation-settled')
            cases[-1]['heldConclusion'] = settled[0]
            cases[-1]['committedReads'] = len(reads)
            for mode, value in (('bulk', 'copied 49189'), ('short', 'short frame: 3')):
                observe(mode, endpoints[0], {'ok': value}, peer)
            observe('limit', endpoints[0], {'err': 'stream SocketError'}, peer)
            observe('fresh-echo', endpoints[0], {'ok': 'pong'}, peer)
        operator.revoke()
        observe('revoked', endpoints[0])
        audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'dotnet-tcp-clean-shutdown')
    return {'status': 'passed', 'component': component, 'cases': cases, 'allowedContacts': sum(1 for c in cases if c['peer']),
            'alternateContacts': 0, 'cleanShutdown': True}
