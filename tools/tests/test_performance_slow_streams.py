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
    def test_cgroup_charges_keep_overlapping_details_without_events(self):
        from tools.performance.mixed import memory_bytes
        snapshot = memory_bytes("anon 70\nfile 50\nfile_dirty 10\nshmem 15\n"
                                "kernel 40\nslab_reclaimable 20\nsock 2\npgfault 831\n")
        self.assertEqual(snapshot, {"anon": 70, "file": 50, "file_dirty": 10, "shmem": 15,
                                    "kernel": 40, "slab_reclaimable": 20, "sock": 2})
        self.assertEqual(memory_bytes("file 0\nanon 2\n"), {"anon": 2, "file": 0})
        for stat in ("file 1\n", "anon 1\n", "anon 1\nfile 2\nsock -1\n"):
            with self.assertRaises(ValueError):
                memory_bytes(stat)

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

    def test_idle_service_inputs_are_distinct_and_match_their_deployments(self):
        import json
        from pathlib import Path
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.performance import density
        from tools.optimization_runner import fixtures

        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            wasm = folder / "test.wasm"
            wasm.write_bytes(b"component")
            manifest = folder / "manifest.json"
            deployment = folder / "deployment.json"
            fixtures.write(manifest, {"metadata": {"tenant": "alice"}, "component": {}})
            fixtures.write(deployment, {"metadata": {"tenant": "alice"}, "spec": {}})
            source = dict(component=wasm, contracts=folder / "contracts", credentials={"tenant": "alice"},
                          manifest=manifest, deployment=deployment)
            packages = [source]
            settings = {"catalogs": {"releaseEntries": 1, "deployments": 16}}
            with patch.object(density.shutil, "disk_usage", return_value=SimpleNamespace(free=2**31)):
                population = density.prepare(folder, packages, settings, 8)
            self.assertEqual((len(packages), population["count"], len(population["checks"])), (9, 8, 3))
            self.assertEqual(settings["audit"], {"mode": "durable", "records": 8192})
            self.assertEqual(settings["catalogs"], {"releaseEntries": 9, "deployments": 16})
            self.assertEqual(len({density.file_id(pkg["component"]) for pkg in packages}), 9)
            for pkg in packages[1:]:
                item = json.loads(pkg["manifest"].read_bytes())
                desired = json.loads(pkg["deployment"].read_bytes())
                self.assertEqual(item["metadata"]["name"], desired["spec"]["service"])
                self.assertEqual(item["component"]["digest"], desired["spec"]["release"])
                self.assertEqual(desired["spec"]["release"], density.file_id(pkg["component"]))
                self.assertEqual(pkg["credentials"], source["credentials"])
                self.assertTrue(pkg["component"].read_bytes().startswith(wasm.read_bytes()))
            self.assertNotIn("name", json.loads(manifest.read_bytes())["metadata"])

    def test_sustained_rounds_preserve_the_service_owner_and_use_new_counter_stores(self):
        from pathlib import Path
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        from tools.performance import mixed

        args = SimpleNamespace(soak=True, smoke=False, source=Path("signed"))
        service = SimpleNamespace(owner=object())
        with (tempfile.TemporaryDirectory() as work, patch.object(mixed.installed, "clone") as clone,
              patch.object(mixed.product, "select"), patch.object(mixed.campaign, "verify_quiet") as drained,
              patch.object(mixed, "pressure", side_effect=lambda *a, **k: {}) as load):
            report = mixed.sustained(args, service, {}, Path(work), 4037, "transform", {})
        self.assertEqual(len(report["additional_rounds"]), 3)
        self.assertEqual(len({call.args[1] for call in clone.call_args_list}), 4)
        self.assertTrue(all(call.args[1].owner is service.owner for call in load.call_args_list))
        self.assertEqual([call.kwargs["offset"] for call in load.call_args_list], [0, 15, 30, 45])
        self.assertEqual([call.args[4] for call in load.call_args_list], [4037, 4040, 4043, 4046])
        self.assertEqual(drained.call_count, 4)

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
                return dict(host="local", cpus=[1], client_cpus=[2], seed=2, schedule="steady", peers=5,
                            smoke=False, population=None, soak=False)

            with (patch.object(mixed.counter, "new_source", return_value=(folder / "test", {})) as sign,
                  patch.object(mixed, "file_id", return_value="fixed"),
                  patch.object(mixed, "compare", side_effect=observe)):
                result = mixed.run(args)
            sign.assert_called_once()
            self.assertEqual(result["order"], ["candidate", "reference"])
            self.assertEqual(arms, [(args.node, "latency", folder / "test", folder),
                                    (args.reference, "default", folder / "test", folder)])
            self.assertIsNone(args.source)
