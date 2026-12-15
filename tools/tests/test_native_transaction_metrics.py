"""Controls for the installed workload. No test creates keys or launches a node."""
import copy
import os
from pathlib import Path
import tempfile
import unittest

from tools import native_transaction_metrics as metrics
from tools.phase2_operator_process import WorkflowError


def sample(grants):
    return {"cellCapacity": [{"granted": str(grants), "totalWaitMicros": str(35 * grants),
                              "rejected": "0", "expired": "0", "cancellations": "0"}],
            "os": {"processes": 1, "listeners": 1, "threads": 10, "handles": 12,
                   "tcpConnections": 0, "rssBytes": 12000, "highWaterRssBytes": 15000}}


def paired():
    first = {"startIdle": sample(0), "endIdle": sample(35), "node": {"id": "test"},
             "stage": "stateless", "clean": True, "reaped": True, "echo": metrics.distribution([100] * 30)}
    second = copy.deepcopy(first)
    second.update(stage="state-enabled", echo=metrics.distribution([80] * 30))
    second["endIdle"]["os"].update(threads=17, rssBytes=10000)
    return [first, second]


class InstalledMetrics(unittest.TestCase):
    def test_complete_latency_series_requires_actual_operations(self):
        report = metrics.distribution(list(range(30, 0, -1)))
        self.assertEqual(report["completed"], 30)
        self.assertEqual(report["ns"], {"p50": 15, "p95": 29, "p99": 30})
        self.assertEqual(report["inCallNs"], 465)
        for timings in ([2] * 29, [2] * 35, [0] * 30, [True] * 30):
            with self.assertRaises(WorkflowError):
                metrics.distribution(timings)

    def test_io_requires_monotonic_observations(self):
        self.assertEqual(metrics.changes({"r": 10}, {"r": 64}), {"r": 54})
        for row in ({"r": 9}, {"other": 12}, {}):
            with self.assertRaises(WorkflowError):
                metrics.changes({"r": 10}, row)

    def test_cold_restart_is_compared_separately_from_warm_work(self):
        pair = paired()
        comparison = metrics.comparison(pair)
        self.assertEqual(comparison["afterWarmCalls"]["threads"], 7)
        self.assertEqual(comparison["afterWarmCalls"]["rssBytes"], -2000)
        self.assertEqual(comparison["echoDeltaNs"]["p99"], -20)
        self.assertEqual(pair[0]["cells"]["totalWaitMicros"], 1225)

    def test_unmatched_profile_and_lost_physical_owner_are_refused(self):
        for key, value in (("node", {}), ("clean", False), ("reaped", False),
                           ("echo", {"completed": 29})):
            pair = paired()
            pair[1][key] = value
            with self.assertRaises(WorkflowError):
                metrics.comparison(pair)

    def test_duplicate_guest_or_discarded_waiter_does_not_count_as_replay(self):
        for key, value in (("granted", 105), ("granted", 69), ("rejected", 1), ("expired", 1),
                           ("cancellations", 1)):
            row = paired()[0]
            row["endIdle"] = sample(70)
            self.assertEqual(metrics.calls(row, 70)["granted"], 70)
            row["endIdle"]["cellCapacity"][0][key] = str(value)
            with self.subTest(key=key), self.assertRaises(WorkflowError):
                metrics.calls(row, 70)

    @unittest.skipUnless(hasattr(os.stat_result, "st_blocks"), "physical block count required")
    def test_physical_file_size_requires_existing_data(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "database"
            path.touch()
            with self.assertRaises(WorkflowError):
                metrics.store_size(path)
            path.write_bytes(b"counter")
            self.assertEqual(metrics.store_size(path)["fileBytes"], 7)


if __name__ == "__main__":
    unittest.main()
