import copy
import unittest
from unittest.mock import Mock

from tools import sdk_client_residency as live, sdk_network_residency as receipts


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

    def test_process_metrics_keep_the_root_distinct_from_its_process_group(self):
        identity = {'processId': 12, 'startTimeTicks': '22', 'executableSha256': 'sha256:' + '3' * 64}
        root = {'processId': 12, 'rssBytes': 4096, 'highWaterRssBytes': 5120,
                'residency': {'unavailable': 'permission-denied'}}
        child = dict(root, processId=13, rssBytes=2048, highWaterRssBytes=3072)
        totals = {'rssBytes': 6144, 'highWaterRssBytes': 8192, 'threads': 2, 'handles': 5,
                  'tcpConnections': 1, 'processes': 2}
        probe = Mock(pid=12)
        sample = {'treeComplete': True, 'metrics': totals, 'processTree': [child, root], 'identity': identity,
                  'beganMonotonicNanos': '100', 'finishedMonotonicNanos': '120'}
        probe.sample.return_value = sample
        observed = live.process_metrics(probe)
        probe.sample.assert_called_once_with(root_residency=True)
        self.assertEqual(observed, dict(totals, node=identity, rootRssBytes=4096, rootHighWaterRssBytes=5120,
                                        rootRollup=root['residency'], beganMonotonicNanos='100',
                                        finishedMonotonicNanos='120'))
        probe.sample.return_value = dict(sample, treeComplete=False)
        with self.assertRaisesRegex(RuntimeError, 'observed-node-process-tree'):
            live.process_metrics(probe)
