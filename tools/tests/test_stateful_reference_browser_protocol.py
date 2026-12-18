"""Synthetic protocol controls and real pipe framing; not signed-guest qualification."""
from __future__ import annotations

from copy import deepcopy
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest

from tools.stateful_reference_browser_protocol import (
    BrowserEvidence, BrowserProtocolError, LANGUAGES, MAX_MESSAGE_BYTES, decode_message, read_message,
)
from tools.stateful_reference_browser_retirement import finalize


def ident(number: int) -> str:
    return f"{number:064x}"


def sha(number: int) -> str:
    return "sha256:" + ident(number)


def backend(language: str, ordinal: int) -> dict:
    return {"language": language, "entity": "alice", "publication": "publication:" + sha(ordinal),
            "compilerIdentityKind": "ordinary-build-recorded-materials-and-parameters",
            **{name: sha(ordinal + 10) for name in ("componentDigest", "compilerInputsDigest",
                                                  "sourceSnapshotDigest", "hostAbiDigest", "companionDigest")}}


def fixture(count=1):
    scope = "single-backend" if count == 1 else "six-backend-matrix" if count == 6 else "partial-backend-matrix"
    sources = [backend(language, i + 1) for i, language in enumerate(LANGUAGES[:count])]
    rows = []
    for i, source in enumerate(sources):
        original = lambda n: {"commandId": ident(100 + i * 10 + n), "clientKey": f"synthetic-{i}-{n}",
                              "bodyDigest": sha(500 + n), "resultDigest": sha(600 + n), "effectIds": []}
        committed, rejected = original(1), original(2)
        committed["effectIds"] = [ident(1000 + i * 10 + n) for n in (1, 2)]
        delivered = [original(4), original(5)]
        for ordinal, item in enumerate(delivered):
            item["effectIds"] = [ident(2000 + i * 10 + ordinal * 2 + n) for n in (1, 2)]
        rejected["reloadedBeforeLookup"] = True
        rows.append({"language": source["language"], "backendInput": deepcopy(source), "ssrDigest": sha(70),
                     "revisions": ["0", "3"], "commandPosts": 5, "lostCommit": committed, "deliveredCommits": delivered,
                     "lostRejection": rejected, "staleCommand": {"commandId": ident(100 + i * 10 + 3),
                                                                 "status": 409, "effectCount": 0},
                     "originalEffectDispositions": ["pending", "pending"], "bobSsrDigest": sha(71),
                     "sameTenantForeignResultStatus": 403, "sameTenantForeignEffectStatus": 403,
                     "tokenRotationSameCommand": True})
    receipt = {"schemaVersion": "latent.stateful-reference.browser.v2", "passed": True, "scope": scope,
               "transport": "real-node-http", "responseLoss": "actual-terminal-reply-then-abort",
               "requests": 20 * count, "observedFrontendAssetDigest": sha(42), "observations": rows,
               "backendSelectionRequiresConductorAttestation": True}
    return sources, receipt


def phase_messages(row):
    return ({"event": "waiting", "phase": "backend-selected", "language": row["language"]},
            {"event": "complete", "phase": "backend-browser", "language": row["language"],
             "originalCommandIds": [row[key]["commandId"] for key in ("lostCommit", "lostRejection")]})


def prepared(count=1):
    sources, receipt = fixture(count)
    protocol = BrowserEvidence(receipt["scope"], sources, sha(42))
    for row in receipt["observations"]:
        waiting, complete = phase_messages(row)
        protocol.waiting(waiting)
        protocol.complete(complete)
    return protocol, receipt


