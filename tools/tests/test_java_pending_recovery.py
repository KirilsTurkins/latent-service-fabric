"""Closed observer/sequence controls; synthetic values do not qualify a native run."""
from __future__ import annotations

import copy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.java_transaction_qualification import configuration as cfg, lifecycle, pending_controls as controls
from tools.java_transaction_qualification.pending_campaign import CLOSE_OPERATION, PendingCampaign
from tools.phase2_operator_process import write_json


def view():
    return list(b'NV\x02' + bytes([19]) * 32
                + b''.join(value.to_bytes(8, 'little') for value in (1, 2, 3, 4)))


def snapshot():
    return ({field: '0' for field in controls.COUNTERS}
        | {field: False for field in controls.FLAGS}
        | dict(generation={'ownerEpoch': '1', 'revision': '2'}, failure='DISPATCHER_FAILURE_NONE',
               paused=True, clockContinuityProven=True, oldestUnresolvedAgeMillis=None, liveWorkers='2', countsObservedAtUnixMillis='3'))


def plan_result():
    return {'action': 'inspect-close-effects', 'acknowledgement': 'sha256:' + 'a' * 64,
        'plan': {'schemaVersion': 'lsf.effect-recovery-close.v1', 'operatorId': cfg.OPERATOR,
            'operationId': CLOSE_OPERATION,
            'scope': {'tenant': cfg.TENANT, 'namespace': cfg.NAMESPACE, 'incarnation': 1},
            'expectedView': view(), 'expectedGuard': [1, 2, 3], 'lossWindowDigest': [34] * 32,
            'reason': 'remote-acceptance-observed-explicit-no-redrive', 'effects': [{
                'effectId': 'e' * 64, 'originalDigest': [1] * 32, 'payloadDigest': [2] * 32,
                'historyDigest': [3] * 32, 'originalDisposition': 'Pending', 'originalClockMillis': 10}]}}


def receipt(plan, *, replay=False):
    return {'action': 'close-effects', 'replay': replay, 'receipt': {
        'schemaVersion': 'lsf.effect-recovery-close.v1', 'outcome': 'closed-without-redrive',
        'plan': copy.deepcopy(plan), 'acknowledgement': [170] * 32, 'observedAtMillis': 11}}


