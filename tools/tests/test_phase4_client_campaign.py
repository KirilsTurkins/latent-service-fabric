"""Cross-language recovery controls, without invoking an SDK or a test node."""
from __future__ import annotations

import base64
import copy
import io
import threading
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import phase4_client_management as operator
from tools import run_phase4_client_reply_loss as relay
from tools import phase4_client_campaign as campaign, phase4_client_probes as clients


def encoded(data):
    return {"encoding": "base64", "data": base64.b64encode(data).decode()}


def original(rejected=False):
    return {
        "commandId": "command", "attemptId": "1", "metadataDurable": True,
        "applicationStateCommitted": not rejected, "fingerprintSha256": encoded(b"x" * 32),
        "key": {"clientKey": "original", "operation": "update"}, "source": {"publicationId": "pub"},
        "outcome": "COMMAND_OUTCOME_REJECTED" if rejected else "COMMAND_OUTCOME_COMMITTED",
        "commit": None if rejected else {"receiptId": "receipt", "effectIds": ["one"],
                                         "committedVersion": encoded(b"version")},
        "retainedResult": ({"kind": "business-rejection", "value": {"payload": encoded(b"reason"), "code": "limit"}}
                           if rejected else {"kind": "success", "value": {"effectIds": ["one"]}}),
    }


class RequestBarrier(unittest.TestCase):
    PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"

    @staticmethod
    def frame(kind, payload, stream=1, flags=0):
        return len(payload).to_bytes(3, "big") + bytes((kind, flags)) + stream.to_bytes(4, "big") + payload

    def send(self, payload, ready=None):
        client = SimpleNamespace(makefile=lambda _: io.BytesIO(self.PREFACE + payload))
        sent = bytearray()
        node = SimpleNamespace(sendall=sent.extend, shutdown=lambda _: None)
        held, problems = threading.Event(), []
        relay.hold_request(client, node, problems, held, "rust-sdk-before-commit", ready=ready)
        return sent, held.is_set(), problems

    def test_fragmented_request_keeps_control_frames_and_no_application_bytes(self):
        message = b"rust-sdk-before-commit"
        data = b"\0" + len(message).to_bytes(4, "big") + message
        headers = self.frame(4, b"", 0) + self.frame(1, b"head", flags=4)
        control = self.frame(6, bytes(8), 0)
        reset = self.frame(3, bytes(4))
        sent, held, problems = self.send(headers + self.frame(0, data[:7]) + control
                                         + self.frame(0, data[7:], flags=1) + reset)
        self.assertFalse(problems)
        self.assertTrue(held)
        self.assertEqual(sent, self.PREFACE + headers + control + reset)

    def test_shutdown_only_starts_after_the_exact_unary_command_is_held(self):
        headers = self.frame(1, b"head", flags=4)
        with tempfile.TemporaryDirectory() as temporary:
            ready = Path(temporary) / "ready"
            for key in (b"other", b"rust-sdk-before-commit"):
                data = bytes([0]) + len(key).to_bytes(4, "big") + key
                _, held, _ = self.send(headers + self.frame(0, data, flags=1), ready)
                self.assertEqual(held, key == b"rust-sdk-before-commit")
                self.assertEqual(ready.exists(), held)

    def test_empty_end_stream_after_complete_body_preserves_the_connection(self):
        message = b"rust-sdk-before-commit"
        data = bytes([0]) + len(message).to_bytes(4, "big") + message
        headers = self.frame(1, b"head", flags=4)
        reset = self.frame(3, bytes(4))
        with tempfile.TemporaryDirectory() as temporary:
            ready = Path(temporary) / "ready"
            sent, held, problems = self.send(headers + self.frame(0, data)
                                             + self.frame(0, b"", flags=1) + reset, ready)
            self.assertTrue(ready.exists() and held)
            self.assertFalse(problems)
            self.assertEqual(sent, self.PREFACE + headers + reset)

    def test_invalid_or_unrelated_body_cannot_prove_precommit(self):
        headers = self.frame(1, b"head", flags=4)
        for payload in (self.frame(0, b"\0\0\0\0\1x"), self.frame(0, b"partial", flags=1),
                        self.frame(0, b"bogus", 3), self.frame(0, bytes(relay.MAX_FRAME + 1))):
            sent, held, problems = self.send(headers + payload)
            self.assertTrue(problems)
            self.assertFalse(held)
            self.assertEqual(sent, self.PREFACE + headers)


