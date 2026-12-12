"""A bounded local SMTP peer for the original MimeKit parser and MailKit sender."""
from email import policy
from email.parser import BytesParser
import hashlib
import select
import socket

from tools.phase2_operator_process import require

MESSAGES = {
    'recipient-rejected': 'RecipientNotAccepted 550',
    'message-rejected': 'MessageNotAccepted 554',
    'reply-lost': 'SmtpProtocolException',
    'message-accepted': 'accepted queued sdk-1',
}


def message_exchange(listener, case, host_name, *, gate=None):
    require(case in MESSAGES, 'mailkit-message-case')
    require(select.select([listener], [], [], 12)[0] == [listener], 'mailkit-message-contact')
    conn, _ = listener.accept()
    return message_session(conn, case, host_name, gate=gate)


def message_session(conn, case, host_name, *, gate=None, greeting=True):
    commands = []
    content = bytearray()
    with conn, conn.makefile('rb') as wire:
        conn.settimeout(8)
        if greeting:
            conn.sendall(b'220 mx.example.test ESMTP\r\n')

        def reply(expected, response):
            line = wire.readline(512)
            require(line == expected.encode('ascii') + b'\r\n', 'mailkit-message-command-' + expected.split()[0])
            commands.append(expected.split()[0])
            conn.sendall(response)

        reply('EHLO ' + host_name, b'250 mx.example.test\r\n')
        reply('MAIL FROM:<sender@example.test>', b'250 sender ok\r\n')
        if case == 'recipient-rejected':
            reply('RCPT TO:<recipient@example.test>', b'550 no recipient\r\n')
        else:
            reply('RCPT TO:<recipient@example.test>', b'250 recipient ok\r\n')
            reply('DATA', b'354 send message\r\n')
            while True:
                line = wire.readline(1001)
                require(line.endswith(b'\r\n') and len(line) <= 1000, 'mailkit-smtp-data-line')
                if line == b'.\r\n':
                    break
                content.extend(line)
                require(len(content) <= 16384, 'mailkit-smtp-data-size')
            headers, separator, body = bytes(content).partition(b'\r\n\r\n')
            require(separator and body == b'..first line\r\nsecond line\r\n', 'mailkit-data-dot-stuffing')
            message = BytesParser(policy=policy.SMTP).parsebytes(headers + separator + body[1:])
            require(message['Subject'] == 'SDK message' and message['Message-Id'] == '<sdk-message@example.test>'
                    and message['From'].addresses[0].addr_spec == 'sender@example.test'
                    and message['To'].addresses[0].addr_spec == 'recipient@example.test'
                    and message.get_content() == '.first line\r\nsecond line\r\n', 'mailkit-message-identity')
            if gate is not None:
                gate.hold_reply()
            if case == 'reply-lost':
                conn.shutdown(socket.SHUT_WR)
                require(wire.read(1) == b'', 'mailkit-lost-reply-additional-command')
            else:
                conn.sendall(b'554 not queued\r\n' if case == 'message-rejected' else b'250 queued sdk-1\r\n')
        if case in ('recipient-rejected', 'message-rejected'):
            reply('RSET', b'250 reset\r\n')
        if case != 'reply-lost':
            reply('QUIT', b'221 Bye\r\n')
    return {'commands': commands, 'dataBytes': len(content),
            'dataSha256': hashlib.sha256(content).hexdigest() if content else None,
            'contacts': 1, 'acceptedMessages': int(case in ('message-accepted', 'reply-lost'))}
