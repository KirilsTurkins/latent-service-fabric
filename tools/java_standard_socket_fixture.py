"""Ordinary external Java project and a loopback peer for the selected Socket API."""
from contextlib import AbstractContextManager
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile
import threading

from tools.java_capsule_project import create
from tools.phase2_operator_process import read_json, require
from tools.rust_capsule_project import ROOT, canonical, digest

PROFILE = 'java-net-socket-tcp-v1'
FACTORY_EXCHANGES = ('factory-staged', 'factory-address', 'factory-host', 'factory-host-only', 'factory-wildcard')
APPLICATION = ROOT / 'tools/fixtures/java-standard-socket/Capsule.java'
QUEUED_READ_RESULT = 'timed reader kept interrupt, both bytes read, both readers closed'
QUEUED_READ_WIRE = ['connected', 'queue-open', 'queue-timeout', 'queue-pair', 'queue-close', 'queue-fin']
FUTURE_DEADLINES = {'future-expires': 'expired pending future',
                    'future-fallback': 'fallback won the earlier deadline',
                    'future-early': 'early result and cancellation kept their outcomes'}
EXCHANGE = ['connected', 'request-42-fin', 'response-43-fin']
COST_VALUE = '32768/4177920'
COST_WIRE = ['connected', 'duplex-writer-46', 'duplex-reply-47', 'duplex-peer-eof']
COST_CASES = {'cost-local-first': [], 'cost-local-repeat': [], 'cost-direct': COST_WIRE,
              'cost-scheduled': COST_WIRE, 'cost-gc-scheduled': COST_WIRE}


def managed_heap_observation(result, *, verify_capture=False):
    witness, separator, measurements = result.partition('|')
    fields = measurements.split('/')
    require(witness == cost_value('cost-gc-scheduled') and separator and len(fields) == 9
            and all(value.isascii() and value.isdecimal() and len(value) <= 19 for value in fields),
            'java-managed-heap-measurements')
    maximum, *sizes = map(int, fields)
    phases = ('beforeAllocation', 'afterAllocation', 'queuedAfterCollection', 'retiredAfterCollection')
    samples = dict(zip(phases, ({'totalBytes': total, 'freeBytes': free}
                                for total, free in zip(sizes[::2], sizes[1::2])), strict=True))
    require(0 < maximum < 2**63 and all(0 <= point['freeBytes'] <= point['totalBytes'] <= maximum
            and point['totalBytes'] > 0 for point in samples.values()), 'java-managed-heap-ranges')
    if verify_capture:
        # The collector can grow or shrink its active heap between samples.
        used = {name: point['totalBytes'] - point['freeBytes'] for name, point in samples.items()}
        payload = 256 * 1024
        require(maximum == 4 * 1024 * 1024 and all(point['totalBytes'] >= 1024 * 1024 for point in samples.values()),
                'java-managed-heap-profile')
        require(used['afterAllocation'] - used['beforeAllocation'] >= payload
                and used['queuedAfterCollection'] >= payload > used['retiredAfterCollection'],
                'java-managed-heap-original-buffer-allocation')
    return {'maximumBytes': maximum, 'samples': samples}


def cost_value(mode):
    return 'queued-live/retired-cleared/262144/33423360' if mode == 'cost-gc-scheduled' else COST_VALUE


def project(directory: Path, *, named=False, published_mail=False, future_deadlines=False) -> Path:
    app = create(directory, 'greeting')
    mail = APPLICATION.parent.with_name('java-angus-socket')
    target = app / 'src/dev/latent/app'
    if future_deadlines:
        source = (APPLICATION.parent / 'future/Capsule.java').read_bytes()
        shutil.copyfile(APPLICATION.with_name('FutureDeadlines.java'), target / 'FutureDeadlines.java')
    elif published_mail:
        source = (mail / 'Capsule.java').read_bytes()
        for name in ('PublishedMailSocket.java', 'SocketSchedulerCost.java', 'CapturedMailBuffer.java'):
            shutil.copyfile(mail / name, target / name)
    else:
        source = APPLICATION.read_bytes()
        for name in ('AddressValues.java', 'HostnameClient.java', 'DefaultSocketClient.java', 'QueuedSocketReads.java'):
            shutil.copyfile(APPLICATION.with_name(name), target / name)
    (app / 'src/dev/latent/app/Capsule.java').write_bytes(source)
    world = app / 'wit/world.wit'
    original = world.read_text(encoding='utf-8')
    require(original.count('world service {') == original.count('greet: func(') == 1,
            'java-socket-ordinary-template')
    imports = ('world service {\n    import latent:runtime/activation@0.1.0;'
               '\n    import latent:network/streams@0.1.0;')
    packages = ['activation-runtime', 'network']
    if named:
        imports += ('\n    import latent:network-nonblocking/streams@0.2.0;'
                    '\n    import latent:network-named-ipv4/addresses@0.1.0;')
        packages.extend(('network-nonblocking', 'network-named-ipv4'))
    world.write_bytes(original.replace('world service {', imports).replace('greet: func(', 'greet: async func(').encode())
    for name in packages:
        target = app / 'wit/deps' / name / 'package.wit'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(app / 'vendor/lsf/wit/platform' / name / 'package.wit', target)
    lock = app / 'sdk-lock.json'
    selection = read_json(lock)
    selection['template'] = {'name': 'java-standard-socket', 'sourceDigest': digest(source),
                             'witDigest': digest(world.read_bytes())}
    lock.write_bytes(canonical(selection) + b'\n')
    capsule = app / 'capsule-project.json'
    settings = read_json(capsule)
    settings['limits']['outboundRequests'] = 2 if named else 1
    capsule.write_bytes(canonical(settings) + b'\n')
    return app


