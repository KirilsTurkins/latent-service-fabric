"""Cross-language recovery controls, without invoking an SDK or a test node."""
from __future__ import annotations

import base64
import copy
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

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
