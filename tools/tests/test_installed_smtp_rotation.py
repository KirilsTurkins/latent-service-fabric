"""The final journal total must be explained by this activation's original read."""
import unittest
from unittest.mock import Mock

from tools import installed_smtp_rotation as rotation
from tools.phase2_operator_process import WorkflowError


class RotationReadAuditTests(unittest.TestCase):
    def records(self, *, activation="held", sequence="4", uncertain=False):
        identity = {"capability": {"rootActivation": activation, "capability": rotation.stream.CAPABILITY,
                                   "operation": "read"}}
        attempt = {"sequence": "4", "data": {"attempt": {"identities": identity}}}
        result, reason = (("AUDIT_OPERATION_RESULT_UNKNOWN", "mutation-uncertain") if uncertain else
                          ("AUDIT_OPERATION_RESULT_NOT_STARTED", "not-started"))
        outcome = {"sequence": "7", "data": {"outcome": {"identities": identity, "attemptSequence": sequence,
                                                           "result": result, "reason": reason}}}
        return attempt, outcome

    def observe(self, records, unknown):
        client = Mock()
        client.call.side_effect = [
            {"data": {"records": [records[0]], "page": {"nextPageToken": "continuation"},
                      "coverage": {"unknownOutcomes": str(unknown)}}},
            {"data": {"records": records[1:], "page": {"nextPageToken": None},
                      "coverage": {"unknownOutcomes": str(unknown)}}}]
        result = rotation.rotation_read_outcome(client, "held", 10, 20)
        self.assertEqual(client.call.call_args.args[-2:], ("--page-token", "continuation"))
        return result

    def test_not_started_and_dispatched_unknown_remain_distinct(self):
        for unknown in (0, 1):
            with self.subTest(unknown=unknown):
                result = self.observe(self.records(uncertain=bool(unknown)), unknown)
                self.assertEqual(result["unknownOutcomes"], unknown)
                self.assertEqual(result["attemptSequence"], "4")

    def test_unrelated_or_duplicated_conclusions_do_not_explain_a_healthy_final_count(self):
        attempt, outcome = self.records(uncertain=True)
        for records, count in (
                (self.records(activation="other", uncertain=True), 1),
                (self.records(sequence="3", uncertain=True), 1),
                ((attempt, outcome, outcome), 1), ((attempt, outcome), 0), (self.records(), 1)):
            with self.subTest(records=records, count=count), self.assertRaises(WorkflowError):
                self.observe(records, count)
