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


class MixedReportTests(unittest.TestCase):
    def test_deadlines_count_late_successes_and_expired_failures_separately(self):
        from tools.performance.windows import Offer, window
        observed = window([
            Offer(0, 0, 30, 2000, 2000, "success"),
            Offer(1, 0, 20, 2001, 2000, "success"),
            Offer(2, 0, None, 8500, 2000, "client-deadline-before-dispatch"),
            Offer(3, 0, 10, 1999, 2000, "failure")], 4, 0, 4)
        self.assertEqual(observed["useful"], 1)
        self.assertEqual(observed["outcomes"]["late-success"], 1)
        self.assertEqual(observed["past_deadline"], 2)
        self.assertEqual(observed["deadline_overshoot_us"]["p50"], .001)
        self.assertEqual(observed["deadline_overshoot_us"]["max"], 6.5)

    def test_quiet_tenant_loss_and_incomplete_recovery_are_visible(self):
        from tools.performance.mixed import summarize
        good = dict(offers=10, useful=10, stable=True, goodput=50, all_offers_us={"p99": 1000})
        lost = dict(good, useful=9, stable=False, goodput=45, all_offers_us={"p99": None})
        slow = dict(good, stable=False, all_offers_us={"p99": 12000})
        summary = summarize([
            dict(cycle=0, phase="service", web=slow, hot=good),
            dict(cycle=0, phase="overload", web=lost, hot=lost),
            dict(cycle=0, phase="recover", web=good, hot=slow, since_overload_ns=500),
            dict(cycle=1, phase="recover", web=good, hot=good, since_overload_ns=450)])
        self.assertEqual(summary["quiet_worst"]["phase"], "overload")
        self.assertEqual(summary["missed"], {"hot": 1, "web": 1})
        self.assertEqual([x["stable"] for x in summary["recoveries"]], [False, True])
        self.assertTrue(summary["recoveries"][0]["fully_served"])
        self.assertEqual(summary["recoveries"][1]["through_end_of_recovery_ns"], 450)

    def test_paired_arms_share_fixture_and_client_but_select_their_own_engines(self):
        from pathlib import Path
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.performance import mixed
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            args = SimpleNamespace(installation=folder, source=None, node=folder / "new", engine="latency",
                                   reference=folder / "old", output=folder / "run", driver=folder,
                                   candidate_first=True, capsules=folder)
            arms = []

            def observe(arm):
                arms.append((arm.node, arm.engine, arm.source, arm.driver))
                return dict(host="local", cpus=[1], client_cpus=[2], seed=2, schedule="steady", peers=5, smoke=False)

            with (patch.object(mixed.counter, "new_source", return_value=(folder / "test", {})) as sign,
                  patch.object(mixed, "file_id", return_value="fixed"),
                  patch.object(mixed, "compare", side_effect=observe)):
                result = mixed.run(args)
            sign.assert_called_once()
            self.assertEqual(result["order"], ["candidate", "reference"])
            self.assertEqual(arms, [(args.node, "latency", folder / "test", folder),
                                    (args.reference, "default", folder / "test", folder)])
            self.assertIsNone(args.source)