class OriginalTests(unittest.TestCase):
    def fields(self, command, rejected=False):
        return campaign.original_fields(command, "pub", "original", rejected=rejected)

    def test_exact_outcomes(self):
        accepted = self.fields(original())
        self.assertEqual((accepted["ORIGINAL_RECEIPT"], accepted["ORIGINAL_EFFECT"]), ("receipt", "one"))
        self.assertEqual(accepted["QUERY_MINIMUM_HEX"], b"version".hex())
        rejected = self.fields(original(True), True)
        self.assertEqual(rejected["REJECTION_PAYLOAD"], b"reason".hex())
        self.assertNotIn("ORIGINAL_RECEIPT", rejected)
        self.assertNotIn("ORIGINAL_EFFECT", rejected)

    def test_binding_and_state_are_required(self):
        changes = ({"source": {"publicationId": "other"}}, {"key": {"clientKey": "other"}},
                   {"metadataDurable": False}, {"applicationStateCommitted": None}, {"attemptId": ""},
                   {"fingerprintSha256": encoded(b"short")}, {"outcome": "COMMAND_OUTCOME_REJECTED"})
        for change in changes:
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                self.fields(original() | change)

    def test_rejection_cannot_alias_commit(self):
        with self.assertRaisesRegex(ValueError, "rejection-no-commit"):
            self.fields(original(True) | {"commit": original()["commit"]}, True)

    def test_effect_alias_and_copied_receipt(self):
        candidate = original()
        changed = copy.deepcopy(candidate)
        changed["commit"]["receiptId"] = "replacement"
        self.assertNotEqual(self.fields(candidate), self.fields(changed))
        candidate["retainedResult"]["value"]["effectIds"] = ["other"]
        with self.assertRaisesRegex(ValueError, "committed-effect"):
            self.fields(candidate)


class ClientProbeTests(unittest.TestCase):
    def test_closed_language_case_matrix(self):
        with tempfile.TemporaryDirectory() as name, patch.object(clients, "executable", side_effect=Path):
            root = Path(name)
            (root / "java-classpath").write_text("classes", encoding="utf-8")
            self.assertEqual(len(clients.LANGUAGES), 6)
            self.assertEqual(len(clients.CASES), 11)
            for language in clients.LANGUAGES:
                built = {case: clients.program(root, language, case)[1] for case in clients.CASES}
                self.assertEqual(built["pending"], built["management"])
                self.assertEqual(built["pending"], built["settled"])
                self.assertEqual(built["commit"], built["recover"])
                self.assertEqual(built["reject"], built["rejection"])
                self.assertEqual(built["reject"], built["conflict"])
                self.assertTrue(all(path.is_relative_to(root) for path in built.values()))

    def test_compiled_client_drift(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source = root / "sdk/typescript-client/dist/node/transaction.js"
            source.parent.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "missing-client-products"):
                clients.attributed_files(root, "typescript", (), {})
            source.write_bytes(b"before")
            baseline = clients.attributed_files(root, "typescript", (), {})
            source.write_bytes(b"after")
            self.assertNotEqual(baseline, clients.attributed_files(root, "typescript", (), {}))

    def test_cancellation_and_drop_are_distinct(self):
        client = SimpleNamespace(directory=Path.cwd(), deadline=time.monotonic() + 60)
        fields = {"ENDPOINT": "127.0.0.1:19092"}
        with patch.object(clients, "withhold", return_value="LOST_REJECTION_UNKNOWN") as proxy:
            for language in ("rust", "c", "go"):
                clients.invoke(Path.cwd(), client, language, "reject", fields)
                expected = "DROPPED_DISPATCH_UNKNOWN" if language == "rust" else "CANCELLED_DISPATCH_UNKNOWN"
                self.assertEqual(proxy.call_args.kwargs["required_marker"], expected)
            with self.assertRaisesRegex(ValueError, "unknown-outcome"):
                clients.invoke(Path.cwd(), client, "rust", "commit", fields)

    def test_unretired_or_duplicated_result_is_invalid(self):
        client = SimpleNamespace(directory=Path.cwd(), deadline=time.monotonic() + 60)
        for cleaned, count in ((False, 1), (True, 2), (True, 0)):
            result = SimpleNamespace(returncode=0, cleaned=cleaned, output=b"LOST_COMMIT_RECOVERED\n" * count)
            with patch.object(clients, "run_owned", return_value=result), self.assertRaises(ValueError):
                clients.invoke(Path.cwd(), client, "go", "recover", {})