class ProtocolControls(unittest.TestCase):
    def test_all_supported_scopes_and_exact_originals(self):
        for count in range(1, 7):
            with self.subTest(count=count):
                protocol, receipt = prepared(count)
                self.assertEqual(protocol.receipt(receipt), receipt)
                self.assertEqual(protocol.state, "finished")
                with self.assertRaisesRegex(BrowserProtocolError, "event-order"):
                    protocol.receipt(receipt)

    def test_source_pins_are_defensive_copies(self):
        sources, receipt = fixture()
        protocol = BrowserEvidence(receipt["scope"], sources, sha(42))
        sources[0]["componentDigest"] = sha(999)
        for value, method in zip(phase_messages(receipt["observations"][0]), (protocol.waiting, protocol.complete)):
            method(value)
        self.assertEqual(protocol.receipt(receipt), receipt)

    def test_scope_and_identity_refusals(self):
        sources, receipt = fixture(6)
        candidates = [("six-backend-matrix", sources[:-1], sha(42)),
                      ("partial-backend-matrix", sources, sha(42)),
                      ("partial-backend-matrix", sources[:1], sha(42)),
                      ("single-backend", sources[:2], sha(42)),
                      ([], sources, sha(42)), ("single-backend", [sources[0]], "not-a-digest"),
                      ("partial-backend-matrix", [sources[0], sources[0]], sha(42))]
        for scope, chosen, frontend in candidates:
            with self.subTest(scope=scope), self.assertRaises(BrowserProtocolError):
                BrowserEvidence(scope, chosen, frontend)
        for name in sources[0]:
            changed = deepcopy(sources[0]); changed[name] = "synthetic-untrusted"
            with self.subTest(field=name), self.assertRaises(BrowserProtocolError):
                BrowserEvidence("single-backend", [changed], sha(42))

    def test_no_completion_before_wait_or_out_of_order_language(self):
        sources, receipt = fixture(2)
        protocol = BrowserEvidence(receipt["scope"], sources, sha(42))
        waiting, complete = phase_messages(receipt["observations"][0])
        with self.assertRaisesRegex(BrowserProtocolError, "event-order"):
            protocol.complete(complete)
        with self.assertRaisesRegex(BrowserProtocolError, "selection-phase"):
            protocol.waiting(dict(waiting, language="go"))
        protocol.waiting(waiting)
        with self.assertRaisesRegex(BrowserProtocolError, "event-order"):
            protocol.waiting(waiting)
        with self.assertRaisesRegex(BrowserProtocolError, "completion-phase"):
            protocol.complete(dict(complete, language="c"))
        with self.assertRaisesRegex(BrowserProtocolError, "event-order"):
            protocol.receipt(receipt)

    def test_closed_completion_and_unique_originals(self):
        for change in (None, {}, [], [ident(1)], [ident(1), ident(1)], [ident(1), {}], [True, ident(2)]):
            sources, receipt = fixture()
            protocol = BrowserEvidence(receipt["scope"], sources, sha(42))
            waiting, complete = phase_messages(receipt["observations"][0]); protocol.waiting(waiting)
            complete["originalCommandIds"] = change
            with self.subTest(change=change), self.assertRaises(BrowserProtocolError):
                protocol.complete(complete)
        protocol, receipt = prepared(2)
        self.assertEqual(protocol.state, "receipt")

    def test_duplicate_completion_across_backends_is_refused(self):
        sources, receipt = fixture(2)
        protocol = BrowserEvidence(receipt["scope"], sources, sha(42))
        first_wait, first_done = phase_messages(receipt["observations"][0])
        second_wait, second_done = phase_messages(receipt["observations"][1])
        protocol.waiting(first_wait); protocol.complete(first_done); protocol.waiting(second_wait)
        second_done["originalCommandIds"] = first_done["originalCommandIds"]
        with self.assertRaisesRegex(BrowserProtocolError, "completion-identities"):
            protocol.complete(second_done)

    def test_receipt_scalars_are_exact_not_truthy(self):
        changes = {"schemaVersion": "future", "passed": 1, "scope": "six-backend-matrix", "transport": "mock",
                   "responseLoss": "fulfilled", "requests": True, "observedFrontendAssetDigest": sha(99),
                   "backendSelectionRequiresConductorAttestation": 1, "observations": {}}
        for name, value in changes.items():
            protocol, receipt = prepared(); receipt[name] = value
            with self.subTest(field=name), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)
        for requests in (0, 4, -1, 257, 5.0, "5", None):
            protocol, receipt = prepared(); receipt["requests"] = requests
            with self.subTest(requests=requests), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)

    def test_unknown_fields_refused_at_every_object_boundary(self):
        for route in ((), ("observations", 0), ("observations", 0, "backendInput"),
                      ("observations", 0, "lostCommit"), ("observations", 0, "lostRejection"),
                      ("observations", 0, "staleCommand")):
            protocol, receipt = prepared(); target = receipt
            for key in route:
                target = target[key]
            target["authorization"] = "synthetic-private-token"
            with self.subTest(route=route), self.assertRaises(BrowserProtocolError) as caught:
                protocol.receipt(receipt)
            self.assertNotIn("synthetic-private-token", str(caught.exception))

    def test_missing_fields_refused_at_every_object_boundary(self):
        for route in ((), ("observations", 0), ("observations", 0, "backendInput"),
                      ("observations", 0, "lostCommit"), ("observations", 0, "lostRejection"),
                      ("observations", 0, "staleCommand")):
            _, baseline = prepared(); target = baseline
            for key in route:
                target = target[key]
            for field in target:
                protocol, receipt = prepared(); candidate = receipt
                for key in route:
                    candidate = candidate[key]
                del candidate[field]
                with self.subTest(route=route, field=field), self.assertRaises(BrowserProtocolError):
                    protocol.receipt(receipt)

    def test_backend_identity_cannot_be_substituted(self):
        for name in ("publication", "componentDigest", "compilerInputsDigest", "sourceSnapshotDigest",
                     "hostAbiDigest", "companionDigest"):
            protocol, receipt = prepared()
            receipt["observations"][0]["backendInput"][name] = ("publication:" if name == "publication" else "") + sha(99)
            with self.subTest(field=name), self.assertRaisesRegex(BrowserProtocolError, "observation-backend"):
                protocol.receipt(receipt)

    def test_missing_reordered_and_extra_backend_rows(self):
        for mutation in (lambda rows: rows.pop(), lambda rows: rows.reverse(), lambda rows: rows.append(deepcopy(rows[0]))):
            protocol, receipt = prepared(2); mutation(receipt["observations"])
            with self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)

    def test_revision_progression_canonical_u64(self):
        for value in (None, {}, ["0"], [0, 3], ["00", "3"], ["-1", "2"], ["1", "3"],
                      [str(2**64 - 2), str(2**64 + 1)], ["0", "3\n"], ["٠", "٣"]):
            protocol, receipt = prepared(); receipt["observations"][0]["revisions"] = value
            with self.subTest(value=value), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)
        protocol, receipt = prepared()
        receipt["observations"][0]["revisions"] = [str(2**64 - 4), str(2**64 - 1)]
        protocol.receipt(receipt)

    def test_five_commands_no_extra_stale_effect_and_foreign_isolation(self):
        changes = [("commandPosts", True), ("commandPosts", 6), ("tokenRotationSameCommand", 1),
                   ("sameTenantForeignResultStatus", 200), ("sameTenantForeignEffectStatus", "403"),
                   ("ssrDigest", "not-ssr"), ("bobSsrDigest", None),
                   ("originalEffectDispositions", ["pending"]),
                   ("originalEffectDispositions", ["pending", "secret\nheader"])]
        for name, value in changes:
            protocol, receipt = prepared(); receipt["observations"][0][name] = value
            with self.subTest(field=name), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)
        for name, value in (("status", 200), ("effectCount", False), ("effectCount", 1), ("commandId", {})):
            protocol, receipt = prepared(); receipt["observations"][0]["staleCommand"][name] = value
            with self.subTest(field=name), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)

    def test_original_keys_results_reload_and_effects_are_bounded(self):
        changes = [("clientKey", "x" * 129), ("clientKey", ""), ("clientKey", "secret\nheader"),
                   ("commandId", "A" * 64), ("commandId", ident(999)), ("bodyDigest", None),
                   ("resultDigest", {}), ("effectIds", [ident(1), ident(1)]), ("effectIds", [ident(1)]),
                   ("effectIds", [{}, ident(1)])]
        for name, value in changes:
            protocol, receipt = prepared(); receipt["observations"][0]["lostCommit"][name] = value
            with self.subTest(field=name), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)
        for name, value in (("reloadedBeforeLookup", 1), ("effectIds", [ident(1)])):
            protocol, receipt = prepared(); receipt["observations"][0]["lostRejection"][name] = value
            with self.subTest(field=name), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)

    def test_each_delivered_edit_has_distinct_command_key_and_effects(self):
        for field in ("commandId", "clientKey", "effectIds"):
            protocol, receipt = prepared()
            row = receipt["observations"][0]
            row["deliveredCommits"][1][field] = row["lostCommit"][field]
            with self.subTest(field=field), self.assertRaisesRegex(BrowserProtocolError, "reuse"):
                protocol.receipt(receipt)
        for malformed in (None, [], [{}], [None, None]):
            protocol, receipt = prepared()
            receipt["observations"][0]["deliveredCommits"] = malformed
            with self.subTest(malformed=malformed), self.assertRaises(BrowserProtocolError):
                protocol.receipt(receipt)

    def test_distinct_commands_keys_and_effects_across_the_matrix(self):
        for kind in ("command", "key", "effect"):
            protocol, receipt = prepared(2); first, second = receipt["observations"]
            if kind == "command":
                second["staleCommand"]["commandId"] = first["lostCommit"]["commandId"]
            elif kind == "key":
                second["lostCommit"]["clientKey"] = first["lostCommit"]["clientKey"]
            else:
                second["lostCommit"]["effectIds"] = first["lostCommit"]["effectIds"]
            with self.subTest(kind=kind), self.assertRaisesRegex(BrowserProtocolError, "reuse"):
                protocol.receipt(receipt)


