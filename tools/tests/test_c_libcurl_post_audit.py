"""Attribute uncertain stream outcomes to the original HTTP or SMTP transfer."""
import unittest

from tools.c_libcurl_post import settled_post_audit
from tools.c_libcurl_starttls import lost_reply_disposition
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

class SmtpLostReplyAudit(unittest.TestCase):
    def setUp(self):
        self.peer = {'contacts': 1, 'dataCommitted': True, 'messageBytes': 42, 'replyAfterCommit': False}
        self.connect = attempt(1, 'connect')
        self.data = attempt(3, 'write')
        self.last = attempt(5, 'write')
        self.close = attempt(7, 'close')

    def journal(self, result, reason, count):
        events = [self.connect, terminal(2, self.connect), self.data, terminal(4, self.data),
                  self.last, terminal(6, self.last, result, reason), self.close, terminal(8, self.close)]
        return {'events': events, 'scopeUnknownOutcomes': count}

    def test_committed_or_uncertain_final_write_with_one_accepted_message(self):
        for result, reason, count in [('COMMITTED', 'completed', 0), ('UNKNOWN', 'mutation-uncertain', 1)]:
            with self.subTest(result=result):
                seen = lost_reply_disposition(self.journal(result, reason, count), self.peer)
                self.assertEqual(seen['pairedStreamOperations'], 4)
                self.assertEqual(seen['committedWrites'], 2 - count)
                self.assertEqual(seen['unknownOutcomes'], count)

    def test_refuses_unrelated_or_incomplete_evidence(self):
        for which in ('scope', 'earlier-write', 'missing', 'duplicate', 'mispair', 'later-write', 'second-contact', 'uncommitted'):
            with self.subTest(which=which), self.assertRaises(WorkflowError):
                journal = self.journal('UNKNOWN', 'mutation-uncertain', 1)
                peer = self.peer.copy()
                events = journal['events']
                if which == 'scope':
                    journal['scopeUnknownOutcomes'] = 2
                elif which == 'earlier-write':
                    events[3] = terminal(4, self.data, 'UNKNOWN', 'mutation-uncertain')
                    events[5] = terminal(6, self.last)
                elif which == 'missing':
                    events.pop()
                elif which == 'duplicate':
                    events.append(events[-1])
                elif which == 'mispair':
                    events[5] = dict(events[5], attemptSequence=self.data['sequence'])
                elif which == 'later-write':
                    later = attempt(9, 'write')
                    events.extend([later, terminal(10, later, 'NOT_STARTED', 'not-started')])
                elif which == 'second-contact':
                    peer['contacts'] = 2
                else:
                    peer['dataCommitted'] = False
                lost_reply_disposition(journal, peer)

    def test_failed_upgrade_keeps_the_original_peer_and_journal_diagnostics(self):
        from concurrent.futures import Future
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from tools.c_libcurl_named_ipv4 import record_starttls_failure
        from tools.phase2_operator_process import read_json

        row = {'activation': 'named-curl-starttls-fresh', 'startedAtUnixMillis': 7}
        failure = Future()
        failure.set_exception(WorkflowError('libcurl-smtp-wire-recipient'))
        occupancy = {'maximumRecords': 4096, 'audit_retained_records': 4096}
        journal = self.journal('UNKNOWN', 'mutation-uncertain', 1)
        with tempfile.TemporaryDirectory() as name:
            output = Path(name)
            (output / 'controls').mkdir()
            with patch('tools.c_libcurl_named_ipv4.audit_usage', return_value=occupancy), patch(
                    'tools.installed_smtp_rotation.original_stream_operations', return_value=journal) as original:
                record_starttls_failure(None, row, failure, output)
            self.assertEqual(original.call_args.args[1:3], (row['activation'], 7))
            report = read_json(output / 'controls/named-curl-starttls-fresh-diagnostics.json')
        self.assertEqual(report, {'peer': {'error': 'libcurl-smtp-wire-recipient'}, 'audit': occupancy,
                                  'stream': journal})
