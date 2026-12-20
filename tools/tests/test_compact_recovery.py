"""Application recovery may query one recorded identity, never repeat a deployment."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.dev_workflow import compact_cli, compact_recovery, helper, paths, service, state
from tools.dev_workflow.common import DevError
from tools.dev_workflow.journal import Journal


class ApplicationRecovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'account'
        paths.new_directory(self.root)
        self.journal = Journal(self.root, 'node', 'team')
        self.original = self.journal.begin('deployment', {'expectedGeneration': '3'})
        self.key = self.original['id']
        self.stopped = {'state': 'stopped', 'dataRetained': True, 'reaped': True}
        self.ready = {'state': 'ready', 'readiness': {'authenticated': True}}
        self.status = {**self.stopped, 'workflow': {'pendingOperation': self.original}}
        self.client = Mock()
        self.client.lookup.return_value = {'outcomeKnown': True, 'category': 'success', 'data': {
            'lookup': 'DEPLOYMENT_OPERATION_LOOKUP_DISPOSITION_FOUND',
            'receipt': {'operationId': self.key, 'tenant': 'team', 'expectedGeneration': '3'}}}
        self.calls = []
        self.connection = SimpleNamespace(config={'kind': 'linux'}, call=self.call)

    def call(self, operation, arguments, **options):
        self.calls.append((operation, arguments))
        if operation == 'recover':
            with patch.object(helper, 'client', return_value=(self.client, self.journal)), \
                    patch.object(service, 'request', return_value=self.ready):
                return helper.recover(self.root, arguments)
        return {'status': self.status, 'up': self.ready, 'down': self.stopped}[operation]

    def inspect(self):
        return compact_recovery.inspect(self.root, self.connection)

    def test_lost_node_reply_starts_looks_up_original_and_drains_only_its_node(self):
        receipt = self.inspect()
        self.assertEqual(receipt, {'id': self.key, 'kind': 'deployment', 'category': 'success', 'state': 'recovered'})
        self.client.lookup.assert_called_once_with('deployment', self.key)
        self.assertEqual(self.calls, [('status', {}), ('up', {}), ('recover', {'expectedOperation': self.key}),
                                     ('down', {})])
        self.assertIsNone(self.journal.read()['pending'])

    def test_lost_helper_reply_shows_history_without_starting_or_replaying(self):
        self.journal.finish(self.original, self.client.lookup.return_value)
        self.status['workflow']['pendingOperation'] = None
        before = self.journal.read()
        receipt = self.inspect()
        self.assertEqual(receipt, {'id': self.key, 'kind': 'deployment', 'category': 'success',
                                   'state': 'no-pending-operation'})
        self.assertEqual(self.calls, [('status', {}), ('recover', {'expectedOperation': None})])
        self.client.lookup.assert_not_called()
        self.assertEqual(before, self.journal.read())

    def test_recovery_checks_changed_intent_and_preserves_a_running_owner(self):
        self.status.update(self.ready)
        for pending in (None, dict(self.original, id='other')):
            self.status['workflow']['pendingOperation'] = pending
            with self.assertRaisesRegex(DevError, 'operation-changed'):
                self.inspect()
        self.client.lookup.assert_not_called()
        self.assertEqual(self.original, self.journal.read()['pending'])
        self.status['workflow']['pendingOperation'] = self.original
        self.assertEqual(self.inspect()['id'], self.key)
        self.assertEqual({'status', 'recover'}, {op for op, _ in self.calls})

    def test_no_lookup_before_readiness_or_replay_after_unknown_outcome(self):
        self.ready['readiness']['authenticated'] = False
        with self.assertRaisesRegex(DevError, 'original-node-not-ready'):
            self.inspect()
        self.client.lookup.assert_not_called()
        self.assertEqual(self.calls[-1], ('down', {}))
        self.ready['readiness']['authenticated'] = True
        self.client.lookup.return_value['data']['lookup'] = 'DEPLOYMENT_OPERATION_LOOKUP_DISPOSITION_UNKNOWN'
        with self.assertRaisesRegex(DevError, 'unknown-or-expired-no-replay') as error:
            self.inspect()
        self.assertTrue(error.exception.uncertain)
        self.assertEqual(self.calls[-1], ('down', {}))
        self.assertEqual(self.original, self.journal.read()['pending'])
        self.client.lookup.assert_called_once_with('deployment', self.key)

    def test_named_state_cannot_be_cleared_by_generic_recovery(self):
        item = {'workspace': 'test-counter', 'original': 'basket', 'installed': True}
        state.atomic(self.root, 'session.json', {'active': item, 'stage': 'interrupted'})
        with patch.object(compact_cli.store, 'project_home', return_value=self.root):
            status = compact_cli.status(SimpleNamespace(command='status'), self.root, self.root, None)
            self.assertTrue(status['uncertain'])
            self.assertEqual('lsf state recover basket', status['next'])
            with self.assertRaisesRegex(DevError, 'use lsf state recover basket'):
                compact_cli.status(SimpleNamespace(command='recover'), self.root, self.root, None)
            self.assertEqual(state.load(self.root, 'session.json')['active'], item)

    def test_process_death_before_exception_record_still_protects_the_journal(self):
        for stage in ('deploy', 'invoke', 'test'):
            with self.subTest(stage=stage), patch.object(compact_cli.store, 'project_home', return_value=self.root):
                state.atomic(self.root, 'session.json', {'stage': stage, 'uncertain': False})
                status = compact_cli.status(SimpleNamespace(command='status'), self.root, self.root, None)
                self.assertTrue(status['uncertain'])
                self.assertEqual('lsf recover', status['next'])
                with self.assertRaisesRegex(DevError, 'inspect unresolved'):
                    compact_cli.status(SimpleNamespace(command='clean'), self.root, self.root, None)
