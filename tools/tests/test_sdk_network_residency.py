import copy
import unittest
from unittest.mock import Mock, patch

from tools import sdk_client_residency as live, sdk_network_residency as receipts
from tools.phase2_operator_process import WorkflowError


class ClientResidencyTests(unittest.TestCase):
    def test_interrupted_scan_is_discarded_with_one_shared_status_loss_limit(self):
        client, process = Mock(), Mock()
        process.owner.exited.return_value = False
        missed = {'category': 'transport-failure'}
        def held(count):
            return {'category': 'success', 'data': {'nodeUsage': {'unavailable': False,
                'streamQuarantinedConnections': 0, 'streamWaitingReads': 1,
                'counters': {'stream_connections': 1, 'stream_pending_operations': 1, 'stream_owners': count}}}}
        with patch.object(live, 'snapshot', return_value={}), patch.object(live, 'held_session', return_value={}), \
                patch.object(live, 'process_metrics', side_effect=[{'scan': 1}, {'scan': 2}, {'scan': 3}]), \
                patch.object(live.time, 'sleep'):
            client.call.side_effect = [missed, held(1), missed, held(2), held(3)]
            result = live.connected_sample(None, client, {'name': 'client'}, process, live.time.monotonic() + 2)
            self.assertEqual(result['pendingRead']['scan'], 2)
            self.assertEqual(result['providerBeforeSample']['owners'], 2)
            self.assertEqual(result['providerAfterSample']['owners'], 3)
            client.call.side_effect = [missed, held(1), missed, missed]
            with self.assertRaisesRegex(WorkflowError, 'stream-memory-usage-transport'):
                live.connected_sample(None, client, {'name': 'client'}, process, live.time.monotonic() + 2)
        self.assertTrue(all(call.args[:2] == ('capability', 'list') for call in client.call.call_args_list))

    def test_completed_client_cannot_reuse_a_partial_sample(self):
        process = Mock()
        process.owner.exited.side_effect = [False, True]
        before = dict(connections=1, pendingOperations=1, quarantined=0)
        with patch.object(live, 'stream_counts', return_value=({}, before)) as observe, \
                patch.object(live, 'process_metrics', return_value={}), \
                self.assertRaisesRegex(ValueError, 'original-pending-operation-not-observed'):
            live.connected_sample(None, Mock(), {}, process, live.time.monotonic() + 2)
        observe.assert_called_once()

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
        counters = dict.fromkeys(receipts.SESSION_BYTES, '1024')
        counters.update(sessions='1', occupied_session_slots='1', session_memory_available='1')
        observation = {'tenantUsage': {'scope': 'tenant', 'unavailable': [], 'counters': counters}}
        measured = copy.deepcopy(measurement)
        measured['pendingRead']['sessionMemory'] = live.held_session(observation)
        self.assertEqual(verify(measured)['sessionMemory']['session_native_confirmed_bytes'], 1024)
        measured['pendingRead']['sessionMemory']['session_native_confirmed_bytes'] += 1
        with self.assertRaisesRegex(ValueError, 'held session memory'):
            verify(measured)
        counters['session_memory_available'] = '0'
        measured['pendingRead']['sessionMemory'] = live.held_session(observation)
        self.assertEqual(verify(measured)['sessionMemory'], {'unavailable': 'accounting-busy'})
        counters['sessions'] = '2'
        with self.assertRaisesRegex(Exception, 'held-session-ownership'):
            live.held_session(observation)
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

        from tools.sdk_runtime_costs import FIELDS, MEMORY, snapshot
        initial = dict.fromkeys(FIELDS + MEMORY, '0')
        initial.update(broker_session_limit='128', broker_reusable_session_slots='128', broker_store_reuse_reports='4')
        baseline = snapshot({'counters': initial, 'unavailable': False})
        held = dict(baseline, runtime_roots=1, broker_reusable_session_slots=127, runtime_native_owners=1,
                    broker_stack_maps=1, broker_stack_mapped_bytes=4096)
        settled = dict(baseline, broker_store_reuse_reports=5, closed_runtime_native_owners_peak_sum=1,
                       broker_memory_registered=1, broker_memory_released=1,
                       broker_native_reserved_peak_sum=1024, broker_native_confirmed_peak_sum=512,
                       closed_runtime_retired_roots=1, closed_runtime_draining_roots=1,
                       broker_stack_maps=1, broker_stack_mapped_bytes=4096, broker_stack_unmaps=1,
                       broker_stack_unmapped_bytes=4096)
        for key, counters in zip(('before', 'pendingRead', 'after'), (baseline, held, settled)):
            measurement[key]['runtimeCounters'] = counters
        cost = verify(measurement)['runtimeCost']
        self.assertEqual((cost['pendingMappedBytes'], cost['guardedStacks']['unmappedBytes']), (4096, 4096))
        self.assertEqual(cost['pendingReservations']['native_owners'], 1)
        self.assertEqual(cost['lifecycleRoots']['retired'], 1)
        self.assertEqual(cost['nativeMemory']['confirmedPeakSumBytes'], 512)
        from tools.sdk_runtime_costs import isolated_call
        from tools.sdk_network_catalogue import ownership_rows
        from tools.phase2_operator_process import WorkflowError
        plain = dict(baseline, broker_reusable_session_slots=127)
        done = dict(baseline, broker_store_reuse_reports=5, broker_memory_registered=1, broker_memory_released=1)
        self.assertEqual(isolated_call(baseline, plain, done, synchronous=True)['pendingRuntimeRoots'], 0)
        with self.assertRaises(WorkflowError):
            isolated_call(baseline, plain, done)
        for invalid in (baseline, held, dict(plain, runtime_timers=1)):
            with self.assertRaises(WorkflowError):
                isolated_call(baseline, invalid, done, synchronous=True)
        with self.assertRaises(WorkflowError):
            isolated_call(baseline, plain, settled, synchronous=True)
        with self.assertRaises(WorkflowError):
            isolated_call(baseline, held, dict(settled, closed_runtime_retired_roots=2))
        from tools.sdk_runtime_costs import LIFECYCLE
        old = [{key: value for key, value in row.items() if key not in LIFECYCLE}
               for row in (baseline, held, settled)]
        self.assertNotIn('lifecycleRoots', isolated_call(*old))
        with self.assertRaises(WorkflowError):
            isolated_call(old[0], held, old[2])
        second = dict(settled, broker_store_reuse_reports=6, closed_runtime_timers_peak_sum=1,
                      broker_memory_registered=2, broker_memory_released=2)
        with self.assertRaises(WorkflowError):
            isolated_call(baseline, held, second)
        pair = isolated_call(baseline, held, second, competing_refusal=True)
        rounds = list(ownership_rows('typescript', {'component': executable},
                                     {'case': 'parked', 'runtimeCostWithRefusal': [pair, pair]}))
        self.assertEqual(len(rounds), 2)
        self.assertIn('parked + refusal 2 | 4,096 | 4,096 | 1 | 1 | 2', rounds[-1])
        for phase, key, value in (('pendingRead', 'runtime_roots', 2), ('pendingRead', 'broker_store_reuse_reports', 5),
                                  ('pendingRead', 'broker_reusable_session_slots', 128),
                                  ('pendingRead', 'runtime_native_owners', 2), ('after', 'broker_stack_unmaps', 0),
                                  ('after', 'broker_store_quarantine_reports', 1), ('after', 'runtime_timers', True)):
            with self.subTest(phase=phase, key=key):
                changed = copy.deepcopy(measurement)
                changed[phase]['runtimeCounters'][key] = value
                with self.assertRaises(ValueError):
                    verify(changed)
        del measurement['after']['runtimeCounters']
        with self.assertRaisesRegex(ValueError, 'incomplete runtime samples'):
            verify(measurement)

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
