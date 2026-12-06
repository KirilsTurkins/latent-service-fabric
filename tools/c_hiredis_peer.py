"""Exchange one bounded request with the ordinary hiredis command encoder and reply parser."""
import select
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor

from tools.phase2_operator_process import require

STOCK = {'echo': ('ok', 'echo-4'), 'set': ('ok', 'stored-2'), 'server-error': ('err', 'server-error-6'),
         'lost': ('err', 'receive-3'), 'missing-reply': ('err', 'receive-3'),
         'short-bulk': ('err', 'receive-3'), 'fresh': ('ok', 'echo-4')}


def exchange(peers, case, tag, *, release=None):
    ready, _, _ = select.select(peers, [], [], 10)
    require(ready == peers[:1], 'hiredis-authorized-peer')
    connection, _ = ready[0].accept()
    with connection, connection.makefile('rb') as wire:
        connection.settimeout(4)
        header = wire.readline(16)
        require(header in (b'*2\r\n', b'*3\r\n'), 'hiredis-request-array')
        parts = []
        for _ in range(int(header[1:])):
            raw = wire.readline(16)
            require(raw.startswith(b'$') and raw.endswith(b'\r\n') and raw[1:-2].isdigit(),
                    'hiredis-request-bulk-header')
            size = int(raw[1:-2])
            require(0 < size <= 32, 'hiredis-request-bulk-bound')
            parts.append(wire.read(size))
            require(wire.read(2) == b'\r\n', 'hiredis-request-terminator')
        mutation = case in ('set', 'lost')
        message = bytes((0, tag, 255, 13))
        expected = [b'SET', b'sdk:owned', message] if mutation else [b'ECHO', message]
        require(parts == expected, 'hiredis-command-arguments')
        if release is not None:
            require(release.wait(5), 'c-client-pending-read-not-released')
        if case in ('echo', 'fresh'):
            connection.sendall(b'$4\r\n' + message[:1])
            connection.sendall(message[1:] + b'\r\n')
        elif case == 'set':
            connection.sendall(b'+OK\r\n')
        elif case == 'server-error':
            connection.sendall(b'-ERR declined\r\n')
        elif case == 'short-bulk':
            connection.sendall(b'$4\r\n' + message[:2])
    return {'command': parts[0].decode('ascii'), 'arguments': [p.hex() for p in parts[1:]],
            'acceptedMutation': mutation, 'reply': case not in ('lost', 'missing-reply')}


def stock_cases(binary, tag):
    rows = {}
    with socket.create_server(('127.0.0.1', 0), backlog=4) as listener, ThreadPoolExecutor(1) as worker:
        for case, (outcome, expected) in STOCK.items():
            reply = worker.submit(exchange, [listener], case, tag)
            process = subprocess.run([binary, '127.0.0.1', str(listener.getsockname()[1]),
                                      str(int(case in ('set', 'lost')))], capture_output=True, check=True, timeout=8)
            peer = reply.result(timeout=12)
            require(process.stdout.decode('ascii').strip() == expected and not select.select([listener], [], [], 0.1)[0],
                    'hiredis-stock-result-' + case)
            rows[case] = {'value': expected, 'outcome': outcome, 'peer': peer}
    return rows
