"""Observe the plaintext greeting, in-place TLS upgrade, and final SMTP delivery."""
from concurrent.futures import ThreadPoolExecutor
import os
import select
import socket
import ssl
import subprocess
import time

from tools import c_libcurl_smtp as smtp, outbound_stream_operator as stream
from tools.installed_smtp_rotation import original_stream_operations
from tools.phase2_operator_process import require

# The mode describes the peer, while version and trust are normal client settings.
CASES = (
    ('starttls12', 'accepted', '2', 'endpoint', 'endpoint'),
    ('starttls13', 'accepted', '3', 'endpoint', 'endpoint'),
    ('starttls-not-offered', 'not-offered', '2', 'endpoint', 'endpoint'),
    ('starttls-refused', 'refused', '2', 'endpoint', 'endpoint'),
    ('starttls-wrong-root', 'trust-refused', '2', 'other', 'endpoint'),
    ('starttls-wrong-pin', 'pin-refused', '3', 'endpoint', 'other'),
    ('starttls-reply-lost', 'response-lost', '3', 'endpoint', 'endpoint'),
    ('starttls-fresh', 'accepted', '3', 'endpoint', 'endpoint'),
)


def expected(mode):
    code, status, count = {
        'accepted': (0, 250, 42), 'response-lost': (56, 354, 42),
        'not-offered': (64, 250, 0), 'refused': (64, 454, 0),
        'trust-refused': (60, 220, 0), 'pin-refused': (90, 220, 0),
    }[mode]
    return {'ok' if code == 0 else 'err': f'curl-{code}/smtp-{status}/upload-{count}'}


def session(peers, mode, version, server, *, greeting=b'EHLO client.example.test', message=smtp.MESSAGE):
    require(select.select(peers, [], [], 10)[0] == [peers[0]], 'smtp-starttls-permitted-peer')
    connection, _ = peers[0].accept()
    report = {'contacts': 1, 'plaintextGreeting': False, 'upgradeRequested': False,
              'negotiatedTls': None, 'authenticatedGreeting': False, 'dataCommitted': False,
              'messageBytes': 0, 'replyAfterCommit': False}
    with connection:
        connection.settimeout(12)
        with connection.makefile('rb') as wire:
            connection.sendall(b'220 peer.example.test ESMTP\r\n')
            smtp.command(wire, greeting)
            report['plaintextGreeting'] = True
            if mode == 'not-offered':
                connection.sendall(b'250 peer.example.test\r\n')
            else:
                connection.sendall(b'250-peer.example.test\r\n250 STARTTLS\r\n')
                smtp.command(wire, b'STARTTLS')
                report['upgradeRequested'] = True
                connection.sendall(b'454 TLS unavailable\r\n' if mode == 'refused' else b'220 Start TLS\r\n')
            if mode in ('not-offered', 'refused'):
                remaining = wire.readline(192)
                require(remaining in (b'', b'QUIT\r\n'), 'smtp-starttls-no-cleartext-envelope')
                if remaining:
                    connection.sendall(b'221 closing\r\n')
                return report
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        selected = ssl.TLSVersion.TLSv1_3 if version == '3' else ssl.TLSVersion.TLSv1_2
        tls.minimum_version = tls.maximum_version = selected
        tls.options |= ssl.OP_NO_TICKET
        tls.load_cert_chain(server / 'server.pem', server / 'server.key')
        try:
            channel = tls.wrap_socket(connection, server_side=True)
        except (ssl.SSLError, ConnectionResetError):
            require(mode == 'trust-refused', 'smtp-starttls-certificate-handshake')
            return report
        with channel, channel.makefile('rb') as wire:
            report['negotiatedTls'] = channel.version()
            require(report['negotiatedTls'] == ('TLSv1.3' if version == '3' else 'TLSv1.2'),
                    'smtp-starttls-negotiated-version')
            if mode == 'pin-refused':
                try:
                    first = wire.readline(192)
                except (ssl.SSLError, ConnectionResetError):
                    first = b''
                require(not first, 'smtp-starttls-pin-before-authenticated-envelope')
                return report
            smtp.command(wire, greeting)
            report['authenticatedGreeting'] = True
            channel.sendall(b'250 peer.example.test\r\n')
            delivery = smtp.deliver(channel, wire, mode, message=message)
            report.update((key, delivery[key]) for key in ('dataCommitted', 'messageBytes', 'replyAfterCommit'))
    return report


