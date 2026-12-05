"""One local SMTP peer for the released libcurl upload implementation."""
from concurrent.futures import ThreadPoolExecutor
import os
import select
import socket

from tools.build_process import run_bounded_result
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

from tools.phase2_operator_process import require

MESSAGE = b'Subject: standard socket\r\n\r\n.first\r\nlast\r\n'


def exchange(peers, disposition):
    require(disposition in ('accepted', 'rejected', 'response-lost'), 'libcurl-smtp-peer-mode')
    require(select.select(peers, [], [], 8)[0] == [peers[0]], 'libcurl-smtp-permitted-contact')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(4)
        with connection.makefile('rb') as wire:
            def command(expected):
                require(wire.readline(192) == expected + b'\r\n', 'libcurl-smtp-wire-command')

            connection.sendall(b'220 peer.example.test ESMTP\r\n')
            command(b'EHLO client.example.test')
            connection.sendall(b'250 peer.example.test\r\n')
            command(b'MAIL FROM:<sender@example.test>')
            connection.sendall(b'250 sender accepted\r\n')
            command(b'RCPT TO:<recipient@example.test>')
            committed = False
            if disposition == 'rejected':
                connection.sendall(b'550 recipient refused\r\n')
            else:
                connection.sendall(b'250 recipient accepted\r\n')
                command(b'DATA')
                connection.sendall(b'354 Send content\r\n')
                for line in (b'Subject: standard socket', b'', b'..first', b'last', b'.'):
                    command(line)
                committed = True
                if disposition == 'accepted':
                    connection.sendall(b'250 enqueued\r\n')
            if disposition != 'response-lost':
                remaining = wire.readline(192)
                require(remaining in (b'QUIT\r\n', b''), 'libcurl-smtp-end-of-session')
                if remaining:
                    connection.sendall(b'221 closing\r\n')
            return {'case': disposition, 'contacts': 1, 'recipientAccepted': disposition != 'rejected',
                    'dataCommitted': committed, 'messageBytes': len(MESSAGE) if committed else 0,
                    'replyAfterCommit': disposition == 'accepted'}


def native_reference(source, work, cases):
    """Build the same published sources with native sockets and compare the SMTP wire and API results."""
    work.mkdir(mode=0o700)
    build = work / 'build'
    fixture = ROOT / 'tools/fixtures/c-libcurl'
    disabled = ('BUILD_SHARED_LIBS', 'BUILD_CURL_EXE', 'BUILD_TESTING', 'BUILD_EXAMPLES',
                'BUILD_LIBCURL_DOCS', 'BUILD_MISC_DOCS', 'CURL_ENABLE_SSL', 'CURL_USE_LIBPSL',
                'CURL_USE_LIBSSH2', 'CURL_ZLIB', 'CURL_BROTLI', 'CURL_ZSTD', 'ENABLE_THREADED_RESOLVER',
                'ENABLE_ARES', 'USE_LIBIDN2', 'CURL_USE_LIBIDN2')
    environment = {'PATH': os.defpath, 'LC_ALL': 'C', 'TZ': 'UTC'}

    def invoke(label, argv, seconds):
        result = run_bounded_result([str(arg) for arg in argv], work, environment, seconds, 4 * 1024 * 1024)
        (work / (label + '.stderr')).write_bytes(result.stderr)
        require(result.returncode == 0, 'libcurl-smtp-stock-' + label)
        return result.stdout

    invoke('configure', ['cmake', '-G', 'Ninja', '-S', source, '-B', build, '-DBUILD_STATIC_LIBS=ON',
                         '-DCMAKE_BUILD_TYPE=Release', *['-D' + option + '=OFF' for option in disabled],
                         '-DCURL_DISABLE_LDAP=ON', '-DCURL_DISABLE_LDAPS=ON'], 240)
    invoke('build', ['cmake', '--build', build, '--parallel', '3', '--target', 'libcurl_static'], 600)
    library = build / 'lib/libcurl.a'
    reference = work / 'smtp-reference'
    invoke('link', ['cc', '-I', source / 'include', fixture / 'smtp-reference.c', library,
                    '-lpthread', '-o', reference], 60)
    observations = []
    with socket.create_server(('127.0.0.1', 0)) as peer, ThreadPoolExecutor(max_workers=1) as worker:
        url = f'smtp://127.0.0.1:{peer.getsockname()[1]}/client.example.test'
        for disposition in ('accepted', 'rejected', 'response-lost'):
            signed = next(row for row in cases if row['case'] == 'smtp-' + disposition)
            pending = worker.submit(exchange, [peer], disposition)
            value = invoke(disposition, [reference, url], 12).decode('ascii').strip()
            observed = pending.result(timeout=8)
            require(signed['value'] == [{'ok' if disposition == 'accepted' else 'err': value}]
                    and signed['peer'] == observed and not select.select([peer], [], [], 0.1)[0],
                    'libcurl-smtp-stock-signed-comparison-' + disposition)
            observations.append({'result': value, 'peer': observed})
    return {'library': file_identity(library), 'application': file_identity(fixture / 'smtp-transfer.h'),
            'cases': observations}


def observe_cases(observe, worker, peers):
    observe('smtp-denied-before-dns', 'X', {'err': 'curl-6/smtp-0/upload-0'}, 0, dns_count=0)
    observe('smtps-unavailable', 'A', {'err': 'curl-1/smtp-0/upload-0'}, 0, dns_count=0)
    for disposition, expected in (
        ('accepted', {'ok': 'curl-0/smtp-250/upload-42'}),
        ('rejected', {'err': 'curl-55/smtp-550/upload-0'}),
        ('response-lost', {'err': 'curl-56/smtp-354/upload-42'}),
    ):
        dynamic = disposition == 'accepted'
        observe('smtp-' + disposition, 'S' if dynamic else 'T', expected, 2, budget=4, dns_count=2 if dynamic else 0,
                peer=worker.submit(exchange, peers, disposition))