class RetriedClients(unittest.TestCase):
    def test_exact_abort_history_and_original_attempt(self):
        def abort(n):
            fence = {"attemptId": str(n), "commandId": "command", "transactionId": str(n) * 64,
                     "ownerFence": encoded(bytes([n]) * 32)}
            return dict(original(True), attemptId=str(n), outcome="COMMAND_OUTCOME_ABORTED", provenAbort=fence,
                        retainedResult={"kind": "technical-failure"})
        first, next_attempt = abort(1), abort(2)
        def compare(value):
            return campaign.retry_history(first, value, "original", "pub")
        self.assertEqual(compare(next_attempt)["attempts"], ["1", "2"])
        for changed in (first, dict(next_attempt, metadataDurable=False), dict(next_attempt, provenAbort=None),
                        dict(next_attempt, commandId="other"), dict(next_attempt, fingerprintSha256=encoded(b"x")),
                        dict(next_attempt, fingerprintSha256=encoded(b"y" * 32)),
                        dict(next_attempt, provenAbort=dict(next_attempt["provenAbort"],
                                                          ownerFence=first["provenAbort"]["ownerFence"]))):
            with self.assertRaises(ValueError):
                compare(changed)

    def test_only_a_clean_complete_schedule_contributes_client_usage(self):
        from tools import phase4_client_metrics as metrics
        process = SimpleNamespace(cleaned=True, returncode=0, elapsed_ms=42, startup_ms=10, teardown_ms=5,
                                  reaped=0, child_usage={k: 1 for k in metrics.USAGE}, output=b"not published")
        rows = [metrics.sample(case, process) for case in metrics.SCHEDULE]
        totals = metrics.summarize(rows)
        self.assertEqual((totals["processes"], totals["userMicros"], totals["peakChildRssKiB"]), (18, 18, 1))
        self.assertEqual(totals["wallMicros"], 18 * 42000)
        for invalid in (rows[:-1], list(reversed(rows)), [dict(rows[0], majorFaults=True), *rows[1:]],
                        [dict(rows[0], maxChildRssKiB=0), *rows[1:]], [dict(rows[0], output="injected"), *rows[1:]]):
            with self.assertRaises(ValueError):
                metrics.summarize(invalid)
        process.cleaned = False
        with self.assertRaises(ValueError):
            metrics.sample("commit", process)