def stock(binary, materials):
    rows = []
    with socket.create_server(('127.0.0.1', 0), backlog=2) as peer, ThreadPoolExecutor(max_workers=1) as worker:
        for label, mode, version, trust, pin in CASES:
            observation = worker.submit(session, [peer], mode, version, materials['endpoint']['directory'])
            args = [binary, str(peer.getsockname()[1]), version, materials[pin]['pin'],
                    materials[trust]['directory'] / 'ca.pem', 'starttls']
            result = subprocess.run(args, check=True, capture_output=True, text=True, timeout=18,
                                    env={'PATH': os.defpath, 'LC_ALL': 'C'})
            value = result.stdout.strip()
            require(value == next(iter(expected(mode).values())), 'smtp-starttls-stock-result-' + label)
            rows.append({'case': label, 'value': value, 'peer': observation.result(timeout=12)})
            require(not select.select([peer], [], [], 0.1)[0], 'smtp-starttls-stock-one-connection')
    return rows


def lost_reply_disposition(journal, peer):
    """Correlate the single accepted envelope with the original stream's terminal writes."""
    require(peer['contacts'] == 1 and peer['dataCommitted'] and peer['messageBytes'] == len(smtp.MESSAGE)
            and not peer['replyAfterCommit'], 'smtp-starttls-lost-reply-peer')
    events = journal['events']
    attempts = {event['sequence']: event['operation'] for event in events if event['kind'] == 'attempt'}
    outcomes = [event for event in events if event['kind'] == 'outcome']
    require(len({event['sequence'] for event in events}) == len(events) and len(attempts) == len(outcomes)
            and {event['attemptSequence'] for event in outcomes} == attempts.keys()
            and all(attempts[event['attemptSequence']] == event['operation']
                    and int(event['attemptSequence']) < int(event['sequence']) for event in outcomes),
            'smtp-starttls-original-attempt-pairing')
    committed = [event for event in outcomes if event['result'] == 'AUDIT_OPERATION_RESULT_COMMITTED']
    connects = [event for event in committed if event['operation'] == 'connect']
    closes = [event for event in committed if event['operation'] == 'close']
    writes = [int(event['sequence']) for event in committed if event['operation'] == 'write']
    write_attempts = [int(sequence) for sequence, operation in attempts.items() if operation == 'write']
    unknown = [event for event in outcomes if event['result'] == 'AUDIT_OPERATION_RESULT_UNKNOWN']
    require(list(attempts.values()).count('connect') == list(attempts.values()).count('close') == 1
            and len(connects) == len(closes) == 1 and writes and int(connects[0]['sequence']) < min(writes)
            and max(writes) < int(closes[0]['attemptSequence'])
            and len(unknown) <= 1 and journal['scopeUnknownOutcomes'] == len(unknown)
            and all(event['operation'] == 'write' and event['reason'] == 'mutation-uncertain'
                    and int(event['attemptSequence']) == max(write_attempts)
                    and max(writes) < int(event['attemptSequence']) < int(event['sequence']) < int(closes[0]['attemptSequence'])
                    for event in unknown), 'smtp-starttls-original-final-write')
    return {'pairedStreamOperations': len(outcomes), 'committedWrites': len(writes),
            'unknownOutcomes': len(unknown), 'unknown': unknown,
            'connectSequence': connects[0]['sequence'], 'closeSequence': closes[0]['sequence']}


def lost_reply_audit(client, row, peer):
    # A full guest TLS session emits more records than the plaintext SMTP control.
    journal = original_stream_operations(client, row['activation'], row['startedAtUnixMillis'],
        time.time_ns() // 1_000_000 + 1, operations=stream.NAMED_OPERATIONS, max_pages=48)
    return lost_reply_disposition(journal, peer)


def signed_cases(observe, worker, peers, materials):
    for label, mode, version, trust, pin in CASES:
        suffix = '\n' + materials[pin]['pin'] + '\n' + materials[trust]['trust']
        observe(label, '~' + version, expected(mode), 2, budget=2, dns_count=0, suffix=suffix,
                peer=worker.submit(session, peers, mode, version, materials['endpoint']['directory']),
                audit=lost_reply_audit if mode == 'response-lost' else None)
