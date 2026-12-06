"""Compare two simultaneous requests on the published native and signed libcurl multi API."""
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


def exchange(peers, mode):
    with ExitStack() as owners:
        sockets = {}
        for _ in range(2):
            require(select.select(peers, [], [], 10)[0] == [peers[0]], 'libcurl-multi-allowed-contact')
            connection, _ = peers[0].accept()
            owners.enter_context(connection)
            connection.settimeout(8)
            wire = owners.enter_context(connection.makefile('rb'))
            path = wire.readline(256)
            roles = {b'GET /multi/held HTTP/1.1\r\n': 'held', b'GET /multi/fast HTTP/1.1\r\n': 'fast'}
            require(path in roles and roles[path] not in sockets, 'libcurl-multi-original-request')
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
        held.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\n')
        fast.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 4\r\nConnection: close\r\n\r\nfast')
        require(fast_wire.read(1) == b'', 'libcurl-multi-fast-client-close')
        if mode != 'K':
            held.sendall(b'slow')
        try:
            require(held_wire.read(1) == b'', 'libcurl-multi-held-client-close')
        except ConnectionResetError:
            if mode != 'K':
                raise
    return {'contacts': 2, 'requests': sorted(sockets), 'bothRequestsBeforeReplies': True,
            'fastClosedFirst': True, 'heldBodyBytes': 0 if mode == 'K' else 4}


def stock_reference(binary, cases):
    observations = []
    with socket.create_server(('127.0.0.1', 0), backlog=4) as listener, ThreadPoolExecutor(1) as peer:
        origin = 'http://127.0.0.1:' + str(listener.getsockname()[1]) + '/multi/'
        for label, mode, expected in CASES:
            incoming = peer.submit(exchange, [listener], mode)
            result = run_bounded_result([str(binary), mode, origin], binary.parent,
                {'PATH': os.defpath, 'LC_ALL': 'C', 'TZ': 'UTC'}, 15, 65536)
            wire = incoming.result(timeout=12)
            value = result.stdout.decode('ascii').strip()
            require(result.returncode == 0 and value == expected, 'libcurl-multi-native-' + label)
            signed = next(row for row in cases if row['case'] == label)
            require(signed['value'] == [{'ok': value}] and signed['peer'] == wire,
                    'libcurl-multi-signed-native-' + label)
            observations.append({'case': label, 'value': value, 'peer': wire})
    return {'cases': observations, 'executable': file_identity(binary),
            'application': file_identity(ROOT / 'tools/fixtures/c-libcurl/multi-http.h')}
