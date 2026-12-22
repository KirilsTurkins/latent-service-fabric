"""An inbox retry must resolve the first commit without starting another backend."""
from copy import deepcopy
import unittest

from tools.native_vm_counter import DATA
from tools.performance.inbox import retained, validate
from tools.performance.inbox_node import grant


def status(recovered):
    step = dict(terminal="succeeded", recoveredTerminal=recovered, streamSequence="1",
                acknowledgement="accepted" if recovered else "uncertain", deliveryCount=1 + int(recovered),
                error=None if recovered else "uncertain",
                inboxHoldReason=None if recovered else "acknowledgement-unconfirmed")
    return dict(lastStep=step, executions=1, backendStarts=int(not recovered), pulls=3,
                recoveredTerminalDeliveries=int(recovered), acknowledged=int(recovered),
                uncertainAcknowledgements=int(not recovered), inboxHoldCount=int(not recovered),
                deliveryErrors=1)


class TransactionalInbox(unittest.TestCase):
    def test_existing_outcome_is_not_a_second_commit(self):
        for recovered in (False, True):
            with self.subTest(recovered=recovered):
                row = status(recovered)
                self.assertEqual(validate(row, recovered=recovered)["backendStarts"], int(not recovered))
                for key in ("backendStarts", "executions", "recoveredTerminalDeliveries", "inboxHoldCount",
                            "uncertainAcknowledgements", "acknowledged"):
                    with self.assertRaises(ValueError):
                        validate(dict(row, **{key: row[key] + 1}), recovered=recovered)
                for key, wrong in (("streamSequence", "2"), ("deliveryCount", 3), ("terminal", "rejected"),
                                   ("error", "other"), ("acknowledgement", "none")):
                    with self.assertRaises(ValueError):
                        validate(dict(row, lastStep=dict(row["lastStep"], **{key: wrong})), recovered=recovered)

    def test_duplicate_must_have_the_original_scope_attempt_and_retention(self):
        history = dict(history="retained-commit", streamSequence="1",
                       retention=dict(attemptGeneration="1", effectCount="0"))
        report = dict(inputBinding="source", enrolled=True, selectedDelivery=history)
        self.assertEqual(retained(report, "source"), history)
        with self.assertRaises(ValueError):
            retained(report, "replaced")
        for changed in (dict(history="pending"), dict(streamSequence="2"),
                        dict(retention=dict(attemptGeneration="2", effectCount="0"))):
            with self.assertRaises(ValueError):
                retained(dict(report, selectedDelivery=dict(history, **changed)), "source")

    def test_grant_targets_only_the_inspected_trigger(self):
        operator = dict(principals=[dict(kind="administrator", subject="installation-operator")],
                        operations=["namespace-inspect"])
        user = dict(principals=[dict(kind="user", subject="counter-user")], publications=["pub"],
                    operations=DATA, resources=dict(scopes=[dict(recoveryScope="user")]))
        document = {"rules": [user, operator]}
        original = deepcopy(document)
        caller = dict(tenant="examples", ownerKind="trigger", subject="counter-ingress",
                      recoveryKind="original-caller", recoveryScope="narrow")
        hosts = dict(configuredTriggerCallers=[caller])
        before, admin, trigger = grant(document, hosts, "pub")["rules"]
        self.assertEqual(document, original)
        self.assertEqual(before, user)
        self.assertIn("namespace-enroll-inbox-source", admin["operations"])
        self.assertEqual(trigger["operations"], DATA)
        self.assertEqual(trigger["resources"]["scopes"][0]["recoveryScope"], "narrow")
        with self.assertRaises(ValueError):
            grant(document, hosts, "other")
        caller["subject"] = "other"
        with self.assertRaises(ValueError):
            grant(document, hosts, "pub")
