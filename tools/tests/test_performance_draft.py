"""The installed experiment accepts a single business commit and correlated deliveries."""
import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest

from tools.dev_workflow.common import DevError
from tools.dev_workflow.node_transaction_command import ABORTED, COMMITTED, REJECTED, summarize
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


class DraftOutcomes(unittest.TestCase):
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
