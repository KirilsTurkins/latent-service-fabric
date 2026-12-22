"""Fixed-origin archive and actual-node consumer controls; no node is executed."""
from pathlib import Path
import json
import stat
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import stream_operator_frontend_products as products
from tools import qualify_stream_operator_node as programme
from tools.dev_workflow.common import DevError, encode
from tools.phase2_operator_process import WorkflowError

FIXTURE = Path(__file__).parent / 'fixtures/stream-operator-frontend-380-build.json'


class DrainAuditCursor(unittest.TestCase):
    def test_dense_frozen_journal_has_its_own_shared_read_only_allowance(self):
        from tools.installed_smtp_rotation import original_stream_operations
        from tools.phase2_operator_process import Client
        from tools.rust_capsule_node import MAX_CALLS, RecordingClient, TenantJournalReader

        count = MAX_CALLS + 2
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = RecordingClient("unused", root, None, 100, evidence=root / "controls")
            client.node, client.config = object(), root / "operator.json"
            reader = TenantJournalReader(client, root / "journal", count)
            self.assertIs(reader.node, client.node)
            self.assertEqual((reader.config, reader.deadline), (client.config, client.deadline))

            def respond(owner, *args, **kwargs):
                owner.calls += 1
                last = owner.calls == count
                coverage = {"epoch": "same-install", "unknownOutcomes": "0", "retainedFloor": "1", "highWatermark": str(count),
                            "scanned": "1", "stop": "AUDIT_PAGE_STOP_END" if last else "AUDIT_PAGE_STOP_BYTE_LIMIT"}
                return {"category": "success", "data": {"coverage": coverage, "records": [],
                        "page": {"nextPageToken": None if last else str(owner.calls)}}}

            with patch.object(Client, "call", respond):
                for args in (("deployment", "delete"), ("audit", "query", "--scope", "node", "--page-size", "1"),
                             ("audit", "query", "--scope", "tenant", "--page-size", "1", "--scope", "node")):
                    with self.assertRaisesRegex(WorkflowError, "stream-journal-read-only-query"):
                        reader.call(*args)
                journal = original_stream_operations(reader, "guest", 1, 2, record_limit=count)
                self.assertEqual(journal["coverage"]["pages"], count)
                self.assertEqual(reader.control_attempts, count)
                self.assertEqual(client.control_attempts, 0)
                self.assertEqual(client.maximum_calls, MAX_CALLS)
                self.assertLess(reader.retained, 4 * 1024 * 1024)
                query = ("audit", "query", "--scope", "tenant", "--page-size", "1")
                reader.call(*query)
                with self.assertRaisesRegex(WorkflowError, "authoring-control-count"):
                    reader.call(*query)
                self.assertEqual(reader.control_attempts, count + 1)

    def test_filtered_drain_continuations_preserve_the_original_read_past_the_control_allowance(self):
        from tools import stream_reachability_drain as drain
        from tools.phase2_operator_process import Client
        from tools.rust_capsule_node import MAX_CALLS, RecordingClient, TenantJournalReader

        count = MAX_CALLS + 2
        process = SimpleNamespace(authoring_activation='held')
        identity = {'rootActivation': 'held', 'capability': drain.CAPABILITY, 'operation': 'read'}
        with TemporaryDirectory() as name:
            root = Path(name)
            client = RecordingClient('unused', root, None, float('inf'), evidence=root / 'controls')
            client.node, client.config = object(), root / 'operator.json'
            reader = TenantJournalReader(client, root / 'pages', count)

            def page(owner, *args, **kwargs):
                owner.calls += 1
                last = owner.calls == count
                expected = ('audit', 'query', '--scope', 'tenant', '--page-size', '128', '--from-unix-millis', '900')
                self.assertEqual(args, expected if owner.calls == 1 else (*expected, '--page-token', str(owner.calls - 1)))
                records = []
                if owner.calls == 1:
                    records.append({'sequence': '1', 'acceptedAtUnixMillis': '900',
                                    'data': {'attempt': {'identities': {'capability': identity}}}})
                if last:
                    records.append({'sequence': str(count), 'data': {'outcome': {'identities': {'capability': identity},
                                    'attemptSequence': '1', 'result': 'AUDIT_OPERATION_RESULT_UNKNOWN',
                                    'reason': 'mutation-uncertain'}}})
                return {'category': 'success', 'data': {'records': records,
                        'coverage': {'epoch': 'same-install', 'retainedFloor': '1', 'highWatermark': str(count),
                                     'scanned': '1', 'stop': 'AUDIT_PAGE_STOP_END' if last else 'AUDIT_PAGE_STOP_BYTE_LIMIT'},
                        'page': {'nextPageToken': None if last else str(owner.calls)}}}

            with patch.object(Client, 'call', page):
                first = drain.start_journal(reader, '900')
                self.assertEqual(drain.read_journal(reader, process, count, float('inf'), first_page=first),
                                 ([('1', '900')], [('1', 'AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain')]))
            self.assertEqual(reader.control_attempts, count)
            self.assertEqual(client.control_attempts, 0)
            self.assertLess(reader.retained, 4 * 1024 * 1024)

    def test_large_audit_pages_are_returned_intact_while_only_their_receipts_accumulate(self):
        from tools.build_snapshot import canonical, digest
        from tools.phase2_operator_process import Client
        from tools.qualify_stream_reachability import ReachabilityClient
        from tools.rust_capsule_node import MAX_CALLS

        identity = {'rootActivation': 'original', 'operation': 'read', 'publication': 'sha256:' + 'a' * 64}
        records = [{'sequence': str(i + 1), 'data': {'attempt': {'identities': {'capability': identity}}}}
                   for i in range(128)]
        from tools.qualify_java_standard_socket import AuditPageRecordingClient

        for client_type, schema in (
            (ReachabilityClient, 'latent.stream-reachability.audit-page.v1'),
            (AuditPageRecordingClient, 'latent.authoring-control.audit-page.v1'),
        ):
            with self.subTest(schema=schema):
                coverage = {'epoch': 'tenant-epoch', 'highWatermark': '256', 'retainedFloor': '1', 'scanned': '128',
                            'stop': 'AUDIT_PAGE_STOP_RECORD_LIMIT'}
                reply = {'category': 'success', 'data': {'records': records, 'coverage': coverage,
                                                        'page': {'nextPageToken': 'next'}}}
                full_size = len(json.dumps(reply).encode())
                calls = 4 * 1024 * 1024 // full_size + 1
                self.assertLess(calls, MAX_CALLS - 2)

                def respond(client, *args, **kwargs):
                    client.calls += 1
                    return reply

                with TemporaryDirectory() as tmp, patch.object(Client, 'call', respond):
                    root = Path(tmp)
                    client = client_type('unused', root, None, float('inf'), evidence=root / 'evidence')
                    for _ in range(calls):
                        self.assertIs(client.call('audit', 'query', '--scope', 'tenant', '--page-size', '128'), reply)
                    self.assertGreater(calls * full_size, 4 * 1024 * 1024)
                    self.assertLess(client.retained, 256 * 1024)
                    retained = json.loads((client.evidence / f'{calls:03}.json').read_bytes())
                    self.assertEqual(retained, {'schemaVersion': schema,
                        'responseDigest': digest(canonical(reply)), 'coverage': coverage,
                        'returnedRecords': len(records), 'hasNextPage': True})
                    self.assertEqual(client.calls, client.control_attempts)

                    for args, category, codes in ((('capability', 'list'), 'success', (0,)),
                                                  (('audit', 'query', '--scope', 'tenant'), 'platform-failure', (4,))):
                        reply = {'category': category, 'data': {}}
                        self.assertIs(client.call(*args, codes=codes), reply)
                        self.assertEqual(json.loads((client.evidence / f'{client.calls:03}.json').read_bytes()), reply)

    def test_freezes_the_held_call_before_following_its_original_audit_cursor(self):
        from tools import stream_reachability_drain as drain

        process = SimpleNamespace(authoring_started_unix_millis=1, authoring_activation='held',
                                  owner=SimpleNamespace(exited=lambda: False))
        usage = {'unavailable': [], 'streamQuarantinedConnections': '0', 'streamWaitingReads': '1',
                 'counters': {'stream_owners': '1', 'stream_connections': '1',
                              'stream_pending_operations': '1', 'stream_stopped': '0'}}
        coverage = {'epoch': 'initial', 'retainedFloor': '1', 'highWatermark': '2', 'scanned': '1'}
        identity = {'rootActivation': 'held', 'capability': drain.CAPABILITY, 'operation': 'read'}
        first = {'records': [], 'page': {'nextPageToken': 'held-page'},
                 'coverage': {**coverage, 'stop': 'AUDIT_PAGE_STOP_SCAN_LIMIT'}}
        last = {'records': [{'sequence': '2', 'acceptedAtUnixMillis': '900',
                             'data': {'attempt': {'identities': {'capability': identity}}}}],
                'page': {'nextPageToken': None}, 'coverage': {**coverage, 'stop': 'AUDIT_PAGE_STOP_END'}}
        calls = []
        observations = iter(({**usage, 'streamWaitingReads': '0'}, None, usage))

        def before_signal(*args, **kwargs):
            if args[:2] == ('capability', 'list'):
                self.assertEqual(kwargs, {'codes': (0, 5)})
                page = next(observations)
                if page is None:
                    return {'category': 'transport-failure', 'data': {}}
                usage['counters']['broker_tenant_session_refusals'] = '0'
                usage['counters'].update(broker_session_limit='128', broker_reusable_session_slots='127')
                tenant = {'unavailable': [], 'counters': {'sessions': '1', 'session_limit': '2',
                                                         'occupied_session_slots': '1'}}
                return {'category': 'success', 'data': {'nodeUsage': page, 'tenantUsage': tenant}}
            self.assertFalse(kwargs)
            self.assertIsNone(next(observations, None))
            self.assertEqual(args[:2], ('audit', 'query'))
            self.assertNotIn('--page-token', args)
            self.assertNotIn('--from-unix-millis', args)
            self.assertNotIn('--to-unix-millis', args)
            calls.append(args)
            return {'data': first}

        client = SimpleNamespace(call=before_signal, cancellation=SimpleNamespace(check=lambda: None))
        snapshot, observed, sessions, lost = drain.snapshot_pending_stream(
            client, SimpleNamespace(call=before_signal), {'name': 'guest'}, process, float('inf'))
        self.assertEqual(sessions, {'limit': 2, 'occupied': 1, 'brokerRefusals': 0,
                                    'nodeLimit': 128, 'reusableNodeSlots': 127})
        self.assertEqual(observed, usage)
        self.assertEqual(lost, 1)
        self.assertEqual(len(calls), 1)

        def after_signal(*args):
            self.assertEqual(args, (*calls[0], '--page-token', 'held-page'))
            return {'data': last}

        client.call = after_signal
        self.assertEqual(drain.read_journal(client, process, 2, float('inf'), first_page=snapshot), ([('2', '900')], []))
        last['coverage']['highWatermark'] = '3'
        with self.assertRaisesRegex(WorkflowError, 'stream-drain-audit-coverage'):
            drain.read_journal(client, process, 3, float('inf'), first_page=snapshot)

    def test_scans_every_page_of_the_original_snapshot_before_returning_its_read(self):
        from tools import stream_reachability_drain as drain

        process = SimpleNamespace(authoring_started_unix_millis=1, authoring_activation='held')
        identity = {'rootActivation': 'held', 'capability': drain.CAPABILITY, 'operation': 'read'}
        pages = []
        for sequence in range(1, 28):
            records = []
            if sequence == 26:
                records.append({'sequence': '26', 'acceptedAtUnixMillis': '900',
                                'data': {'attempt': {'identities': {'capability': identity}}}})
            if sequence == 27:
                records.append({'sequence': '27', 'data': {'outcome': {'identities': {'capability': identity},
                    'attemptSequence': '26', 'result': 'AUDIT_OPERATION_RESULT_UNKNOWN', 'reason': 'mutation-uncertain'}}})
            final = sequence == 27
            pages.append({'data': {'records': records, 'page': {'nextPageToken': None if final else str(sequence)},
                           'coverage': {'epoch': 'initial', 'retainedFloor': '1', 'highWatermark': '27', 'scanned': '1',
                                        'stop': 'AUDIT_PAGE_STOP_END' if final else 'AUDIT_PAGE_STOP_SCAN_LIMIT'}}})
        calls = []

        def page(*args):
            calls.append(args)
            return pages[len(calls) - 1]

        attempts, outcomes = drain.read_journal(SimpleNamespace(call=page), process, 27, float('inf'))
        self.assertEqual(attempts, [('26', '900')])
        self.assertEqual(outcomes, [('26', 'AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain')])
        self.assertEqual(calls[1:], [(*calls[0], '--page-token', str(seq)) for seq in range(1, 27)])

    def test_refuses_a_stalled_or_incomplete_audit_snapshot(self):
        from tools import stream_reachability_drain as drain

        process = SimpleNamespace(authoring_started_unix_millis=1, authoring_activation='held')
        for scanned, token, reason, error in (
                ('0', 'same-page', 'AUDIT_PAGE_STOP_SCAN_LIMIT', 'cursor'),
                ('1', 'next', 'AUDIT_PAGE_STOP_END', 'cursor'),
                ('1', None, 'AUDIT_PAGE_STOP_END', 'incomplete')):
            data = {'records': [], 'page': {'nextPageToken': token},
                    'coverage': {'epoch': 'initial', 'retainedFloor': '1', 'highWatermark': '2', 'scanned': scanned,
                                 'stop': reason}}
            with self.subTest(scanned=scanned, token=token), self.assertRaisesRegex(WorkflowError, 'stream-drain-audit-' + error):
                drain.read_journal(SimpleNamespace(call=lambda *args: {'data': data}), process, 2, float('inf'))

    def test_waits_for_the_original_terminal_record_and_preserves_a_definitive_mismatch(self):
        from tools import stream_reachability_drain as drain

        process = SimpleNamespace(authoring_activation='held')
        client = SimpleNamespace(deadline=float('inf'), cancellation=SimpleNamespace(check=lambda: None))
        frozen = {'epoch': 'initial', 'retainedFloor': '1', 'highWatermark': '26'}
        pending = ('26', '900')
        expected = ('26', 'AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain')
        committed = ('26', 'AUDIT_OPERATION_RESULT_COMMITTED', 'committed')
        for attempts, outcome, error in (([pending], expected, None),
                                         ([pending], committed, 'stream-drain-original-read-outcome'),
                                         ([('27', '900')], expected, 'stream-drain-original-read-attempt')):
            snapshots = [([pending], []), (attempts, [outcome])]
            first = [((), {'coverage': {**frozen, 'highWatermark': high}}) for high in ('26', '27', '28')]
            with self.subTest(outcome=outcome, attempts=attempts), TemporaryDirectory() as tmp, \
                    patch.object(drain, 'read_journal', side_effect=snapshots) as read, \
                    patch.object(drain, 'start_journal', side_effect=first) as start, patch.object(drain.time, 'sleep'):
                if error:
                    with self.assertRaisesRegex(WorkflowError, error):
                        drain.settled_read(client, process, 128, pending, frozen, Path(tmp))
                else:
                    self.assertEqual(drain.settled_read(client, process, 128, pending, frozen, Path(tmp)), expected)
                self.assertEqual(read.call_count, 2)
                self.assertEqual([call.args for call in start.call_args_list], [(client, '900'), (client, '900'), (client, None)])
                receipt = json.loads((Path(tmp) / 'operator-drain-audit.json').read_bytes())
                self.assertEqual(receipt, {'activation': 'held', 'expectedReadAttempt': '26', 'completeSnapshots': 2,
                    'readAttempts': [s for s, _ in attempts], 'readOutcomes': [{'attempt': outcome[0], 'result': outcome[1],
                                                               'reason': outcome[2]}]})

    def test_an_unpublished_read_outcome_expires_under_the_original_deadline(self):
        from tools import stream_reachability_drain as drain

        frozen = {'epoch': 'initial', 'retainedFloor': '1', 'highWatermark': '26'}
        client = SimpleNamespace(deadline=1, cancellation=SimpleNamespace(check=lambda: None),
                                 call=lambda *args: {'data': {'coverage': frozen}})
        with TemporaryDirectory() as tmp, patch.object(drain.time, 'monotonic', side_effect=[0, 0, 1]), \
                patch.object(drain.time, 'sleep'), patch.object(drain, 'read_journal') as read:
            with self.assertRaisesRegex(ValueError, 'stream-drain-read-outcome-deadline'):
                drain.settled_read(client, SimpleNamespace(authoring_activation='held'), 128, ('26', '900'), frozen, Path(tmp))
            read.assert_not_called()
            receipt = json.loads((Path(tmp) / 'operator-drain-audit.json').read_bytes())
            self.assertEqual((receipt['completeSnapshots'], receipt['readAttempts'], receipt['readOutcomes']),
                             (0, ['26'], []))


