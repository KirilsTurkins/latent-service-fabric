"""Compare released libcurl and its guest TLS backend against a controlled HTTPS peer."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import select
import socket
import ssl
import subprocess

from tools.phase2_operator_process import require
from tools.run_oci_registry_tests import openssl_path, tls_certificates

# Each case selects the TLS version, server, trust anchor and pinned public key.
CASES = (
    ('https-tls12', '2', 'endpoint', 'endpoint', 'endpoint', 0),
    ('https-tls13', '3', 'endpoint', 'endpoint', 'endpoint', 0),
    ('https-wrong-root', '2', 'endpoint', 'other', 'endpoint', 60),
    ('https-wrong-hostname', '2', 'other', 'other', 'other', 60),
    ('https-wrong-pin', '3', 'endpoint', 'endpoint', 'other', 90),
    ('https-fresh', '3', 'endpoint', 'endpoint', 'endpoint', 0),
)


def materials(directory):
    result = {}
    openssl = openssl_path()
    for label, name in (('endpoint', 'second.test'), ('other', 'other.test')):
        path = directory / label
        path.mkdir(mode=0o700)
        tls_certificates(path, dns_names=(name, 'redirect.test', 'denied.test') if label == 'endpoint' else (name,))
        key = subprocess.check_output([openssl, 'x509', '-in', path / 'server.pem', '-pubkey', '-noout'], timeout=15)
        der = subprocess.run([openssl, 'pkey', '-pubin', '-outform', 'DER'], input=key,
                             check=True, capture_output=True, timeout=15).stdout
        result[label] = {'directory': path, 'pin': 'sha256//' + base64.b64encode(hashlib.sha256(der).digest()).decode('ascii'),
                         'trust': (path / 'ca.pem').read_text(encoding='ascii')}
    return result


def exchange(peers, version, directory, accepted):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    selected = ssl.TLSVersion.TLSv1_3 if version == '3' else ssl.TLSVersion.TLSv1_2
    tls.minimum_version = tls.maximum_version = selected
    tls.options |= ssl.OP_NO_TICKET
    tls.load_cert_chain(directory / 'server.pem', directory / 'server.key')
    ready, _, _ = select.select(peers, [], [], 10)
    require(ready == [peers[0]], 'c-libcurl-https-permitted-endpoint')
    raw, _ = peers[0].accept()
    with raw:
        raw.settimeout(12)
        try:
            channel = tls.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, ConnectionResetError) as error:
            require(not accepted, 'c-libcurl-https-unexpected-handshake-failure')
            return {'contacts': 1, 'tlsVersion': None, 'authenticatedRequest': False,
                    'handshakeError': type(error).__name__}
        with channel:
            protocol = channel.version()
            require(protocol == ('TLSv1.3' if version == '3' else 'TLSv1.2'), 'c-libcurl-https-version')
            data = bytearray()
            while b'\r\n\r\n' not in data and len(data) < 4096:
                try:
                    block = channel.recv(1024)
                except (ssl.SSLError, ConnectionResetError):
                    if accepted:
                        raise
                    break
                if not block:
                    break
                data.extend(block)
            if accepted:
                head, end, extra = bytes(data).partition(b'\r\n\r\n')
                lines = head.split(b'\r\n')
                host = ('host: second.test:' + str(peers[0].getsockname()[1])).encode('ascii')
                require(end and not extra and lines[0] == b'GET /tls HTTP/1.1' and host in [
                    line.lower() for line in lines[1:]], 'c-libcurl-https-actual-request')
                channel.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 6\r\nConnection: close\r\n\r\ntls-ok')
            else:
                require(not data, 'c-libcurl-https-refusal-before-http')
            return {'contacts': 1, 'tlsVersion': protocol, 'authenticatedRequest': accepted, 'handshakeError': None}


def expected(code):
    return {'ok': 'curl-0/http-200/tls-ok'} if code == 0 else {'err': f'curl-{code}/http-0/'}


def signed_cases(observe, worker, peers, pki):
    for label, version, server, trust, pin, code in CASES:
        suffix = '\n' + pki[pin]['pin'] + '\n' + pki[trust]['trust']
        observe(label, '!' + version, expected(code), 2, budget=2, dns_count=0, suffix=suffix,
                peer=worker.submit(exchange, peers, version, pki[server]['directory'], code == 0))


def stock_cases(binary, pki):
    results = []
    with socket.create_server(('127.0.0.1', 0), backlog=2) as peer, ThreadPoolExecutor(max_workers=1) as worker:
        for label, version, server, trust, pin, code in CASES:
            served = worker.submit(exchange, [peer], version, pki[server]['directory'], code == 0)
            response = subprocess.run([binary, str(peer.getsockname()[1]), version, pki[pin]['pin'],
                                       pki[trust]['directory'] / 'ca.pem'], capture_output=True, text=True,
                                      env={'PATH': os.defpath, 'LC_ALL': 'C'}, timeout=18, check=True)
            observed = response.stdout.strip()
            require(observed == next(iter(expected(code).values())), 'c-libcurl-stock-' + label + '-' + observed[:80])
            results.append({'case': label, 'value': observed, 'peer': served.result(timeout=12)})
    return results