class ManagementTests(unittest.TestCase):
    def test_application_process_never_receives_the_operator_role(self):
        participants = {
            lang: {"commands": {"commit": {"clientKey": lang, "original": {"ORIGINAL_ID": lang}}},
                   "observations": {}} for lang in clients.LANGUAGES
        }
        client = SimpleNamespace(evidence=SimpleNamespace(record=lambda *_: None, passed=lambda *_: None))
        fields = {"TOKEN": "rotated-app", "TENANT": "test"}
        status = {"generation": {"ownerEpoch": "2", "revision": "4"}}
        with patch.object(operator, "invoke", return_value="verified") as invoke, \
                patch.object(operator.dispatch, "drained_dispatcher", return_value=status), \
                patch.object(operator, "check_pause", return_value={"receiptId": "receipt"}):
            operator.controls(Path.cwd(), client, fields, participants)
        self.assertEqual(len(invoke.call_args_list), 12)
        for app, admin in zip(invoke.call_args_list[::2], invoke.call_args_list[1::2]):
            self.assertEqual(app.args[2], admin.args[2])
            self.assertEqual(app.args[3], "pending")
            self.assertEqual(app.args[4]["TOKEN"], "rotated-app")
            self.assertNotIn("CONTROL_ID", app.args[4])
            self.assertEqual(admin.args[3], "management")
            self.assertEqual(admin.args[4]["TOKEN"], operator.lifecycle.TOKEN)
            self.assertNotIn("COMMAND_KEY", admin.args[4])
            self.assertEqual((admin.args[4]["OWNER_EPOCH"], admin.args[4]["REVISION"]), ("2", "4"))
        self.assertEqual(fields, {"TOKEN": "rotated-app", "TENANT": "test"})

    def test_lookup_verifies_original_epoch_action_and_durable_audit(self):
        before = {"ownerEpoch": "2", "revision": "4"}
        acknowledged = {"status": "AUDIT_ACK_STATUS_DURABLE", "attemptSequence": "7"}
        receipt = {"operationId": "operation", "authenticatedOperator": operator.lifecycle.operator_actor(),
                   "actorTenant": operator.lifecycle.cfg.TENANT, "action": "DISPATCHER_ACTION_PAUSE",
                   "disposition": "STATE_OPERATION_DISPOSITION_COMMITTED", "clockContinuityProven": True,
                   "restoreReviewRequired": False, "beforeGeneration": dict(before),
                   "afterGeneration": dict(before, revision="5")}
        reply = {"outcomeKnown": True, "data": {"receipt": receipt, "auditAcknowledgement": acknowledged}}
        client = SimpleNamespace(call=lambda *args: reply)
        self.assertEqual(operator.check_pause(client, "operation", before), receipt)
        for key, wrong in (("operationId", "other"), ("beforeGeneration", dict(before, revision="3")),
                           ("afterGeneration", dict(before, ownerEpoch="3")), ("action", "DISPATCHER_ACTION_RESUME"),
                           ("clockContinuityProven", False), ("restoreReviewRequired", True)):
            with self.subTest(key=key), patch.dict(receipt, {key: wrong}), self.assertRaises(ValueError):
                operator.check_pause(client, "operation", before)
        with patch.dict(acknowledged, status="failed"), self.assertRaises(ValueError):
            operator.check_pause(client, "operation", before)

    def test_duplicate_or_missing_recipient_coverage_cannot_qualify(self):
        counts = {"posts": 7, "mutations": 7, "retainedRecords": 7, "originalRecords": 0,
                  "duplicatePosts": 0, "lostRepliesAfterAcceptance": 0}
        peer = SimpleNamespace(client=SimpleNamespace(deadline=time.monotonic() + 60),
                               recipient_observation=lambda: counts, peer_record=lambda key: {"sequence": key})
        effects = set(range(1, 8))
        self.assertEqual(len(operator.accepted(peer, effects)), 7)
        with patch.dict(counts, duplicatePosts=1), self.assertRaises(ValueError):
            operator.accepted(peer, effects)
        with self.assertRaises(ValueError):
            operator.accepted(peer, effects - {5})
        with patch.object(peer, "peer_record", return_value={"sequence": 1}), self.assertRaises(ValueError):
            operator.accepted(peer, effects)
