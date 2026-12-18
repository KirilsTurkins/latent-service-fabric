"""One local SMTP peer for the released libcurl upload implementation."""
from concurrent.futures import ThreadPoolExecutor
import select
import socket

from tools.c_libcurl_configure import build_reference
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

from tools.phase2_operator_process import require

MESSAGE = b'Subject: standard socket\r\n\r\n.first\r\nlast\r\n'


def command(wire, expected):
    if wire.readline(192) != expected + b'\r\n':
        stage = {b'EHLO': 'greeting', b'STARTTLS': 'upgrade', b'MAIL': 'sender', b'RCPT': 'recipient',
                 b'DATA': 'data', b'.': 'terminator'}.get(expected.partition(b' ')[0], 'content')
        require(False, 'libcurl-smtp-wire-' + stage)


def deliver(connection, wire, disposition, *, message=MESSAGE):
    command(wire, b'MAIL FROM:<sender@example.test>')
    connection.sendall(b'250 sender accepted\r\n')
    command(wire, b'RCPT TO:<recipient@example.test>')
    committed = False
    if disposition == 'rejected':
        connection.sendall(b'550 recipient refused\r\n')
    else:
        connection.sendall(b'250 recipient accepted\r\n')
        command(wire, b'DATA')
        connection.sendall(b'354 Send content\r\n')
        require(message.endswith(b'\r\n') and len(message) <= 4096, 'smtp-fixture-message-bound')
        for line in message[:-2].split(b'\r\n'):
            command(wire, b'.' + line if line.startswith(b'.') else line)
        command(wire, b'.')
        committed = True
        if disposition == 'accepted':
            connection.sendall(b'250 enqueued\r\n')
    if disposition != 'response-lost':
        remaining = wire.readline(192)
        require(remaining in (b'QUIT\r\n', b''), 'libcurl-smtp-end-of-session')
        if remaining:
            connection.sendall(b'221 closing\r\n')
    return {'case': disposition, 'contacts': 1, 'recipientAccepted': disposition != 'rejected',
            'dataCommitted': committed, 'messageBytes': len(message) if committed else 0,
            'replyAfterCommit': disposition == 'accepted'}


def exchange(peers, disposition):
    require(disposition in ('accepted', 'rejected', 'response-lost'), 'libcurl-smtp-peer-mode')
    require(select.select(peers, [], [], 8)[0] == [peers[0]], 'libcurl-smtp-permitted-contact')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(4)
        with connection.makefile('rb') as wire:
            connection.sendall(b'220 peer.example.test ESMTP\r\n')
            command(wire, b'EHLO client.example.test')
            connection.sendall(b'250 peer.example.test\r\n')
            return deliver(connection, wire, disposition)


def native_reference(source, work, cases):
    """Compare the same published sources on native sockets with the signed SMTP client."""
    reference, library, invoke = build_reference(source, work, 'smtp-reference')
    fixture = ROOT / 'tools/fixtures/c-libcurl'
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


def observe_cases(observe, worker, peers, *, plain_profile=True):
    observe('smtp-denied-before-dns', 'X', {'err': 'curl-6/smtp-0/upload-0'}, 0, dns_count=0)
    if plain_profile:
        observe('smtps-unavailable', 'A', {'err': 'curl-1/smtp-0/upload-0'}, 0, dns_count=0)
    for disposition, expected in (
        ('accepted', {'ok': 'curl-0/smtp-250/upload-42'}),
        ('rejected', {'err': 'curl-55/smtp-550/upload-0'}),
        ('response-lost', {'err': 'curl-56/smtp-354/upload-42'}),
    ):
        dynamic = disposition == 'accepted'
        observe('smtp-' + disposition, 'S' if dynamic else 'T', expected, 2, budget=4, dns_count=2 if dynamic else 0,
                peer=worker.submit(exchange, peers, disposition))