class ArchiveMetadata:
    """Explicit metadata double carrying the authentic retained build receipt."""
    def __init__(self):
        self.raw = FIXTURE.read_bytes()
        self.record = products.manifest(self.raw)
        rows = self.record['files'] | {'build.json': {'size': len(self.raw)}}
        self.entries = {name: SimpleNamespace(file_size=row['size'], compress_size=row['size'],
            external_attr=stat.S_IFREG << 16, flag_bits=0, is_dir=lambda: False)
            for name, row in rows.items()}

    def getinfo(self, name):
        return self.entries[name]

    def namelist(self):
        return list(self.entries)

    def read(self, info):
        assert info is self.entries['build.json']
        return self.raw


class StreamOperatorNode(unittest.TestCase):
    def test_signed_run_uses_the_selected_frozen_operator_outside_the_checkout(self):
        from tools.qualify_stream_reachability import Operator
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            installed = root / "frontend"
            command = Operator(installed, root)
            response = {"schemaVersion": "latent.outbound-stream.operator.result.v1", "command": "grant",
                        "status": "completed", "result": {"binding": "approved"}}
            with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, json.dumps(response))) as run:
                self.assertEqual(command("grant", "--cli", root / "latent"), response["result"])
                self.assertEqual(run.call_args.args[0], [str(installed / "dist/latent-dev/latent-dev"),
                    "stream-operator", "grant", "--cli", str(root / "latent")])
                self.assertEqual(run.call_args.kwargs["cwd"], root / "operator")
                self.assertEqual(run.call_args.kwargs["env"]["PATH"], str(root / "operator"))
                with self.assertRaises(WorkflowError):
                    command("revoke")
                self.assertEqual(command.commands, ["grant"])
                self.assertEqual(run.call_count, 2)

    def test_packaged_operator_requires_the_complete_build_inventory(self):
        from tools.qualify_stream_reachability import frontend_identity
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            files = {"dist/latent-dev/latent-dev": {"sha256": "sha256:" + "1" * 64, "size": 20}}
            build = {"schemaVersion": "latent.dev.frontend-build.v1", "sourceCommit": "a" * 40,
                     "sourceDirty": False, "target": "linux-x86_64", "files": files,
                     "frontendSha256": files["dist/latent-dev/latent-dev"]["sha256"]}
            (root / "build.json").write_bytes(encode(build))
            with patch("subprocess.check_output", return_value=build["sourceCommit"]), \
                    patch("tools.dev_distribution.frontend_files", return_value=files):
                self.assertEqual(frontend_identity(root)["fileCount"], 1)
                files["dist/latent-dev/extra"] = files["dist/latent-dev/latent-dev"]
                with self.assertRaises(WorkflowError):
                    frontend_identity(root)

    def test_pending_sampler_preserves_tenant_and_node_from_the_same_page(self):
        from unittest.mock import Mock, call
        from tools.stream_reachability_drain import PendingReadSampler
        sampler = PendingReadSampler()
        client = Mock()
        target = {"name": "deployment"}
        observed = {"nodeUsage": {"streamWaitingReads": "1"}, "tenantUsage": {"unavailable": []}}
        missed = {"category": "transport-failure", "data": {}}
        client.call.side_effect = [missed, {"category": "success", "data": observed}, missed, missed]
        self.assertIsNone(sampler.sample(client, target))
        self.assertIs(sampler.sample(client, target), observed)
        self.assertEqual(sampler.lost, 1)
        self.assertIsNone(sampler.sample(client, target))
        with self.assertRaisesRegex(WorkflowError, "usage-transport"):
            sampler.sample(client, target)
        self.assertEqual(client.cancellation.check.call_args_list, [call()] * 4)
        for request in client.call.call_args_list:
            self.assertEqual(request.args[:4], ("capability", "list", "--deployment", "deployment"))
            self.assertEqual(request.kwargs["codes"], (0, 5))

    def test_pending_snapshot_cannot_outlive_the_call_or_reset_its_transport_limit(self):
        from unittest.mock import Mock
        from tools import stream_reachability_drain as drain

        client, reader, activation = Mock(), Mock(), Mock()
        client.call.return_value = {"category": "transport-failure", "data": {}}
        target = {"name": "deployment"}
        with patch.object(drain.time, "sleep"):
            activation.owner.exited.return_value = False
            with self.assertRaisesRegex(WorkflowError, "usage-transport"):
                drain.snapshot_pending_stream(client, reader, target, activation, float("inf"))
            self.assertEqual(client.call.call_count, 3)
            activation.owner.exited.side_effect = [False, True]
            with self.assertRaisesRegex(ValueError, "pending-read-deadline"):
                drain.snapshot_pending_stream(client, reader, target, activation, float("inf"))
            self.assertEqual(client.call.call_count, 4)
            activation.owner.exited.side_effect = None
            with patch.object(drain.time, "monotonic", side_effect=[1.0, 2.0]), \
                    self.assertRaisesRegex(ValueError, "pending-read-deadline"):
                drain.snapshot_pending_stream(client, reader, target, activation, 2.0)
            self.assertEqual(client.call.call_count, 5)
        reader.call.assert_not_called()

    def test_only_readiness_sampling_can_reobserve_unavailable_management_transport(self):
        from unittest.mock import Mock
        from tools.stream_reachability_memory import IO_CAPACITY, STREAM_OWNERS, wait_for_read
        active = {"unavailable": [], "counters": dict.fromkeys((*STREAM_OWNERS, *IO_CAPACITY), "1"),
                  "streamWaitingReads": "1", "streamQuarantinedConnections": "0"}
        lost = {"category": "transport-failure", "data": {}}
        ready = {"category": "success", "data": {"nodeUsage": active}}
        client, process = Mock(), Mock()
        process.owner.exited.return_value = False
        client.call.side_effect = [lost, ready]
        self.assertEqual(wait_for_read(client, {"name": "target"}, process, float("inf")), (1, active))
        self.assertTrue(all(call.args[:2] == ("capability", "list") for call in client.call.call_args_list))
        client.call.side_effect = [lost, lost, lost, ready]
        with self.assertRaisesRegex(WorkflowError, "usage-transport"):
            wait_for_read(client, {"name": "target"}, process, float("inf"))
        process.owner.exited.return_value = True
        with self.assertRaisesRegex(WorkflowError, "pending-read"):
            wait_for_read(client, {"name": "target"}, process, float("inf"))

    def test_refused_calls_match_the_registry_of_the_original_drained_epoch(self):
        from tools.stream_reachability_drain import capacity_totals

        refusals = [{"activation": "second"}, {"activation": "third"}]
        totals = {"maximumConnections": 1, "maximumConnectionsPerActivation": 1,
                  "peakOccupiedConnectionSlots": 1, "connectionCapacityRefusals": 2,
                  "occupiedConnectionSlots": 0, "availableConnectionSlots": 0,
                  "retiredConnectionSlots": 0, "quarantinedConnections": 0}
        self.assertEqual(capacity_totals(totals, refusals), totals)
        for key in totals:
            with self.subTest(key=key), self.assertRaisesRegex(WorkflowError, "capacity-registry"):
                capacity_totals({**totals, key: totals[key] + 1}, refusals)
        with self.assertRaisesRegex(WorkflowError, "capacity-registry"):
            capacity_totals(totals, refusals[:1] * 2)

    def test_capacity_requires_a_completed_library_refusal_with_original_read_still_charged(self):
        from tools.stream_reachability_memory import IO_CAPACITY, STREAM_OWNERS, capacity_refusal

        usage = {"unavailable": [], "counters": dict.fromkeys((*STREAM_OWNERS, *IO_CAPACITY), "1"),
                 "streamWaitingReads": "1", "streamQuarantinedConnections": "0", "streamAvailableConnectionSlots": "0"}
        result = {"processReaped": True, "exitCode": 0, "activation": "second", "elapsedNanos": "1000",
                  "response": {"outcomeKnown": True, "data": {"resolvedRevision": "current",
                               "consumption": {"outboundRequests": 0, "cpuFuel": "1"}}},
                  "decoded": [False]}
        self.assertEqual(capacity_refusal(result, "current", usage)["peerContacts"], 0)
        spare = {**usage, "streamAvailableConnectionSlots": "1"}
        self.assertEqual(capacity_refusal(result, "current", spare, available=1)["availableConnectionSlots"], 1)
        with self.assertRaises(WorkflowError):
            capacity_refusal(result, "current", usage, available=1)
        for invalid in ({"processReaped": False}, {"exitCode": 4}, {"decoded": [True]}, {"decoded": [0]}):
            with self.subTest(invalid=invalid), self.assertRaises(WorkflowError):
                capacity_refusal({**result, **invalid}, "current", usage)
        with self.assertRaises(WorkflowError):
            capacity_refusal(result, "different", usage)
        with self.assertRaises(WorkflowError):
            capacity_refusal(result, "current", {**usage, "streamWaitingReads": "0"})
        with self.assertRaises(WorkflowError):
            capacity_refusal(result, "current", {**usage, "streamQuarantinedConnections": "1"})
        with self.assertRaises(WorkflowError):
            capacity_refusal(result, "current", {**usage, "streamAvailableConnectionSlots": "1"})
        result["response"]["data"]["consumption"]["outboundRequests"] = 1
        with self.assertRaises(WorkflowError):
            capacity_refusal(result, "current", usage)

    def test_parked_read_requires_charged_io_and_retirement_releases_it(self):
        from tools.stream_reachability_memory import IO_CAPACITY, STREAM_OWNERS, stream_state

        counters = dict.fromkeys((*STREAM_OWNERS, *IO_CAPACITY), "1")
        usage = {"unavailable": [], "counters": counters, "streamWaitingReads": "1",
                 "streamQuarantinedConnections": "0"}
        self.assertTrue(stream_state(usage, 1))
        counters["io_staged_bytes"] = "0"
        self.assertFalse(stream_state(usage, 1))
        counters.update(dict.fromkeys(counters, "0"))
        usage["streamWaitingReads"] = "0"
        self.assertTrue(stream_state(usage, 0))
        counters["broker_buffer_bytes"] = "32"
        self.assertFalse(stream_state(usage, 0))

    def test_authentic_frontend_receipt_and_fixed_origin_do_not_relabel_process_double_as_node(self):
        record = products.manifest(FIXTURE.read_bytes())
        self.assertEqual(record['sourceCommit'], products.SOURCE)
        self.assertFalse(record['streamOperatorSmoke']['realLatentd'])
        reader = products.FrozenOperatorFrontend()
        reader.branch = 'development'
        with self.assertRaisesRegex(WorkflowError, 'fixed-completed-origin'):
            reader._pins()
        with self.assertRaisesRegex(WorkflowError, 'exact-receipt-preimage'):
            products.manifest(FIXTURE.read_bytes() + b' ')
        for raw in (FIXTURE.read_bytes(), bytes(products.ARTIFACT['size_in_bytes'])):
            with self.assertRaisesRegex(WorkflowError, 'exact-whole-archive-preimage'):
                products.sealed_archive(raw)
        class BoundedRanges:
            """Explicit range double enforces the unchanged per-request bound."""
            def __init__(self, missing_tail):
                self.counts, self.position, self.missing_tail = [], None, missing_tail
            def seek(self, offset):
                self.position = offset
            def read(self, count):
                assert 0 < count <= 8 * 1024**2
                self.counts.append(count)
                return bytes(count - int(self.missing_tail and len(self.counts) == 4))
        for missing_tail in (False, True):
            remote = BoundedRanges(missing_tail)
            reason = 'whole-archive-chunk' if missing_tail else 'exact-whole-archive-preimage'
            with self.assertRaisesRegex(WorkflowError, reason):
                products.acquire_archive(remote)
            self.assertEqual(remote.position, 0)
            self.assertEqual(remote.counts, [8388608, 8388608, 8388608, 595225])

    def test_closed_frontend_index_requires_exact_members_sizes_compression_and_regular_files(self):
        reader = products.FrozenOperatorFrontend()
        archive = ArchiveMetadata()
        self.assertEqual(len(reader.preflight(archive)), 154)
        archive.entries['../foreign'] = archive.entries['build.json']
        with self.assertRaisesRegex(WorkflowError, 'closed-archive-members'):
            reader.preflight(archive)
        for property_name, value in (('file_size', 1), ('compress_size', 64 * 1024**2),
                                     ('external_attr', stat.S_IFLNK << 16), ('flag_bits', 1)):
            archive = ArchiveMetadata()
            setattr(archive.entries['dist/latent-dev/latent-dev'], property_name, value)
            with self.assertRaisesRegex(WorkflowError, 'fixed-member'):
                reader.preflight(archive)
        archive = ArchiveMetadata()
        archive.entries['build.json'].compress_size = 64 * 1024**2
        with self.assertRaisesRegex(WorkflowError, 'receipt-length'):
            reader.preflight(archive)

    def test_actual_node_refusal_parser_rejects_uncertainty_foreign_fields_and_success(self):
        value = {'schemaVersion': 'latent.outbound-stream.operator.result.v1', 'command': 'prepare',
                 'status': 'failed', 'code': 'stream-operator-node-check-rejected-prepared-file-retained',
                 'uncertain': False}
        result = subprocess.CompletedProcess([], 1, b'', encode(value))
        self.assertFalse(programme.operator_refusal(result, value['code'])['uncertain'])
        for row in ({**value, 'uncertain': True}, {**value, 'privateInput': 'DO-NOT-DISCLOSE'},
                    {**value, 'status': 'completed'}):
            with self.assertRaisesRegex(DevError, 'exact-redacted-refusal'):
                programme.operator_refusal(subprocess.CompletedProcess([], 1, b'', encode(row)), value['code'])
        with self.assertRaisesRegex(DevError, 'refusal-exit-and-channel'):
            programme.operator_refusal(subprocess.CompletedProcess([], 0, b'', encode(value)), value['code'])

    def test_complete_original_baseline_is_preserved_while_stream_addition_is_explicit(self):
        base = programme.configuration(4096, True)
        before = encode(base)
        selected = programme.installation()
        value = programme.expected_configuration(base, selected)
        self.assertEqual(encode(base), before)
        self.assertEqual(value['credentials'], base['credentials'])
        self.assertEqual(value['providers']['blob'], base['providers']['blob'])
        self.assertEqual(value['providers']['bindings'][:-1], base['providers']['bindings'])
        self.assertEqual(value['providers']['outboundStreams'], selected['installation'])
        self.assertEqual(value['budgetProfile']['mode'], 'phase3')
        self.assertEqual(value['audit']['mode'], 'durable')
        self.assertEqual(value['capabilityPolicies'], {'formatVersion': 1})


