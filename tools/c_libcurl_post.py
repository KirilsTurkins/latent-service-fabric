"""Observe binary libcurl POST bodies, lost replies and cancellation on a one-cell node."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
from threading import Event
import time

from tools.c_thread_runtime_node import usage
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.phase2_operator_process import require, write_json
from tools.phase2_operator_scenario import NODE_ID
from tools.rust_capsule_node import finish_call, selected_revision, start_call


def receive_headers(connection):
    request = bytearray()
    while b'\r\n\r\n' not in request:
        chunk = connection.recv(min(1024, 4096 - len(request)))
        require(bool(chunk), 'c-libcurl-incomplete-or-oversized-request')
        request.extend(chunk)
    headers, body = bytes(request).split(b'\r\n\r\n', 1)
    return headers.split(b'\r\n'), body


def post_exchange(peers, journal: Path, expected: bytes, reply: str, committed=None):
    """The peer publishes a commit only after receiving the complete body."""
    require(reply in ('created', 'lost', 'held'), 'c-libcurl-post-reply-mode')
    listener = peers[0]
    require(select.select(peers, [], [], 10)[0] == [listener], 'c-libcurl-post-peer')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(8)
        lines, body = receive_headers(connection)
        require(lines[0] == b'POST /submit HTTP/1.1', 'c-libcurl-post-method-target')
        headers = [line.lower() for line in lines[1:]]
        required = (b'host: 127.0.0.1:' + str(listener.getsockname()[1]).encode('ascii'),
                    b'content-type: application/octet-stream', b'content-length: 4')
        require(all(headers.count(line) == 1 for line in required), 'c-libcurl-post-headers')
        while len(body) < 4:
            chunk = connection.recv(4 - len(body))
            require(bool(chunk), 'c-libcurl-post-incomplete-body')
            body += chunk
        require(body == expected, 'c-libcurl-post-captured-buffer')
        with journal.open('xb') as entry:
            entry.write(body)
        if committed is not None:
            committed.set()
        if reply == 'created':
            connection.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 5\r\nConnection: close\r\n\r\nsaved')
        if reply != 'held':
            connection.shutdown(socket.SHUT_WR)
        require(connection.recv(1) == b'', 'c-libcurl-post-client-retired')
    require(journal.read_bytes() == expected, 'c-libcurl-post-persisted')
    return {'requestLine': lines[0].decode('ascii'), 'contentType': 'application/octet-stream',
            'committedBodyHex': body.hex(), 'responseStatus': 201 if reply == 'created' else None,
            'peerObservedClientClose': True, 'contacts': 1}


def cancel(client, activation):
    receipt = client.call('activation', 'cancel', activation, '--reason', 'signed libcurl POST cancellation')
    require(receipt['outcomeKnown'] and receipt['data']['activationId'] == activation
            and receipt['data']['disposition'] == 'accepted', 'c-libcurl-post-cancel-accepted')
    return receipt['data']['disposition']


def cancelled_result(client, process, revision):
    row = finish_call(client, process)
    response = row['response']
    require(row['exitCode'] == 4 and row['decoded'] is None and row['processReaped']
            and response['outcomeKnown'] and response['error']['code'] == 'cancelled'
            and response['data']['resolvedRevision'] == revision, 'c-libcurl-post-original-cancelled-result')
    return response['data']['consumption']


def settled_post_audit(journal):
    """Match the original request's peer-confirmed write and each subsequent terminal."""
    events = journal['events']
    require(len({event['sequence'] for event in events}) == len(events), 'c-libcurl-duplicate-journal-sequence')
    attempts = {event['sequence']: event['operation'] for event in events if event['kind'] == 'attempt'}
    outcomes = [event for event in events if event['kind'] == 'outcome']
    settled = {event['attemptSequence'] for event in outcomes}
    require(len(settled) == len(outcomes) and all(
        attempts.get(event['attemptSequence']) == event['operation']
        and int(event['attemptSequence']) < int(event['sequence']) for event in outcomes),
        'c-libcurl-cancel-audit-pairing')
    if not attempts or settled != attempts.keys():
        return None
    writes = [int(event['sequence']) for event in outcomes if event['operation'] == 'write'
              and event['result'] == 'AUDIT_OPERATION_RESULT_COMMITTED']
    unknown = [event for event in outcomes if event['result'] == 'AUDIT_OPERATION_RESULT_UNKNOWN']
    require(writes and len(unknown) <= 1 and all(
        event['operation'] in ('read', 'ready') and event['reason'] == 'mutation-uncertain'
        and int(event['attemptSequence']) > max(writes) for event in unknown),
        'c-libcurl-cancel-audit-after-confirmed-write')
    require(journal['scopeUnknownOutcomes'] == len(unknown), 'c-libcurl-unrelated-unknown-audit-outcome')
    return {'committedWriteSequences': writes, 'unknown': unknown, 'unknownOutcomes': len(unknown)}