class ChunkedProcess:
    """Only a pipe/cancellation double, never evidence of physical ownership."""
    def __init__(self, chunks, *, eof=True, error=None):
        self.chunks, self.eof, self.error = list(chunks), eof, error
        self.buffers, self.streams = [bytearray(), bytearray()], [object(), None]
        self.owner = SimpleNamespace(exited=lambda: True)
        self.calls = 0

    def drain(self):
        self.calls += 1
        if self.error:
            raise self.error
        if self.chunks:
            self.buffers[0].extend(self.chunks.pop(0))
        elif self.eof:
            self.streams[0] = None


class FramingControls(unittest.TestCase):
    def test_closed_json_syntax_and_redacted_errors(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":{"b":1,"b":2}}', b'{"x":NaN}', b'{"x":Infinity}',
                    b'{"x":-Infinity}', b'{"x":1e999}', b'[]', b'null', b'"secret"',
                    b'{"secret": "\xff"}', b'{"secret"', b'{}{}', b'\xef\xbb\xbf{}', b''):
            with self.subTest(raw=raw), self.assertRaises(BrowserProtocolError) as caught:
                decode_message(raw)
            self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(decode_message(b'{"x":1.25}'), {"x": 1.25})

    def test_deep_json_and_huge_integers_fail_without_raw_exceptions(self):
        for raw in (b'{"x":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}',
                    b'{"x":' + b'9' * 5000 + b'}'):
            with self.assertRaises(BrowserProtocolError):
                decode_message(raw)

    def test_nesting_scanner_ignores_escaped_quotes_and_delimiters_in_strings(self):
        text = '[[["quoted" { } \\ ]]]' * 100
        raw = json.dumps({"x": text}).encode()
        self.assertEqual(decode_message(raw), {"x": text})
        self.assertEqual(decode_message(b'{"x":' + b'[' * 15 + b'0' + b']' * 15 + b'}'),
                         {"x": [[[[[[[[[[[[[[[0]]]]]]]]]]]]]]]})
        with self.assertRaisesRegex(BrowserProtocolError, "message-depth"):
            decode_message(b'{"x":' + b'[' * 16 + b'0' + b']' * 16 + b'}')
        with self.assertRaisesRegex(BrowserProtocolError, "number-size"):
            decode_message(b'{"x":1.' + b'0' * 64 + b'}')

    def test_exact_32k_frame_survives_three_pipe_chunks_after_leader_exit(self):
        raw = b'{"x":"' + b'x' * (MAX_MESSAGE_BYTES - 8) + b'"}'
        self.assertEqual(len(raw), MAX_MESSAGE_BYTES)
        process = ChunkedProcess([raw[:16384], raw[16384:], b'\n'])
        self.assertEqual(read_message(process, time.monotonic() + 1)["x"], "x" * (MAX_MESSAGE_BYTES - 8))
        self.assertEqual(process.calls, 3)

    def test_over_limit_with_or_without_newline(self):
        for suffix in (b"", b"\n"):
            process = ChunkedProcess([b" " * (MAX_MESSAGE_BYTES + 1) + suffix])
            with self.assertRaisesRegex(BrowserProtocolError, "message-size"):
                read_message(process, time.monotonic() + 1)

    def test_multiple_frames_preserve_tail(self):
        process = ChunkedProcess([b'{"one":1}\n{"two":2}\n'])
        self.assertEqual(read_message(process, time.monotonic() + 1), {"one": 1})
        self.assertEqual(read_message(process, time.monotonic() + 1), {"two": 2})
        self.assertEqual(process.buffers[0], b"")

    def test_partial_utf8_is_decoded_only_after_complete_frame(self):
        raw = '{"x":"é"}\n'.encode()
        position = raw.index(b"\xc3") + 1
        process = ChunkedProcess([raw[:position], raw[position:]])
        self.assertEqual(read_message(process, time.monotonic() + 1), {"x": "é"})

    def test_truncation_blank_lines_and_deadlines(self):
        for raw in (b"", b"{}", b'\n'):
            with self.subTest(raw=raw), self.assertRaises(BrowserProtocolError):
                read_message(ChunkedProcess([raw]), time.monotonic() + 1)
        for deadline in (time.monotonic() - 1, float("inf"), float("nan"), True):
            with self.subTest(deadline=deadline), self.assertRaisesRegex(BrowserProtocolError, "deadline"):
                read_message(ChunkedProcess([]), deadline)
        with self.assertRaisesRegex(BrowserProtocolError, "deadline"):
            read_message(ChunkedProcess([], eof=False), time.monotonic() + 0.02)

    def test_owner_cancellation_and_cumulative_bounds_propagate(self):
        for error in (KeyboardInterrupt(), RuntimeError("process-output-limit")):
            with self.subTest(error=type(error).__name__), self.assertRaises(type(error)) as caught:
                read_message(ChunkedProcess([], error=error), time.monotonic() + 1)
            self.assertIs(caught.exception, error)

    def test_real_child_pipe_with_frame_larger_than_node_startup_limit(self):
        raw = b'{"x":"' + b'x' * 20000 + b'"}\n'
        script = "import sys; sys.stdout.buffer.write(" + repr(raw) + "); sys.stdout.buffer.flush()"
        child = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        class Pipe:
            buffers = [bytearray(), bytearray()]
            streams = [child.stdout, child.stderr]
            total = 0
            def drain(self):
                for i, stream in enumerate(self.streams):
                    if stream is None:
                        continue
                    try:
                        chunk = os.read(stream.fileno(), 16384)
                    except BlockingIOError:
                        continue
                    self.total += len(chunk)
                    if self.total > 65536:
                        raise RuntimeError("fixture-pipe-limit")
                    self.buffers[i].extend(chunk)
                    if not chunk:
                        self.streams[i] = None
        try:
            os.set_blocking(child.stdout.fileno(), False); os.set_blocking(child.stderr.fileno(), False)
            self.assertEqual(len(read_message(Pipe(), time.monotonic() + 5)["x"]), 20000)
            self.assertEqual(child.wait(timeout=5), 0)
        finally:
            if child.poll() is None:
                child.kill(); child.wait(timeout=5)
            child.stdout.close(); child.stderr.close()


