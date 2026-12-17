"""Require actual invocation or explicit pre-execution refusal, as appropriate."""
from types import SimpleNamespace
import unittest

from tools.phase2_operator_process import WorkflowError
from tools.stateful_reference_limits import cancelled_after_commit, limited_result


BACKEND = SimpleNamespace(component_digest="selected", publication="original")


def failure(code, kind, **fields):
    return {"category": "platform-failure", "outcomeKnown": True, "command": "transaction query",
            "error": {"code": code, "details": [{"kind": kind, "fields": fields}]}, "data": {}}


class GuestLimits(unittest.TestCase):
    def test_exhaustion_requires_selected_guest_consumption_and_no_side_effects(self):
        reply = failure("resource-exhausted", "activation.fuel-exhausted", dimension="cpu-fuel")
        usage = {"cpuFuel": "1", "stateWriteBytes": "0", "effectCount": 0, "outboundRequests": 0}
        invocation = {"componentDigest": "selected", "publicationId": "original",
                      "result": {"kind": "technical-failure"}, "consumption": usage}
        reply["data"]["invocation"] = invocation
        self.assertTrue(limited_result("fuel", reply, BACKEND)["executed"])
        for change in ({"publicationId": "another"}, {"consumption": dict(usage, cpuFuel="0")},
                       {"consumption": dict(usage, effectCount=1)}, {"result": {"kind": "success"}}):
            reply["data"]["invocation"] = dict(invocation, **change)
            with self.assertRaises(WorkflowError):
                limited_result("fuel", reply, BACKEND)

    def test_admission_failures_do_not_count_as_execution_or_unknown_transport_outcomes(self):
        memory = failure("resource-exhausted", "activation.resource-exhausted", dimension="memory-bytes",
                         requested="65537", limit="65536", consumed="0")
        deadline = failure("admission-rejected", "admission.limit", dimension="deadline", reason="queue-deadline-infeasible")
        for kind, reply in [("memory", memory), ("deadline", deadline)]:
            self.assertFalse(limited_result(kind, reply, BACKEND)["executed"])
            for change in ({"outcomeKnown": False}, {"category": "transport-failure"}, {"data": {"invocation": {}}}):
                with self.assertRaises(WorkflowError):
                    limited_result(kind, dict(reply, **change), BACKEND)
        with self.assertRaises(WorkflowError):
            limited_result("deadline", memory, BACKEND)

    def test_postcommit_cancellation_requires_the_same_committed_attempt(self):
        command = {"commandId": "stable", "attemptId": "1", "metadataDurable": True, "applicationStateCommitted": True,
                   "outcome": "COMMAND_OUTCOME_COMMITTED", "key": {"clientKey": "client"},
                   "source": {"publicationId": "original", "componentDigest": "selected"}}
        original = {"command-id": "stable", "attempt-id": "1"}
        data = {"command": command, "cancellationDisposition": "COMMAND_CANCEL_DISPOSITION_ALREADY_COMMITTED"}
        result = {"outcomeKnown": True, "category": "success", "data": data}
        cancelled_after_commit(result, BACKEND, "client", original)
        for change in ({"command": dict(command, attemptId="2")}, {"command": dict(command, applicationStateCommitted=False)},
                       {"cancellationDisposition": "COMMAND_CANCEL_DISPOSITION_REQUESTED"}):
            with self.assertRaises(WorkflowError):
                cancelled_after_commit(dict(result, data=dict(data, **change)), BACKEND, "client", original)
