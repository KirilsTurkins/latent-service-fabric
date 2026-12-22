"""The installed experiment accepts a single business commit and correlated deliveries."""
import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from tools.dev_workflow.common import DevError
from tools.dev_workflow.node_transaction_command import ABORTED, COMMITTED, REJECTED, summarize
from tools.performance import draft_pressure
from tools.performance.draft_race import KEYS, rejected, settled
from tools.performance.draft_backlog import delivery, verify_recipients


def originals():
    row = dict(key={"clientKey": KEYS[0]}, commandId="c1", attemptId="1", metadataDurable=True,
               applicationStateCommitted=True, outcome=COMMITTED, commit={"receiptId": "receipt",
               "effectIds": ["web", "event"], "committedVersion": {"data": "AQ=="}})
    proof = dict(commandId="c2", attemptId="1", transactionId="3" * 64, ownerFence={
        "encoding": "base64", "data": base64.b64encode(bytes(32)).decode()})
    return [row, dict(key={"clientKey": KEYS[1]}, commandId="c2", attemptId="1", metadataDurable=True,
                     applicationStateCommitted=False, outcome=ABORTED, commit=None, provenAbort=proof)]


def answers(records):
    return [{"category": "success" if i == 0 else "platform-failure", "error": {"code": "state-conflict"},
             "data": {"command": copy.deepcopy(row), "replayed": False}} for i, row in enumerate(records)]


class DeliveryPressure(unittest.TestCase):
    def setUp(self):
        self.trials = []
        for n in range(draft_pressure.SESSIONS):
            values = [10**9] * 4 + list(range(n * 14 + 1, n * 14 + 15))
            self.trials.append({"backlog": dict(acknowledged=36, remaining=0,
                                                editNs=values, queryNs=values.copy())})

    def test_only_live_edits_and_reads_contribute_to_percentiles(self):
        result = draft_pressure.summarize(self.trials)
        self.assertEqual(result["observations"], 112)
        self.assertEqual(result["editNs"], {"p50": 56, "p95": 107, "p99": 111})
        self.assertEqual(result["editNs"], result["queryNs"])

    def test_requires_full_windows_and_drain(self):
        with self.assertRaises(DevError):
            draft_pressure.summarize(self.trials[:-1])
        for key, bad in (("editNs", [1]), ("queryNs", [0] * 18), ("acknowledged", 35), ("remaining", 1)):
            changed = copy.deepcopy(self.trials)
            changed[0]["backlog"][key] = bad
            with self.subTest(key=key), self.assertRaises(DevError):
                draft_pressure.summarize(changed)

    def test_node_ticks_ignore_spaces_and_parentheses_in_task_name(self):
        with tempfile.TemporaryDirectory() as work:
            fields = ["S", *(str(i) for i in range(4, 25))]
            (Path(work) / "stat").write_text("1 (node (test)) " + " ".join(fields))
            self.assertEqual(draft_pressure.ticks(Path(work)), (22, 29))


