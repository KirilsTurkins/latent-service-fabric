"""Link details cannot turn an invalid backend outcome into success or safe cleanup."""
from __future__ import annotations

import unittest

from tools.dev_workflow import common, protocol


CODE = "guest-build-failed-last-deployment-retained"
DETAIL = {"hostAbiProfile": "lsf-host-abi-phase3-v5", "kind": "missing-declared-export",
          "interface": "outside:weather/reading@1.2.3"}
SOURCE = {"path": "src/main.rs", "line": 7, "column": 3, "severity": "error",
          "code": "E0308", "message": "type mismatch"}


class BackendLinkDiagnostics(unittest.TestCase):
    def reply(self, fields, *, operation="build", code=CODE, uncertain=False):
        request = protocol.request(operation, "workspace", {})
        # Exercise the same JSON documents as a helper/frontend round trip.
        response = common.decode(common.encode(protocol.response(request, fields, code=code, uncertain=uncertain)))
        return protocol.result(response, request)

    def assert_invalid(self, fields, *, expected, **outcome):
        with self.assertRaises(common.DevError) as caught:
            self.reply(fields, **outcome)
        self.assertEqual(caught.exception.code, expected)
        self.assertTrue(caught.exception.uncertain)
        self.assertEqual(caught.exception.link_fields(), {})
        self.assertEqual(caught.exception.diagnostics, [])

    def test_success_without_link_details_preserves_legacy_result(self):
        for operation in ("build", "status", "deploy"):
            with self.subTest(operation=operation):
                value = {"state": "complete"}
                self.assertEqual(self.reply(value, operation=operation, code="success"), value)

    def test_legacy_failure_and_source_diagnostics_are_unchanged(self):
        for uncertain in (False, True):
            with self.subTest(uncertain=uncertain), self.assertRaises(common.DevError) as caught:
                self.reply({"diagnostics": [SOURCE]}, uncertain=uncertain)
            self.assertEqual(caught.exception.code, CODE)
            self.assertEqual(caught.exception.uncertain, uncertain)
            self.assertEqual(caught.exception.diagnostics, [SOURCE])
            self.assertEqual(caught.exception.link_fields(), {})

    def test_known_failure_preserves_every_supported_kind_and_profile(self):
        kinds = ("unsupported-import", "missing-declared-import", "undeclared-import",
                 "missing-declared-export", "undeclared-export")
        profiles = ("lsf-host-abi-phase3-v4", "lsf-host-abi-phase3-v5", "lsf-host-abi-phase3-v7",
                    "lsf-host-abi-phase4-v1")
        for kind in kinds:
            for profile in profiles:
                detail = {**DETAIL, "kind": kind, "hostAbiProfile": profile}
                with self.subTest(kind=kind, profile=profile), self.assertRaises(common.DevError) as caught:
                    self.reply({"linkDiagnostic": detail, "diagnostics": [SOURCE]})
                self.assertEqual(caught.exception.code, CODE)
                self.assertFalse(caught.exception.uncertain)
                self.assertEqual(caught.exception.link_fields(), {"linkDiagnostic": detail})
                self.assertEqual(caught.exception.diagnostics, [SOURCE])

    def test_success_cannot_carry_link_failure_even_when_details_are_empty(self):
        for detail in (DETAIL, None, {}, [], ""):
            with self.subTest(detail=detail):
                self.assert_invalid({"linkDiagnostic": detail}, code="success",
                                    expected="backend-link-diagnostic-outcome")

    def test_other_operations_cannot_claim_a_link_failure(self):
        for operation in sorted((protocol.FEATURES | {"hello"}) - {"build"}):
            with self.subTest(operation=operation):
                self.assert_invalid({"linkDiagnostic": DETAIL}, operation=operation,
                                    expected="backend-link-diagnostic-outcome")

    def test_unrelated_error_codes_cannot_claim_a_link_failure(self):
        for code in ("guest-build-cleanup-unconfirmed", "guest-build-superseded", "transport-lost",
                     "compiler-input-or-build-failed"):
            with self.subTest(code=code):
                self.assert_invalid({"linkDiagnostic": DETAIL}, code=code,
                                    expected="backend-link-diagnostic-outcome")

    def test_contradictory_link_detail_cannot_downgrade_unknown_cleanup(self):
        for code in (CODE, "success", "guest-build-cleanup-unconfirmed"):
            with self.subTest(code=code):
                self.assert_invalid({"linkDiagnostic": DETAIL, "diagnostics": [SOURCE]},
                                    code=code, uncertain=True, expected="backend-link-diagnostic-outcome")

    def test_malformed_link_details_are_uncertain_and_never_forwarded(self):
        cases = [(None, "document-object-required"), ([], "document-object-required"),
                 ("private compiler output", "document-object-required"), ({}, "unknown-or-missing-field"),
                 ({**DETAIL, "log": "private compiler output"}, "unknown-or-missing-field")]
        for field in DETAIL:
            cases.append(({key: value for key, value in DETAIL.items() if key != field}, "unknown-or-missing-field"))
        for field, expected in (("kind", "link-diagnostic-kind"), ("hostAbiProfile", "link-diagnostic-profile"),
                                ("interface", "link-diagnostic-interface")):
            for invalid in (None, [], {}, True, 7, "../private/input", "unexpected\noutput"):
                cases.append(({**DETAIL, field: invalid}, expected))
        for detail, expected in cases:
            for uncertain in (False, True):
                with self.subTest(detail=detail, uncertain=uncertain):
                    self.assert_invalid({"linkDiagnostic": detail, "diagnostics": [SOURCE]}, uncertain=uncertain,
                                        expected="backend-link-diagnostic-outcome" if uncertain else expected)

    def test_unassociated_response_never_surfaces_link_details(self):
        request = protocol.request("build", "workspace", {})
        response = protocol.response(request, {"linkDiagnostic": DETAIL}, code=CODE)
        for fields in ({"requestId": "0" * 32}, {"workspace": "other"}, {"protocol": "other"}):
            with self.subTest(fields=fields), self.assertRaises(common.DevError) as caught:
                protocol.result({**response, **fields}, request)
            self.assertEqual(caught.exception.code, "backend-response-identity")
            self.assertEqual(caught.exception.link_fields(), {})


if __name__ == "__main__":
    unittest.main()