def cancelled_post_audit(client, activation):
    # The broker can observe cancellation on either side of read/readiness dispatch.
    until = min(client.deadline, time.monotonic() + 5)
    while time.monotonic() < until:
        journal = original_stream_operations(client, activation)
        write_json(client.evidence / 'curl-post-cancel-audit.json', journal)
        result = settled_post_audit(journal)
        if result is not None:
            audit_cleanup_ready(client, expected_unknown_outcomes=result['unknownOutcomes'])
            return result
        time.sleep(0.01)
    raise ValueError('c-libcurl-cancel-audit-retirement-deadline')


def cancellation_cases(client, target, peers, journal):
    """Hold one committed POST, observe the queued caller, then cancel each by ID."""
    audit_cleanup_ready(client)
    held_id = 'curl-post-cancel-dispatched'
    queued_id = 'curl-post-cancel-queued'
    argument = ['u' + str(peers[0].getsockname()[1])]
    committed = Event()
    revision = selected_revision(client, target)
    with ThreadPoolExecutor(max_workers=1) as peer, ExitStack() as processes:
        exchange = peer.submit(post_exchange, peers, journal, b'Z\x00B\xff', 'held', committed)
        held = start_call(client, target, 'greeting', 'greet', argument, held_id)
        processes.callback(held.close)
        if not committed.wait(5):
            if exchange.done():
                exchange.result()
            raise ValueError('c-libcurl-pending-post-commit')
        queued = start_call(client, target, 'greeting', 'greet', argument, queued_id)
        processes.callback(queued.close)
        until = min(client.deadline, time.monotonic() + 2)
        while True:
            require(time.monotonic() < until and not held.owner.exited() and not queued.owner.exited(),
                    'c-libcurl-pending-posts')
            inventory = client.call('node', 'get', NODE_ID)['data']['inventory']
            cells = inventory['cellCapacity']
            if int(inventory['queueDepth']) == 1:
                require(len(cells) == 1 and int(cells[0]['total']) == int(cells[0]['active']) == 1
                        and int(cells[0]['queueDepth']) == 1, 'c-libcurl-sole-cell-and-queued-post')
                break
        queued_ack = cancel(client, queued_id)
        queued_use = cancelled_result(client, queued, revision)
        require(all(int(v) == 0 for k, v in queued_use.items() if k != 'wallTimeMicros')
                and not held.owner.exited() and not exchange.done() and not select.select(peers, [], [], 0)[0],
                'c-libcurl-queued-no-guest-or-second-peer')
        held_ack = cancel(client, held_id)
        held_use = cancelled_result(client, held, revision)
        observation = exchange.result(timeout=8)
        require(int(held_use['outboundRequests']) == 1 and not select.select(peers, [], [], 0.1)[0],
                'c-libcurl-cancelled-post-once')
    owners = usage(client, target, idle=True)['nodeUsage']
    require(int(owners['streamQuarantinedConnections']) == int(owners['counters']['stream_owners']) == 0,
            'c-libcurl-post-cancel-retirement')
    return [{'case': 'post-cancel-before-dispatch', 'error': 'cancelled', 'cancellation': queued_ack,
             'observedQueueDepth': 1, 'consumption': queued_use, 'contacts': 0},
            {'case': 'post-cancel-after-dispatch', 'error': 'cancelled', 'cancellation': held_ack,
             'peer': observation, 'consumption': held_use, 'contacts': 1,
             'audit': cancelled_post_audit(client, held_id)}]
