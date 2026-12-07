import copy
import os
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest

from tools import sdk_client_residency as live, sdk_network_residency as receipts
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import Process
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe


class ClientResidencyTests(unittest.TestCase):
    def test_receipt_requires_same_process_original_intervals_and_live_provider(self):
        executable = 'sha256:' + '3' * 64
        node = {'executableSha256': executable, 'processId': 12, 'startTimeTicks': '22'}
        idle = dict(connections=0, pendingOperations=0, owners=0, waitingReads=0, quarantined=0)
        live_stream = dict(idle, connections=1, owners=1, pendingOperations=1, waitingReads=1)
        def frame(start):
            return {'node': node, 'beganMonotonicNanos': str(start), 'finishedMonotonicNanos': str(start + 1),
                    'rssBytes': 4096, 'highWaterRssBytes': 8192, 'threads': 1, 'handles': 3, 'tcpConnections': 1,
                    'processes': 1, 'rootRollup': {'unavailable': 'permission-denied'},
                    'providerBeforeSample': dict(idle), 'providerAfterSample': dict(idle)}
        measurement = {'before': frame(1), 'pendingRead': frame(3), 'after': frame(5), 'requestReceived': True,
                       'providerBeforeSample': live_stream, 'providerAfterSample': live_stream}
        def verify(value):
            return receipts.client('accepted', {'nodeProcessTree': value}, executable)
        saved = verify(measurement)
        self.assertEqual(saved['node'], node)
        self.assertEqual(saved['checkpoints'][1]['rootRollup'], {'unavailable': 'permission-denied'})
        self.assertIsNone(receipts.client('accepted', {}, None))
        legacy = {key: {'rssBytes': 4096} for key in ('before', 'pendingRead', 'after')}
        self.assertIsNone(receipts.client('accepted', {'nodeProcessTree': dict(legacy, requestReceived=True)}, None))
        for phase, key, value in (('pendingRead', 'node', dict(node, processId=13)),
                                  ('after', 'beganMonotonicNanos', '3'),
                                  ('pendingRead', 'rootRollup', {'bytes': {'rssBytes': 1}}),
                                  ('after', 'providerAfterSample', live_stream)):
            with self.subTest(phase=phase, key=key):
                changed = copy.deepcopy(measurement)
                changed[phase][key] = value
                with self.assertRaises(ValueError):
                    verify(changed)
        with self.assertRaisesRegex(ValueError, 'span OS scan'):
            verify(dict(measurement, providerAfterSample=idle))

    @unittest.skipUnless(sys.platform == 'linux', 'requires an owned Linux process with /proc')
    def test_real_process_group_across_one_held_socket(self):
        script = """import socket, sys, time
from pathlib import Path
Path('ready').touch()
while not Path('start').exists():
    time.sleep(0.01)
with socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=8) as peer:
    retained = bytearray(1024 * 1024)
    peer.sendall(b'x')
    assert peer.recv(1) == b'y'
Path('closed').touch()
time.sleep(20)
"""
        with tempfile.TemporaryDirectory() as temporary, owned_cancellation() as cancellation, socket.create_server(('127.0.0.1', 0)) as listener:
            directory = Path(temporary)
            executable = Path(sys.executable).resolve()
            original = file_identity(executable)
            process = Process([str(executable), '-c', script, str(listener.getsockname()[1])],
                              directory, dict(os.environ), cancellation)
            def wait_for(filename):
                until = time.monotonic() + 8
                while not (directory / filename).exists():
                    self.assertFalse(process.owner.exited())
                    self.assertLess(time.monotonic(), until)
                    time.sleep(0.01)
            try:
                wait_for('ready')
                probe = Probe(process, original)
                before = live.process_metrics(probe)
                (directory / 'start').touch()
                listener.settimeout(8)
                with listener.accept()[0] as peer:
                    peer.settimeout(8)
                    self.assertEqual(peer.recv(1), b'x')
                    held = live.process_metrics(probe)
                    self.assertEqual(held['tcpConnections'], before['tcpConnections'] + 1)
                    peer.sendall(b'y')
                wait_for('closed')
                after = live.process_metrics(probe)
                self.assertEqual(before['tcpConnections'], after['tcpConnections'])
                data = receipts.report('original-socket', [('before', before), ('connected', held), ('after', after)],
                                       original['sha256'], None)
                self.assertEqual(data['node']['processId'], process.owner.process.pid)
                self.assertGreater(data['checkpoints'][1]['rootRssBytes'], 0)
            finally:
                process.close()
