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
        stopped = dict(row, clientKey="go-sdk-shutdown", localOutcome="SHUTDOWN_COMMIT_UNKNOWN")
        self.assertEqual(check.held_command("go", stopped, "00ff", shutdown=True)["lookup"], "not-found")
        for changed in (row, dict(stopped, clientKey=row["clientKey"]), dict(stopped, localOutcome=row["localOutcome"])):
            with self.assertRaises(ValueError):
                check.held_command("go", changed, "00ff", shutdown=True)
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


class NativeCI(unittest.TestCase):
    def test_require_the_named_binary_a_real_pass_and_a_completed_suite(self):
        from tools.transaction_ci import cases, passed
        groups, _ = cases()
        self.assertEqual({row['criterion'] for row in groups}, {*range(1, 9), *range(15, 21)})
        checked = {name for row in groups for name in row['tests']}
        self.assertGreaterEqual(len(checked), 100)
        selected = {'latent_state::model::conflict'}
        start = '     Running unittests src/lib.rs (target/debug/deps/latent_state-0102030405060708)'
        ok = 'test model::conflict ... ok'
        end = 'test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out'

        def observe(*lines):
            data = ''.join('2026-01-02T03:04:05.0000000Z ' + line + '\n' for line in lines)
            return passed(data.encode(), selected)

        self.assertEqual(observe('\x1b[32m' + start + '\x1b[0m', ok, end), {'latent_state::model::conflict': 2})
        for lines in ((start, ok), (start, ok, end.replace('ok.', 'FAILED.')),
                      (start.replace('latent_state', 'other'), ok, end),
                      (start, '  "logTail": "' + ok + '"', end), (start, ok.replace('ok', 'ignored'), end)):
            with self.subTest(lines=lines):
                self.assertEqual(observe(*lines), {})


