"""Ordinary libcurl connection reuse and explicit new connections across two HTTPS transfers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
import select
import socket
import ssl
import subprocess

from tools.phase2_operator_process import require


# code, case, expected new sockets for the second transfer, original outbound charge
CASES = (
    ('r', 'https-reuse', 0, 2),
    ('c', 'https-peer-closes', 1, 3),
    ('f', 'https-force-fresh', 1, 3),
    ('a', 'https-switch-origin', 1, 4),
    ('d', 'https-denied-second', 0, 2),
    ('r', 'https-reuse-after-denial', 0, 2),
)


def expected(mode, connects, *, stock):
    if mode == 'd' and not stock:
        return 'curl-6/200-one-1/0--0'
    return 'curl-0/200-one-1/201-two-' + str(1 if mode == 'd' else connects)


def accept(listener, contexts, tls):
    require(select.select([listener], [], [], 10)[0], 'c-libcurl-pool-peer-accept')
    raw, _ = listener.accept()
    contexts.enter_context(raw)
    raw.settimeout(8)
    conn = contexts.enter_context(tls.wrap_socket(raw, server_side=True))
    require(conn.version() == 'TLSv1.3', 'c-libcurl-pool-peer-version')
    return conn


def request(conn, host, port, sequence):
    data = bytearray()
    while len(data) < 4096 and b'\r\n\r\n' not in data:
        chunk = conn.recv(min(1024, 4096 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    prefix, end, extra = bytes(data).partition(b'\r\n\r\n')
    lines = prefix.split(b'\r\n')
    require(end and not extra and lines[0] == f'GET /pool/{sequence} HTTP/1.1'.encode()
            and [line.lower() for line in lines[1:] if line.lower().startswith(b'host:')]
                == [f'host: {host}:{port}'.encode()], 'c-libcurl-pool-original-request')
    return {'path': f'/pool/{sequence}', 'host': host}


def exchange(peers, material, mode, *, stock):
    listener = peers[0]
    port = listener.getsockname()[1]
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3
    tls.options |= ssl.OP_NO_TICKET
    tls.load_cert_chain(material['directory'] / 'server.pem', material['directory'] / 'server.key')
    with ExitStack() as opened:
        first = accept(listener, opened, tls)
        requests = [request(first, 'second.test', port, 1)]
        close = mode == 'c'
        connection = b'close' if close else b'keep-alive'
        first.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: '
                      + connection + b'\r\n\r\none')
        if close:
            first.close()
        if mode == 'd' and not stock:
            return {'contacts': 1, 'requests': requests, 'tlsVersion': 'TLSv1.3'}
        reused = mode == 'r'
        second = first if reused else accept(listener, opened, tls)
        host = {'a': 'redirect.test', 'd': 'denied.test'}.get(mode, 'second.test')
        requests.append(request(second, host, port, 2))
        second.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 3\r\nConnection: close\r\n\r\ntwo')
        return {'contacts': 1 if reused else 2, 'requests': requests, 'tlsVersion': 'TLSv1.3'}


def stock_cases(binary, material):
    rows = []
    with socket.create_server(('127.0.0.1', 0), backlog=4) as listener, ThreadPoolExecutor(max_workers=1) as worker:
        for mode, name, connections, _ in CASES:
            served = worker.submit(exchange, [listener], material, mode, stock=True)
            result = subprocess.run([binary, str(listener.getsockname()[1]), '3', material['pin'],
                                     material['directory'] / 'ca.pem', 'pair-' + mode],
                                    env={'PATH': os.defpath, 'LC_ALL': 'C'}, timeout=18,
                                    capture_output=True, text=True, check=True)
            peer = served.result(timeout=12)
            require(result.stdout.strip() == expected(mode, connections, stock=True)
                    and not select.select([listener], [], [], 0.1)[0], 'c-libcurl-pool-stock-' + name)
            rows.append({'case': name, 'value': result.stdout.strip(), 'peer': peer})
    return rows


def signed_cases(observe, worker, peers, material):
    suffix = '\n' + material['pin'] + '\n' + material['trust']
    for mode, name, connections, charge in CASES:
        value = expected(mode, connections, stock=False)
        observe(name, '^' + mode + '3', {'err' if mode == 'd' else 'ok': value}, charge,
                dns_count=0, suffix=suffix, peer=worker.submit(exchange, peers, material, mode, stock=False))
