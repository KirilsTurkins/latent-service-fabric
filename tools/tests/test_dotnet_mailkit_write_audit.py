import unittest

from tools.qualify_dotnet_mailkit_host import verify_write_deadline_audit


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
