"""Independent warm campaigns must have one provenance and all three whole cases."""
import copy
import unittest

from tools.performance.join import join
from tools.performance.plan import LOAD, REFERENCE, WARM, assignment, fixed_rate, signature


def window(case, rate, target, *, valid=True):
    count = LOAD["minimum_offers"]
    duration = count * (10**9 // rate)
    threshold = LOAD["warm_objective_us"][case]
    return dict(case=case, scheduled_per_second=rate, warmup=LOAD["warmup"], burst=1,
                objective_us=threshold, offers=count, outcomes={"success": count}, useful=count,
                unique_activations=count, in_flight=[1] * 4, sender_lag_us={"p99": 50},
                all_offers_us={"p50": 450, "p95": 530, "p99": target if valid else threshold + 1},
                elapsed_ns=duration, drain_ns=0, goodput=count * 10**9 / duration, stable=valid,
                limits=[] if valid else ["tail"], server={"cpu_ns": 10**8, "peak_charged_bytes": 2048})


def trial(case, index, side):
    rate, target = (2000, 1000) if side == "reference" else (3000, 700)
    step = int(rate * LOAD["rate_step_fraction"])
    probes = [window(case, rate + d, target, valid=d <= 0) for d in (0, step, -step)]
    return dict(case=case, pair=index, side=side, clean=True, retired={"remaining": 0},
                fixed=window(case, fixed_rate(2000), target),
                search={"status": "bracketed", "stable_rate": rate, "trials": probes})


def inputs():
    base = dict(schema="lsf.performance.v1", plan=signature(), host={"cpus": [0, 2]},
                driver={"commit": "d" * 40}, complete=True,
                reference={"commit": REFERENCE, "profile": "release", "files": {}})
    control = dict(**base, mode="calibrate", trials=[
        trial(case, index, "reference") for case in WARM for index in range(3)])
    return {case: copy.deepcopy(dict(**base, mode="full", calibration=control,
            candidate={"commit": "b" * 40, "profile": "release"},
            trials=[trial(case, i, side) for i in range(5) for side in assignment(i)])) for case in WARM}


class CaseSelection(unittest.TestCase):
    def test_complete_comparison_preserves_faults_and_cannot_pass_overall(self):
        runs = inputs()
        invalid = copy.deepcopy(runs["http"]["trials"][:2])
        invalid[0]["search"]["status"] = "unstable"
        runs["http"]["invalid_pairs"] = [{"arms": invalid, "reasons": ["unstable"]}]
        result, score = join(runs)
        self.assertEqual(len(result["trials"]), 30)
        self.assertEqual(result["invalid_pairs"], runs["http"]["invalid_pairs"])
        self.assertEqual(result["campaigns"]["http"]["faults"], 1)
        self.assertEqual(score["decision"], "partial")
        self.assertEqual([r["status"] for r in score["metrics"]], ["met", "met"])

    def test_markdown_preserves_decision_and_distinguishes_capacity_cost(self):
        from tools.performance import report, table

        combined, score = join(inputs())
        original = copy.deepcopy(score)
        view = table.render({"rows": report.observations(combined)}, score)
        self.assertEqual(score, original)
        self.assertIn("0.700 [0.700, 0.700]", view)
        self.assertIn("50000/50000 → 50000/50000", view)
        self.assertIn("0.45/0.53/1.00 → 0.45/0.53/0.70", view)
        self.assertIn("0.010 → 0.010", view)
        self.assertIn("**partial**", view)
        self.assertIn("Capacity rows reuse the fixed-load cost control.", view)
        self.assertEqual(view.count("| Linux "), 6)

    def test_first_build_is_only_attached_to_the_unchanged_run(self):
        from tools.performance.table import context

        samples = [{"initial_ms": ms} for ms in (29000, 10100, 12340)]
        self.assertEqual(context(samples, "unchanged_ms"), ("3/3", "first 12.34 s"))
        self.assertEqual(context(samples, "edit_ms"), ("3/3", "—"))
        self.assertEqual(context(samples, "first_response_us"), ("3/3", "—"))
        self.assertEqual(context(samples, "warm_p99_us"), ("—", "—"))

    def test_rejects_mixed_inputs_and_substituted_pairs(self):
        for key in ("host", "driver", "calibration", "candidate", "reference", "plan"):
            runs = inputs()
            runs["echo"][key] = {}
            with self.subTest(key=key), self.assertRaises(ValueError):
                join(runs)
        for indices in ([1, 0, *range(2, 10)], [*range(8)], [*range(8), 0, 1]):
            runs = inputs()
            runs["transform"]["trials"] = [runs["transform"]["trials"][n] for n in indices]
            with self.assertRaises(ValueError):
                join(runs)
        with self.assertRaises(ValueError):
            join({"echo": inputs()["echo"]})

    def test_rejects_discarded_fixed_failure_and_excess_faults(self):
        for reasons, number in ((["unstable"], 1), (["unstable"], LOAD["max_invalid_pairs"] + 1)):
            runs = inputs()
            invalid = copy.deepcopy(runs["echo"]["trials"][:2])
            invalid[0]["search"]["status"] = "unstable"
            if number == 1:
                invalid[0]["fixed"].update(stable=False, limits=["tail"])
            runs["echo"]["invalid_pairs"] = [{"arms": invalid, "reasons": reasons}] * number
            with self.assertRaises(ValueError):
                join(runs)

    def test_result_mismatch_is_not_a_valid_capacity_boundary(self):
        runs = inputs()
        bad = runs["http"]["trials"][3]["search"]["trials"][1]
        bad["outcomes"] = {"invalid-response": 1, "success": LOAD["minimum_offers"] - 1}
        bad["useful"] -= 1
        with self.assertRaises(ValueError):
            join(runs)
