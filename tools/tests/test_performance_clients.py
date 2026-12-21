"""The cross-language timing protocol reports successful requests only."""
import unittest

from tools.performance.clients import observations


class ClientTiming(unittest.TestCase):
    def setUp(self):
        self.rows = [b"101 202 303 404", *(f"{n} 3 2 4".encode() for n in range(1, 8)), b"60"]

    def test_separates_first_reused_and_concurrent(self):
        sample = observations(b"\r\n".join(self.rows) + b"\r\n")
        self.assertEqual(sample["firstNs"], {"echo": 101, "command": 202, "lookup": 303, "query": 404})
        self.assertEqual(sample["repeatedNs"], {"echo": 4, "command": 3, "lookup": 2, "query": 4})
        self.assertEqual(sample["twoConcurrentEchoNs"], 60)
        self.assertEqual(sample["useful"], 34)

    def test_no_partial_extra_or_invalid_timings(self):
        for result in (self.rows[:-1], self.rows + [b"1"], [b"1 2 3", *self.rows[1:]],
                       [b"1 2 3 4 5", *self.rows[1:]]):
            with self.assertRaises(ValueError):
                observations(b"\n".join(result))
        for value in (b"0", b"-1", b"60000000001", b"1e5", b"1 2", b"debug"):
            with self.assertRaises(ValueError):
                observations(b"\n".join([*self.rows[:-1], value]))
