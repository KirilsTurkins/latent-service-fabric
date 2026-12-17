"""Check saturation accounting and forbid hidden replays by the measured driver."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from tools import stateful_reference_pressure as pressure
from tools.phase2_operator_process import WorkflowError
from tools.tests.test_stateful_reference_metrics import query, users


def full():
    return {"commandCount": "26", "pendingEffectCount": "52",
            "quota": {"effectRows": "96", "resultRows": "64", "effectBytes": "4194304", "recoveryBytes": "1048576"}}


class Backlog(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.campaign = pressure.Pressure(users(), time.monotonic() + 30, self.directory)

    def test_limit_is_exact_and_keeps_each_command_pair(self):
        pressure.check_state(full(), 26)
        for changes in ({"commandCount": "27"}, {"pendingEffectCount": "51"},
                        {"quota": {**full()["quota"], "effectRows": "97"}}):
            with self.assertRaises(WorkflowError):
                pressure.check_state({**full(), **changes}, 26)

    def test_idle_workers_cannot_conceal_held_claim_or_other_delivery(self):
        observation = {key: "0" for key in pressure.dispatch.COUNTERS}
        observation["pendingEffects"] = "52"
        with patch.object(pressure.dispatch, "drained_dispatcher", return_value=observation):
            self.assertEqual(pressure.held(None, 52)["pendingEffects"], 52)
            for field in ("claims", "pendingEffects", "dispatchingEffects", "uncertainEffects",
                          "blockedEffects", "deadLetterEffects"):
                with self.subTest(field=field), patch.dict(observation, {field: "1"}), self.assertRaises(WorkflowError):
                    pressure.held(None, 52)

    def test_unknown_edit_is_saved_once_and_never_resubmitted(self):
        transport = self.campaign.workload.http
        transport.request = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.campaign.commit("bob", (0, 0, "absent"), 0)
        transport.request.assert_called_once()
        args, keywords = transport.request.call_args
        self.assertEqual(args, ("POST", "/drafts/bob/edit"))
        self.assertEqual(json.loads(keywords["body"])[0]["draft-id"], "bob")
        original = json.loads((self.directory / "bob-0-request.json").read_bytes())
        self.assertEqual(original["clientKey"], dict(keywords["headers"])["Idempotency-Key"])
        self.assertFalse(self.campaign.commands)

    def test_alice_result_cannot_satisfy_bob_read(self):
        with patch.object(self.campaign.workload, "call", return_value=(query(), 5)) as call:
            with self.assertRaisesRegex(ValueError, "draft-query-view"):
                self.campaign.workload.query("bob")
            call.assert_called_once_with("query?input=WyJib2IiXQ", 200, subject="bob", entity="bob")

    def test_duplicate_effect_fails_before_read(self):
        self.campaign.effects.add("prior")
        outcome = {"disposition": "committed", "effect-ids": ["prior", "other"], "command-id": "different"}
        with patch.object(self.campaign.workload, "call", return_value=(outcome, 9)) as call:
            with self.assertRaisesRegex(WorkflowError, "new-effect-pair"):
                self.campaign.commit("alice", (0, 0, "absent"), 0)
            call.assert_called_once()

    def test_full_namespace_keeps_abort_fence_and_unchanged_draft(self):
        current = (26, 36, "key")
        writer = self.campaign.workload
        aborted = {"command-id": "last", "attempt-id": "1", "disposition": "aborted",
                   "effect-ids": [], "abort-fence": {"owner-fence": "exact"}}
        for change, draft in (({}, current), ({"abort-fence": None}, current), ({}, (27, 99, "new"))):
            answers = [(aborted, 1), ({**aborted, **change}, 2)]
            with self.subTest(change=change, draft=draft), \
                    patch.object(writer, "call", side_effect=answers) as calls, \
                    patch.object(writer, "query", return_value=(draft, 3)), \
                    patch.object(pressure, "namespace", return_value={**full(), "commandCount": "27"}), \
                    patch.object(pressure, "write_json"):
                if not change and draft == current:
                    self.assertTrue(self.campaign.overflow(None, None, current)["sameDraft"])
                else:
                    with self.assertRaises(WorkflowError):
                        self.campaign.overflow(None, None, current)
                self.assertEqual([call.args for call in calls.call_args_list], [("edit", 409), ("result", 409)])

    def test_capacity_needs_correct_namespace_accounting_and_physical_retirement(self):
        from tools.stateful_reference_capacity import charges
        backend = Mock(entity="alice")
        reply = {"schemaVersion": "latent.native-transaction-recovery.v2", "operationSucceeded": True,
                 "failure": None, "catalogsRetired": True, "retirement": {
                     "clean": True, "physicallyRetired": True, "liveWorkers": 0, "acceptedJobs": 0, "threadsJoined": 4},
                 "result": {"action": "inspect-retained-capacity", "tenant": "examples",
                            "namespace": "order-drafts-alice", "incarnation": 1,
                            "retainedCapacity": {"status": "accounted", "resultRows": {"used": 27},
                                                 "effectRows": {"used": 52}, "effectBytes": {
                                                     "limit": 4194304, "used": 4085276, "remaining": 109028}}}}

        def sample():
            return charges(json.dumps(reply).encode(), backend, 26, 1)

        self.assertEqual(sample(), reply["result"])
        for owner, field, changed in ((reply["retirement"], "liveWorkers", 1),
                                      (reply["result"], "namespace", "order-drafts-bob"),
                                      (reply["result"]["retainedCapacity"]["effectBytes"], "used", 1092)):
            with self.subTest(field=field), patch.dict(owner, {field: changed}), self.assertRaises((WorkflowError, ValueError)):
                sample()

    def test_byte_budget_stops_before_row_limit(self):
        self.assertEqual(pressure.COMMITS, 26)
        free = pressure.EFFECT_BYTES - pressure.EFFECTS * pressure.RESERVED_PER_EFFECT
        self.assertLess(free, pressure.RESERVED_PER_EFFECT * 2)
        self.assertGreaterEqual(free, 0)
