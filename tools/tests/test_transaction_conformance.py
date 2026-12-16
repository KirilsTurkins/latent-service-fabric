"""Cross-run comparison must not promote a failed, changed, or unrelated input."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from tools import transaction_conformance as check
from tools.java_transaction_qualification.evidence import Evidence, encoded
from tools.stateful_reference_conductor import digest


def sha(n):
    return digest(str(n).encode())


class Campaign(unittest.TestCase):
    def completed(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        store = Evidence(root / "evidence")
        for stage in check.PROFILES["precommit"][2].split():
            store.passed(stage, {"checked": True})
        inventory = store.summary()
        record = store.record("inventory", inventory)
        result = {"evidenceInventory": record, "trust": "ephemeral-native-package-test-only",
                  "sourceIdentityKind": "supplied-build-identity", "cliProcesses": 2,
                  "measuredCases": inventory["cases"]}
        return root, result

    def test_cancellation_before_payload_requires_actual_absence_and_same_view(self):
        missing = {"schemaVersion": "latent.cli.result.v1", "command": "transaction lookup",
                   "data": {}, "category": "not-found", "requestDispatched": True, "outcomeKnown": True,
                   "error": {"code": "not-found", "message": "The platform reported a failure.",
                             "retryable": False, "details": []}}
        row = {"clientKey": "go-sdk-before-commit", "localOutcome": "CANCELLED_COMMIT_UNKNOWN",
               "commands": "5", "pending": "3", "lookup": missing,
               "before": {"some": [0, 255]}, "after": {"some": [0, 255]}}
        self.assertEqual(check.held_command("go", row, "00ff")["lookup"], "not-found")
        for changed in (dict(row, lookup=dict(missing, requestDispatched=False)), dict(row, commands="6"),
                        dict(row, after={"some": [0]}), dict(row, pending="4"),
                        dict(row, clientKey="go-sdk-lost-response"), dict(row, lookup=dict(missing, category="busy"))):
            with self.assertRaises(ValueError):
                check.held_command("go", changed, "00ff")

    def test_completed_observations_are_read_only(self):
        root, result = self.completed()
        expected = {key: {"checked": True} for key in result["measuredCases"]}
        self.assertEqual(check.observations("precommit", root, result), expected)
        self.assertEqual(check.observations("precommit", root, result), expected)
        with self.assertRaises(ValueError):
            check.observations("pending", root, result)
        result["measuredCases"].pop()
        with self.assertRaises(ValueError):
            check.observations("precommit", root, result)

    def test_a_case_or_unlisted_file_disqualifies_changed_inventory(self):
        for path in ("inventory.json", "case-actual-precommit-crash-recovery.json", "other.json"):
            with self.subTest(path=path):
                root, result = self.completed()
                (root / "evidence" / path).write_bytes(b"{}")
                with self.assertRaises(ValueError):
                    check.observations("precommit", root, result)

    def test_consistent_bytes_are_not_enough_for_a_failed_observation(self):
        root, result = self.completed()
        path = root / "evidence"
        inventory = check.decode((path / "inventory.json").read_bytes())
        changed = encoded({"passed": False, "observed": {}})
        entry = inventory["files"][0]
        (path / entry["path"]).write_bytes(changed)
        inventory["bytes"] += len(changed) - entry["bytes"]
        entry.update(bytes=len(changed), digest=digest(changed))
        raw = encoded(inventory)
        result["evidenceInventory"].update(bytes=len(raw), digest=digest(raw))
        (path / "inventory.json").write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "case-result"):
            check.observations("precommit", root, result)

    def test_client_requires_the_exact_values_guest(self):
        selected = {}
        value = {"variant": "put-once-values", "componentDigest": sha(1), "companionDigest": sha(2),
                 "sourceDigest": sha(3), "hostAbiDigest": sha(4), "requirementsDigest": sha(5),
                 "compilerSource": "a" * 40, "signedNodeExecutionQualified": False}
        result = {"input": value, "compilerSourceCommit": value["compilerSource"]}
        check.components("values", result, sha(4), selected)
        check.components("external", result, sha(4), selected)
        for key in ("componentDigest", "companionDigest", "hostAbiDigest", "sourceDigest", "requirementsDigest"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.components("external", dict(result, input=dict(value, **{key: sha(8)})), sha(4), selected)

    def test_delivery_matches_the_original_authorized_attempt_and_remote_record(self):
        effect = {"commandId": "c", "commandAttemptId": "a", "effectId": "2" * 64, "dispatchAttempt": 0,
                  "disposition": "EFFECT_DISPOSITION_PENDING", "providerReceipt": None}
        held = {"command": {"key": {"clientKey": "held-v1"}, "outcome": "COMMAND_OUTCOME_COMMITTED",
                            "commandId": "c", "attemptId": "a", "commit": {"effectIds": [effect["effectId"]]}},
                "effect": effect}
        sent = dict(effect, disposition="EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED",
                    dispatchAttempt=1, providerReceipt="receipt")
        remote = {"idempotencyKey": "lsf-effect-" + effect["effectId"]}
        delivery = {"remote": remote, "effect": sent}
        self.assertEqual(check.migrated_delivery(held, delivery, "held-v1"), effect["effectId"])
        for row, field, value in ((sent, "commandAttemptId", "other"), (sent, "dispatchAttempt", 2),
                                  (remote, "idempotencyKey", "lsf-effect-" + "0" * 64),
                                  (effect, "dispatchAttempt", 1), (held["command"]["commit"], "effectIds", [])):
            with self.subTest(field=field):
                original, row[field] = row[field], value
                with self.assertRaisesRegex(ValueError, "migrated-effect"):
                    check.migrated_delivery(held, delivery, "held-v1")
                row[field] = original

    def test_child_cannot_claim_execution_or_rollback(self):
        result = {"signedGuestExecutionQualified": False, "strictChildDenialQualified": False,
                  "postStageRollbackQualified": False, "cliProcesses": 0,
                  "commands": [{"stage": stage, "exitCode": 0} for stage in
                               ("forbidden-child-contracts", "child-import-check")],
                  "refusal": {"schemaVersion": "latent.java.child-import-refusal.v1",
                              "contract": "latent:service/invoke@0.1.0", "path": "$.imports[3]",
                              "code": "unsupported-transaction-host-import", "manifestDigest": sha(1)}}
        check.admission(result)
        for key in ("signedGuestExecutionQualified", "strictChildDenialQualified", "postStageRollbackQualified"):
            with self.assertRaises(ValueError):
                check.admission(dict(result, **{key: True}))
        result["refusal"]["path"] = "$.imports[0]"
        with self.assertRaises(ValueError):
            check.admission(result)


class Settlement(unittest.TestCase):
    def setUp(self):
        self.ids = {"pauses": set(range(6)), "commands": set(range(12)), "effects": {sha(n)[7:] for n in range(6)}}
        self.records = {sha(n)[7:]: {"sequence": n + 1, "idempotencyKey": "lsf-effect-" + sha(n)[7:],
                                     "endpointIncarnation": "local"} for n in range(7)}
        self.stopped = {"listenerClosed": True, "endpointIncarnation": "local", "activeConnections": 0,
                        "posts": 7, "mutations": 7, "retainedRecords": 7, "duplicatePosts": 0}
        self.retired = {"recipient": {"record": self.stopped, "reaped": True},
                        "nodeSessions": [{"reaped": True, "record": {"clean": True, "event": "stopped"}}
                                         for _ in range(6)]}
        dispatch = {k + "Effects": "0" for k in ("accepted", "blocked", "deadLetter", "dispatching",
                                                  "pending", "uncertain")}
        self.cases = {"values-physical-retirement": self.retired,
                      "external-effect-acceptance": {"receipts": self.records, "dispatcher": dispatch}}

    def test_distinct_owners_and_original_commands(self):
        check.settlement(self.cases, self.ids, "local")
        for key in self.ids:
            ids = deepcopy(self.ids)
            ids[key].pop()
            with self.assertRaises(ValueError):
                check.settlement(self.cases, ids, "local")
        self.ids["effects"].pop()
        self.ids["effects"].add(sha(8)[7:])
        with self.assertRaises(ValueError):
            check.settlement(self.cases, self.ids, "local")

    def test_changed_recipient_or_lingering_work_fails(self):
        for target, key, bad in ((self.records[sha(0)[7:]], "endpointIncarnation", "other"),
                                 (self.records[sha(0)[7:]], "sequence", 2),
                                 (self.records[sha(0)[7:]], "idempotencyKey", "wrong"),
                                 (self.stopped, "duplicatePosts", 1), (self.stopped, "posts", 8),
                                 (self.retired["nodeSessions"][2], "reaped", False),
                                 (self.cases["external-effect-acceptance"]["dispatcher"], "pendingEffects", "1")):
            saved, target[key] = target[key], bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.settlement(self.cases, self.ids, "local")
            target[key] = saved


if __name__ == "__main__":
    unittest.main()
