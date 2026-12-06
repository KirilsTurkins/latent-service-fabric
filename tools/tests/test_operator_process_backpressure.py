"""Exercise bounded service diagnostics while an operator subprocess waits for a reply."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import Process, WorkflowError


@unittest.skipUnless(sys.platform == "linux", "owned subprocess groups use Linux pipes")
class ServiceOutputTests(unittest.TestCase):
    def exchange(self, byte_count, limit):
        producer = """
import fcntl, os, sys
from pathlib import Path
fcntl.fcntl(2, fcntl.F_SETPIPE_SZ, 4096)
sys.stderr.buffer.write(b"x" * int(sys.argv[1]))
sys.stderr.buffer.flush()
Path("answered").touch()
"""
        consumer = """
import time
from pathlib import Path
while not Path("answered").is_file():
    time.sleep(0.005)
print("reply")
"""
        with tempfile.TemporaryDirectory() as work, owned_cancellation() as cancellation:
            directory = Path(work)
            deadline = time.monotonic() + 5
            service = Process([sys.executable, "-c", producer, str(byte_count)],
                              directory, os.environ, cancellation, maximum=limit)
            try:
                request = Process([sys.executable, "-c", consumer], directory, os.environ,
                                  cancellation, service=service)
                try:
                    try:
                        reply = request.complete(deadline)
                    except WorkflowError:
                        # A second reader observes the same excess after the first
                        # has consumed the byte that crossed the limit.
                        with self.assertRaisesRegex(WorkflowError, "process-output-limit"):
                            service.drain()
                        raise
                    diagnostics = service.complete(deadline)
                    return reply.stdout, diagnostics.stderr
                finally:
                    request.close()
            finally:
                service.close()

    def test_request_can_complete_after_the_service_fills_its_diagnostic_pipe(self):
        reply, diagnostics = self.exchange(32768, 32768)
        self.assertEqual(reply, b"reply\n")
        self.assertEqual(diagnostics, b"x" * 32768)

    def test_service_output_still_obeys_its_own_cumulative_limit(self):
        with self.assertRaisesRegex(WorkflowError, "process-output-limit"):
            self.exchange(32769, 32768)
