"""Cross-publication checks require separate operator intent and original identity."""
import copy
import json
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from tools import stateful_reference_rollout as rollout
from tools.java_transaction_qualification import http as web


def plans():
    return [{"entities": {"alice": {"publication": str(index), "resultPolicy": "shared"},
                          "bob": {"resultPolicy": "other"}}} for index in range(6)]


def users():
    return [{"subject": "alice", "token": "a" * 24, "rotatedToken": "r" * 24},
            {"subject": "bob", "token": "b" * 24}]


class RolloutTests(unittest.TestCase):
    def test_explicit_scope_independent_of_physical_publication(self):
        original = users()
        self.assertEqual(rollout.scope(plans(), original)[0]["token"], "r" * 24)
        self.assertEqual(original, users())
        for entity, name, value in (("alice", "publication", "1"), ("alice", "resultPolicy", "different"),
                                    ("bob", "resultPolicy", "shared")):
            matrix = plans()
            matrix[0]["entities"][entity][name] = value
            with self.assertRaisesRegex(ValueError, "shared-result-scope"):
                rollout.scope(matrix, users())
        original[0]["rotatedToken"] = original[1]["token"]
        with self.assertRaisesRegex(ValueError, "rotation"):
            rollout.scope(plans(), original)

    def test_receipt_must_keep_all_original_identifiers_and_must_not_include_a_body(self):
        original = dict.fromkeys(web.FIELDS)
        original.update({"command-id": "fixed", "attempt-id": "1", "effect-ids": ["one", "two"],
                         "result": {"field": 1}, "representation": "application-result", "disposition": "committed"})
        retained = dict(original, result=None, representation="receipt-only")
        rollout.replay(original, retained, True)
        rollout.replay(original, copy.deepcopy(original), False)
        for key, value in (("attempt-id", "2"), ("result", original["result"]), ("command-id", None),
                           ("effect-ids", ["two"]), ("disposition", "rejected"), ("result-expires-at", "1")):
            with self.assertRaisesRegex(ValueError, "expired-receipt"):
                rollout.replay(original, {**retained, key: value}, True)
        with self.assertRaises(ValueError):
            rollout.replay(original, retained, False)

    def test_pending_effect_has_no_session_data_or_application_body(self):
        effect = {"effect-id": "original", "dispatch-attempt": 0, "disposition": "pending"}
        value = dict.fromkeys(web.FIELDS)
        value.update({"profile": "transaction-http-v1", "representation": "effect-status",
                      "effect-ids": [], "disposition": "effect", "effect": effect})
        reply = {"status": 200, "body": json.dumps(value).encode(),
                 "headers": [("Cache-Control", "no-store"), ("Content-Type", web.RESULT_MEDIA)]}
        rollout.pending(reply, "original")
        for changed in (dict(value, result="foreign"), dict(value, effect=dict(effect, disposition="uncertain")),
                        dict(value, effect={**effect, "dispatch-attempt": False})):
            with self.assertRaisesRegex(ValueError, "original-pending"):
                rollout.pending(dict(reply, body=json.dumps(changed).encode()), "original")
        with self.assertRaises(ValueError):
            rollout.pending(reply, "different")
        reply["headers"].append(("Set-Cookie", "unexpected"))
        with self.assertRaisesRegex(ValueError, "effect-header"):
            rollout.pending(reply, "original")

    def test_refusals_do_not_return_a_receipt_or_replay_a_cookie(self):
        reply = {"status": 403, "headers": [], "body": b""}
        rollout.redacted(reply, 403)
        for changed in (dict(reply, status=404), dict(reply, body=b"secret"), dict(reply, headers=[("set-cookie", "")])):
            with self.assertRaisesRegex(ValueError, "expected-redacted"):
                rollout.redacted(changed, 403)

    def test_pause_must_be_confirmed_and_drained_before_any_edit(self):
        client = SimpleNamespace(deadline=time.monotonic() + 90, directory=None)
        campaign = rollout.Rollout(client, plans(), users())
        empty = {"paused": False, "pendingControl": False, "pendingEffects": "0"}
        with patch.object(rollout.dispatch, "inspect_dispatcher", return_value=empty), \
                patch.object(rollout.dispatch, "control_dispatcher") as pause, \
                patch.object(rollout, "held", side_effect=ValueError("drain failed")) as held:
            with self.assertRaisesRegex(ValueError, "drain failed"):
                campaign.seed(None)
            self.assertEqual(pause.call_args.args[1], "pause")
            self.assertIsInstance(client.evidence, rollout.Controls)
            held.assert_called_once_with(client, 0)
            self.assertEqual(campaign.writer.http.requests, 0)

    def test_schedule_must_not_skip_or_reissue_an_exchange(self):
        campaign = rollout.Rollout(SimpleNamespace(deadline=time.monotonic() + 90), plans(), users())
        campaign.writer.http.requests = 42
        campaign.rotated.http.requests = 84
        self.assertEqual(campaign.totals()["requests"], 126)
        for delta in (-1, 1):
            campaign.rotated.http.requests = 84 + delta
            with self.assertRaisesRegex(ValueError, "bounded-requests"):
                campaign.totals()