def stock_factories():
    source = APPLICATION.with_name('DefaultSocketClient.java')
    with tempfile.TemporaryDirectory(prefix='lsf-stock-java-factory-') as name, Peer() as peer:
        directory = Path(name)
        subprocess.run(['javac', '-proc:none', '-d', directory, source], check=True, capture_output=True, timeout=30)
        results = {}
        for mode in FACTORY_EXCHANGES:
            value = subprocess.check_output(['java', '-cp', directory, 'dev.latent.app.DefaultSocketClient',
                                             mode, str(peer.port)], text=True, timeout=8).strip()
            require(value == 'socket reply 43', 'java-stock-socket-factory-' + mode)
            results[mode] = value
        require(peer.events == EXCHANGE * len(FACTORY_EXCHANGES),
                'java-stock-socket-factory-wire')
    return {'source': digest(source.read_bytes()), 'results': results, 'peerEvents': peer.events}


def stock_future_deadlines():
    source = APPLICATION.with_name('FutureDeadlines.java')
    with tempfile.TemporaryDirectory(prefix='lsf-stock-java-deadlines-') as name, Peer() as peer:
        subprocess.run(['javac', '-proc:none', '-d', name, source], check=True, capture_output=True, timeout=30)
        cases = {}
        for mode, expected in FUTURE_DEADLINES.items():
            first = len(peer.events)
            value = subprocess.check_output(['java', '-cp', name, 'dev.latent.app.FutureDeadlines', mode,
                                             str(peer.port)], text=True, timeout=10).strip()
            events = peer.events[first:]
            require(value == expected and events == EXCHANGE, 'java-stock-deadline-' + mode)
            cases[mode] = {'value': value, 'peerEvents': events}
    return {'source': digest(source.read_bytes()), 'cases': cases}


def stock_queued_reads():
    source = APPLICATION.with_name('QueuedSocketReads.java')
    with tempfile.TemporaryDirectory(prefix='lsf-stock-java-queued-reads-') as name, Peer() as peer:
        subprocess.run(['javac', '-proc:none', '-d', name, source], check=True, capture_output=True, timeout=30)
        value = subprocess.check_output(['java', '-cp', name, 'dev.latent.app.QueuedSocketReads', str(peer.port)],
                                        text=True, timeout=10).strip()
    require(value == QUEUED_READ_RESULT and peer.events == QUEUED_READ_WIRE, 'java-stock-queued-read-results')
    return {'source': digest(source.read_bytes()), 'value': value, 'peerEvents': peer.events}


def stock_hostnames():
    source = APPLICATION.with_name('HostnameClient.java')
    with tempfile.TemporaryDirectory(prefix='lsf-stock-java-hostname-') as temporary:
        work = Path(temporary)
        hosts = work / 'hosts'
        hosts.write_text('127.0.0.1 peer.sdk.test alias.sdk.test\n')
        subprocess.run(['javac', '-proc:none', '-d', work, source], check=True, capture_output=True, timeout=30)
        outcomes = []
        with Peer() as peer:
            for host, arguments, expected in (
                    ('peer.sdk.test', [], 43), ('alias.sdk.test', [], 43), ('peer.sdk.test', ['0'], 43),
                    ('peer.sdk.test', ['750'], 43), ('alias.sdk.test', ['750'], 43),
                    ('peer.sdk.test', ['0', 'unresolved'], -1)):
                reply = subprocess.check_output(['java', '-Djdk.net.hosts.file=' + str(hosts), '-cp', work,
                    'dev.latent.app.HostnameClient', host, str(peer.port), *arguments], text=True, timeout=8).strip()
                require(int(reply) == expected, 'java-socket-stock-named-reply')
                outcomes.append({'host': host, 'arguments': arguments, 'reply': int(reply)})
        require(peer.events == ['connected', 'request-42-fin', 'response-43-fin'] * 5,
                'java-socket-stock-named-wire')
    return {'source': digest(source.read_bytes()), 'outcomes': outcomes, 'peerEvents': peer.events}


