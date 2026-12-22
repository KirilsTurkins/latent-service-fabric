"""The registry link must preserve opaque frames and account for both directions."""
from pathlib import Path
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from tools.performance.registry_link import shape


class DeliveryTests(unittest.TestCase):
    def test_only_the_local_tls_peer_is_addressable(self):
        for origin in ("http://127.0.0.1:8000", "https://127.0.0.1", "https://other.invalid:443"):
            with self.subTest(origin=origin), self.assertRaises(ValueError), shape(origin):
                self.fail("unexpected registry address")

    def test_half_closed_request_keeps_the_return_path_and_counts_exact_bytes(self):
        payload = bytes(range(256)) * 67
        with socket.socket() as server:
            server.settimeout(4)
            server.bind(("127.0.0.1", 0))
            server.listen()
            with shape(f"https://127.0.0.1:{server.getsockname()[1]}") as (origin, link):
                with socket.create_connection(("127.0.0.1", urlsplit(origin).port), timeout=4) as caller:
                    caller.sendall(payload)
                    caller.shutdown(socket.SHUT_WR)
                    peer, _ = server.accept()
                    with peer:
                        peer.settimeout(4)
                        with peer.makefile("rb") as stream:
                            self.assertEqual(stream.read(), payload)
                        peer.sendall(b"ok")
                    with caller.makefile("rb") as stream:
                        self.assertEqual(stream.read(), b"ok")
            self.assertEqual(link.snapshot(), dict(connections=1, client_bytes=len(payload), registry_bytes=2))

    @unittest.skipUnless(Path("/proc/self/io").exists(), "Linux performance harness")
    def test_withdrawal_preserves_old_pins_only_until_the_route_generation_changes(self):
        from tools.performance.catalog_changes import verify
        from tools.phase2_operator_process import WorkflowError

        def pin(generation, digest):
            return {"routeGeneration": str(generation), "releaseDigest": digest}

        before, after = ("5", {"blue", "green"}), ("6", {"green"})
        cases = [pin(5, "blue"), pin(5, "green"), pin(6, "green"), pin(6, "green")]
        verify(cases, before, after)
        for incorrect in ([pin(6, "blue"), *cases[1:]], [*cases[:3], pin(5, "green")],
                          [pin(4, "blue"), *cases[1:]], cases[:3]):
            with self.assertRaises(WorkflowError):
                verify(incorrect, before, after)

    def test_a_successful_reply_still_needs_the_expected_route_and_release(self):
        from tools.performance import delivery
        from tools.phase2_operator_process import WorkflowError
        client = SimpleNamespace(directory=Path("."))
        with patch.object(delivery, "invoke", return_value={"releaseDigest": "d", "routeGeneration": "7"}):
            delivery.check(client, {}, {"routeGeneration": "7"}, "d", "ok")
            for digest, route in (("x", "7"), ("d", "6")):
                with self.subTest(digest=digest, route=route), self.assertRaises(WorkflowError):
                    delivery.check(client, {}, {"routeGeneration": route}, digest, "stale")
