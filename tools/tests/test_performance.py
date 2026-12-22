"""Deterministic contract tests. These fixtures never count as measurements."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from tools.performance.controls import clock
from tools.performance.plan import (GUESTS, PLAN, RATES, REFERENCE, assignment, fingerprint,
                                    fixed_rate, groups, manifest, signature)
from tools.performance.score import UNITS, evaluate
from tools.performance.windows import NS, Offer, capacity, window


def example():
    candidate = "e" * 40
    baseline = {"plan": signature(), "machine": fingerprint("test-host"), "workload": fingerprint("work"),
                "driver": fingerprint("client"), "limits": fingerprint(PLAN), "product": fingerprint("old"),
                "commit": REFERENCE, "profile": "release", "offers": 10000, "resolution": 0.001,
                "value": 100, "cpu_ns_per_result": 2000, "peak_charged_bytes": 100, "valid": True,
                "status": "bracketed"}
    rows = []
    for (host, metric), cases in groups().items():
        for case in cases:
            for i in range(5):
                new = {**baseline, "product": fingerprint("new"), "commit": candidate,
                       "value": 150 if metric in RATES else 40}
                rows.append(dict(host=host, metric=metric, unit=UNITS[metric], case=case, pair=i,
                                 order=assignment(i), reference=baseline.copy(), candidate=new))
    return {"schema": "lsf.performance.pairs.v1", "candidate": candidate, "pairs": 5, "rows": rows}


class ScoreTests(unittest.TestCase):
    def test_examples_are_replayable(self):
        data = json.loads(json.dumps(example()))
        decision = evaluate(data)
        self.assertEqual(decision["decision"], "pass")
        self.assertEqual(len(decision["metrics"]), 9)
        self.assertEqual(len(GUESTS), 6)
        self.assertEqual(manifest()["identity"], signature())
        self.assertEqual(fixed_rate(2400), 1440)
        # One slow case cannot be hidden behind two very fast cases.
        for row in data["rows"][:5]:
            row["candidate"]["value"] = 111
        self.assertEqual(evaluate(data)["decision"], "regression")
        data["rows"].pop()
        self.assertEqual(evaluate(data)["decision"], "inconclusive")

    def test_one_driver_per_suite_across_independent_campaigns(self):
        data = example()
        for row in data["rows"]:
            if row["metric"] in ("edit_ms", "unchanged_ms"):
                for side in ("reference", "candidate"):
                    row[side]["driver"] = fingerprint("installed-conductor")
        self.assertEqual(evaluate(data)["decision"], "pass")
        for metric in ("fresh_query_p99_us", "first_response_us", "edit_ms"):
            changed = copy.deepcopy(data)
            for row in changed["rows"]:
                if row["metric"] == metric:
                    for side in ("reference", "candidate"):
                        row[side]["driver"] = fingerprint("other-driver")
            self.assertEqual(evaluate(changed)["decision"], "inconclusive", metric)

    def test_identical_work_and_product_required(self):
        for field, value in (("unit", "ns"), ("order", ("candidate", "reference")),
                             ("pair", 1), ("case", "renamed"), ("host", "another")):
            data = example()
            data["rows"][0][field] = value
            self.assertEqual(evaluate(data)["decision"], "inconclusive", field)
        for field, value in (("plan", "a" * 64), ("machine", fingerprint("different")),
                             ("limits", fingerprint({"cells": 8})), ("profile", "instrumented"),
                             ("valid", False), ("product", fingerprint("third")), ("offers", 9999),
                             ("commit", REFERENCE), ("value", float("nan")), ("value", True),
                             ("peak_charged_bytes", 1 << 64), ("value", .00001), ("driver", "malformed")):
            data = example()
            data["rows"][0]["candidate"][field] = value
            self.assertEqual(evaluate(data)["decision"], "inconclusive", field)
        data = example()
        data["rows"][1] = copy.deepcopy(data["rows"][0])
        self.assertEqual(evaluate(data)["decision"], "inconclusive")

    def test_rate_ratios_keep_the_original_denominator_and_cpu_guard(self):
        data = example()
        for row in data["rows"]:
            if row["metric"] == "useful_per_second":
                row["candidate"]["value"] = 125
        self.assertEqual(evaluate(data)["decision"], "missed")
        for field in ("cpu_ns_per_result", "peak_charged_bytes"):
            data = example()
            for row in data["rows"][:5]:
                row["candidate"][field] *= 1.12
            self.assertEqual(evaluate(data)["decision"], "regression")

    def test_uncertain_results_and_generator_limits(self):
        data = example()
        for row in data["rows"]:
            if row["metric"] == "warm_p99_us":
                row["candidate"]["value"] = [60, 65, 74, 98, 99][row["pair"]]
        self.assertEqual(evaluate(data)["decision"], "inconclusive")
        data = example()
        for row in data["rows"]:
            if row["metric"] == "unique_commits_per_second":
                row["candidate"]["status"] = "lower-bound"
        self.assertEqual(evaluate(data)["decision"], "inconclusive")


class ColdBurstTests(unittest.TestCase):
    def test_insertions_account_for_eviction_and_waiters(self):
        from tools.performance.cold_burst import insertions

        initial = dict(available=True, maximumConcurrentPreparations="1", maximumEntries="4",
                       preparing="0", invalidations="0", entries="1", evictions="0", misses="1")
        self.assertEqual(insertions(initial, dict(initial, entries="2", misses="9")), 1)
        full = dict(initial, entries="4", evictions="5", misses="9")
        self.assertEqual(insertions(initial, full), 8)
        for changes in (dict(misses="8"), dict(invalidations="1"), dict(preparing="1"),
                        dict(maximumConcurrentPreparations="2")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                insertions(initial, dict(full, **changes))


class ArrivalTests(unittest.TestCase):
    def test_clock_cost_and_bad_response(self):
        self.assertTrue(clock()["stable"])
        self.assertEqual(clock(delay_us=1250)["all_offers_us"]["p99"], 1250)
        self.assertEqual(clock(delay_us=5100)["limits"], ["tail"])
        self.assertEqual(clock(bad=9)["limits"], ["result-mismatch"])

    def test_late_missing_and_delayed(self):
        offers = [Offer(0, 0, None, 1, NS, "client-overload"),
                  Offer(1, 1000000, 2000000, 5000000, 4000000, "success")]
        result = window(offers, 2, 1000, 5000)
        self.assertEqual(result["useful"], 0)
        self.assertIsNone(result["all_offers_us"]["p99"])
        self.assertEqual(result["outcomes"], {"client-overload": 1, "late-success": 1})
        self.assertEqual(result["complete_success_us"]["max"], 4000)
        self.assertIn("sender-lag", result["limits"])
        for bad in (offers[:1], offers[:1] * 2, offers + offers):
            with self.assertRaises(ValueError):
                window(bad, 2, 1000, 5000)
        with self.assertRaises(ValueError):
            window(offers, 2, 2000, 5000)

    def test_backlog_and_drain_are_distinct(self):
        rows = [Offer(i, i * 1000000, i * 1000000, 2 * NS, 3 * NS, "success") for i in range(20)]
        result = window(rows, 20, 1000, 3_000_000)
        self.assertEqual(result["limits"], ["backlog", "drain"])
        self.assertEqual(result["goodput"], 10)

    def test_search_does_not_promote_a_saturated_driver(self):
        def probe(rate):
            return clock(rate=rate, count=100, delay_us=100 if rate <= 2500 else 6000)
        for seed in (500, 3000):
            result = capacity(probe, hint=seed)
            self.assertEqual(result["status"], "bracketed")
            self.assertLessEqual(result["stable_rate"], 2500)
            self.assertGreaterEqual(result["stable_rate"], 2375)
        self.assertEqual(capacity(probe, high=2000)["status"], "lower-bound")
        self.assertEqual(capacity(probe, low=3000)["status"], "below-range")
        def limited(rate):
            sample = probe(rate)
            if rate > 2500:
                sample["limits"].append("sender-lag")
            return sample
        self.assertEqual(capacity(limited, hint=2500)["status"], "generator-limited")
        with self.assertRaises(ValueError):
            capacity(lambda rate: clock(rate=rate, bad=1))

    def test_client_and_server_pause_preserve_the_offered_population(self):
        def pause(client):
            for i in range(1000):
                start = i * 1_000_000
                delay = 20_000_000 if 300 <= i < 325 else 0
                yield Offer(i, start, start + (delay if client else 0), start + delay + 100_000,
                            start + NS, "success")
        for client in (False, True):
            measured = window(pause(client), 1000, 1000, 5000)
            self.assertEqual(measured["offers"], 1000)
            self.assertEqual(measured["all_offers_us"]["p99"], 20100)
            self.assertEqual("sender-lag" in measured["limits"], client)

    def test_stage_replay_uses_local_durations_and_preserves_partial_measurements(self):
        from tools.performance.profile import parse
        row = Offer(1, 0, 5000, 75000, NS, "success")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "stages"
            rows = ["lsf.stages.v1 1 4 2 3", "12 2 1 WireOwner 300000000 51000",
                    "12 2 1 Admit 300010000 10000", "12 2 1 HostImports 300020000 15",
                    "12 2 1 Reclamation 300040000 0", "12 2 1 HostCalls 300041000 2",
                    "12 2 1 AsyncChild 300043000 1554234566697", "12 2 1 CompileLeader 300050000 1",
                    "12 2 1 JobDelay 300060000 2000", "147 0 0 Worker 300060100 4300"]
            output.write_text(chr(10).join(rows), encoding="ascii")
            report = parse(output, {(2, 1): row})
            self.assertEqual(report["transport_residual_us"]["p50"], 19)
            self.assertEqual(report["contention"], 4)
            self.assertEqual(report["truncated"], 2)
            self.assertEqual(report["counts"]["HostCalls"]["sum"], 2)
            self.assertEqual(report["counts"]["AsyncChild"]["sum"], 1)
            self.assertEqual(report["counts"]["CompileLeader"]["sum"], 1)
            self.assertEqual(report["per_request_us"]["JobDelay"]["p50"], 2)
            self.assertNotIn("Worker", report["events_us"])
            self.assertEqual(report["per_request_us"]["HostImports"]["p50"], 15)
            self.assertEqual(report["per_request_us"]["Reclamation"]["p50"], 0)
            self.assertNotIn("Guest", report["per_request_us"])
            with self.assertRaises(ValueError):
                parse(output, {})

    def test_paired_rate_boundary_replay_rejects_changed_counts_or_budget(self):
        from tools.performance.report import boundary

        def trial(rate):
            sample = clock(count=10000, rate=rate, delay_us=100 if rate <= 2000 else 7000)
            sample.update(case="echo", warmup=300, burst=1)
            return sample

        case = {"case": "echo", "search": capacity(trial, hint=2000)}
        self.assertEqual(boundary(case)["scheduled_per_second"], 2000)
        for key, bad in (("useful", 9999), ("objective_us", 5001), ("goodput", 30000)):
            mutated = copy.deepcopy(case)
            mutated["search"]["trials"][0][key] = bad
            with self.assertRaises(ValueError):
                boundary(mutated)

    def test_control_requires_exact_repeated_fields_and_private_identity(self):
        import io
        from time import monotonic_ns
        from tools.performance.http_controls import response

        class Peer(io.BytesIO):
            recv = io.BytesIO.read

        raw = (b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nX-Subject: web-user\r\n"
               b"X-Activation: act-1\r\nX-Tag: alpha\r\nX-Tag: beta\r\n\r\nbody")
        activation, first, last, received = response(Peer(raw), monotonic_ns(), b"body", False)
        self.assertEqual((activation, received), (b"act-1", len(raw)))
        self.assertGreaterEqual(last, first)
        for changed in (raw.replace(b"alpha", b"beta"), raw.replace(b"web-user", b"foreign"),
                        raw.replace(b"X-Tag:", b"Authorization: leaked\r\nX-Tag:"),
                        raw.replace(b"Content-Length: 4", b"Content-Length: 4\r\nContent-Length: 4"),
                        raw[:-1], raw + b"extra"):
            with self.assertRaises(ValueError):
                response(Peer(changed), monotonic_ns(), b"body", False)

    def test_authentication_and_fresh_http_activation(self):
        from tools.performance.http_load import validate
        body = b'{"greeting":"Hello Browser"}'
        response = (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 28\r\n"
                    b"X-App-Principal: web-user\r\nX-App-Activation: a-1\r\nCache-Control: no-store\r\n\r\n" + body)
        seen = set()
        self.assertIsNone(validate(response[:-2], seen))
        self.assertEqual(validate(response, seen), "success")
        self.assertEqual(validate(response, seen), "invalid-response")
        for key in (b"web-user", b"no-store", b"Hello"):
            self.assertEqual(validate(response.replace(key, b"a" * len(key)), set()), "invalid-response")


if __name__ == "__main__":
    unittest.main()
