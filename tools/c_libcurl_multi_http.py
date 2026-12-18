"""Compare simultaneous transfers on stock and signed libcurl, using multi or one easy handle per pthread."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
import select
import socket

from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

CASES = (
    ('multi-two-completions', 'M', 'fast-0-201-fast/held-0-200-slow'),
    ('multi-callback-refusal', 'J', 'fast-23-201-fast/held-0-200-slow'),
    ('multi-remove-pending', 'K', 'fast-0-201-fast/held-removed-0'),
    ('multi-fresh-pair', 'M', 'fast-0-201-fast/held-0-200-slow'),
)


THREAD_CASES = (
    ('pthread-two-blocking-easy', 'P', 'fast-0-201-fast/held-0-200-slow'),
    ('pthread-callback-refusal', 'E', 'fast-23-201-fast/held-0-200-slow'),
    ('pthread-partial-body', 'B', 'fast-0-201-fast/held-18-200-slow'),
    ('pthread-fresh-pair', 'P', 'fast-0-201-fast/held-0-200-slow'),
)


def exchange(peers, mode):
    threaded = mode in ('P', 'E', 'B')
    prefix = b'/threads/' if threaded else b'/multi/'
    destinations = {'held': peers[0], 'fast': peers[1] if threaded else peers[0]}
    with ExitStack() as owners:
        sockets = {}
        for _ in range(2):
            ready = select.select(peers, [], [], 10)[0]
            require(ready and all(listener in destinations.values() for listener in ready), 'libcurl-multi-allowed-contact')
            listener = ready[0]
            connection, _ = listener.accept()
            owners.enter_context(connection)
            connection.settimeout(8)
            wire = owners.enter_context(connection.makefile('rb'))
            path = wire.readline(256)
            roles = {b'GET ' + prefix + role.encode('ascii') + b' HTTP/1.1\r\n': role for role in ('held', 'fast')}
            require(path in roles and roles[path] not in sockets and listener is destinations[roles[path]],
                    'libcurl-multi-original-request')
            total = len(path)
            while True:
                line = wire.readline(1024)
                total += len(line)
                require(line.endswith(b'\r\n') and total <= 8192, 'libcurl-multi-request-headers')
                if line == b'\r\n':
                    break
            sockets[roles[path]] = connection, wire
        held, held_wire = sockets['held']
        fast, fast_wire = sockets['fast']
        declared = b'6' if mode == 'B' else b'4'
        held.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: ' + declared + b'\r\nConnection: close\r\n\r\n')
        fast.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 4\r\nConnection: close\r\n\r\nfast')
        require(fast_wire.read(1) == b'', 'libcurl-multi-fast-client-close')
        if mode != 'K':
            held.sendall(b'slow')
            if mode == 'B':
                held.shutdown(socket.SHUT_WR)
        try:
            require(held_wire.read(1) == b'', 'libcurl-multi-held-client-close')
        except ConnectionResetError:
            if mode != 'K':
                raise
    return {'contacts': 2, 'requests': sorted(sockets), 'bothRequestsBeforeReplies': True,
            'fastClosedFirst': True, 'heldBodyBytes': 0 if mode == 'K' else 4}


def stock_reference(binary, cases, *, threaded=False):
    observations = []
    with ExitStack() as owners, ThreadPoolExecutor(1) as peer:
        listeners = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=4))
                     for _ in range(2 if threaded else 1)]
        path = 'threads' if threaded else 'multi'
        origins = [f'http://127.0.0.1:{listener.getsockname()[1]}/{path}/' for listener in listeners]
        for label, mode, expected in (THREAD_CASES if threaded else CASES):
            incoming = peer.submit(exchange, listeners, mode)
            result = run_bounded_result([str(binary), mode, *origins], binary.parent,
                {'PATH': os.defpath, 'LC_ALL': 'C', 'TZ': 'UTC'}, 15, 65536)
            wire = incoming.result(timeout=12)
            value = result.stdout.decode('ascii').strip()
            require(result.returncode == 0 and value == expected, 'libcurl-multi-native-' + label)
            signed = next(row for row in cases if row['case'] == label)
            require(signed['value'] == [{'ok': value}] and signed['peer'] == wire,
                    'libcurl-multi-signed-native-' + label)
            observations.append({'case': label, 'value': value, 'peer': wire})
    return {'cases': observations, 'executable': file_identity(binary),
            'application': file_identity(ROOT / 'tools/fixtures/c-libcurl' / ('threaded-http.h' if threaded else 'multi-http.h'))}
