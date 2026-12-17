"""Compare stock and signed libcurl redirects, HTTP status, truncated bodies and callback refusal."""
from concurrent.futures import ThreadPoolExecutor
import os
import select
import socket
import ssl
import subprocess
import time

from tools.phase2_operator_process import require


# Each response comes from the same controlled listener. The client sees the original HTTP origins.
CASES = (
    ('https-http-error', 'curl-0/http-418/tea'),
    ('https-truncated-body', 'curl-18/http-200/cut'),
    ('https-truncated-tls', 'curl-56/http-200/cut'),
    ('https-callback-refusal', 'curl-23/http-200/'),
    ('https-redirect-same-origin', 'curl-0/http-200/final'),
    ('https-redirect-cross-origin', 'curl-0/http-200/final'),
    ('https-redirect-denied', 'curl-6/http-307/'),
    ('https-response-fresh', 'curl-0/http-200/fresh'),
)
REDIRECTS = {
    'https-redirect-same-origin': 'second.test',
    'https-redirect-cross-origin': 'redirect.test',
    'https-redirect-denied': 'denied.test',
}
RESPONSES = {
    'https-http-error': ('418 Teapot', 3, b'tea'),
    'https-truncated-body': ('200 OK', 9, b'cut'),
    'https-truncated-tls': ('200 OK', 9, b'cut'),
    'https-callback-refusal': ('200 OK', 17, b'0123456789abcdef!'),
    'https-response-fresh': ('200 OK', 5, b'fresh'),
}


def serve(peers, tls, host, path, authority, response, *, close_notify=False):
    ready = select.select(peers, [], [], 12)[0]
    require(ready == [peers[0]], 'c-libcurl-https-response-one-original-peer')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(8)
        with tls.wrap_socket(connection, server_side=True) as channel:
            require(channel.version() == 'TLSv1.3', 'c-libcurl-response-negotiated-version')
            header = bytearray()
            while b'\r\n\r\n' not in header and len(header) < 4096:
                chunk = channel.recv(min(1024, 4096 - len(header)))
                if not chunk:
                    break
                header.extend(chunk)
            head, end, extra = bytes(header).partition(b'\r\n\r\n')
            lines = head.split(b'\r\n')
            expected_host = f'host: {host}:{peers[0].getsockname()[1]}'.encode()
            require(end and not extra and lines[0] == f'GET {path} HTTP/1.1'.encode()
                    and [line.lower() for line in lines[1:] if line.lower().startswith(b'host:')] == [expected_host],
                    'c-libcurl-response-original-url')
            selected = [line for line in lines[1:] if line.lower().startswith(b'authorization:')]
            require(selected == ([b'Authorization: SDK-redirect-control'] if authority else []),
                    'c-libcurl-response-authorization-origin')
            channel.sendall(response)
            if close_notify:
                # OpenSSL sends close_notify before it asks to read the client's reply.
                # The finite fixture needs the authenticated end of this direction only.
                channel.setblocking(False)
                deadline = time.monotonic() + 8
                while True:
                    try:
                        channel.unwrap().close()
                        break
                    except ssl.SSLWantReadError:
                        break
                    except ssl.SSLWantWriteError:
                        require(select.select([], [channel], [], max(0, deadline - time.monotonic()))[1],
                                'c-libcurl-response-close-notify-write')
    return {'host': host, 'path': path, 'authorizationMarker': authority}


def exchange(peers, directory, label, *, stock):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3
    tls.load_cert_chain(directory / 'server.pem', directory / 'server.key')
    target = REDIRECTS.get(label)
    if target:
        port = peers[0].getsockname()[1]
        location = f'https://{target}:{port}/final'
        redirect = ('HTTP/1.1 307 Temporary Redirect\r\nLocation: ' + location
                    + '\r\nContent-Length: 0\r\nConnection: close\r\n\r\n').encode()
        requests = [serve(peers, tls, 'second.test', '/tls', True, redirect)]
        if stock or label != 'https-redirect-denied':
            final = b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nfinal'
            requests.append(serve(peers, tls, target, '/final', target == 'second.test', final))
    else:
        status, length, body = RESPONSES[label]
        response = f'HTTP/1.1 {status}\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n'.encode() + body
        requests = [serve(peers, tls, 'second.test', '/tls', True, response,
                          close_notify=label == 'https-truncated-body')]
    return {'contacts': len(requests), 'requests': requests, 'tlsVersion': 'TLSv1.3'}


def signed_cases(observe, worker, peers, material):
    suffix = '\n' + material['pin'] + '\n' + material['trust']
    for label, value in CASES:
        charge = {'https-redirect-same-origin': 3, 'https-redirect-cross-origin': 4}.get(label, 2)
        expected = {'ok' if value.startswith('curl-0/') else 'err': value}
        observe(label, '>3', expected, charge, dns_count=0, suffix=suffix,
                peer=worker.submit(exchange, peers, material['directory'], label, stock=False))


def stock_cases(binary, material):
    result = []
    with socket.create_server(('127.0.0.1', 0), backlog=3) as peer, ThreadPoolExecutor(max_workers=1) as worker:
        for label, value in CASES:
            served = worker.submit(exchange, [peer], material['directory'], label, stock=True)
            run = subprocess.run([binary, str(peer.getsockname()[1]), '3', material['pin'],
                                  material['directory'] / 'ca.pem', 'redirect'], capture_output=True, text=True,
                                 env={'PATH': os.defpath, 'LC_ALL': 'C'}, timeout=18, check=True)
            expected = 'curl-0/http-200/final' if label == 'https-redirect-denied' else value
            observed = served.result(timeout=12)
            require(run.stdout.strip() == expected and not select.select([peer], [], [], 0.1)[0],
                    'c-libcurl-https-response-stock-' + label + '-' + run.stdout.strip()[:65])
            result.append({'case': label, 'value': run.stdout.strip(), 'peer': observed})
    return result
