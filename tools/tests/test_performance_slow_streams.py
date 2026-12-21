"""The fixed provider trace accounts for every delayed guest, including late replies."""
import unittest

from tools.performance.slow_streams import summary


class StreamPressureTests(unittest.TestCase):
    def test_slow_consumer_and_queue_time_stay_visible(self):
        row = summary(b"lsf-stream 0 0 65000 60100\nlsf-stream 1 50000 111000 60300\n", 2)
        self.assertEqual(row["responses"], 2)
        self.assertEqual(row["late"], 1)
        self.assertEqual(row["total_us"]["p99"], 111000)
        self.assertEqual(row["start_lag_us"]["p99"], 50000)
        self.assertEqual(row["peer_us"]["p99"], 60300)

    def test_incomplete_or_impossible_counters_do_not_qualify(self):
        for row in (b"", b"lsf-stream 1 0 70000 60100", b"lsf-stream 0 0 90000 100"):
            with self.subTest(row=row), self.assertRaises(ValueError):
                summary(row, 1)
