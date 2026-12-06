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
# Each trial starts with an empty handle and the peer sets a host-only Secure cookie for /pool.
COOKIE_CASES = (
    ('m', 'https-cookie-accepted', 0, 2),
    ('p', 'https-cookie-outside-path', 0, 2),
    ('h', 'https-cookie-other-host', 1, 4),
    ('n', 'https-cookie-fresh-handle', 1, 4),
    ('z', 'https-cookie-explicit-clear', 0, 2),
    ('s', 'https-cookie-requires-secure-transport', 1, 3),
    ('o', 'https-cookie-default-handle', 0, 2),
)
COOKIE_MODES = frozenset(case[0] for case in COOKIE_CASES)


def expected(mode, connects, *, stock):
    if mode == 'd' and not stock:
        return 'curl-6/200-one-1/0--0'
    return 'curl-0/200-one-1/201-two-' + str(1 if mode == 'd' else connects)


def accept(listener, contexts, tls):
    require(select.select([listener], [], [], 10)[0], 'c-libcurl-pool-peer-accept')
    raw, _ = listener.accept()
    contexts.enter_context(raw)
    raw.settimeout(8)
    if tls is None:
        return raw
    conn = contexts.enter_context(tls.wrap_socket(raw, server_side=True))
    require(conn.version() == 'TLSv1.3', 'c-libcurl-pool-peer-version')
    return conn


def request(conn, host, port, path, *, expect_cookie=None):
    data = bytearray()
    while len(data) < 4096 and b'\r\n\r\n' not in data:
        chunk = conn.recv(min(1024, 4096 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    prefix, end, extra = bytes(data).partition(b'\r\n\r\n')
    lines = prefix.split(b'\r\n')
    require(end and not extra and lines[0] == f'GET {path} HTTP/1.1'.encode()
            and [line.lower() for line in lines[1:] if line.lower().startswith(b'host:')]
                == [f'host: {host}:{port}'.encode()], 'c-libcurl-pool-original-request')
    result = {'path': path, 'host': host}
    if expect_cookie is not None:
        cookies = [line.partition(b':')[2].strip() for line in lines[1:] if line.lower().startswith(b'cookie:')]
        require(cookies == ([b'lsf_sample=one'] if expect_cookie else []), 'c-libcurl-cookie-scope')
        result['receivedSessionCookie'] = bool(cookies)
    return result


def exchange(peers, material, mode, *, stock):
    listener = peers[0]
    port = listener.getsockname()[1]
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3
    tls.options |= ssl.OP_NO_TICKET
    tls.load_cert_chain(material['directory'] / 'server.pem', material['directory'] / 'server.key')
    with ExitStack() as opened:
        first = accept(listener, opened, tls)
        cookie_case = mode in COOKIE_MODES
        requests = [request(first, 'second.test', port, '/pool/1', expect_cookie=False if cookie_case else None)]
        close = mode == 'c'
        connection = b'close' if close else b'keep-alive'
        cookie = b'Set-Cookie: lsf_sample=one; Path=/pool; Secure; HttpOnly\r\n' if cookie_case else b''
        first.sendall(b'HTTP/1.1 200 OK\r\n' + cookie + b'Content-Length: 3\r\nConnection: '
                      + connection + b'\r\n\r\none')
        if close:
            first.close()
        if mode == 'd' and not stock:
            return {'contacts': 1, 'requests': requests, 'tlsVersion': 'TLSv1.3'}
        reused = mode in ('r', 'm', 'p', 'z', 'o')
        second = first if reused else accept(listener, opened, None if mode == 's' else tls)
        host = {'a': 'redirect.test', 'h': 'redirect.test', 'd': 'denied.test'}.get(mode, 'second.test')
        path = '/outside/2' if mode == 'p' else '/pool/2'
        requests.append(request(second, host, port, path, expect_cookie=(mode == 'm') if cookie_case else None))
        second.sendall(b'HTTP/1.1 201 Created\r\nContent-Length: 3\r\nConnection: close\r\n\r\ntwo')
        seen = {'contacts': 1 if reused else 2, 'requests': requests, 'tlsVersion': 'TLSv1.3'}
        if cookie_case:
            seen['secondScheme'] = 'http' if mode == 's' else 'https'
        return seen


def stock_cases(binary, material, *, cases=CASES):
    rows = []
    with socket.create_server(('127.0.0.1', 0), backlog=4) as listener, ThreadPoolExecutor(max_workers=1) as worker:
        for mode, name, connections, _ in cases:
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


def signed_cases(observe, worker, peers, material, *, cases=CASES):
    suffix = '\n' + material['pin'] + '\n' + material['trust']
    for mode, name, connections, charge in cases:
        value = expected(mode, connections, stock=False)
        observe(name, '^' + mode + '3', {'err' if mode == 'd' else 'ok': value}, charge,
                dns_count=0, suffix=suffix, peer=worker.submit(exchange, peers, material, mode, stock=False))
