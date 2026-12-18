"""Private, finite JetStream fixture for the disconnected packaged C exercise."""
from contextlib import contextmanager
import base64
import io
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import tarfile
import time

if __package__:
    from .nats_deferred_support import DeferredClient
else:
    from nats_deferred_support import DeferredClient
from tools.dev_workflow import paths, service, state
from tools.dev_workflow.common import digest, require

ARCHIVE = 'sha256:61c3d55f69f61ec616b75782250936445f2819e9e5f2ae6159b10a31abd2200c'
SERVER = 'sha256:2d0dc83e0547185a6820377114215d6a7c645f607aeb31728fffaf3d84e77c10'
PARTS = 5
NAME = 'nats-server-v2.14.6-linux-amd64/nats-server'


def receive(directory, packet):
    part = packet['part']
    require(type(part) is int and 0 <= part < PARTS, 'bounded-transaction-peer-transfer')
    if part == 0:
        paths.new_directory(directory)
        paths.write_new(directory / 'owner', secrets.token_bytes(32))
    paths.private_root(directory)
    content = base64.b64decode(packet['data'], validate=True)
    require(0 < len(content) <= 1440000, 'peer-part-byte-bound')
    paths.write_new(directory / str(part), content)
    if part == PARTS - 1:
        archive = b''.join(paths.read(directory, str(i), 1440000) for i in range(PARTS))
        install(directory, archive)
    return {'part': part, 'owner': digest(paths.read(directory, 'owner', 32))}


def install(directory, archive):
    require(digest(archive) == ARCHIVE, 'reviewed-nats-archive-required')
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as source:
        entry = source.getmember(NAME)
        require(entry.isfile() and entry.size <= 32 * 1024**2, 'regular-bounded-peer-required')
        binary = source.extractfile(entry).read()
    require(digest(binary) == SERVER, 'reviewed-jetstream-peer-required')
    paths.write_new(directory / 'nats-server', binary)
    (directory / 'nats-server').chmod(0o700)


def initialize(directory, signer):
    tls = directory / 'tls'
    subprocess.run([signer, 'fixture-tls', tls], check=True, capture_output=True, timeout=30)
    authority = paths.read(tls, 'ca.der', 16384)
    paths.write_new(directory / 'ca.pem', ssl.DER_cert_to_PEM_cert(authority).encode('ascii'))
    with socket.socket() as test:
        test.bind(('127.0.0.1', 0))
        port = test.getsockname()[1]
    password = secrets.token_hex(32)
    paths.write_new(directory / 'credential', password.encode('ascii'))
    operator_password = secrets.token_hex(32)
    paths.write_new(directory / 'operator-secret', operator_password.encode('ascii'))
    state.atomic(directory, 'nats.conf', {'server_name': 'lsf-packaged', 'host': '127.0.0.1', 'port': port,
        'max_connections': 16, 'max_subscriptions': 16, 'max_payload': 65536, 'write_deadline': '1s',
        'jetstream': {'store_dir': str(directory / 'store'), 'max_memory_store': 16777216, 'max_file_store': 16777216},
        'tls': {'cert_file': str(tls / 'server.pem'), 'key_file': str(tls / 'key.pem'), 'handshake_first': True},
        'authorization': {'users': [
            {'user': 'operator', 'password': operator_password, 'permissions': {
                'publish': ['$JS.API.>'], 'subscribe': ['_INBOX.ADMIN.>']}},
            {'user': 'publisher', 'password': password, 'permissions': {
                'publish': ['lsf.deferred.allowed', '$JS.API.STREAM.INFO.DURABLE'], 'subscribe': ['_INBOX.LSF.>']}}]}})
    with running(directory) as client:
        client.create()
        qualification = client.qualification()
    return {'identity': {'id': 'aggregate-events', 'tenant': 'examples', 'service': 'event-host', 'epoch': 1},
        'configuration': {'formatVersion': 1,
            'endpoint': {'serverName': 'localhost', 'peer': f'127.0.0.1:{port}', 'allowNonPublicPeer': True},
            'publicRoots': False, 'extraRoots': [list(authority)], 'topics': [{'tenant': 'examples', 'topic': 'updated',
                'subject': 'lsf.deferred.allowed', 'stream': 'DURABLE', 'duplicateWindowMillis': 30000}],
            'idempotencyNamespace': 'packaged-aggregate', 'maximumPayloadBytes': 8192, 'timeoutMillis': 5000},
        'credentialDirectory': str(directory), 'credentialReference': 'event-credential',
        'credentialFile': 'credential', 'credentialUsername': 'publisher',
        'deferred': [{'topic': 'updated', 'qualification': qualification}]}


@contextmanager
def running(directory: Path):
    paths.private_root(directory)
    require(paths.digest_file(directory, 'nats-server', 32 * 1024**2)[0] == SERVER, 'peer-changed')
    port = state.load(directory, 'nats.conf')['port']
    client = DeferredClient(port, directory / 'ca.pem', False, server_name='localhost',
                            password=paths.read(directory, 'operator-secret', 64).decode('ascii'))
    process = subprocess.Popen([directory / 'nats-server', '-c', directory / 'nats.conf'], cwd=directory,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=service.parent_death)
    try:
        until = time.monotonic() + 15
        while True:
            require(process.poll() is None and time.monotonic() < until, 'owned-broker-start-failed')
            try:
                # A verified TLS identity and successful control connection precede any mutation.
                info = client.request('$JS.API.INFO', {})
                require('error' not in info and process.poll() is None, 'authenticated-peer-required')
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
        yield client
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            require(process.wait(timeout=10) == 0, 'unclean-peer-shutdown')
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
            raise


def accepted(client, qualification, effect):
    require(client.qualification() == qualification, 'original-event-scope-required')
    info = client.request('$JS.API.STREAM.INFO.DURABLE', {})
    require(info['state']['messages'] == info['state']['last_seq'] == 1, 'one-persisted-event-required')
    message = client.request('$JS.API.STREAM.MSG.GET.DURABLE', {'seq': 1})['message']
    headers = base64.b64decode(message['hdrs'], validate=True).split(b'\r\n')
    ids = [row.split(b':', 1)[1].strip() for row in headers if row.lower().startswith(b'nats-msg-id:')]
    require(message['subject'] == 'lsf.deferred.allowed' and message['seq'] == 1 and ids == [b'lsf-effect-' + effect.encode('ascii')],
            'correlated-jetstream-effect-required')
    return {'effectId': effect, 'streamCreated': qualification['streamCreated'], 'sequence': 1,
            'payloadSha256': digest(base64.b64decode(message['data'], validate=True))}