class Distribution(unittest.TestCase):
    def test_build_rejects_mixed_components_profiles_and_absent_measurements(self):
        from tools import transaction_build_matrix as matrix

        cost = {key: 1 for key in matrix.TIMERS}
        measured = {phase: cost for phase in ("sourceToPackage", "unchangedVerification", "signing")}
        value = {"outsideCheckout": True, "cacheHit": True, "authorPathIncludesSpacesAndUnicode": True,
                 "portable": "unsupported", "nodeQualified": False, "signedComponent": sha(1),
                 "signedCompanion": sha(2), "signedPackage": sha(3), "testSigner": sha(4),
                 "buildHost": {"platform": "linux-x86_64", **measured},
                 "build": {"schemaVersion": "latent.dev.build.v1", "hostAbi": matrix.TRANSACTION_HOST_ABI,
                           "host": "linux-x86_64", "target": "wasm-component", "authority": "observed-local-build",
                           "packager": sha(5), "template": {"ownerIssue": matrix.LANGUAGES["rust"],
                           "revision": "a" * 40, "sha256": sha(6)}, "buildKey": sha(7), "recipe": sha(8),
                           "source": sha(9), "toolInventory": sha(10),
                           "artifacts": {"component": sha(1), "transactionBinding": sha(2)},
                           "package": {"kind": "capsule", "packageDigest": sha(11), "componentDigest": sha(1),
                                       "executionAuthorized": False, "trustEvaluated": False}}}
        def verify(row):
            return matrix.template(row, "rust", "a" * 40, sha(5))
        self.assertEqual(verify(value)["buildHost"], measured)
        for change in ({"signedComponent": sha(5)}, {"signedCompanion": sha(8)}, {"nodeQualified": True},
                       {"build": dict(value["build"], hostAbi="stateless")}, {"portable": "passed"},
                       {"buildHost": dict(value["buildHost"], signing=dict(cost, wallNs=False))}):
            with self.subTest(field=list(change)), self.assertRaises(ValueError):
                verify({**value, **change})

    def test_installed_application_rejects_changed_toolchain_or_event(self):
        from tools import transaction_installed_matrix as matrix

        source = "e" * 40
        template = {"template": sha(2), "toolInventory": sha(3)}
        builds = {"checkout": source, "languages": {"go": {
            "toolBundle": sha(1), "templates": {"transactional-aggregate": template}}}}
        install = {"sourceCommit": source, "version": "version", "profile": "local-experimental-v1",
                   "releaseManifestSha256": sha(8), "archiveSha256": sha(9)}
        tools = {"publisherAuthenticated": True, "language": "go", "sourceCommit": source,
                 "hostAbi": matrix.TRANSACTION_HOST_ABI, "bundle": sha(1)[7:], "version": "version"}
        build = {"hostAbi": matrix.TRANSACTION_HOST_ABI, "template": {"revision": source, "sha256": sha(2)},
                 "toolInventory": sha(3), "artifacts": {"component": sha(4)}, "source": sha(5), "packager": sha(6)}
        original = {"accepted": {"sequence": 1, "effectId": "effect", "payloadSha256": sha(7)},
                    "commandId": "command", "attemptId": "attempt"}
        value = {"language": "go", "passed": True, "target": "direct", "tools": tools, "installation": install,
                 "installedOperator": False,
                 "build": build, "publication": {"publication": "p", "deployed": False, "componentDigest": sha(4)},
                 "activation": {"publication": "p", "activated": True}, "namespace": {"audited": True},
                 "management": {"node": "same", "state": "ready"}, "active": {"node": "same", "state": "ready"},
                 "afterCreate": {"node": "same", "state": "stopped", "reaped": True,
                                 "cleanShutdown": True, "dataRetained": True},
                 "retained": {**original, "publication": "p", "retainedCount": "1"},
                 "discarded": {**original, "applications": 1, "commit": {"effectIds": ["effect"]}},
                 "originalSource": sha(10), "preservedSource": sha(11), "watchExercised": True,
                 "failedEdit": {"path": "app/src/main.go", "phase": "build", "uncertain": False,
                                "code": "guest-build-failed-last-deployment-retained"},
                 "editedComponent": sha(12), "correctedBuild": "third",
                 "purge": {"state": "purged"}, "retirement": {"peerRetired": True}}
        value["finalDown"] = value["afterCreate"]
        value["afterEditRestart"] = value["afterEdit"] = {**value["retained"], "afterEdit": True}
        value.update({name: {"status": "passed"} for name in ("firstRead", "rejected", "freshRead")})
        value.update({name: {"publication": "p"} for name in ("review", "authority", "deployment")})
        def verify(row):
            return matrix.application(row, builds, "go", "direct")
        self.assertEqual(verify(value)["runtime"], sha(9))
        self.assertEqual(verify(value)["editedComponent"], sha(12))
        for change in ({"tools": dict(tools, bundle=sha(11)[7:])}, {"build": dict(build, toolInventory=sha(12))},
                       {"afterCreate": dict(value["afterCreate"], dataRetained=False)},
                       {"active": dict(value["active"], node="another")},
                       {"discarded": dict(value["discarded"], applications=2)}, {"watchExercised": False},
                       {"failedEdit": dict(value["failedEdit"], uncertain=True)},
                       {"failedEdit": dict(value["failedEdit"], path="app/src/lib.rs")},
                       {"afterEditRestart": dict(value["afterEdit"], retainedCount="2")},
                       {"editedComponent": sha(4)}, {"correctedBuild": ""},
                       {"retained": dict(value["retained"], attemptId="other")}, {"preservedSource": sha(10)}):
            with self.subTest(field=list(change)), self.assertRaises(ValueError):
                verify({**value, **change})

    def test_decisions_require_the_original_attempt_and_matching_acknowledgement(self):
        from tools.transaction_installed_matrix import checked_decisions
        rejected = {"disposition": "COMMAND_OUTCOME_REJECTED", "applicationStateCommitted": False,
                    "clientKey": "first", "commandId": "c1", "attemptId": "a1", "receiptId": None, "effectIds": []}
        committed = {"disposition": "COMMAND_OUTCOME_COMMITTED", "applicationStateCommitted": True,
                     "clientKey": "second", "commandId": "c2", "attemptId": "a2", "receiptId": "r2", "effectIds": ["e"]}
        value = {"installedOperator": True, "rejected": {"transactionCommand": rejected},
                 "discarded": {"operation": "second", "commit": committed, "commandId": "c2", "attemptId": "a2"},
                 "originalOutcomes": {"rejected": rejected, "committed": committed,
                                      "wrongEffect": "transaction-status-effect-not-in-original-commit"},
                 "observedEffect": {"effectId": "e", "dispatchAttempt": 1,
                                    "disposition": "EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED"}}
        self.assertTrue(checked_decisions(value))
        for change in ({"rejected": dict(rejected, receiptId="new")}, {"committed": dict(committed, attemptId="other")},
                       {"wrongEffect": "effect-missing"}, {"committed": dict(committed, effectIds=["other"])}):
            with self.assertRaises(ValueError):
                checked_decisions(dict(value, originalOutcomes={**value["originalOutcomes"], **change}))
        with self.assertRaises(ValueError):
            checked_decisions(dict(value, observedEffect=dict(value["observedEffect"], dispatchAttempt=2)))

    def test_wsl_portable_boundary_rejects_an_unrelated_component_or_fallback(self):
        from tools.transaction_installed_matrix import portable_refusal
        artifacts = {"component": sha(1), "capsule": sha(2), "contracts": sha(3)}
        files = {key: {"sha256": value} for key, value in artifacts.items()}
        refused = {"code": "portable-transaction-profile-not-qualified", "uncertain": False}
        export = {"source": "exact-owned-build-read-only-export", "files": files}
        boundary = {"export": export, "refusal": refused, "bundle": "win"}
        def check(**changes):
            return portable_refusal({"target": "wsl", "build": {"artifacts": artifacts},
                                     "portableBoundary": {**boundary, **changes}}, {"bundle": "win"})
        self.assertEqual(check(), refused["code"])
        for change in ({"export": dict(export, files=dict(files, component={"sha256": sha(4)}))},
                       {"export": dict(export, files={"component": files["component"]})}, {"bundle": "other"},
                       {"refusal": dict(refused, uncertain=True)}, {"refusal": dict(refused, code="invalid-project")}):
            with self.assertRaises(ValueError):
                check(**change)

    def test_windows_cost_never_attributes_a_guest_or_missing_process_to_the_frontend(self):
        from tools.transaction_installed_matrix import windows_cost
        sample = {"available": True, "scope": "windows-direct-process", "user100ns": 8, "system100ns": 4}
        result = windows_cost([{"windowsProcess": sample}, {}, {"windowsProcess": {"available": False}}])
        self.assertEqual((result["processes"], result["user100ns"], result["memorySamples"]), (1, 8, 0))
        with self.assertRaises(ValueError):
            windows_cost([{"windowsProcess": dict(sample, scope="linux-guest")}])