class Peer(AbstractContextManager):
    def __init__(self, *, mail_deadlines=False):
        self.events = []
        self.failure = None
        self.stopping = threading.Event()
        self.duplex_written = threading.Event()
        self.duplex_release = threading.Event()
        self.held_read = threading.Event()
        self.drain_write = threading.Event()
        self.write_prefix_bytes = 0
        self.listener = socket.socket()
        if mail_deadlines:
            # Set the window before listen so accepted sockets inherit it.
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(4)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.serve)
        self.thread.start()

    def serve(self):
        try:
            while not self.stopping.is_set():
                if not select.select([self.listener], [], [], 0.05)[0]:
                    continue
                with self.listener.accept()[0] as connection:
                    require(len(self.events) < 36, 'java-socket-peer-event-bound')
                    self.events.append('connected')
                    connection.settimeout(4)
                    command = connection.recv(1)
                    if command in (b'\x00', b'\x01'):
                        with connection.makefile('rb') as wire:
                            request = command + wire.read(3)
                            require(request[1:] == bytes((80, 255, 13)), 'java-mail-socket-binary-command')
                            self.events.append('mail-request-' + request.hex())
                            if command == b'\x01':
                                self.events.append('mail-reply-lost')
                            else:
                                connection.sendall(request[:1])
                                connection.sendall(request[1:])
                                require(wire.read(1) == b'', 'java-mail-socket-eof')
                                self.events.append('mail-echo-eof')
                    elif command == bytes([2]):
                        connection.sendall(command)
                        first = connection.recv(1)
                        if not first:
                            self.events.append('mail-write-budget-eof')
                            continue
                        require(first == b'Z', 'java-mail-first-write-byte')
                        self.events.append('mail-write-prefix')
                        self.write_prefix_bytes = 1
                        require(self.drain_write.wait(8), 'java-mail-observe-write-before-drain')
                        while True:
                            chunk = connection.recv(16384)
                            if not chunk:
                                break
                            self.write_prefix_bytes += len(chunk)
                            require(self.write_prefix_bytes < 4 * 1024 * 1024 and chunk == b'Z' * len(chunk),
                                    'java-mail-bounded-write-prefix')
                        self.events.append('mail-write-closed')
                    elif command == bytes([3]):
                        self.events.append('mail-read-held')
                        self.held_read.set()
                        require(connection.recv(1) == b'', 'java-mail-sibling-read-close')
                        self.events.append('mail-read-closed')
                    elif command == b'Q':
                        self.events.append('queue-open')
                        for marker, reply, event in ((b'T', b'A', 'queue-timeout'), (b'R', b'BC', 'queue-pair')):
                            require(connection.recv(1) == marker, 'java-socket-' + event)
                            self.events.append(event)
                            connection.sendall(reply)
                        require(connection.recv(1) == b'C', 'java-socket-close-queued-readers')
                        self.events.append('queue-close')
                        require(connection.recv(1) == b'', 'java-socket-queued-readers-eof')
                        self.events.append('queue-fin')
                    elif command == bytes([44]):
                        self.events.append('held-response')
                        require(connection.recv(1) == b'', 'java-socket-timeout-close')
                        self.events.append('timeout-peer-eof')
                    elif command == bytes([45]):
                        require(connection.recv(1) == bytes([46]), 'java-socket-duplex-writer')
                        self.events.append('duplex-writer-46')
                        self.duplex_written.set()
                        require(self.duplex_release.wait(4), 'java-socket-duplex-read-observation')
                        connection.sendall(bytes([47]))
                        self.events.append('duplex-reply-47')
                        require(connection.recv(1) == b'', 'java-socket-duplex-close')
                        self.events.append('duplex-peer-eof')
                    else:
                        require(command == bytes([42]) and connection.recv(1) == b'', 'java-socket-request-and-fin')
                        self.events.append('request-42-fin')
                        connection.sendall(bytes([43]))
                        connection.shutdown(socket.SHUT_WR)
                        self.events.append('response-43-fin')
        except (OSError, ValueError, RuntimeError) as error:
            self.failure = type(error).__name__

    def __exit__(self, failure_type, *_):
        self.stopping.set()
        self.drain_write.set()
        self.thread.join(6)
        self.listener.close()
        if failure_type is None:
            require(not self.thread.is_alive() and self.failure is None, 'java-socket-peer-retirement')
