"""Compare neon's ordinary HTTP response parser and request body with stock C."""
from concurrent.futures import ThreadPoolExecutor
import select
import socket
import subprocess

from tools.phase2_operator_process import require

MODES = {'get': 'g', 'not-found': 'n', 'post': 'p', 'empty': 'e', 'lost': 'l', 'blocks': 'b',
         'truncated': 't', 'abandon': 'a', 'reuse': 'k', 'fresh': 'g'}
BODY = bytes.fromhex('00ff41805a')


def read_request(wire, mode, tag):
    method = 'POST' if mode in ('p', 'l') else 'GET'
    require(wire.readline(513) == f'{method} /{mode} HTTP/1.1\r\n'.encode(), 'neon-method-target')
    headers = {}
    for _ in range(32):
        line = wire.readline(1025)
        if line == b'\r\n':
            break
        name, sep, value = line.partition(b':')
        require(sep and len(line) <= 1024 and line.endswith(b'\r\n'), 'neon-header')
        headers[name.lower()] = value.strip()
    else:
        raise ValueError('neon-header-count')
    expected = bytes((0, tag, 255, 13)) if method == 'POST' else b''
    require(int(headers.get(b'content-length', b'0')) == len(expected), 'neon-request-length')
    body = wire.read(len(expected))
    require(body == expected, 'neon-request-body')
    return method, body


def block_exchange(connection, wire, mode, tag):
    length = len(BODY) + (3 if mode == 't' else 0)
    connection.sendall(f'HTTP/1.1 200 OK\r\nContent-Length: {length}\r\n\r\n'.encode() + BODY)
    paths = ['/' + mode]
    if mode == 'k':
        read_request(wire, 'again', tag)
        paths.append('/again')
        connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 1\r\nConnection: close\r\n\r\nR')
    if mode == 't':
        connection.shutdown(socket.SHUT_WR)
    if mode == 'a':
        try:
            require(wire.read(1) == b'', 'neon-peer-observed-abandon')
        except ConnectionResetError:
            pass  # The client may close while response bytes are still queued.
    return {'method': 'GET', 'path': paths[0], 'requestPaths': paths, 'declaredFirstBodyBytes': length,
            'offeredFirstBodyHex': BODY.hex(), 'closedByClient': mode == 'a', 'acceptedMutation': False, 'reply': True}


def exchange(peers, case, tag, *, gate=None):
    ready, _, _ = select.select(peers, [], [], 10)
    require(ready == peers[:1], 'neon-granted-peer')
    connection, _ = ready[0].accept()
    with connection, connection.makefile('rb') as wire:
        connection.settimeout(4)
        mode = MODES[case]
        method, body = read_request(wire, mode, tag)
        if mode in ('b', 't', 'a', 'k'):
            return block_exchange(connection, wire, mode, tag)
        if gate is not None:
            gate.hold_reply()
        sent = case != 'lost'
        if sent:
            status = {'not-found': '404 Not Found', 'empty': '204 No Content',
                      'post': '201 Created'}.get(case, '200 OK')
            header = f'HTTP/1.1 {status}\r\nX-Neon-Response: observed\r\nConnection: close\r\n'.encode()
            if case in ('get', 'fresh'):
                connection.sendall(header + b'Transfer-Encoding: chunked\r\n\r\n2\r\n' + BODY[:2] + b'\r\n')
                connection.sendall(b'3\r\n' + BODY[2:] + b'\r\n0\r\n\r\n')
            else:
                reply = {'post': body, 'not-found': b'absent', 'empty': b''}[case]
                connection.sendall(header + f'Content-Length: {len(reply)}\r\n\r\n'.encode() + reply)
        return {'method': method, 'path': '/' + mode, 'requestBodyHex': body.hex(),
                'acceptedMutation': method == 'POST', 'reply': sent}


def stock_cases(binary, tag):
    expected = {'get': '0/200/1/' + BODY.hex(), 'fresh': '0/200/1/' + BODY.hex(),
                'not-found': '0/404/1/616273656e74', 'empty': '0/204/1/',
                'blocks': '0/200/0/0/' + BODY.hex(), 'truncated': '0/200/-1/-1/' + BODY.hex(),
                'abandon': '0/200/1/-1/' + BODY[:2].hex(),
                'reuse': '0/200/0/0/' + BODY.hex() + '+0/200/0/0/52',
                'post': '0/201/1/' + bytes((0, tag, 255, 13)).hex()}
    rows = {}
    with socket.create_server(('127.0.0.1', 0), backlog=4) as peer, ThreadPoolExecutor(1) as pool:
        for case, mode in MODES.items():
            reply = pool.submit(exchange, [peer], case, tag)
            child = subprocess.run([binary, mode, str(peer.getsockname()[1])], capture_output=True,
                                   text=True, timeout=10)
            value = child.stdout.strip()
            if case == 'lost':
                require(child.returncode == 3 and value.split('/')[0] != '0'
                        and value.endswith('/0/0/'), 'neon-original-lost-post')
            else:
                require(child.returncode == (3 if case == 'truncated' else 0) and value == expected[case],
                        'neon-stock-' + case)
            rows[case] = {'value': value, 'outcome': 'ok' if child.returncode == 0 else 'err',
                          'peer': reply.result(timeout=12)}
            require(not select.select([peer], [], [], 0.05)[0], 'neon-stock-extra-contact')
    return rows
