"""An installed frontend can inspect settled work without mutating its journal."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.dev_workflow import cli, common, journal, node_transaction_command as tx
from tools.dev_workflow import node_transaction_status as status, paths, state, workflow_status
from tools.tests.test_transaction_guest_workflow import synthetic_transaction, transaction_command_case


class TransactionStatusTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "test-lookup"
        paths.new_directory(self.root)
        self.journal = journal.Journal(self.root, "node", "examples")
        self.reply = None
        self.client = Mock()

    def submit(self, *, reject=False, lose=False):
        def send(*args, **kwargs):
            operation = self.journal.read()["pending"]
            self.reply = synthetic_transaction(operation)
            command = self.reply["data"]["command"]
            command.update(commandId="a" * 64, attemptId="1",
                           retainedResult={"kind": "success", "value": "private-response"},
                           retention={"payloadAvailable": True, "remainingRecoveryMillis": "7200"})
            command["commit"].update(commandId=command["commandId"], attemptId="1",
                                     receiptId="b" * 64, effectIds=["c" * 64])
            if reject:
                command.update(commit=None, outcome=tx.REJECTED, applicationStateCommitted=False,
                               retainedResult={"kind": "business-rejection", "value": "private-rejection"})
                self.reply["category"] = "declared-error"
            if lose:
                return {"category": "transport-failure", "outcomeKnown": False, "data": {}}
            return self.reply

        self.client.call.side_effect = send
        tx.execute(self.root, self.client, self.journal, transaction_command_case(), b"private-input",
                   {}, {"publicationId": "publication:sha256:" + "d" * 64}, caller="alice")

    def read(self, effect=None):
        data = {"clientKey": self.reply["data"]["command"]["key"]["clientKey"]}
        if effect is not None:
            data["effectId"] = effect
        return status.inspect(self.root, "operator", self.journal, data)

    def test_exact_application_attempt_and_one_effect_with_expired_body(self):
        self.submit()
        before = (self.root / "operations.json").read_bytes()
        reply = copy.deepcopy(self.reply)
        command = reply["data"]["command"]
        key = command["key"]["clientKey"]
        command.update(retainedResult=None, retention={"payloadAvailable": False, "remainingRecoveryMillis": "0"})
        self.assertEqual(workflow_status.observe(self.root)["recentTransactionKeys"], [key])
        effect = {"commandId": command["commandId"], "commandAttemptId": "1", "effectId": "c" * 64,
                  "dispatchAttempt": 2, "disposition": "EFFECT_DISPOSITION_UNCERTAIN_AFTER_DISPATCH",
                  "occurredAtUnixMillis": str(2**64 - 1), "providerReceipt": "private-ack"}
        app = Mock()
        app.call.side_effect = [reply, {"category": "success", "outcomeKnown": True, "data": {"effect": effect}}]
        with patch("tools.dev_workflow.transaction_profile.application_client", return_value=(app, "alice")) as select:
            result = self.read("c" * 64)
        select.assert_called_once_with(self.root, "operator", original="alice")
        calls = [call.args for call in app.call.call_args_list]
        self.assertEqual([args[1] for args in calls], ["lookup", "effect"])
        self.assertEqual(calls[0][-2:], ("--attempt-id", "1"))
        self.assertEqual(calls[0][2:-2], calls[1][2:-2])
        self.assertIn("publication:sha256:" + "d" * 64, calls[0])
        self.assertIn(key, calls[0])
        self.assertEqual(result["transactionCommand"]["remainingRecoveryMillis"], "0")
        self.assertFalse(result["transactionCommand"]["payloadAvailable"])
        self.assertEqual(result["effect"]["disposition"], effect["disposition"])
        self.assertNotIn(b"private-", common.encode(result) + before)
        self.assertEqual(before, (self.root / "operations.json").read_bytes())

    def test_recovered_rejection_is_visible_only_after_settlement(self):
        with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain"):
            self.submit(reject=True, lose=True)
        pending = self.journal.read()["pending"]
        with self.assertRaisesRegex(common.DevError, "pending-use-recover"):
            self.read()
        app = Mock()
        self.assertEqual(self.reply["category"], "declared-error")
        app.call.return_value = self.reply
        tx.recover(app, self.journal, pending)
        before = self.journal.read()
        with patch("tools.dev_workflow.transaction_profile.application_client", return_value=(app, "alice")):
            result = self.read()
            self.assertEqual(result["transactionCommand"]["disposition"], tx.REJECTED)
            self.assertNotIn("private-", str(result))
            with self.assertRaisesRegex(common.DevError, "effect-not-in-original-commit"):
                self.read("c" * 64)
        self.assertEqual(self.journal.read(), before)
        self.assertTrue(all(call.args[1] != "effect" for call in app.call.call_args_list))

    def test_actor_and_current_remote_grants_are_required(self):
        self.submit()
        with patch("tools.dev_workflow.transaction_profile.application_client",
                   side_effect=common.DevError("transaction-recovery-requires-original-caller")):
            with self.assertRaisesRegex(common.DevError, "original-caller"):
                self.read()
        app = Mock()
        app.call.return_value = {**self.reply, "category": "platform-failure"}
        with patch("tools.dev_workflow.transaction_profile.application_client", return_value=(app, "alice")):
            with self.assertRaisesRegex(common.DevError, "lookup-unavailable"):
                self.read("c" * 64)
        self.assertEqual(app.call.call_count, 1)

    def test_refuse_substituted_receipts_and_unrelated_effect(self):
        self.submit()
        app = Mock()
        with patch("tools.dev_workflow.transaction_profile.application_client", return_value=(app, "alice")):
            for field in ("commandId", "attemptId"):
                for parent in (False, True):
                    reply = copy.deepcopy(self.reply)
                    cmd = reply["data"]["command"]
                    (cmd if parent else cmd["commit"])[field] = "different"
                    app.call.return_value = reply
                    with self.assertRaisesRegex(common.DevError, "identity-mismatch"):
                        self.read()
            wrong = {"commandId": "a" * 64, "commandAttemptId": "2", "effectId": "c" * 64}
            app.call.side_effect = [self.reply, {"category": "success", "outcomeKnown": True, "data": {"effect": wrong}}]
            with self.assertRaisesRegex(common.DevError, "identity-mismatch"):
                self.read("c" * 64)

    def test_older_history_has_no_fallback_to_an_operator(self):
        self.submit()
        data = self.journal.read()
        del data["history"][0]["transaction"]
        state.atomic(self.root, "operations.json", data)
        with self.assertRaisesRegex(common.DevError, "saved-selector-unavailable"):
            self.read()

    def test_frontend_validates_before_connect_and_uses_status(self):
        key = "dev-" + "0" * 32
        def dispatch(*args):
            return cli.dispatch(cli.parser().parse_args(["dev", "status", "--workspace", "test-lookup", *args]))
        with patch.object(cli, "_root", return_value=self.root), patch.object(cli, "_backend") as backend:
            for args in (["--effect-id", "c" * 64], ["--client-key", "unknown"],
                         ["--client-key", key, "--runtime"], ["--client-key", key, "--effect-id", "abc"]):
                with self.assertRaises(common.DevError):
                    dispatch(*args)
            backend.assert_not_called()
            connection = Mock()
            backend.return_value = self.root, connection
            dispatch("--client-key", key, "--effect-id", "c" * 64)
            connection.call.assert_called_once_with("status", {"transaction": {"clientKey": key, "effectId": "c" * 64}})
