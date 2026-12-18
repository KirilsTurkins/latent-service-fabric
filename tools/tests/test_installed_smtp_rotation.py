"""The final journal total must be explained by this activation's original read."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import installed_smtp_current_generation as current, installed_smtp_rotation as rotation
from tools.phase2_operator_process import WorkflowError


class RotationReadAuditTests(unittest.TestCase):
    def test_tenant_memory_requires_an_available_coherent_sample(self):
        from tools.sdk_runtime_costs import session_memory, SESSION_BYTES
        counters = dict.fromkeys(SESSION_BYTES, '0')
        counters.update(session_memory_available='1', session_native_reserved_bytes='2048',
                        session_native_confirmed_bytes='1024')
        self.assertEqual(session_memory(counters)['session_native_confirmed_bytes'], 1024)
        for field, value in (('session_memory_available', '0'), ('session_runtime_peak_sum_bytes', '01'),
                             ('session_native_reserved_bytes', '511'), ('session_pending_growth_bytes', str(2**64))):
            with self.assertRaisesRegex(WorkflowError, 'session-memory'):
                session_memory({**counters, field: value})

    def test_pending_stream_requires_the_original_tenant_runtime_root(self):
        counts = {'runtime_roots': '1', 'session_limit': '1', 'occupied_session_slots': '1'}
        for kind in ('tasks', 'executors', 'queued_work', 'waits', 'timers', 'results', 'native_owners'):
            counts['runtime_' + kind] = '0'
            counts['runtime_' + kind + '_max_root_peak'] = '2'
        usage = {'nodeUsage': {'counters': dict(counts)}, 'tenantUsage': {'unavailable': False, 'counters': counts}}
        counts['runtime_waits'] = '1'
        self.assertEqual(rotation.pending_runtime(usage)['reservations']['waits'], {'tenant': 1, 'peak': 2, 'node': 0})
        counts['runtime_roots'] = '0'
        with self.assertRaisesRegex(WorkflowError, 'live-runtime-root'):
            rotation.pending_runtime(usage)

    def records(self, *, activation="held", sequence="4", uncertain=False):
        identity = {"capability": {"rootActivation": activation, "capability": rotation.stream.CAPABILITY,
                                   "operation": "read"}}
        attempt = {"sequence": "4", "data": {"attempt": {"identities": identity}}}
        result, reason = (("AUDIT_OPERATION_RESULT_UNKNOWN", "mutation-uncertain") if uncertain else
                          ("AUDIT_OPERATION_RESULT_NOT_STARTED", "not-started"))
        outcome = {"sequence": "7", "data": {"outcome": {"identities": identity, "attemptSequence": sequence,
                                                           "result": result, "reason": reason}}}
        return attempt, outcome

    def test_dense_activation_preserves_snapshot_across_full_size_pages(self):
        client = Mock()
        attempted, finished = self.records()
        coverage = {"epoch": "same", "retainedFloor": "1", "highWatermark": "7", "unknownOutcomes": "0"}
        client.call.side_effect = [
            {"data": {"records": [attempted], "page": {"nextPageToken": "next"},
                      "coverage": {**coverage, "stop": "AUDIT_PAGE_STOP_BYTE_LIMIT"}}},
            {"data": {"records": [finished], "page": {"nextPageToken": None},
                      "coverage": {**coverage, "stop": "AUDIT_PAGE_STOP_END"}}},
        ]
        journal = rotation.original_stream_operations(client, "held", 10, 20, max_pages=48, page_size=128)
        self.assertEqual([event["sequence"] for event in journal["events"]], ["4", "7"])
        for call in client.call.call_args_list:
            self.assertEqual(call.args[call.args.index("--page-size") + 1], "128")
        for invalid in (0, 129, True):
            with self.assertRaisesRegex(WorkflowError, "stream-journal-page-size"):
                rotation.original_stream_operations(client, "held", page_size=invalid)
        self.assertEqual(client.call.call_count, 2)

    def test_full_snapshot_covers_an_original_attempt_after_more_than_24_filtered_pages(self):
        client = Mock()
        attempted, finished = self.records()
        attempted['sequence'] = '26'
        finished['sequence'] = '27'
        finished['data']['outcome']['attemptSequence'] = '26'
        pages = []
        for sequence in range(1, 28):
            last = sequence == 27
            records = {26: [attempted], 27: [finished]}.get(sequence, [])
            pages.append({'data': {'records': records, 'page': {'nextPageToken': None if last else str(sequence)},
                          'coverage': {'epoch': 'frozen', 'retainedFloor': '1', 'highWatermark': '27',
                                       'unknownOutcomes': '0', 'scanned': '1',
                                       'stop': 'AUDIT_PAGE_STOP_END' if last else 'AUDIT_PAGE_STOP_SCAN_LIMIT'}}})
        client.call.side_effect = pages
        result = rotation.original_stream_operations(client, 'held', 10, 20, page_size=128, record_limit=32)
        self.assertEqual([event['sequence'] for event in result['events']], ['26', '27'])
        self.assertEqual(result['coverage'], {'pages': 27, 'scanned': 27, 'retainedFloor': 1,
                                             'highWatermark': 27, 'recordLimit': 32})

    def test_full_snapshot_requires_forward_progress_and_complete_original_coverage(self):
        for token, count, reason in [('next', '0', 'cursor-progress'), (None, '1', 'truncated-snapshot'),
                                     (None, '3', 'retained-coverage')]:
            with self.subTest(token=token, count=count):
                client = Mock()
                client.call.return_value = {'data': {'records': [], 'page': {'nextPageToken': token},
                    'coverage': {'epoch': 'frozen', 'retainedFloor': '3', 'highWatermark': '4', 'scanned': count,
                                 'unknownOutcomes': '0', 'stop': 'AUDIT_PAGE_STOP_END' if token is None
                                                                  else 'AUDIT_PAGE_STOP_SCAN_LIMIT'}}}
                with self.assertRaisesRegex(WorkflowError, reason):
                    rotation.original_stream_operations(client, 'held', 10, 20, record_limit=8)

    def test_active_writer_yields_no_partial_or_successful_snapshot(self):
        client = Mock()
        attempted, _ = self.records()
        first = {'category': 'success', 'data': {'records': [attempted], 'page': {'nextPageToken': 'next'},
                 'coverage': {'epoch': 'same', 'retainedFloor': '1', 'highWatermark': '7'}}}
        busy = {'category': 'platform-failure', 'outcomeKnown': True, 'requestDispatched': True,
                'error': {'code': 'resource-exhausted',
                          'details': [{'kind': 'audit-journal', 'fields': {'reason': 'audit-busy'}}]}}
        client.call.side_effect = [first, busy]
        self.assertIsNone(rotation.original_stream_operations(client, 'held', 10, 20, live_sample=True))
        self.assertEqual(client.call.call_count, 2)
        for failure in ({**busy, 'outcomeKnown': False}, {**busy, 'requestDispatched': False},
                        {**busy, 'error': {**busy['error'], 'details': []}}):
            client.call.side_effect = [failure]
            with self.assertRaisesRegex(WorkflowError, 'unexpected-live-query-failure'):
                rotation.original_stream_operations(client, 'held', 10, 20, live_sample=True)
        with self.assertRaisesRegex(WorkflowError, 'live-sample-interval'):
            rotation.original_stream_operations(client, 'held', live_sample=True)

    def observe(self, records, unknown, *, prior=0):
        client = Mock()
        coverage = {"epoch": "test-epoch", "retainedFloor": "1", "highWatermark": "7",
                    "unknownOutcomes": str(unknown)}
        client.call.side_effect = [
            {"data": {"records": [records[0]], "page": {"nextPageToken": "continuation"},
                      "coverage": {**coverage, "stop": "AUDIT_PAGE_STOP_BYTE_LIMIT"}}},
            {"data": {"records": records[1:], "page": {"nextPageToken": None},
                      "coverage": {**coverage, "stop": "AUDIT_PAGE_STOP_END"}}}]
        result = rotation.rotation_read_outcome(client, "held", 10, 20, prior_unknown=prior)
        self.assertEqual(client.call.call_args.args[-2:], ("--page-token", "continuation"))
        return result

    def test_not_started_and_dispatched_unknown_remain_distinct(self):
        for unknown in (0, 1):
            with self.subTest(unknown=unknown):
                result = self.observe(self.records(uncertain=bool(unknown)), unknown)
                self.assertEqual(result["unknownOutcomes"], unknown)
                self.assertEqual(result["attemptSequence"], "4")

    def test_restart_counts_only_the_new_original_read(self):
        for unknown in (0, 1):
            result = self.observe(self.records(uncertain=bool(unknown)), 1 + unknown, prior=1)
            self.assertEqual(result["unknownOutcomes"], unknown)
        with self.assertRaisesRegex(WorkflowError, 'original-read-conclusion'):
            self.observe(self.records(uncertain=True), 1, prior=1)

    def test_restart_keeps_the_bound_loopback_operator_and_original_provider(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / 'node.json'
            original = {'bind': '127.0.0.1:0', 'providers': {'epoch': 2}}
            rotation.write_json(config, original)
            for endpoint in ('127.0.0.1:0', '0.0.0.0:8080', '127.0.0.1:65536'):
                with self.assertRaisesRegex(WorkflowError, 'restart-loopback'):
                    rotation.pin_restart_endpoint(config, endpoint)
            rotation.pin_restart_endpoint(config, '127.0.0.1:40521')
            self.assertEqual(rotation.read_json(config), {**original, 'bind': '127.0.0.1:40521'})

    def test_unrelated_or_duplicated_conclusions_do_not_explain_a_healthy_final_count(self):
        attempt, outcome = self.records(uncertain=True)
        for records, count in (
                (self.records(activation="other", uncertain=True), 1),
                (self.records(sequence="3", uncertain=True), 1),
                ((attempt, outcome, outcome), 1), ((attempt, outcome), 0), (self.records(), 1)):
            with self.subTest(records=records, count=count), self.assertRaises(WorkflowError):
                self.observe(records, count)


class CurrentPublicationTests(unittest.TestCase):
    def test_missing_rejection_status_reports_original_code_without_repeating_the_signal(self):
        node = Mock()
        node.line.return_value = {**self.publication(), 'control': None, 'failureCode': 'StateConflict',
                                  'operationResult': 'rejected-or-unconfirmed'}
        with self.assertRaisesRegex(WorkflowError, 'observation-unavailable-StateConflict'):
            current.read_control({}, Mock(), node, {}, 100)
        node.line.assert_called_once_with(100)

    def publication(self, *, outcome='installed-generation-bindings-published'):
        return {
            'schemaVersion': 'latent.standalone.status.v1', 'event': 'stream-control',
            'operationResult': 'observed', 'failureCode': None,
            'control': {
                'operation': 'publish-bindings', 'outcome': outcome, 'failureCode': None,
                'configuredGeneration': 1, 'installedBindingGeneration': 1,
                'bindingPublicationPending': False, 'executionPermission': False,
            },
        }

    def test_confirmed_publication_observes_physical_retirement_without_another_signal(self):
        client, node = Mock(deadline=100), Mock()
        node.line.return_value = self.publication()
        first = {'connections': 0, 'pending_operations': 0, 'owners': 1}
        retired = dict(first, owners=0)
        seen = {'action': 'publish-current', 'greetingBytesSentBeforeSignal': 0}
        with patch.object(current, 'usage', side_effect=[first, retired]) as sample, \
                patch.object(current.time, 'monotonic', return_value=10), patch.object(current.time, 'sleep'):
            current.complete({'providerControl': seen}, client, node, {})
        node.line.assert_called_once_with(45)
        self.assertEqual(sample.call_count, 2)
        self.assertEqual(seen['after'], first)
        self.assertEqual(seen['lastUsage'], retired)

    def test_zero_owners_sampled_after_the_original_deadline_remains_a_timeout(self):
        client, node = Mock(deadline=100), Mock()
        node.line.return_value = self.publication()
        seen = {'action': 'publish-current', 'greetingBytesSentBeforeSignal': 0}
        held = {'connections': 1, 'pending_operations': 1, 'owners': 1}
        released = dict.fromkeys(held, 0)
        with patch.object(current, 'usage', side_effect=[held, released]), \
                patch.object(current.time, 'monotonic', side_effect=[10, 44, 46]), \
                patch.object(current.time, 'sleep'), \
                self.assertRaisesRegex(WorkflowError, 'installed-current-provider-retirement'):
            current.complete({'providerControl': seen}, client, node, {})
        node.line.assert_called_once_with(45)
        self.assertEqual(seen['lastUsage'], released)

    def test_unconfirmed_publication_and_unretired_owners_still_fail(self):
        held = {'connections': 0, 'pending_operations': 0, 'owners': 1}
        for outcome, reason in [('installed-generation-binding-publication-unconfirmed', 'publication'),
                                ('installed-generation-bindings-published', 'retirement')]:
            with self.subTest(outcome=outcome):
                client, node = Mock(deadline=100), Mock()
                node.line.return_value = self.publication(outcome=outcome)
                seen = {'action': 'publish-current', 'greetingBytesSentBeforeSignal': 0}
                with patch.object(current, 'usage', return_value=held) as sample, \
                        patch.object(current.time, 'monotonic', side_effect=[10, 46]), \
                        self.assertRaisesRegex(WorkflowError, 'installed-current-provider-' + reason):
                    current.complete({'providerControl': seen}, client, node, {})
                node.line.assert_called_once_with(45)
                sample.assert_called_once()
                self.assertEqual(seen['control']['outcome'], outcome)
                self.assertEqual(seen['after'], held)