class RetirementControls(unittest.TestCase):
    def setup_case(self, *, close_error=None, finished=True, record_error=None, summary_error=None):
        order, saved = [], []
        class Browser:
            closed = False
            owner = SimpleNamespace(finished=False)
            buffers = [bytearray(b"untrusted-output"), bytearray(b"Authorization: Bearer synthetic-secret")]
            total = sum(map(len, buffers))
            def close(self):
                order.append("close"); self.closed = True; self.owner.finished = finished
                if close_error:
                    raise close_error
        class Evidence:
            def record(self, name, value):
                order.append("record")
                if record_error:
                    raise record_error
                saved.append((name, deepcopy(value)))
            def summary(self):
                order.append("summary")
                if summary_error:
                    raise summary_error
                return {"count": len(saved)}
        def write(path, value):
            order.append("write"); saved.append((path, deepcopy(value)))
        return Browser(), {"passed": True, "coreBrowserQualified": True}, Evidence(), write, saved, order

    def test_qualification_only_after_retirement_and_no_raw_logs(self):
        browser, report, evidence, write, saved, order = self.setup_case()
        finalize(browser, report, evidence, "receipt", write, completed=True, primary_error=None)
        self.assertEqual(order, ["close", "record", "summary", "write"])
        self.assertTrue(report["passed"] and report["coreBrowserQualified"] and report["browserProcessReaped"])
        self.assertFalse(report["phase4ApplicationQualified"] or report["retryAuthorized"])
        self.assertNotIn("synthetic-secret", json.dumps(saved))
        self.assertNotIn("untrusted-output", json.dumps(saved))
        self.assertEqual(saved[0][1]["totalBytes"], browser.total)
        self.assertFalse(saved[0][1]["rawOutputRetained"])

    def test_closed_flag_without_finished_owner_is_not_success(self):
        browser, report, evidence, write, saved, _ = self.setup_case(finished=False)
        with self.assertRaisesRegex(BrowserProtocolError, "not-reaped"):
            finalize(browser, report, evidence, "receipt", write, completed=True, primary_error=None)
        self.assertFalse(report["passed"] or report["coreBrowserQualified"] or report["browserProcessReaped"])
        self.assertFalse(saved[-1][1]["passed"])

    def test_close_failure_writes_refusal_before_raising(self):
        error = RuntimeError("synthetic-secret-close")
        browser, report, evidence, write, saved, _ = self.setup_case(close_error=error)
        with self.assertRaises(RuntimeError) as caught:
            finalize(browser, report, evidence, "receipt", write, completed=True, primary_error=None)
        self.assertIs(caught.exception, error)
        self.assertFalse(report["passed"])
        self.assertEqual(report["failureStage"], "browser-retirement")
        self.assertNotIn("synthetic-secret-close", json.dumps(saved))

    def test_primary_error_is_not_replaced_by_cleanup_or_evidence_failure(self):
        for choice in ("close_error", "record_error", "summary_error"):
            browser, report, evidence, write, _, _ = self.setup_case(**{choice: RuntimeError("secondary")})
            primary = KeyboardInterrupt()
            with self.subTest(choice=choice), self.assertRaises(KeyboardInterrupt) as caught:
                try:
                    raise primary
                finally:
                    finalize(browser, report, evidence, "receipt", write, completed=False, primary_error=primary)
            self.assertIs(caught.exception, primary)
            self.assertFalse(report["passed"] or report["coreBrowserQualified"])

    def test_evidence_failure_revokes_success(self):
        for choice in ("record_error", "summary_error"):
            error = OSError("synthetic-secret-filesystem")
            browser, report, evidence, write, saved, _ = self.setup_case(**{choice: error})
            with self.subTest(choice=choice), self.assertRaises(OSError) as caught:
                finalize(browser, report, evidence, "receipt", write, completed=True, primary_error=None)
            self.assertIs(caught.exception, error)
            self.assertFalse(report["passed"] or report["coreBrowserQualified"])
            self.assertEqual(saved[-1][0], "receipt")
            self.assertFalse(saved[-1][1]["passed"])
            self.assertNotIn("synthetic-secret-filesystem", json.dumps(saved))

    def test_receipt_write_failure_never_masks_primary(self):
        browser, report, evidence, _, _, _ = self.setup_case()
        def broken_write(*_):
            raise OSError("write failed")
        primary = RuntimeError("first")
        finalize(browser, report, evidence, "receipt", broken_write, completed=False, primary_error=primary)
        self.assertFalse(report["passed"])
        with self.assertRaises(OSError):
            finalize(browser, report, evidence, "receipt", broken_write, completed=True, primary_error=None)
        self.assertFalse(report["passed"])

    def test_no_process_or_incomplete_run_cannot_qualify(self):
        browser, report, evidence, write, _, _ = self.setup_case()
        finalize(browser, report, evidence, "receipt", write, completed=False, primary_error=None)
        self.assertFalse(report["passed"])
        with self.assertRaisesRegex(BrowserProtocolError, "process-missing"):
            finalize(None, report, evidence, "receipt", write, completed=True, primary_error=None)
        self.assertFalse(report["passed"] or report["browserProcessReaped"])


if __name__ == "__main__":
    unittest.main()
