from concurrent.futures import Future, ThreadPoolExecutor
import socket
import unittest

from tools.qualify_dotnet_mailkit_host import audit_counts, managed_failure, verify_write_deadline_audit
from tools.dotnet_mailkit_message_peer import message_exchange


class LostReplyTests(unittest.TestCase):
    def test_managed_peer_reports_only_fixed_stages_and_journal_counts(self):
        for error, stage in [(RuntimeError('managed-socket-finite-cancellation-ms-73'),
                              'managed-socket-finite-cancellation-ms-73'),
                             (RuntimeError('managed-socket-unknown-data'), 'failed'),
                             (TimeoutError('private address'), 'timeout')]:
            future = Future()
            self.assertEqual(managed_failure(future), 'pending')
            future.set_exception(error)
            self.assertEqual(managed_failure(future), stage)
        counters = {'audit_retained_records': 1024, 'audit_dropped_observations': 1, 'audit_unavailable_events': 0}
        self.assertEqual(audit_counts({'counters': {**counters, 'other': 'private'}}), counters)

    def test_peer_accepts_once_then_waits_for_client_eof(self):
        with socket.create_server(('127.0.0.1', 0)) as listener, ThreadPoolExecutor(1) as pool:
            peer = pool.submit(message_exchange, listener, 'reply-lost', 'client.capsule.test')
            with socket.create_connection(listener.getsockname(), timeout=3) as client, client.makefile('rb') as wire:
                self.assertTrue(wire.readline().startswith(b'220 '))
                for command, code in ((b'EHLO client.capsule.test', b'250'), (b'MAIL FROM:<sender@example.test>', b'250'),
                                      (b'RCPT TO:<recipient@example.test>', b'250'), (b'DATA', b'354')):
                    client.sendall(command + b'\r\n')
                    self.assertTrue(wire.readline().startswith(code))
                client.sendall(b'From: Sender <sender@example.test>\r\nTo: Recipient <recipient@example.test>\r\n'
                               b'Message-Id: <sdk-message@example.test>\r\nSubject: SDK message\r\n'
                               b'Content-Type: text/plain; charset=us-ascii\r\n\r\n..first line\r\nsecond line\r\n.\r\n')
                self.assertEqual(wire.read(1), b'')
                self.assertFalse(peer.done())
                client.shutdown(socket.SHUT_WR)
            result = peer.result(timeout=3)
            self.assertEqual(result['commands'], ['EHLO', 'MAIL', 'RCPT', 'DATA'])
            self.assertEqual((result['contacts'], result['acceptedMessages']), (1, 1))


class MailKitWriteAuditTests(unittest.TestCase):
    def journal(self, result, reason, unknown):
        return {'scopeUnknownOutcomes': unknown, 'events': [
            {'kind': 'attempt', 'operation': 'write', 'sequence': '10'},
            {'kind': 'outcome', 'operation': 'write', 'sequence': '12', 'attemptSequence': '10',
             'result': 'AUDIT_OPERATION_RESULT_COMMITTED', 'reason': 'committed'},
            {'kind': 'attempt', 'operation': 'write', 'sequence': '14'},
            {'kind': 'outcome', 'operation': 'write', 'sequence': '15', 'attemptSequence': '14',
             'result': result, 'reason': reason}]}

    def test_exact_terminal_write_determines_the_scope_count(self):
        for result, reason, count in (('AUDIT_OPERATION_RESULT_COMMITTED', 'committed', 0),
                                      ('AUDIT_OPERATION_RESULT_NOT_STARTED', 'not-started', 0),
                                      ('AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain', 1)):
            with self.subTest(result=result):
                journal = self.journal(result, reason, count)
                self.assertEqual(verify_write_deadline_audit(journal), count)
                journal['scopeUnknownOutcomes'] += 1
                with self.assertRaisesRegex(RuntimeError, 'final-write-accounted'):
                    verify_write_deadline_audit(journal)

    def test_each_outcome_belongs_to_its_original_write(self):
        journal = self.journal('AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain', 1)
        journal['events'][-1]['attemptSequence'] = '10'
        with self.assertRaisesRegex(RuntimeError, 'attempts-settled'):
            verify_write_deadline_audit(journal)
        journal = self.journal('AUDIT_OPERATION_RESULT_COMMITTED', 'committed', 1)
        journal['events'][1].update(result='AUDIT_OPERATION_RESULT_UNKNOWN', reason='mutation-uncertain')
        with self.assertRaisesRegex(RuntimeError, 'prefix-committed'):
            verify_write_deadline_audit(journal)