class UnavailableInspection(unittest.TestCase):
    """Pure public-result parsers; these do not execute or qualify a node."""

    def test_unavailable_inspection_requires_exact_publication_and_never_invents_usage_or_authority(self):
        import copy
        publication = 'publication:sha256:' + 'a' * 64
        value = {'executionPermission': False, 'state': 'compiled-plan', 'nextPageToken': None,
            'revision': {'deploymentId': 'blue', 'publicationId': publication}, 'capabilities': [],
            'nodeUsage': {'scope': 'node', 'counters': {}}}
        self.assertFalse(programme.inspection_view(value, publication)['streamUsageObserved'])
        variants = [dict(value, executionPermission=True), dict(value, state='binding-plan-unavailable'),
                    dict(value, nextPageToken='another-page'), dict(value, capabilities=[{}]),
                    dict(value, nodeUsage=None),
                    dict(value, nodeUsage={'scope': 'node', 'counters': {'stream_owners': '0'}})]
        for changed in variants:
            with self.assertRaises(DevError):
                programme.inspection_view(changed, publication)
        for field in ('deploymentId', 'publicationId'):
            changed = copy.deepcopy(value)
            changed['revision'][field] = 'foreign'
            with self.assertRaisesRegex(DevError, 'exact-publication'):
                programme.inspection_view(changed, publication)
        ordinary = copy.deepcopy(value)
        ordinary['capabilities'] = [{'id': programme.CLOCK, 'contract': programme.CLOCK,
            'provider': programme.CLOCK_PROFILE,
            'inspection': {'providerProfile': programme.CLOCK_PROFILE}}]
        self.assertEqual(len(programme.inspection_view(ordinary, publication, clock=True)['capabilities']), 1)
        ordinary['capabilities'][0]['provider'] = 'foreign'
        with self.assertRaisesRegex(DevError, 'ordinary-clock-control'):
            programme.inspection_view(ordinary, publication, clock=True)

    def test_frozen_frontend_projection_keeps_failed_scope_and_publication_outcomes_closed(self):
        value = {'schemaVersion': 'latent.outbound-stream.operator.result.v1', 'command': 'inspect',
            'status': 'completed', 'result': {'executionPermission': False}}
        success = subprocess.CompletedProcess([], 0, encode(value), b'')
        self.assertEqual(programme.inspection_frontend(success), value['result'])
        refusal = 'stream-operator-inspection-publication-changed'
        failed = {'schemaVersion': value['schemaVersion'], 'command': 'inspect', 'status': 'failed',
                  'code': refusal, 'uncertain': False}
        result = subprocess.CompletedProcess([], 1, b'', encode(failed))
        self.assertEqual(programme.inspection_frontend(result, refusal=refusal)['code'], refusal)
        for changed in (dict(failed, uncertain=True), dict(failed, command='grant'),
                        dict(failed, code='operator-outcome-uncertain'), dict(failed, raw='forbidden')):
            with self.assertRaises(DevError):
                programme.inspection_frontend(subprocess.CompletedProcess([], 1, b'', encode(changed)),
                                               refusal=refusal)
        with self.assertRaises(DevError):
            programme.inspection_frontend(subprocess.CompletedProcess([], 0, encode(value), b'error'))
        self.assertEqual(len(programme.INSPECT_CASES), len(set(programme.INSPECT_CASES)))
        self.assertEqual(len(programme.INSPECT_CASES), 9)


if __name__ == '__main__':
    unittest.main()
