"""A finite SMTP and STARTTLS peer for the installed Go client qualification."""
import asyncio
import hashlib
import ssl

from tools.outbound_stream_fixture import MAX_ATTEMPTS, MAX_CONNECTIONS
from tools.run_oci_registry_tests import tls_certificates


MESSAGE = b'Subject: controlled fixture\r\n\r\nOne controlled message.\r\n'
DELIVERIES = (
    ('delivery-accepted', 'accept', 'published-smtp-delivery-acknowledged'),
    ('delivery-recipient-refused', 'refuse-recipient', 'published-smtp-delivery-error'),
    ('delivery-reply-lost', 'lose-reply', 'published-smtp-delivery-error'),
    ('delivery-retired-root', 'retired-root', 'published-smtp-error'),
    ('delivery-fresh', 'accept', 'published-smtp-delivery-acknowledged'),
)


async def receive_message(reader, writer, scenario, state):
    async def expect(line):
        if await reader.readline() != line:
            raise ValueError('installed-smtp-delivery-framing')

    async def reply(line):
        writer.write(line)
        await writer.drain()

    state['phase'] = 'envelope'
    await expect(b'MAIL FROM:<sender@example.invalid>\r\n')
    await reply(b'250 Sender OK\r\n')
    await expect(b'RCPT TO:<recipient@example.invalid>\r\n')
    if scenario == 'refuse-recipient':
        await reply(b'550 Recipient unavailable\r\n')
        state['phase'] = 'recipient-refused'
        return
    await reply(b'250 Recipient OK\r\n')
    await expect(b'DATA\r\n')
    await reply(b'354 Send message\r\n')
    received = bytearray()
    for expected in MESSAGE.splitlines(keepends=True):
        line = await reader.readline()
        if line != expected:
            raise ValueError('installed-smtp-delivery-body')
        received.extend(line)
    await expect(b'.\r\n')
    state['committedBytes'] = len(received)
    state['committedDigest'] = hashlib.sha256(received).hexdigest()
    if scenario == 'lose-reply':
        state['phase'] = 'committed-without-reply'
        return
    await reply(b'250 Delivery accepted\r\n')
    state['acknowledged'] = True
    await expect(b'QUIT\r\n')
    state['quit'] = True
    await reply(b'221 Bye\r\n')
    state['phase'] = 'complete'


def check_retired_root(session):
    if not (session['upgraded'] and session['phase'] == 'tls-handshake' and session['handshakeRefused']
            and session['version'] is None and not session['noop'] and not session['quit']
            and not session['acknowledged'] and session['committedBytes'] == 0
            and session['committedDigest'] is None and session['failure'] is None):
        raise ValueError('smtp-retired-trust-reached-application')