class PendingMigrationChecks(unittest.TestCase):
    def test_select_only_the_matching_predecessor_and_never_mutate_the_selector(self):
        import copy
        old = {'function': 'update', 'tenant': 'tenant', 'contract': 'aggregate', 'deployment': 'draft',
               'binding': 'draft', 'incarnation': 1, 'componentDigest': 'old', 'publication': 'v1',
               'companionDigest': 'first', 'deferredHttp': {'providerIncarnation': 'original',
               'requirementsDigest': 'v1-send', 'dispatchAuthority': {
                   'formatVersion': 1, 'mode': 'signed-service-integration'}}}
        writer = dict(old, componentDigest='new', publication='v2', companionDigest='second',
                      deferredHttp=dict(old['deferredHttp'], requirementsDigest='v2-send'))
        original = copy.deepcopy(old)
        wrong = copy.deepcopy(writer)
        wrong['deferredHttp']['providerIncarnation'] = 'moved'
        for invalid in [wrong, dict(writer, incarnation=2), dict(writer, publication='v1')]:
            with self.assertRaises(ValueError):
                cfg.select_retained_dispatch([invalid], [old])
        cfg.select_retained_dispatch([writer], [old])
        self.assertEqual(writer['deferredHttp']['retainedDispatch'], {'publication': 'v1', 'componentDigest': 'old',
                         'companionDigest': 'first', 'requirementsDigest': 'v1-send'})
        self.assertEqual(original, old)
        with self.assertRaises(ValueError):
            cfg.select_retained_dispatch([writer], [old])

    def test_paused_migration_requires_every_effect_field_before_activation(self):
        from tools.java_transaction_qualification.pending_migration import pending_identity
        original = {'disposition': 'committed', 'command-id': 'command', 'attempt-id': 'attempt',
                    'effect-ids': ['old']}
        value = {'effectId': 'old', 'commandId': 'command', 'commandAttemptId': 'attempt',
                 'dispatchAttempt': 0, 'disposition': 'EFFECT_DISPOSITION_PENDING', 'providerReceipt': None}
        pending_identity(value, original)
        for key, wrong in [('effectId', 'new'), ('commandId', 'other'), ('commandAttemptId', 'changed'),
                           ('dispatchAttempt', 1), ('providerReceipt', {}), ('disposition', 'uncertain')]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                pending_identity(dict(value, **{key: wrong}), original)

    def test_migration_and_restored_activation_use_separate_programs(self):
        with tempfile.TemporaryDirectory() as root:
            node = lifecycle.Node(SimpleNamespace(phase4=True), Path(root) / 'node', Path(root),
                                  current_publication_program=True, current_program='pending-migration')
            self.assertEqual(node.program, (*lifecycle.PENDING_NODE_PROGRAM[:4], 'compatible-metadata',
                                           'compatible-runtime', 'writer-metadata', 'writer-runtime'))
            with self.assertRaises(ValueError):
                node.start(Path(root) / 'unselected', restore_authority=True)
            self.assertEqual(node.restore_authority_sessions, 0)

    def test_both_negative_controls_must_refuse_and_retire_the_native_owner(self):
        from tools.java_transaction_qualification.pending_migration import review_pause
        digest = 'sha256:' + '3' * 64
        pause = {'receiptId': digest, 'action': 'DISPATCHER_ACTION_PAUSE',
                 'clockContinuityProven': True, 'restoreReviewRequired': False}

        def reply(reason, clean=True):
            return {'operationSucceeded': False, 'result': None,
                    'failure': {'message': f'protected-migration:Review({reason})'},
                    'retirement': {'clean': clean, 'physicallyRetired': True, 'acceptedJobs': 0}}

        owner = Mock()
        owner.native.run.side_effect = [reply('Unavailable'), reply('Conflict')]
        self.assertEqual(review_pause(owner, {'operationId': 'original'}, pause), digest)
        first, second = [entry.args[2] for entry in owner.native.run.call_args_list]
        self.assertEqual(first, {'action': 'stage-migration', 'operationId': 'original'})
        self.assertNotEqual(second.pop('pendingPause'), digest)
        self.assertEqual(first, second)
        for bad in [reply('Unavailable'), reply('Conflict', False)]:
            owner.native.run.side_effect = [reply('Unavailable'), bad]
            with self.assertRaises(ValueError):
                review_pause(owner, {}, pause)


