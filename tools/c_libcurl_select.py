"""Exercise the same two libcurl connect-only sockets on the host and in a signed component."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
import select
import socket

from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

CASE = 'two-socket-select'
VALUE = 'fast-then-held-and-eof'


def exchange(peers):
    with ExitStack() as owners:
        connections = []
        for _ in range(2):
            require(select.select(peers, [], [], 10)[0] == [peers[0]], 'libcurl-select-allowed-peer')
            connection, _ = peers[0].accept()
            owners.enter_context(connection)
            connection.settimeout(8)
            # Accept both sockets before waiting for the guest to identify them.
            connections.append(connection)
        by_role = {}
        for connection in connections:
            role = connection.recv(1)
            require(role in (b'H', b'F') and role not in by_role, 'libcurl-select-independent-sockets')
            by_role[role] = connection
        held, fast = by_role[b'H'], by_role[b'F']
        require(held.recv(1) == b'G', 'libcurl-select-expiration-before-response')
        fast.sendall(b'f')
        require(fast.recv(1) == b'D', 'libcurl-select-fast-first')
        held.sendall(b'h')
        held.shutdown(socket.SHUT_WR)
        require(fast.recv(1) == b'' and held.recv(1) == b'', 'libcurl-select-original-sockets-closed')
    return {'contacts': 2, 'received': ['H', 'F', 'G', 'D'], 'returned': ['f', 'h'],
            'heldWriteHalfClosed': True, 'bothClientsClosed': True}


def stock_reference(binary, cases):
    with socket.create_server(('127.0.0.1', 0)) as listener, ThreadPoolExecutor(max_workers=1) as peer:
        incoming = peer.submit(exchange, [listener])
        url = 'http://127.0.0.1:' + str(listener.getsockname()[1]) + '/'
        result = run_bounded_result([str(binary), 'S', url], binary.parent,
                                    {'PATH': os.defpath, 'LC_ALL': 'C', 'TZ': 'UTC'}, 15, 65536)
        require(result.returncode == 0 and result.stdout.decode('ascii').strip() == VALUE, 'libcurl-select-stock-result')
        wire = incoming.result(timeout=10)
    signed = next(row for row in cases if row['case'] == CASE)
    require(signed['value'] == [{'ok': VALUE}] and signed['peer'] == wire, 'libcurl-select-stock-and-signed-wire')
    return {'case': CASE, 'value': VALUE, 'peer': wire, 'executable': file_identity(binary),
            'application': file_identity(ROOT / 'tools/fixtures/c-libcurl/socket-select.h')}