class StartTlsPeer:
    """The controller advances the peer during each original invocation."""

    def credentials(self, directory):
        directory.mkdir(mode=0o700)
        tls_certificates(directory, dns_names=(self.server_name,))
        root = (directory / 'ca.pem').read_text(encoding='ascii')
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.maximum_version = ssl.TLSVersion.TLSv1_3
        context.options |= ssl.OP_NO_TICKET | ssl.OP_NO_RENEGOTIATION
        context.load_cert_chain(directory / 'server.pem', directory / 'server.key')
        return root, context

    def rotate(self, directory):
        """Replace the peer identity between connections on the same listener."""
        if self.clients or not self.listener.is_serving():
            raise ValueError('smtp-trust-rotation-not-idle')
        new_root, context = self.credentials(directory)
        if self.root_pem == new_root:
            raise ValueError('smtp-trust-root-unchanged')
        def pin(root):
            return 'sha256:' + hashlib.sha256(ssl.PEM_cert_to_DER_cert(root)).hexdigest()
        receipt = {'previousRoot': pin(self.root_pem), 'currentRoot': pin(new_root)}
        self.root_pem, self.context = new_root, context
        return receipt

    def __init__(self, directory):
        self.server_name = 'mail.stream.test'
        self.root_pem, self.context = self.credentials(directory)
        self.loop = asyncio.new_event_loop()
        self.clients, self.sessions = set(), []
        self.delivery = None
        self.pending_trust = None
        self.attempts = self.expired = self.rejected = 0
        try:
            self.listener = self.loop.run_until_complete(asyncio.start_server(
                self.accept, '127.0.0.1', 0, limit=512, backlog=MAX_CONNECTIONS))
            self.port = self.listener.sockets[0].getsockname()[1]
        except BaseException:
            self.loop.close()
            raise

    def accept(self, reader, writer):
        self.attempts += 1
        if self.attempts > MAX_ATTEMPTS or len(self.clients) >= MAX_CONNECTIONS:
            self.rejected += 1
            writer.close()
            return
        task = self.loop.create_task(self.exchange(reader, writer))
        self.clients.add(task)
        task.add_done_callback(self.clients.discard)

    async def exchange(self, reader, writer):
        state = {'transport': 'tcp', 'upgraded': False, 'version': None,
                 'handshakeRefused': False, 'noop': False, 'quit': False,
                 'phase': 'greeting', 'failure': None}
        scenario = self.delivery
        if scenario is not None:
            state.update(committedBytes=0, committedDigest=None, acknowledged=False)
        self.sessions.append(state)

        async def send(reply):
            writer.write(reply)
            await writer.drain()

        async def command(phase):
            state['phase'] = phase
            line = await reader.readline()
            if not line:
                raise EOFError
            return line

        async def expect(phase, line):
            if await command(phase) != line:
                raise ValueError('installed-smtp-unexpected-command')

        try:
            async with asyncio.timeout(10):
                await send(b'220 mail.stream.test\r\n')
                await expect('plain-ehlo', b'EHLO localhost\r\n')
                await send(b'250-mail.stream.test\r\n250 STARTTLS\r\n')
                line = await command('plain-command')
                if line == b'STARTTLS\r\n':
                    state['upgraded'] = True
                    state['phase'] = 'tls-handshake'
                    # A client can send ClientHello as soon as it sees 220, even while
                    # drain yields. The TLS transport resumes the original socket.
                    writer.transport.pause_reading()
                    await send(b'220 Begin TLS\r\n')
                    try:
                        context = self.context
                        await writer.start_tls(context, ssl_handshake_timeout=3)
                    except (ssl.SSLError, ConnectionResetError):
                        state['handshakeRefused'] = True
                        return
                    connection = writer.get_extra_info('ssl_object')
                    state['version'] = connection.version()
                    if context.verify_mode == ssl.CERT_REQUIRED:
                        certificate = connection.getpeercert(binary_form=True)
                        if not certificate or connection.session_reused:
                            raise ValueError('installed-smtp-fresh-client-certificate-required')
                        state['clientCertificate'] = hashlib.sha256(certificate).hexdigest()
                    await expect('tls-ehlo', b'EHLO localhost\r\n')
                    await send(b'250 mail.stream.test\r\n')
                    line = await command('tls-command')
                if line != b'NOOP\r\n':
                    raise ValueError('installed-smtp-expected-noop')
                state['noop'] = True
                if self.pending_trust is not None:
                    # The original handshake owns its context through QUIT.
                    # Only new handshakes see the replacement trust anchor.
                    original, replacement, next_context = self.pending_trust
                    if (len(self.clients) != 1 or state.get('clientCertificate') != original
                            or writer.is_closing() or next_context is self.context):
                        raise ValueError('installed-smtp-live-rotation-owner')
                    self.context = next_context
                    self.pending_trust = None
                    state['nextClientCertificate'] = replacement
                await send(b'250 OK\r\n')
                if scenario is not None:
                    if state['version'] != 'TLSv1.3':
                        raise ValueError('installed-smtp-verified-delivery-required')
                    await receive_message(reader, writer, scenario, state)
                    return
                await expect('quit', b'QUIT\r\n')
                state['quit'] = True
                await send(b'221 Bye\r\n')
                state['phase'] = 'complete'
        except TimeoutError:
            state['failure'] = 'deadline'
            self.expired += 1
        except EOFError:
            state['failure'] = 'peer-eof'
            self.rejected += 1
        except (OSError, ValueError) as error:
            if isinstance(error, ssl.SSLError):
                state['failure'] = 'tls-error'
            elif isinstance(error, OSError):
                state['failure'] = 'transport-error'
            else:
                state['failure'] = 'invalid-command'
            self.rejected += 1
        finally:
            transport = writer.transport
            if transport is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=0.5)
                except (OSError, TimeoutError):
                    transport.abort()

    def next_delivery(self, scenario):
        if self.clients or scenario not in {item[1] for item in DELIVERIES}:
            raise ValueError('installed-smtp-delivery-transition')
        self.delivery = scenario

    def check(self):
        self.loop.run_until_complete(asyncio.sleep(0))

    def close(self):
        self.listener.close()
        for task in tuple(self.clients):
            task.cancel()
        if self.clients:
            self.loop.run_until_complete(asyncio.gather(*self.clients, return_exceptions=True))
        self.loop.run_until_complete(self.listener.wait_closed())
        self.listener = None
        self.loop.close()