class PendingRecoveryControls(unittest.TestCase):
    def test_program_selectors_reject_unknown_untyped_and_legacy_pending_before_process(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            with patch.object(lifecycle, 'Process') as process:
                for selected in ('other', [], True, 0, None):
                    with self.subTest(selected=selected), self.assertRaises(ValueError):
                        lifecycle.Node(SimpleNamespace(phase4=True), root / 'unused', root,
                                       current_publication_program=True, current_program=selected)
                with self.assertRaises(ValueError):
                    lifecycle.Node(SimpleNamespace(phase4=True), root / 'unused', root,
                                   current_program='pending-close')
                process.assert_not_called()

    def test_pending_session_order_cannot_expand_terminal_or_legacy_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            node = lifecycle.Node(SimpleNamespace(phase4=True, environment={}, cancellation=None), root / 'unused', root,
                current_publication_program=True, current_program='pending-close')
            rows = [{'publication': 'publication:sha256:' + 'a' * 64, 'function': function}
                    for function in ('update', 'query', 'scan')]
            path = root / 'configuration.json'
            with patch.object(lifecycle, 'Process', side_effect=RuntimeError('native-not-created')) as process:
                for position, session in enumerate(lifecycle.PENDING_NODE_PROGRAM):
                    node.ordinal = position
                    path = root / f'configuration-{position}.json'
                    write_json(path, {'state': {'formatVersion': 2, 'operations': [] if position < 2 else rows}})
                    with self.subTest(position=position), self.assertRaisesRegex(RuntimeError, 'native-not-created'):
                        node.start(path, current_session=session)
                self.assertEqual(process.call_count, 6)
                node.ordinal = 6
                with self.assertRaises(ValueError):
                    node.start(path, current_session='pending-restored-runtime')
                node.ordinal = 4
                with self.assertRaises(ValueError):
                    node.start(path, current_session='diagnostic-metadata')
            ordinary = lifecycle.Node(SimpleNamespace(phase4=True), root / 'unused', root,
                                       current_publication_program=True)
            self.assertEqual(ordinary.program, lifecycle.CURRENT_NODE_PROGRAM)
            self.assertEqual(len(ordinary.program), 14)
            legacy = lifecycle.Node(SimpleNamespace(), root / 'unused', root)
            legacy.ordinal = 6
            with patch.object(lifecycle, 'Process') as process, self.assertRaises(ValueError):
                legacy.start(path)
            process.assert_not_called()

    def test_restore_authority_is_one_empty_operation_session_at_exact_pending_position(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            node = lifecycle.Node(SimpleNamespace(phase4=True, environment={}, cancellation=None), root / 'unused', root,
                current_publication_program=True, current_program='pending-close')
            path = root / 'configuration.json'
            write_json(path, {'state': {'formatVersion': 2, 'operations': [], 'createIfMissing': False}})
            with patch.object(lifecycle, 'Process', side_effect=RuntimeError('native-not-created')) as process:
                node.ordinal = 4
                with self.assertRaises(ValueError):
                    node.start(path, restore_authority=True)
                process.assert_not_called()
                node.ordinal = 5
                with self.assertRaisesRegex(RuntimeError, 'native-not-created'):
                    node.start(path, restore_authority=True)
                self.assertEqual(node.restore_authority_sessions, 1)
                with self.assertRaises(ValueError):
                    node.start(path, restore_authority=True)
                self.assertEqual(process.call_count, 1)

    def test_logical_pause_with_any_live_physical_owner_cannot_satisfy_drain(self):
        client = SimpleNamespace(deadline=10**12)
        for field in controls.PHYSICAL:
            value = snapshot()
            value[field] = '1'
            with self.subTest(field=field), patch.object(controls, 'inspect_dispatcher', return_value=value), \
                 patch.object(controls.time, 'sleep'), self.assertRaisesRegex(ValueError, 'not-drained'):
                controls.drained_dispatcher(client)
        with patch.object(controls, 'inspect_dispatcher', return_value=snapshot()):
            self.assertEqual(controls.drained_dispatcher(client)['liveWorkers'], '2')
        value = snapshot()
        value['restoreReviewRequired'] = True
        with patch.object(controls, 'inspect_dispatcher', return_value=value), self.assertRaises(ValueError):
            controls.drained_dispatcher(client)

    def test_close_plan_preserves_exact_pending_effect_window_view_and_operator(self):
        value = plan_result()
        expected, ack = controls.close_plan(value, CLOSE_OPERATION, 'e' * 64, view(), 'sha256:' + '2' * 64)
        self.assertEqual(expected, value['plan'])
        self.assertEqual(ack, value['acknowledgement'])
        for field, changed in (('operatorId', 'other'), ('operationId', 'other'),
                ('expectedView', view()[:-1]), ('lossWindowDigest', [1] * 32), ('approved', True)):
            invalid = copy.deepcopy(value)
            invalid['plan'][field] = changed
            with self.subTest(field=field), self.assertRaises(ValueError):
                controls.close_plan(invalid, CLOSE_OPERATION, 'e' * 64, view(), 'sha256:' + '2' * 64)
        for changed in ({'effectId': 'f' * 64}, {'originalDisposition': 'ProviderAcknowledged'},
                        {'originalClockMillis': True}, {'originalDigest': [0] * 32}):
            invalid = copy.deepcopy(value)
            invalid['plan']['effects'][0].update(changed)
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                controls.close_plan(invalid, CLOSE_OPERATION, 'e' * 64, view(), 'sha256:' + '2' * 64)

    def test_close_is_abandonment_and_replay_cannot_replace_receipt_or_acknowledgement(self):
        plan = plan_result()['plan']
        value = receipt(plan)
        self.assertEqual(controls.close_receipt(value, plan, 'sha256:' + 'a' * 64, replay=False), value['receipt'])
        for field, changed in (('outcome', 'delivered'), ('acknowledgement', [1] * 32),
                ('observedAtMillis', True), ('observedAtMillis', 9), ('approved', True)):
            invalid = copy.deepcopy(value)
            invalid['receipt'][field] = changed
            with self.subTest(field=field), self.assertRaises(ValueError):
                controls.close_receipt(invalid, plan, 'sha256:' + 'a' * 64, replay=False)
        with self.assertRaises(ValueError):
            controls.close_receipt(value, plan, 'sha256:' + 'a' * 64, replay=True)

    def test_changed_replay_stops_before_review_resume_or_runtime_start(self):
        runner = PendingCampaign.__new__(PendingCampaign)
        inspected = plan_result()
        first, repeated = receipt(inspected['plan']), receipt(inspected['plan'], replay=True)
        repeated['receipt']['observedAtMillis'] = 12
        runner.action = Mock(side_effect=[inspected, first, repeated])
        runner.inspect, runner.resume = Mock(), Mock()
        runner.node = SimpleNamespace(start=Mock())
        with self.assertRaisesRegex(ValueError, 'replay-is-immutable'):
            runner.close_original({'effect-ids': ['e' * 64]}, {'view': view()},
                                  'sha256:' + '2' * 64, 'sha256:' + '3' * 64)
        self.assertEqual(runner.action.call_count, 3)
        runner.inspect.assert_not_called()
        runner.resume.assert_not_called()
        runner.node.start.assert_not_called()

    def test_dispatcher_audit_is_not_synthesized_from_nonnull_or_known_receipt(self):
        controls.durable_audit({'status': 'AUDIT_ACK_STATUS_DURABLE', 'attemptSequence': '1'})
        for value in ({}, {'status': 'AUDIT_ACK_STATUS_UNAVAILABLE', 'attemptSequence': '1'},
                      {'status': 'AUDIT_ACK_STATUS_DURABLE', 'attemptSequence': True},
                      {'status': 'AUDIT_ACK_STATUS_DURABLE', 'attemptSequence': '0'}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                controls.durable_audit(value)

    def test_live_owner_after_signed_commit_prevents_quiesce_and_backup(self):
        from tools.java_transaction_qualification import pending_campaign
        runner = PendingCampaign.__new__(PendingCampaign)
        original = {'disposition': 'committed', 'effect-ids': ['e' * 64]}
        runner.campaign = SimpleNamespace(query=Mock(return_value=({}, {'key-version': {'none': None}})),
            result=Mock(return_value=original), socket=Mock(return_value={}), originals={})
        runner.client = SimpleNamespace()
        runner.publication = 'publication:sha256:' + 'a' * 64
        runner.pending_effect = Mock(return_value={'disposition': 'EFFECT_DISPOSITION_PENDING'})
        runner.observation = Mock(return_value={'posts': 0, 'mutations': 0, 'retainedRecords': 0})
        runner.quiesce, runner.snapshot = Mock(), Mock()
        with patch.object(controls, 'control_dispatcher'), \
             patch.object(controls, 'drained_dispatcher', side_effect=[snapshot(), ValueError('physical-live')]), \
             patch.object(pending_campaign.http, 'aggregate', return_value={'count': '1'}), \
             patch.object(pending_campaign.lifecycle, 'lookup', return_value={}), \
             patch.object(pending_campaign, 'rpc_result'):
            with self.assertRaisesRegex(ValueError, 'physical-live'):
                runner.execute()
        runner.quiesce.assert_not_called()
        runner.snapshot.assert_not_called()

    def test_unknown_dispatcher_operation_lookup_cannot_qualify_plausible_original_receipt(self):
        from tools.tests.java_read_observer_fixtures import reply
        audit = {'status': 'AUDIT_ACK_STATUS_DURABLE', 'attemptSequence': '1'}
        original = {'operationId': 'original-pause', 'receiptId': 'sha256:' + 'a' * 64,
            'action': 'DISPATCHER_ACTION_PAUSE', 'authenticatedOperator': lifecycle.operator_actor(),
            'actorTenant': cfg.TENANT, 'beforeGeneration': {'ownerEpoch': '1', 'revision': '2'},
            'afterGeneration': {'ownerEpoch': '1', 'revision': '3'}, 'observedAtUnixMillis': '10',
            'clockContinuityProven': True, 'restoreReviewRequired': False,
            'disposition': 'STATE_OPERATION_DISPOSITION_COMMITTED'}
        recovery = {'family': 'dispatcher', 'scope': 'node', 'tenant': cfg.TENANT,
            'operationId': 'original-pause', 'action': 'DISPATCHER_ACTION_PAUSE',
            'expectedGeneration': original['beforeGeneration'], 'automaticRetry': False}
        responses = [
            reply('dispatcher inspect', {'dispatcher': snapshot(), 'auditAcknowledgement': audit}),
            {'outcomeKnown': True, 'data': {'receipt': original, 'replayed': False, 'published': True,
                                          'paused': True, 'auditAcknowledgement': audit, 'recovery': recovery}},
            {'outcomeKnown': False, 'data': {'receipt': original, 'auditAcknowledgement': audit}}]
        client = SimpleNamespace(call=Mock(side_effect=responses), deadline=10**12, evidence=SimpleNamespace(passed=Mock()))
        with self.assertRaisesRegex(ValueError, 'historical-dispatcher-receipt-is-original'):
            controls.control_dispatcher(client, 'pause', 'original-pause')
        self.assertEqual(client.call.call_count, 3)
        client.evidence.passed.assert_not_called()


class DispatcherRecoverySelectorControls(unittest.TestCase):
    def setUp(self):
        self.audit = {'status': 'AUDIT_ACK_STATUS_DURABLE', 'attemptSequence': '1'}
        self.original = {'operationId': 'original-pause', 'receiptId': 'sha256:' + 'a' * 64,
            'action': 'DISPATCHER_ACTION_PAUSE', 'authenticatedOperator': lifecycle.operator_actor(),
            'actorTenant': cfg.TENANT, 'beforeGeneration': {'ownerEpoch': '1', 'revision': '2'},
            'afterGeneration': {'ownerEpoch': '1', 'revision': '3'}, 'observedAtUnixMillis': '10',
            'clockContinuityProven': True, 'restoreReviewRequired': False,
            'disposition': 'STATE_OPERATION_DISPOSITION_COMMITTED'}
        self.recovery = {'family': 'dispatcher', 'scope': 'node', 'tenant': cfg.TENANT,
            'operationId': 'original-pause', 'action': 'DISPATCHER_ACTION_PAUSE',
            'expectedGeneration': self.original['beforeGeneration'], 'automaticRetry': False}

    def client(self, control_recovery, lookup_recovery):
        return SimpleNamespace(call=Mock(side_effect=[
            {'outcomeKnown': True, 'data': {'dispatcher': snapshot(), 'auditAcknowledgement': self.audit}},
            {'outcomeKnown': True, 'data': {'receipt': self.original, 'replayed': False, 'published': True,
                'paused': True, 'auditAcknowledgement': self.audit, 'recovery': control_recovery}},
            {'outcomeKnown': True, 'data': {'receipt': self.original, 'auditAcknowledgement': self.audit,
                'recovery': lookup_recovery}}]), evidence=SimpleNamespace(passed=Mock()))

    def test_current_cli_selector_keeps_original_control_and_immutable_operation_lookup(self):
        from tools.tests.java_read_observer_fixtures import reply
        client = self.client(self.recovery, copy.deepcopy(self.recovery))
        responses = list(client.call.side_effect)
        responses[0] = reply('dispatcher inspect', responses[0]['data'])
        client.deadline = 10**12
        del responses[2]['data']['recovery']
        client.call.side_effect = responses
        result = controls.control_dispatcher(client, 'pause', 'original-pause')
        self.assertEqual(result, self.original)
        self.assertEqual(client.call.call_count, 3)
        self.assertEqual(client.call.call_args_list[1].args[:2], ('dispatcher', 'pause'))
        self.assertEqual(client.call.call_args_list[2].args[:2], ('dispatcher', 'operation'))
        client.evidence.passed.assert_called_once()

    def test_changed_or_unknown_selector_cannot_qualify_control_or_original_lookup(self):
        from tools.tests.java_read_observer_fixtures import reply
        replacements = {'family': 'namespace', 'scope': 'tenant', 'tenant': 'other',
            'operationId': 'replacement', 'action': 'DISPATCHER_ACTION_RESUME',
            'expectedGeneration': {'ownerEpoch': '2', 'revision': '2'}, 'automaticRetry': True}
        for field, replacement in replacements.items():
            changed = dict(self.recovery, **{field: replacement})
            for control_recovery, lookup_recovery in ((changed, self.recovery), (self.recovery, changed)):
                with self.subTest(field=field, control=control_recovery is changed):
                    client = self.client(control_recovery, lookup_recovery)
                    responses = list(client.call.side_effect)
                    responses[0] = reply('dispatcher inspect', responses[0]['data'])
                    client.deadline = 10**12
                    if control_recovery is changed:
                        del responses[2]['data']['recovery']
                    client.call.side_effect = responses
                    reason = ('original-dispatcher-recovery-selector' if control_recovery is changed
                              else 'historical-dispatcher-receipt-is-original')
                    with self.assertRaisesRegex(ValueError, reason):
                        controls.control_dispatcher(client, 'pause', 'original-pause')
                    client.evidence.passed.assert_not_called()
        for changed in (None, dict(self.recovery, extra=False), dict(self.recovery, automaticRetry=0)):
            with self.subTest(changed=changed):
                client = self.client(changed, self.recovery)
                responses = list(client.call.side_effect)
                responses[0] = reply('dispatcher inspect', responses[0]['data'])
                client.call.side_effect = responses
                client.deadline = 10**12
                with self.assertRaisesRegex(ValueError, 'original-dispatcher-recovery-selector'):
                    controls.control_dispatcher(client, 'pause', 'original-pause')
                client.evidence.passed.assert_not_called()

    def test_read_only_lookup_rejects_even_a_matching_mutation_recovery_selector(self):
        from tools.tests.java_read_observer_fixtures import reply
        client = self.client(self.recovery, copy.deepcopy(self.recovery))
        responses = list(client.call.side_effect)
        responses[0] = reply('dispatcher inspect', responses[0]['data'])
        client.call.side_effect = responses
        client.deadline = 10**12
        with self.assertRaisesRegex(ValueError, 'historical-dispatcher-receipt-is-original'):
            controls.control_dispatcher(client, 'pause', 'original-pause')
        self.assertEqual(client.call.call_count, 3)
        client.evidence.passed.assert_not_called()


if __name__ == '__main__':
    unittest.main()