class DraftOutcomes(unittest.TestCase):
    def test_restart_rechecks_original_publication_and_includes_preparation(self):
        from tools.performance import draft_deploy

        owner = Mock()
        admission = {"publication": "p", "componentDigest": "component"}
        record = {}
        with patch.object(draft_deploy.helper, "client", return_value=(owner.operator, None)), \
                patch.object(draft_deploy.transaction_profile, "ensure_prepared", owner.prepare), \
                patch.object(draft_deploy.time, "monotonic_ns", side_effect=[10, 30, 70]):
            draft_deploy.restart(owner.draft, admission, record)
        self.assertEqual(owner.mock_calls, [call.draft.call("down"), call.draft.call("up"),
                                            call.prepare(owner.operator, admission)])
        self.assertEqual(record, {"restartNs": 60, "restartPreparationNs": 40})

    def test_refused_preparation_cannot_report_a_successful_restart(self):
        from tools.performance import draft_deploy

        draft, record = Mock(), {}
        with patch.object(draft_deploy.helper, "client", return_value=(Mock(), None)), \
                patch.object(draft_deploy.transaction_profile, "ensure_prepared",
                             side_effect=DevError("transaction-test-publication-unavailable")):
            with self.assertRaises(DevError):
                draft_deploy.restart(draft, {}, record)
        self.assertEqual(record, {})
        self.assertEqual(draft.call.call_args_list, [call("down"), call("up")])

    def test_receipt_offsets_are_correlated_by_owner_and_effect(self):
        record = originals()[0]
        record["commit"]["committedAtUnixMillis"] = "500"
        rows = [dict(commandId="c1", effectId=name, dispatchAttempt=i, occurredAtUnixMillis=str(500 + i))
                for i, name in enumerate(("event", "web"), start=1)]
        self.assertEqual(delivery([record], rows), [{"attempts": 1, "commitToRecordMillis": 1},
                                                  {"attempts": 2, "commitToRecordMillis": 2}])
        rows[0]["commandId"] = "c2"
        with self.assertRaises(DevError):
            delivery([record], rows)

    def test_clients_wait_after_the_executor_delivers_each_edit(self):
        from unittest.mock import patch
        from tools.performance import draft_race

        events = []

        class Line:
            def wait(self, *, timeout):
                events.append(("wait", timeout))

        class Client:
            def edit(self, key, *, units):
                events.append((key, units))
                return "submitted"

        with patch.object(draft_race, "_start_line", None):
            draft_race._ready(Line())
            self.assertEqual(events, [])
            start, end, result = draft_race._edit(Client(), 1)
        self.assertEqual(events, [("wait", 30), (KEYS[1], 10)])
        self.assertGreaterEqual(end, start)
        self.assertEqual(result, "submitted")

    def test_only_one_settled_winner(self):
        rows = originals()
        self.assertEqual(settled(answers(rows), rows), 0)
        rows.reverse()
        for row, key in zip(rows, KEYS):
            row["key"]["clientKey"] = key
        self.assertEqual(settled(answers(rows[::-1])[::-1], rows), 1)

    def test_replay_wrong_identity_lost_proof_and_second_success_fail(self):
        rows = originals()
        for mutation in ("duplicate", "changed", "proof", "both", "error"):
            delivered = answers(rows)
            if mutation == "duplicate":
                delivered[0]["data"]["replayed"] = True
            elif mutation == "changed":
                delivered[0]["data"]["command"]["commandId"] = "elsewhere"
            elif mutation == "proof":
                del delivered[1]["data"]["command"]["provenAbort"]
            elif mutation == "error":
                delivered[1]["error"]["code"] = "unavailable"
            else:
                delivered[1]["category"] = "success"
            with self.subTest(mutation=mutation), self.assertRaises(DevError):
                settled(delivered, rows)

    def test_rejection_cannot_commit(self):
        rows = originals()
        receipt = summarize({**rows[1], "outcome": REJECTED, "provenAbort": None})
        rejected(receipt)
        with self.assertRaises(DevError):
            rejected({**receipt, "effectIds": ["stray"]})


class Broker:
    def qualification(self):
        return "generation-one"

    def request(self, method, request):
        if method == "$JS.API.STREAM.INFO.DURABLE":
            return {"state": {"messages": 2, "last_seq": 2}}
        number = request["seq"]
        header = f"NATS/1.0\r\nNats-Msg-Id: lsf-effect-event-{number}\r\n\r\n".encode()
        return {"message": {"subject": "lsf.deferred.allowed", "seq": number,
                            "hdrs": base64.b64encode(header), "data": base64.b64encode(b"draft-change-v1:alice")}}


class DraftDestinations(unittest.TestCase):
    def test_correlates_each_command_even_if_total_counts_match(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "current-recipient-observation.json").write_text(json.dumps({
                "posts": 2, "mutations": 2, "retainedRecords": 2, "duplicatePosts": 0}))
            for i in (1, 2):
                key = "lsf-effect-web-" + str(i)
                (folder / (key + ".json")).write_text(json.dumps({"idempotencyKey": key,
                    "payloadBase64": base64.b64encode(b"draft-change-v1:alice").decode()}))
            rows = [{"effectIds": [f"event-{i}", f"web-{i}"]} for i in (1, 2)]
            verify_recipients(Broker(), folder, "generation-one", rows)
            with self.assertRaises(DevError):
                verify_recipients(Broker(), folder, "generation-one", rows * 2)
            with self.assertRaises(DevError):
                verify_recipients(Broker(), folder, "generation-one", [rows[0], rows[0]])
            with self.assertRaises(DevError):
                verify_recipients(Broker(), folder, "generation-two", rows)


if __name__ == "__main__":
    unittest.main()
