"""Admission and forwarding boundaries for the separate client processes."""
import io
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import run_order_draft_clients as matrix


class DraftClients(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(endpoint="http://127.0.0.1:48127", incarnation="1",
                                    publication="publication", committed_key="original", rejected_key="reject",
                                    command="commit", attempt="1", route="draft", verify_restored=False, verify_expired=False)
        self.pair = b"alice-private\nbob-private\n"

    def test_closed_local_destination_and_two_bounded_lines_before_any_process(self):
        with patch.object(matrix.subprocess, "run") as process:
            for data in (b"", b"same\nsame\n", b"a\nb", b"secret x\nb\n", b"a\nb\r\n",
                         b"x" * 257 + b"\ny\n", b"a\n\xff\n"):
                with self.assertRaises(ValueError):
                    matrix.run(self.args, io.BytesIO(data))
            for endpoint in ("http://example.test:81", "http://127.0.0.1:65536", "127.0.0.1:81",
                             "http://127.0.0.1:81/", "http://127.0.0.1:0"):
                self.args.endpoint = endpoint
                with self.assertRaises(ValueError):
                    matrix.run(self.args, io.BytesIO(self.pair))
            process.assert_not_called()

    def test_exact_subjects_on_private_stdin_and_identical_original_selectors(self):
        with patch.object(matrix.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, \
             patch("builtins.print"):
            matrix.run(self.args, io.BytesIO(self.pair))
        self.assertEqual(list(matrix.participants()), ["rust", "typescript", "go", "c", "java", "dotnet"])
        self.assertEqual(run.call_count, 6)
        for call, command in zip(run.call_args_list, matrix.participants().values(), strict=True):
            self.assertEqual(call.args[0], [*command, *(getattr(self.args, field) for field in matrix.FIELDS)])
            self.assertEqual(call.kwargs["input"], self.pair)
            self.assertEqual(call.kwargs["timeout"], 60)
            self.assertIs(call.kwargs["stderr"], subprocess.DEVNULL)
            self.assertNotIn("shell", call.kwargs)

    def test_restored_history_is_explicit_and_passed_to_every_client(self):
        self.args.verify_restored = True
        with patch.object(matrix.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, \
             patch("builtins.print"):
            matrix.run(self.args, io.BytesIO(b"x" * 256 + b"\nb\n"))
        self.assertEqual(run.call_count, 6)
        for call in run.call_args_list:
            self.assertEqual(call.args[0][-2:], ["draft", "--verify-restored"])

    def test_expired_recovery_requires_its_own_scenario(self):
        self.args.verify_expired = True
        with patch.object(matrix.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, \
             patch("builtins.print"):
            matrix.run(self.args, io.BytesIO(self.pair))
            self.assertEqual(run.call_count, 6)
            for call in run.call_args_list:
                self.assertEqual(call.args[0][-2:], ["draft", "--verify-expired"])
            run.reset_mock()
            self.args.verify_restored = True
            with self.assertRaises(ValueError):
                matrix.run(self.args, io.BytesIO(self.pair))
            run.assert_not_called()

    def test_failed_or_timed_out_client_stops_without_another_attempt(self):
        for result in (SimpleNamespace(returncode=1), OSError("private"), subprocess.TimeoutExpired("private", 60)):
            with patch.object(matrix.subprocess, "run", side_effect=[result]) as run, \
                 self.assertRaisesRegex(ValueError, "rust") as raised:
                matrix.run(self.args, io.BytesIO(self.pair))
            self.assertNotIn("private", str(raised.exception))
            self.assertEqual(run.call_count, 1)
