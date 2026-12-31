"""Source/data controls only; no local C link, native build or guest execution."""
import json
import copy
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from tools import c_thread_runtime_fixture as fixture
from tools import c_thread_runtime_node as node
from tools.c_capsule_project import validate
from tools.rust_capsule_project import snapshot


class CThreadRuntime(unittest.TestCase):
    def test_prepared_products_are_checked_before_any_compiler_or_node_work(self):
        from unittest.mock import patch
        from tools import host_codec_owned_reply_native_products as native
        from tools import qualify_c_thread_runtime as qualification
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'refused'
            with patch.object(qualification.sys, 'platform', 'linux'), \
                    patch.object(qualification.sys, 'version_info', (3, 13)), \
                    patch.object(qualification.os, 'geteuid', return_value=1000, create=True), \
                    patch.object(qualification, 'native_evidence', side_effect=RuntimeError('fixed-v7-refusal')) as admission, \
                    patch.object(qualification.compiler, 'build') as compiler, \
                    patch.object(qualification.node, 'run') as node, \
                    self.assertRaisesRegex(RuntimeError, '^fixed-v7-refusal$'):
                qualification.qualify(Path(directory) / 'prepared', output)
            admission.assert_called_once_with(native, Path(directory) / 'prepared')
            compiler.assert_not_called()
            node.assert_not_called()

    def test_pre_call_audit_idle_requires_real_zero_samples_and_bounds_nonquiescent_work(self):
        from unittest.mock import patch
        from tools.phase2_operator_process import WorkflowError
        names = ('audit_queued_operations', 'audit_queued_bytes', 'audit_reserved_records',
                 'audit_reserved_bytes', 'audit_pending_attempts', 'audit_query_owners',
                 'audit_query_bytes', 'audit_recovery_pending', 'audit_closed')
        zero = {'nodeUsage': {'counters': dict.fromkeys(names, 0)}}
        busy = {'nodeUsage': {'counters': {**zero['nodeUsage']['counters'], 'audit_query_owners': 1}}}
        output = Path('/unused-private-output')
        client = SimpleNamespace(deadline=10**12)
        with patch.object(node, 'usage', side_effect=[busy, zero]) as sample, \
                patch.object(node, 'write_json') as write, patch.object(node.time, 'sleep') as sleep:
            self.assertIs(node.wait_audit_idle(client, 'target', output, 'activation'), zero)
            self.assertEqual(sample.call_count, 2)
            self.assertEqual(write.call_count, 3)
            self.assertIs(write.call_args.args[1], zero)
            self.assertEqual(write.call_args.args[0].name, 'audit-before-activation.json')
            sleep.assert_called_once_with(0.01)
        with patch.object(node, 'usage', return_value=busy) as sample, \
                patch.object(node, 'write_json') as write, patch.object(node.time, 'sleep') as sleep:
            with self.assertRaisesRegex(ValueError, 'precall-audit-idle-premise'):
                node.wait_audit_idle(client, 'target', output, 'activation')
            self.assertEqual((sample.call_count, write.call_count, sleep.call_count), (16, 16, 15))
            self.assertTrue(all(call.args[0].name != 'audit-before-activation.json'
                                for call in write.call_args_list))
        # A slow writer can still retire before the last allowed sample.
        clock = [0.0]
        def advance(seconds):
            clock[0] += seconds

        def draining(*args, **kwargs):
            return busy if clock[0] < 4 else zero

        with patch.object(node, 'usage', side_effect=draining), patch.object(node, 'write_json'), \
                patch.object(node.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(node.time, 'sleep', side_effect=advance):
            self.assertIs(node.wait_audit_idle(client, 'target', output, 'activation'), zero)
            self.assertLess(clock[0], 8)
            clock[0] = 0.0
            with self.assertRaisesRegex(ValueError, 'precall-audit-idle-premise'):
                node.wait_audit_idle(SimpleNamespace(deadline=0.25), 'target', output, 'activation')
            self.assertEqual(clock[0], 0.25)

        for field in ('audit_closed', 'audit_recovery_pending'):
            bad = {'nodeUsage': {'counters': {**zero['nodeUsage']['counters'], field: 1}}}
            with self.subTest(field=field), patch.object(node, 'usage', return_value=bad) as sample, \
                    patch.object(node, 'write_json'), patch.object(node.time, 'sleep') as sleep:
                with self.assertRaisesRegex(WorkflowError, 'precall-audit-live'):
                    node.wait_audit_idle(client, 'target', output, 'activation')
                sample.assert_called_once()
                sleep.assert_not_called()

    def test_deadline_matches_child_occurrence_to_a_live_sample_even_if_the_journal_finishes_later(self):
        from unittest.mock import Mock, patch

        inventory = {'topology': {'available': True, 'complete': True, 'entries': [
            {'name': name, 'activeCount': '1'} for name in node.LIVE]}}
        client = SimpleNamespace(deadline=10**12, call=lambda *args: {'data': {'inventory': inventory}})
        for occurred, expect_pass in ((150, True), (99, False), (200, False), (230, False)):
            with self.subTest(occurred=occurred), tempfile.TemporaryDirectory() as work:
                output = Path(work)
                process = SimpleNamespace(authoring_activation='original', authoring_started_unix_millis=100,
                    owner=SimpleNamespace(exited=Mock(side_effect=[False, False, True])))
                pages = [{'data': {'records': [{'sequence': '7', 'acceptedAtUnixMillis': '400',
                    'data': {'observation': {'occurredAtUnixMillis': str(occurred)}}}]}}]
                witness = {'childObserveCompletedSequence': 7}
                with patch.object(node.time, 'time_ns', side_effect=[200_000_000, 250_000_000]), \
                        patch.object(node, 'sample', return_value={'inventory': inventory}), \
                        patch.object(node, 'usage', return_value={}), \
                        patch.object(node, 'child_audit_pages', return_value=pages), \
                        patch.object(node, 'child_entry', return_value=witness):
                    if expect_pass:
                        self.assertEqual(node.deadline_child(client, process, None, {}, output, {}), witness)
                        proof = json.loads((output / 'child-original.json').read_bytes())
                        self.assertEqual((proof['sampleStartedUnixMillis'], proof['sampleEndedUnixMillis'],
                                          proof['auditAcceptedUnixMillis']), (200, 250, 400))
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'must-precede-live-physical-sample'):
                            node.deadline_child(client, process, None, {}, output, {})
                        self.assertFalse((output / 'child-original.json').exists())

    def test_failed_child_audit_retains_raw_page_and_live_inventory_before_original_refusal(self):
        from unittest.mock import patch
        page = {'category': 'success', 'outcomeKnown': True, 'requestDispatched': True,
            'data': {'page': {'nextPageToken': None}, 'records': [], 'coverage': {
                'epoch': 'a' * 32, 'retainedFloor': '1', 'highWatermark': '0', 'scanned': '0',
                'droppedObservations': '1', 'unknownOutcomes': '1',
                'previousSessionLossUnknown': False, 'stop': 'AUDIT_PAGE_STOP_END'}}}
        inventory = {'topology': {'available': True, 'complete': True,
            'entries': [{'name': name, 'activeCount': '1'} for name in node.LIVE]}}
        client = SimpleNamespace(deadline=10**12, call=lambda *args: page if args[0] == 'audit'
            else {'data': {'inventory': inventory}})
        process = SimpleNamespace(authoring_activation='c-retention', authoring_started_unix_millis=1,
            owner=SimpleNamespace(exited=lambda: False))
        with tempfile.TemporaryDirectory() as directory, patch.object(node, 'selected_revision', return_value={}):
            output = Path(directory)
            with self.assertRaisesRegex(RuntimeError, '^c-thread-positive-audit-known-coverage$'):
                node.wait_child(client, process, None, {}, output)
            self.assertEqual(json.loads((output / 'child-audit-c-retention-0-1.json').read_bytes()), page)
            self.assertEqual(json.loads((output / 'child-inventory-c-retention-0.json').read_bytes()), inventory)

    def test_c_diagnostic_audit_envelope_matches_original_eighteen_observation_burst_only(self):
        settings = {'workers': {'runtime': 1, 'control': 1}, 'cells': [
            {'capacity': 1, 'queueCapacity': 2, 'maximumMemoryBytes': 67108864}],
            'audit': {'mode': 'durable', 'records': 1024, 'diskBytes': 16777216,
                'queuedOperations': 8, 'queryOwners': 2},
            'execution': {'maximumCpuFuel': 10000000000, 'maximumWallTimeMillis': 5000},
            'providers': {'bindings': [{'name': 'original-http-binding'}]}}
        before = copy.deepcopy(settings)
        capsule = {'imports': [{'contract': name, 'optional': False} for name in node.IMPORTS],
            'execution': {'limits': {'memoryBytes': 33554432, 'wallTimeLimitMillis': 5000}}}
        node.configure(settings, capsule)
        expected = dict(before['audit'], queuedOperations=77)
        self.assertEqual(settings['audit'], expected)
        self.assertEqual(77 * 4096, (9 * 2 + 1) * 16384 + 4096)
        self.assertEqual((77 * 4096 - 4096) // 16384 - 1, 18)
        self.assertLess(76 * 4096, 19 * 16384 + 4096)
        for name in ('workers', 'cells', 'execution'):
            self.assertEqual(settings[name], before[name])
        self.assertEqual(settings['providers']['activationRuntime']['limits'], fixture.LIMITS)
        for field in ('queuedOperations', 'records', 'diskBytes', 'queryOwners'):
            bad = copy.deepcopy(before)
            bad['audit'][field] += 1
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError,
                    '^c-thread-original-diagnostic-audit-envelope$'):
                node.configure(bad, capsule)

    @staticmethod
    def positive_child_model():
        revision = {'publicationId': 'publication:sha256:' + '1' * 64,
            'releaseDigest': 'sha256:' + '2' * 64, 'revisionId': 'revision-v1:sha256:' + '3' * 64,
            'routeGeneration': '7'}
        inventory = {'topology': {'available': True, 'complete': True,
            'entries': [{'name': name, 'activeCount': '1'} for name in node.LIVE]}}
        records = []
        for sequence, capability, operation in ((1, node.NATIVE, 'start'), (2, node.ACTIVATION, 'observe')):
            records.append({'epoch': 'a' * 32, 'sequence': str(sequence), 'data': {'observation': {
                'kind': 'PHASE2_AUDIT_EVENT_KIND_CAPABILITY_PROVIDER_OUTCOME', 'identities': {
                    'publicationId': revision['publicationId'], 'componentDigest': revision['releaseDigest'],
                    'revision': revision['revisionId'], 'routeGeneration': '7', 'capability': {
                        'activation': 'c-positive', 'rootActivation': 'c-positive',
                        'service': 'examples/' + node.SERVICE, 'capability': capability,
                        'providerProfile': node.PROVIDERS[capability][1], 'operation': operation,
                        'providerOutcome': 'AUDIT_PROVIDER_OUTCOME_HOST_COMPLETED'}}}}})
        pages = [{'category': 'success', 'outcomeKnown': True, 'requestDispatched': True, 'data': {
            'records': records, 'page': {'nextPageToken': None}, 'coverage': {
                'epoch': 'a' * 32, 'retainedFloor': '1', 'highWatermark': '2', 'scanned': '2',
                'droppedObservations': '328', 'unknownOutcomes': '0',
                'previousSessionLossUnknown': False, 'stop': 'AUDIT_PAGE_STOP_END'}}}]
        return inventory, pages, revision

    def test_retained_current_child_pair_is_positive_evidence_with_raw_loss_not_losslessness(self):
        inventory, pages, revision = self.positive_child_model()
        original = copy.deepcopy(pages)
        result = node.child_entry(inventory, pages, 'c-positive', expected_revision=revision, positive_only=True)
        self.assertEqual(result['nativeStartCompletedSequence'], 1)
        self.assertEqual(result['childObserveCompletedSequence'], 2)
        self.assertEqual(result['auditCoverage']['droppedObservationsByPage'], ['328'])
        self.assertTrue(result['auditCoverage']['optionalObservationLossReported'])
        self.assertFalse(result['auditCoverage']['losslessCaptureClaimed'])
        self.assertFalse(result['auditCoverage']['negativeEvidenceClaimed'])
        self.assertEqual(pages, original)
        with self.assertRaisesRegex(RuntimeError, '^c-thread-lossless-current-audit-required$'):
            node.child_entry(inventory, pages, 'c-positive', expected_revision=revision)
        for missing in (0, 1):
            partial = copy.deepcopy(pages)
            del partial[0]['data']['records'][missing]
            self.assertIsNone(node.child_entry(inventory, partial, 'c-positive',
                expected_revision=revision, positive_only=True))

    def test_positive_child_barrier_refuses_unknown_coverage_and_stale_or_fabricated_pairs(self):
        inventory, pages, revision = self.positive_child_model()
        for name in ('epoch', 'session', 'unknown', 'saturated', 'bool-counter', 'noncanonical-counter',
                     'incomplete', 'scan', 'duplicate', 'order', 'high', 'revision', 'provider', 'outcome'):
            bad = copy.deepcopy(pages)
            coverage, records = bad[0]['data']['coverage'], bad[0]['data']['records']
            if name == 'epoch': coverage['epoch'] = 'b' * 32
            elif name == 'session': coverage['previousSessionLossUnknown'] = True
            elif name == 'unknown': coverage['unknownOutcomes'] = '1'
            elif name == 'saturated': coverage['droppedObservations'] = str(2**64 - 1)
            elif name == 'bool-counter': coverage['droppedObservations'] = True
            elif name == 'noncanonical-counter': coverage['droppedObservations'] = '0328'
            elif name == 'incomplete': bad[0]['data']['page']['nextPageToken'] = 'not-complete'
            elif name == 'scan': coverage['scanned'] = '1'
            elif name == 'duplicate': records.append(copy.deepcopy(records[-1])); coverage['scanned'] = '3'
            elif name == 'order': records.reverse()
            elif name == 'high': records[-1]['sequence'] = '3'
            elif name == 'revision': records[-1]['data']['observation']['identities']['revision'] = 'foreign'
            elif name == 'provider': records[-1]['data']['observation']['identities']['capability']['providerProfile'] = 'foreign'
            else: records[-1]['data']['observation']['identities']['capability']['providerOutcome'] = 'AUDIT_PROVIDER_OUTCOME_REJECTED'
            with self.subTest(name=name):
                if name == 'outcome':
                    self.assertIsNone(node.child_entry(inventory, bad, 'c-positive',
                        expected_revision=revision, positive_only=True))
                else:
                    with self.assertRaises(RuntimeError):
                        node.child_entry(inventory, bad, 'c-positive', expected_revision=revision, positive_only=True)
        self.assertIsNone(node.child_entry(inventory, pages, 'stale', expected_revision=revision, positive_only=True))
        with self.assertRaisesRegex(RuntimeError, '^c-thread-closed-audit-evidence-mode$'):
            node.child_entry(inventory, pages, 'c-positive', expected_revision=revision, positive_only='true')

    def test_positive_child_cursor_requires_one_frozen_session_and_retains_each_actual_loss_count(self):
        inventory, pages, revision = self.positive_child_model()
        first, last = copy.deepcopy(pages[0]), copy.deepcopy(pages[0])
        first['data']['records'] = first['data']['records'][:1]
        last['data']['records'] = last['data']['records'][1:]
        first['data']['coverage'].update(scanned='1', droppedObservations='327', stop='AUDIT_PAGE_STOP_RECORD_LIMIT')
        last['data']['coverage']['scanned'] = '1'
        first['data']['page']['nextPageToken'] = 'fixed-cursor'
        pair = [first, last]
        witness = node.child_entry(inventory, pair, 'c-positive', expected_revision=revision, positive_only=True)
        self.assertEqual(witness['auditCoverage']['droppedObservationsByPage'], ['327', '328'])
        for name in ('epoch', 'high', 'decreasing-loss', 'early-end', 'cycle'):
            bad = copy.deepcopy(pair)
            if name == 'epoch': bad[-1]['data']['coverage']['epoch'] = 'b' * 32
            elif name == 'high': bad[-1]['data']['coverage']['highWatermark'] = '3'
            elif name == 'decreasing-loss': bad[-1]['data']['coverage']['droppedObservations'] = '326'
            elif name == 'early-end': bad[0]['data']['page']['nextPageToken'] = None
            else: bad.append(copy.deepcopy(last)); bad[1]['data']['page']['nextPageToken'] = 'fixed-cursor'
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                node.child_entry(inventory, bad, 'c-positive', expected_revision=revision, positive_only=True)

    def test_explicit_fixed_product_source_is_checked_without_falling_back_to_v1(self):
        from unittest.mock import Mock, patch
        from tools.phase2_operator_process import WorkflowError
        from tools import qualify_c_thread_runtime as qualification
        compiled = {'sha256': 'sha256:' + '1' * 64, 'files': 3, 'bytes': 32,
            'scope': 'explicit-apps-crates-rust-sdk-workloads-and-workspace-inputs',
            'hermetic': False, 'implicitCompilerInputs': 'not-attested'}
        identity = {'sha256': 'sha256:' + '2' * 64, 'bytes': 1}
        products = {'latent': identity, 'latentd': identity, 'examples/package': identity,
            'examples/capsule_contracts': identity, 'examples/capsule_authoring': identity}
        selected = SimpleNamespace(SOURCE='a' * 40,
            verify_prepared=Mock(return_value={'compiledSource': 'a' * 40, 'products': products}),
            native_products=Mock(return_value={'controlled': 'source-routing-model'}))
        snapshot = {'native': compiled, 'materials': {'controlled/' + str(i): identity for i in range(148)}}
        def expected_source(source):
            self.assertEqual(source, selected.SOURCE)
            return compiled
        with patch.object(qualification, 'git_source_identity', side_effect=expected_source), \
                patch.object(qualification, 'source_identity', return_value=compiled), \
                patch.object(qualification, 'read_json', return_value=snapshot), \
                patch.object(qualification, 'file_identity', return_value=identity):
            before, proof, tools = qualification.native_evidence(selected, Path('controlled'))
            self.assertEqual(proof['compiledSourceRevision'], selected.SOURCE)
            self.assertEqual(proof['compiledNativeSource'], proof['consumerNativeSource'])
            self.assertEqual(proof['auxiliaryMaterialsByteExact'], 148)
            self.assertEqual(before['compiledSource'], selected.SOURCE)
            self.assertEqual(tools, {'controlled': 'source-routing-model'})
            selected.native_products.reset_mock()
            selected.verify_prepared.return_value['compiledSource'] = 'b' * 40
            with self.assertRaisesRegex(WorkflowError, 'c-thread-all-five-products-from-exact-native-producer'):
                qualification.native_evidence(selected, Path('controlled'))
            selected.native_products.assert_not_called()
            selected.verify_prepared.return_value['compiledSource'] = selected.SOURCE
            with patch.object(qualification, 'source_identity', return_value={**compiled, 'bytes': 33}):
                with self.assertRaisesRegex(WorkflowError, 'c-thread-current-native-source-must-be-byte-exact'):
                    qualification.native_evidence(selected, Path('controlled'))
            selected.native_products.assert_not_called()

    def test_current_native_source_equality_is_required_before_any_product_use(self):
        from unittest.mock import Mock, patch
        from tools import qualify_c_thread_runtime as qualification
        from tools import host_codec_native_products as guard
        compiled = json.loads((qualification.ROOT /
            'tools/tests/fixtures/host-codec-inputs.json').read_bytes())['v1']
        products = Mock(SOURCE=guard.SOURCE)
        products.verify_prepared.return_value = {'compiledSource': guard.SOURCE, 'products': {
            name: {'sha256': 'sha256:' + '0'*64, 'bytes': 1} for name in
            ('latent', 'latentd', 'examples/package', 'examples/capsule_contracts', 'examples/capsule_authoring')}}
        products.native_products.return_value = {'latentd': Path('unexecuted')}
        proof = {'compiledSourceRevision': guard.SOURCE,
                 'compiledNativeSource': compiled, 'consumerNativeSource': compiled,
                 'compiledSourceByteExact': True, 'reviewedSourceChanges': []}
        with patch.object(qualification, 'git_source_identity', return_value=compiled), \
                patch.object(qualification, 'source_identity', return_value=compiled):
            self.assertEqual(qualification.assert_current(qualification.ROOT), proof)
        for field in ('sha256', 'files', 'bytes', 'scope', 'hermetic', 'implicitCompilerInputs'):
            with self.subTest(field=field), \
                    patch.object(qualification, 'git_source_identity', return_value=compiled), \
                    patch.object(qualification, 'source_identity', return_value={**compiled, field: 'foreign'}), \
                    self.assertRaisesRegex(RuntimeError, 'must-be-byte-exact'):
                qualification.assert_current(qualification.ROOT)
        auxiliary = {f'controlled-{i}': {'sha256': 'sha256:'+'0'*64, 'bytes': 1} for i in range(148)}
        snapshot = {'native': compiled, 'materials': auxiliary}
        with patch.object(qualification, 'assert_current', return_value=proof), \
                patch.object(qualification, 'read_json', return_value=snapshot), \
                patch.object(qualification, 'file_identity', return_value=next(iter(auxiliary.values()))):
            before, actual, native = qualification.native_evidence(products, Path('prepared'))
        self.assertEqual((before, actual, native),
                         (products.verify_prepared.return_value, proof, products.native_products.return_value))
        self.assertEqual(actual['auxiliaryMaterialsByteExact'], 148)
        self.assertEqual(actual['perProductCompilation'], {name: {'sourceRevision': guard.SOURCE,
            'nativeSource': compiled, 'identity': identity}
            for name, identity in products.verify_prepared.return_value['products'].items()})
        products.native_products.reset_mock()
        for drift in ('missing-product', 'foreign-source', 'old-auxiliary-count'):
            bad_before = copy.deepcopy(products.verify_prepared.return_value)
            bad_snapshot = copy.deepcopy(snapshot)
            if drift == 'missing-product': del bad_before['products']['latentd']
            elif drift == 'foreign-source': bad_before['compiledSource'] = 'f' * 40
            else: bad_snapshot['materials'].pop('controlled-147')
            with self.subTest(drift=drift), \
                    patch.object(products, 'verify_prepared', return_value=bad_before), \
                    patch.object(qualification, 'assert_current', return_value=proof), \
                    patch.object(qualification, 'read_json', return_value=bad_snapshot), \
                    patch.object(qualification, 'file_identity', return_value=next(iter(auxiliary.values()))), \
                    self.assertRaises(RuntimeError):
                qualification.native_evidence(products, Path('prepared'))
            products.native_products.assert_not_called()
        with patch.object(qualification, 'git_source_identity', return_value=copy.deepcopy(compiled)), \
                patch.object(qualification, 'source_identity', return_value=dict(compiled, sha256='sha256:' + '1' * 64)), \
                self.assertRaisesRegex(RuntimeError, 'must-be-byte-exact'):
            qualification.native_evidence(products, Path('prepared'))
        products.native_products.assert_not_called()
        products.SOURCE = 'f' * 40
        with patch.object(qualification, 'assert_current', return_value=proof), \
                self.assertRaisesRegex(RuntimeError, 'exact-native-producer'):
            qualification.native_evidence(products, Path('prepared'))
        products.native_products.assert_not_called()
        products.verify_prepared.side_effect = RuntimeError('original receipt drift')
        with patch.object(qualification, 'assert_current', side_effect=AssertionError('receipt must be first')), \
                self.assertRaisesRegex(RuntimeError, '^original receipt drift$'):
            qualification.native_evidence(products, Path('prepared'))
        products.native_products.assert_not_called()

    def test_fresh_ordinary_project_is_selected_locked_and_uses_standard_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            project = fixture.prepare(Path(directory) / 'ordinary')
            config, lock, _ = validate(snapshot(project))
            self.assertEqual(config['world'], fixture.WORLD)
            self.assertEqual(config['threadingProfile'], 'c-context144-sync-cooperative-v1')
            self.assertEqual(config['limits']['memoryBytes'], 32 * 1024 * 1024)
            self.assertEqual(config['limits']['outboundRequests'], 0)
            source = (project / 'src/main.c').read_text()
            self.assertEqual(sorted(path.name for path in (project / 'src').glob('*.c')), ['main.c'])
            self.assertIn('#include "synchronization.h"', source)
            self.assertEqual((project / 'src/synchronization.h').read_bytes(),
                (fixture.ROOT / (fixture.FIXTURE + 'synchronization.h')).read_bytes())
            for ordinary in ('pthread_create(', 'pthread_join(', 'pthread_self(', 'pthread_equal(',
                             'thrd_create(', 'thrd_join(', 'thrd_current(', 'thrd_equal(',
                             'pthread_key_create(', '_Thread_local', 'errno ='):
                self.assertIn(ordinary, source)
            for private in ('thread-abi.h', 'lsf_c_', 'import_module', 'thread-new', 'thread_switch'):
                self.assertNotIn(private, source)
            self.assertEqual(lock['language'], 'c')
            self.assertNotIn('grants', config)

    def test_real_child_owner_observation_is_exact_and_cannot_be_relabelled_pending(self):
        row = fixture.observation('joined:2:2:2:1:1:3:2:6:1048576', 2)
        self.assertEqual(row['nativeOwners'], 6)
        self.assertFalse(row['waitForPollPendingClaimed'])
        for value in ('joined:2:1:2:1:1:3:2:6:1048576', 'joined:2:2:2:0:1:3:2:6:1048576',
                      'joined:2:2:2:1:0:3:2:6:1048576', 'joined:2:2:2:1:1:3:2:5:1048576',
                      'joined:2:2:2:1:1:3:2:6:0', 'joined:2:2:2:1:1:3:2:6:33554433',
                      'joined:02:2:2:1:1:3:2:6:1048576', 'joined:2:2:2:1:1:3:2:6:1048576:1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fixture.observation(value, 2)
        with self.assertRaises(ValueError):
            fixture.observation('joined:2:2:2:1:1:3:2:6:1048576', True)

    def test_synchronization_observation_requires_both_real_waiters_without_relaxing_original_join(self):
        value = 'joined:2:2:2:2:2:3:2:6:1048576'
        row = fixture.observation(value, 2, synchronized=True)
        self.assertEqual((row['waits'], row['parkedTasks']), (2, 2))
        self.assertFalse(row['waitForPollPendingClaimed'])
        with self.assertRaises(ValueError):
            fixture.observation(value, 2)
        for bad in ('joined:2:2:2:1:1:3:2:6:1048576', 'joined:2:2:2:2:1:3:2:6:1048576',
                    'joined:2:2:2:2:2:3:2:5:1048576', 'joined:2:2:2:2:2:3:2:6:0'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                fixture.observation(bad, 2, synchronized=True)
        for invalid in ('yes', 1, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                fixture.observation(value, 2, synchronized=invalid)
        with self.assertRaises(ValueError):
            fixture.observation('joined:1:1:1:2:2:2:1:4:1048576', 1, synchronized=True)

    def test_child_entry_requires_exact_current_native_and_child_events_and_five_owners(self):
        revision = {'publicationId': 'publication:sha256:' + '1' * 64,
                    'releaseDigest': 'sha256:' + '2' * 64,
                    'revisionId': 'revision-v1:sha256:' + '3' * 64, 'routeGeneration': '7'}
        inventory = {'topology': {'available': True, 'complete': True, 'entries': [
            {'name': name, 'activeCount': '1'} for name in node.LIVE]}}
        def event(sequence, capability, operation):
            return {'epoch': 'a' * 32, 'sequence': str(sequence), 'data': {'observation': {
                'kind': 'PHASE2_AUDIT_EVENT_KIND_CAPABILITY_PROVIDER_OUTCOME',
                'identities': {'publicationId': revision['publicationId'], 'componentDigest': revision['releaseDigest'],
                    'revision': revision['revisionId'], 'routeGeneration': '7', 'capability': {
                        'activation': 'c-cancel', 'rootActivation': 'c-cancel',
                        'service': 'examples/' + node.SERVICE, 'capability': capability,
                        'providerProfile': node.PROVIDERS[capability][1], 'operation': operation,
                        'providerOutcome': 'AUDIT_PROVIDER_OUTCOME_HOST_COMPLETED'}}}}}
        pages = [{'category': 'success', 'outcomeKnown': True, 'data': {
            'records': [event(1, node.NATIVE, 'start'), event(2, node.ACTIVATION, 'observe')],
            'page': {'nextPageToken': None}, 'coverage': {'droppedObservations': '0'}}}]
        result = node.child_entry(inventory, pages, 'c-cancel', expected_revision=revision)
        self.assertTrue(result['sourceBoundChildEntry'])
        self.assertFalse(result['typedObserveSuccessClaimed'])
        self.assertFalse(result['waitForPollPendingClaimed'])
        self.assertIsNone(node.child_entry(inventory, pages, 'stale-activation', expected_revision=revision))
        for mutate in ('owner', 'incomplete', 'loss', 'foreign-revision', 'provider', 'duplicate', 'reordered'):
            bad_inventory, bad_pages = copy.deepcopy(inventory), copy.deepcopy(pages)
            if mutate == 'owner':
                bad_inventory['topology']['entries'][0]['activeCount'] = '0'
            elif mutate == 'incomplete':
                bad_inventory['topology']['complete'] = False
            elif mutate == 'loss':
                bad_pages[0]['data']['coverage']['droppedObservations'] = '1'
            elif mutate == 'foreign-revision':
                bad_pages[0]['data']['records'][1]['data']['observation']['identities']['revision'] = 'foreign'
            elif mutate == 'provider':
                bad_pages[0]['data']['records'][1]['data']['observation']['identities']['capability']['providerProfile'] = 'wrong'
            elif mutate == 'duplicate':
                bad_pages[0]['data']['records'].append(copy.deepcopy(bad_pages[0]['data']['records'][1]))
            else:
                bad_pages[0]['data']['records'][0]['sequence'] = '3'
            with self.subTest(mutate=mutate):
                if mutate in ('owner', 'reordered'):
                    self.assertIsNone(node.child_entry(bad_inventory, bad_pages, 'c-cancel', expected_revision=revision))
                else:
                    with self.assertRaises(RuntimeError):
                        node.child_entry(bad_inventory, bad_pages, 'c-cancel', expected_revision=revision)

    def test_cleanup_preserves_original_failure_but_refuses_failed_success_cleanup(self):
        def refused():
            raise ValueError('cleanup')
        record = {}
        with self.assertRaisesRegex(RuntimeError, '^original$'):
            with node.owned_cleanup(record) as cleanup:
                cleanup.callback(refused)
                raise RuntimeError('original')
        self.assertTrue(record['originalFailurePreserved'])
        with self.assertRaisesRegex(ValueError, '^cleanup$'):
            with node.owned_cleanup({}) as cleanup:
                cleanup.callback(refused)

    def test_failed_invocation_completion_cannot_be_hidden_by_failed_close(self):
        class Process:
            def complete(self, _deadline):
                raise RuntimeError('actual-invocation-failure')

            def close(self):
                raise ValueError('secondary-close-failure')

        with self.assertRaisesRegex(RuntimeError, '^actual-invocation-failure$'):
            node.finish_call(SimpleNamespace(deadline=10**12), Process())

    def test_actual_empty_list_usage_schema_is_required(self):
        value = {'nextPageToken': None, 'nodeUsage': {'scope': 'node', 'unavailable': [],
                 'counters': {name: '0' for name in node.ACTIVE_COUNTERS}}}
        client = SimpleNamespace(call=lambda *args: {'data': value})
        self.assertEqual(node.usage(client, {'name': node.SERVICE}, idle=True), value)
        for unavailable in (False, True, ['provider']):
            value['nodeUsage']['unavailable'] = unavailable
            with self.subTest(unavailable=unavailable), self.assertRaises(RuntimeError):
                node.usage(client, {'name': node.SERVICE}, idle=True)


class CHttpClientControls(unittest.TestCase):
    def test_libfetch_results_require_exact_case_error_checksum_and_no_bool_exit(self):
        from tools.standard_http.vectors import DOMAIN, PARTIAL, json_bytes
        def encoded(data):
            value = 0
            for byte in data:
                value = (33 * value + byte) & 0xffffffff
            return str(len(data)) + ':' + str(value)
        values = {'normal': (0, [{'ok': encoded(json_bytes(DOMAIN))}]),
            'not-found': (3, [{'err': 'unavailable'}]), 'denied': (3, [{'err': 'permission-denied'}]),
            'early-close': (0, [{'ok': 'closed'}]),
            'sibling': (0, [{'ok': encoded(PARTIAL) + ':' + encoded(json_bytes(DOMAIN)) + ':1:1:1'}])}
        self.assertEqual(tuple(values), fixture.HTTP_CASES)
        for case, (code, decoded) in values.items():
            fixture.http_result({'exitCode': code, 'decoded': decoded}, case)
            for wrong in ({'exitCode': 4, 'decoded': decoded}, {'exitCode': code, 'decoded': []},
                          {'exitCode': code, 'decoded': [{'ok': 'closed'}] if case != 'early-close' else [{'ok': '0'}]}):
                with self.assertRaisesRegex(ValueError, '^c-libfetch-exact-ordinary-result$'):
                    fixture.http_result(wrong, case)
        with self.assertRaisesRegex(ValueError, '^c-libfetch-exact-ordinary-result$'):
            fixture.http_result({'exitCode': False, 'decoded': values['normal'][1]}, 'normal')
        with self.assertRaisesRegex(ValueError, '^c-libfetch-exact-ordinary-result$'):
            fixture.http_result({'exitCode': 0, 'decoded': values['normal'][1]}, 'unknown')


    def test_libucl_normal_profile_binds_six_original_grants_and_refuses_surface_drift(self):
        from unittest.mock import patch
        from tools.c_guest.standard_facilities import IMPORTS as standard
        from tools.guest_runtime_profiles import profiles
        settings = {'workers': {'runtime': 1, 'control': 1},
            'cells': [{'capacity': 1, 'queueCapacity': 2, 'maximumMemoryBytes': 67108864}],
            'audit': {'mode': 'durable', 'records': 1024, 'diskBytes': 16777216,
                      'queuedOperations': 8, 'queryOwners': 2},
            'execution': {'maximumCpuFuel': 10000000000, 'maximumWallTimeMillis': 5000},
            'providers': {'http': {}, 'bindings': [{'name': 'http-binding'}]}}
        capsule = {'imports': [{'contract': name, 'optional': False}
                              for name in (*node.IMPORTS, node.HTTP)],
                   'execution': {'limits': {'memoryBytes': 33554432, 'wallTimeLimitMillis': 5000}}}
        expanded = copy.deepcopy(capsule)
        expanded['imports'] += [{'contract': name, 'optional': False} for name in standard]
        peer = SimpleNamespace(provider_destinations=lambda: [])
        original = node.configure_http(copy.deepcopy(settings), capsule, peer, Path('/owned/peer'))
        actual = node.configure_libucl(copy.deepcopy(settings), expanded, peer, Path('/owned/peer'))
        selected = profiles('c')
        projected = copy.deepcopy(actual)
        for name in selected:
            del projected['providers'][name]
        projected['providers']['bindings'] = projected['providers']['bindings'][:3]
        self.assertEqual(projected, original)
        self.assertEqual(len(actual['providers']['bindings']), 6)
        for change in ('missing', 'extra', 'duplicate', 'optional', 'bool-int'):
            bad = copy.deepcopy(expanded)
            if change == 'missing':
                bad['imports'].pop()
            elif change == 'extra':
                bad['imports'].append({'contract': 'unknown:port/api@1.0.0', 'optional': False})
            elif change == 'duplicate':
                bad['imports'][-1] = copy.deepcopy(bad['imports'][-2])
            else:
                bad['imports'][-1]['optional'] = True if change == 'optional' else 0
            with self.subTest(change=change), self.assertRaisesRegex(RuntimeError, '^c-libucl-exact-six-imports$'):
                node.configure_libucl(copy.deepcopy(settings), bad, peer, Path('/owned/peer'))
        startup = [{'id': name, 'capability': values[0], 'profile': values[1],
                    'tenant': 'examples', 'service': 'runtime-host', 'configurationEpoch': '1',
                    'configurationDigest': 'sha256:' + '1' * 64}
                   for name, values in selected.items()]
        target = {'service': 'examples/' + node.SERVICE, 'publication': 'selected-publication'}
        baseline = [{'capability': cap, 'policy': 'base'} for cap in (*node.IMPORTS, node.HTTP)]
        policies = []
        with patch.object(node, 'install_http', return_value=copy.deepcopy(baseline)), \
                patch('tools.static_api.node.policy',
                      side_effect=lambda _client, kind, identity, value: policies.append((kind, identity, value))):
            grants = node.install_libucl(None, SimpleNamespace(startup_record={'providers': startup}), target, {})
        self.assertEqual(grants[:3], baseline)
        self.assertEqual(len(grants), 6)
        self.assertEqual(len(policies), 6)
        for index, (name, (capability, profile, operation, kind)) in enumerate(selected.items()):
            binding, rule = policies[2 * index], policies[2 * index + 1]
            self.assertEqual(binding[0], 'provider-binding')
            self.assertEqual(binding[2]['capability'], capability)
            self.assertEqual(binding[2]['providerProfile'], profile)
            self.assertEqual(binding[2]['restriction'], {'operations': [operation]})
            self.assertEqual(rule[2]['rules'][0], {
                'id': 'runtime', 'effect': 'allow',
                'principals': [{'kind': 'administrator', 'subject': 'workflow-operator'}],
                'services': [target['service']], 'publications': [target['publication']],
                'capability': capability, 'operations': [operation], 'resources': {'kind': kind},
                'ceiling': {'operations': 4096, 'inputBytes': 128 if kind == 'random' else 0,
                            'outputBytes': 65536, 'wallTimeMillis': 5000}})
        wrong = copy.deepcopy(startup); wrong[0]['profile'] = 'foreign-profile'
        with patch.object(node, 'install_http', return_value=copy.deepcopy(baseline)), \
                patch('tools.static_api.node.policy') as policy, \
                self.assertRaisesRegex(RuntimeError, '^c-libucl-original-standard-provider$'):
            node.install_libucl(None, SimpleNamespace(startup_record={'providers': wrong}), target, {})
        policy.assert_not_called()
        fixture.libucl_result({'exitCode': 0, 'decoded': [{'ok': 'ucl:7:caf\u00e9:first:\u03bb:0'}]}, 'normal')
        for row in ({'exitCode': False, 'decoded': [{'ok': 'ucl:7:caf\u00e9:first:\u03bb:0'}]},
                    {'exitCode': 0, 'decoded': [{'ok': 'not-the-domain'}]}):
            with self.assertRaisesRegex(ValueError, '^c-libucl-exact-ordinary-result$'):
                fixture.libucl_result(row, 'normal')

        from tools.standard_http.vectors import DOMAIN, json_bytes
        body = json_bytes(DOMAIN)
        checksum = 2166136261
        for byte in body:
            checksum = ((checksum ^ byte) * 16777619) & 0xffffffff
        self.assertEqual(fixture.CARD_RESOURCE, b'id=7\nname=caf\xc3\xa9\n')
        self.assertIn(b'uint32_t checksum = UINT32_C(2166136261);', fixture.CARD_LIBRARY)
        self.assertIn(b'checksum = (checksum ^ body[i]) * UINT32_C(16777619);', fixture.CARD_LIBRARY)
        expected_card = 'card:7:5:' + str(len(body)) + ':' + str(checksum)
        self.assertEqual(expected_card, 'card:7:5:57:1776131770')
        fixture.unseen_result({'exitCode': 0, 'decoded': [{'ok': expected_card}]}, 'normal')
        fixture.unseen_result({'exitCode': 3, 'decoded': [{'err': 'card-status:5'}]}, 'denied')
        with self.assertRaisesRegex(ValueError, '^c-card-exact-ordinary-result$'):
            fixture.unseen_result({'exitCode': 0, 'decoded': [{'ok': expected_card}]}, 'denied')
        for row in ({'exitCode': False, 'decoded': [{'ok': expected_card}]},
                    {'exitCode': 0, 'decoded': [{'ok': 'card:7:5:57:2650795109'}]},
                    {'exitCode': 0, 'decoded': [{'ok': 'wrong-domain'}]}):
            with self.assertRaisesRegex(ValueError, '^c-card-exact-ordinary-result$'):
                fixture.unseen_result(row, 'normal')
        captures = []
        with tempfile.TemporaryDirectory() as directory:
            for variant in (0, 1):
                project = fixture.prepare_unseen_library(Path(directory) / ('variant-' + str(variant)), variant)
                value = json.loads((project / 'capsule-project.json').read_bytes())
                self.assertEqual(value['languageStandard'], 'c23')
                self.assertEqual(value['runtimeProfile'], 'c-libfetch-clock-entropy-v1')
                lock = json.loads((project / 'latent.dependencies.lock.json').read_bytes())
                self.assertEqual([row['role'] for row in lock['artifacts']], ['application', 'resource'])
                self.assertEqual(lock['executableInputs'], [])
                self.assertEqual(lock['transformations'], [])
                self.assertFalse((Path(directory) / ('outside-card-' + str(variant))).exists())
                captures.append(lock)
        self.assertEqual([row['treeDigest'] for row in captures[0]['artifacts']],
                         [row['treeDigest'] for row in captures[1]['artifacts']])
        self.assertNotEqual([row['id'] for row in captures[0]['artifacts']],
                            [row['id'] for row in captures[1]['artifacts']])
        self.assertNotEqual(captures[0]['manifestDigest'], captures[1]['manifestDigest'])
        from tools import c_catalogue_free_build as isolated
        import os, subprocess, sys
        with tempfile.TemporaryDirectory() as directory:
            source, staged = isolated.stage(node.ROOT, Path(directory) / 'installed')
            self.assertEqual(isolated.verify(source, staged['inventoryDigest']), staged)
            self.assertFalse((source / 'docs').exists())
            self.assertFalse((source / 'tools/compatibility_catalogue.py').exists())
            self.assertEqual((source / isolated.V5).read_bytes(), (node.ROOT / isolated.V5).read_bytes())
            result = subprocess.run([sys.executable, '-I', '-B', str(source / isolated.SELF), '--help'],
                cwd=directory, env={**os.environ, 'PYTHONPATH': str(Path(directory) / 'absent')},
                capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b'--expect-source-digest', result.stdout)
            self.assertFalse(list(source.rglob('*.pyc')))
            self.assertEqual(isolated.verify(source, staged['inventoryDigest']), staged)
            for name, code in (('docs', 'c-outside-source-docs-present'),
                               ('tools/compatibility_catalogue.py', 'c-outside-source-catalogue-reader-present')):
                path = source / name
                if name == 'docs': path.mkdir()
                else: path.write_bytes(b'# unselected reference reader\n')
                try:
                    with self.assertRaisesRegex(ValueError, '^' + code + '$'):
                        isolated.verify(source, staged['inventoryDigest'])
                finally:
                    if name == 'docs': path.rmdir()
                    else: path.unlink()
            path = source / isolated.V5
            original = path.read_bytes(); path.unlink()
            try:
                with self.assertRaisesRegex(ValueError, '^c-outside-source-normal-recipe-incomplete$'):
                    isolated.verify(source, staged['inventoryDigest'])
            finally:
                path.write_bytes(original)
            path = source / 'tools/c_capsule_build.py'
            original = path.read_bytes(); path.write_bytes(original + b'\n# changed\n')
            try:
                with self.assertRaisesRegex(ValueError, '^c-outside-source-mutated$'):
                    isolated.verify(source, staged['inventoryDigest'])
            finally:
                path.write_bytes(original)


        from tools.c_guest.standard_facilities import FETCH_PROFILE, FETCH_STANDARD_PROFILE
        import time
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'never-created'
            deadline = time.monotonic() + 30
            with self.assertRaisesRegex(RuntimeError, '^c-http-exact-client$'):
                node.run_http(Path('absent'), {}, output, deadline=deadline,
                              runtime_profile=FETCH_PROFILE, client_kind='libucl')
            with self.assertRaisesRegex(RuntimeError, '^c-http-exact-client$'):
                node.run_http(Path('absent'), {}, output, deadline=deadline,
                              runtime_profile=FETCH_PROFILE, client_kind='outside-card')
            self.assertFalse(output.exists())
            for bad in ({'calls': 384, 'controlAttempts': 0, 'retainedBytes': 0},
                        {'calls': False, 'controlAttempts': 0, 'retainedBytes': 0},
                        {'calls': 0, 'controlAttempts': 384, 'retainedBytes': 0},
                        {'calls': 0, 'controlAttempts': 0, 'retainedBytes': 4 * 1024**2},
                        {'calls': 0, 'controlAttempts': 0, 'retainedBytes': 0, 'extra': 1}):
                with self.subTest(bad=bad), self.assertRaisesRegex(RuntimeError,
                        '^c-http-original-shared-client-budget$'):
                    node.run_http(Path('absent'), {}, output, deadline=deadline,
                        runtime_profile=FETCH_STANDARD_PROFILE, client_state=bad,
                        client_deadline=deadline)
                self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
