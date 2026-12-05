"""Only the original read after a committed upload may have an uncertain outcome."""
import unittest

from tools.c_libcurl_post import settled_post_audit
from tools.phase2_operator_process import WorkflowError


def attempt(sequence, operation):
    return {'kind': 'attempt', 'sequence': str(sequence), 'operation': operation}


def terminal(sequence, original, result='COMMITTED', reason='completed'):
    return {'kind': 'outcome', 'sequence': str(sequence), 'operation': original['operation'],
            'attemptSequence': original['sequence'], 'result': 'AUDIT_OPERATION_RESULT_' + result, 'reason': reason}


class CancelledPostAudit(unittest.TestCase):
    def setUp(self):
        write = attempt(1, 'write')
        self.written = [write, terminal(2, write)]
        self.read = attempt(3, 'read')

    def test_original_read_before_and_after_dispatch(self):
        for result, reason, count in [('NOT_STARTED', 'not-started', 0), ('UNKNOWN', 'mutation-uncertain', 1)]:
            with self.subTest(result=result):
                after = terminal(4, self.read, result, reason)
                journal = {'events': self.written + [self.read, after], 'scopeUnknownOutcomes': count}
                paired = settled_post_audit(journal)
                self.assertEqual(paired['committedWriteSequences'], [2])
                self.assertEqual(paired['unknown'], [after] if count else [])
                self.assertEqual(paired['unknownOutcomes'], count)

    def test_pairing_refuses_unrelated_or_duplicate_outcomes(self):
        after = terminal(4, self.read, 'UNKNOWN', 'mutation-uncertain')
        for events, count in [(self.written, 1), (self.written + [after], 1),
                              (self.written + [self.read, dict(after, operation='write')], 1),
                              (self.written + [self.read, dict(after, reason='not-started')], 1),
                              (self.written + [self.read, after, dict(after, sequence='5')], 1),
                              (self.written + [self.read, self.read, after], 1),
                              ([attempt(1, 'read'), terminal(2, attempt(1, 'read'), 'UNKNOWN', 'mutation-uncertain'),
                                attempt(3, 'write'), terminal(4, attempt(3, 'write'))], 1)]:
            with self.subTest(events=events, count=count), self.assertRaises(WorkflowError):
                settled_post_audit({'events': events, 'scopeUnknownOutcomes': count})
        self.assertIsNone(settled_post_audit({'events': self.written + [self.read], 'scopeUnknownOutcomes': 0}))