class RecoveryCosts(unittest.TestCase):
    @staticmethod
    def records(action="restore", **changes):
        outcome = {"action": action, "snapshotDigest": sha(7), "importedRows": "13",
                   "pausedForReconciliation": True}
        result = {"schemaVersion": "latent.native-transaction-recovery.v2",
                  "operationSucceeded": True, "result": outcome, "failure": None,
                  "retirement": {"clean": True, "physicallyRetired": True, "threadsJoined": 4,
                                 "liveWorkers": 0, "acceptedJobs": 0}, "catalogsRetired": True}
        raw = encoded({**result, **changes})
        process = {"reaped": True, "exitStatus": 0, "stdout": {"digest": digest(raw), "bytes": len(raw)},
                   "recoveryInterval": {"wallNs": 43000000,
                                        "waitedChildren": dict.fromkeys(check.recovery_costs.COUNTERS, 2)}}
        return {".input": encoded({"request": {"action": action, "file": "private-path"}}),
                ".stdout": raw, "-process.json": encoded(process)}

    def test_only_retired_operations_are_measured_without_request_or_failure_text(self):
        sample = check.recovery_costs.sample
        restored = sample("restore", self.records())
        self.assertEqual((restored["importedRows"], restored["threadsJoined"], restored["wallNs"]), (13, 4, 43000000))
        self.assertNotIn("private-path", str(restored))
        refusal = self.records("stage-migration", operationSucceeded=False, result=None,
                               failure={"code": "unavailable", "message": "private", "retryable": False})
        failed = sample("refused", refusal)
        self.assertIs(failed["succeeded"], False)
        self.assertNotIn("private", str(failed))
        for action, files in [("restore", self.records(catalogsRetired=False)), ("stage-migration", refusal),
                              ("restore", self.records(retirement=None)), ("review", self.records()),
                              ("restore", self.records(result={"action": "restore", "snapshotDigest": sha(7),
                                                               "pausedForReconciliation": False, "importedRows": "13"}))]:
            with self.assertRaises(ValueError):
                sample(action, files)

    def test_historical_and_partial_campaigns_do_not_produce_zero_or_partial_costs(self):
        intervals = check.recovery_costs.Intervals()
        for ordinal in range(1, 13):
            intervals.observe(f"native-recovery-{ordinal:02d}-process.json", encoded({"reaped": True}))
        self.assertIsNone(intervals.summary("pending"))
        intervals.files[1] = self.records("inspect-namespace", result={
            "action": "inspect-namespace", "storeCapacity": {"observedFileBytes": 16384}})
        for name in ("terminal", "pending"):
            with self.assertRaises(ValueError):
                intervals.summary(name)

    def test_full_width_wire_counters_retain_exact_units(self):
        wire = check.recovery_costs.wire_count
        self.assertEqual(wire(str(2**64 - 1)), 2**64 - 1)
        for invalid in ("01", "+4", "0.5", str(2**64), True, 13):
            with self.assertRaises(ValueError):
                wire(invalid)

    def test_missing_reaping_and_changes_to_original_bytes_or_time_are_refused(self):
        for old, new in ((b'"reaped":true', b'"reaped":false'), (b'43000000', b'0'),
                         (b'"userMicros":2', b'"userMicros":true'), (b'"exitStatus":0', b'"exitStatus":1'),
                         (sha(7).encode(), sha(9).encode())):
            files = {k: v.replace(old, new) for k, v in self.records().items()}
            with self.assertRaises(ValueError):
                check.recovery_costs.sample("restore", files)


if __name__ == "__main__":
    unittest.main()
