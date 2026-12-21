"""Cross-host checks for installed application observations."""
import copy
from pathlib import Path
import tempfile
import unittest

from tools.experience import performance
from tools.performance import combine, plan, score


def example(case="rust", backend="linux"):
    stages = {}
    for key in ("unchanged", "edit", "invoke"):
        edited = key == "edit"
        counts = {"invoke": 15, **({"build": 18} if edited else {})}
        output = {"stage": key, "status": 0, "downloadBytes": 0, "decisions": [],
                  "temporarySnapshots": int(edited), "stagesMillis": counts, "elapsedMillis": 50}
        stages[key] = {"stages": output, "componentChanged": edited, "elapsedNs": 50_000_000,
                       "usage": {"entries": 1, "guest": {"samples": 9, "resident": 9000},
                                 "peakBytes": 9000, "cpuNs": 25_000_000}}
    trials = []
    for index in range(5):
        for side in plan.assignment(index):
            sample = copy.deepcopy(stages)
            if side == "candidate":
                for m in sample.values():
                    m["elapsedNs"] //= 3
                    m["stages"]["elapsedMillis"] = 17
            trials.append({"side": side, "pair": index, **sample, "initial": {"status": 0,
                           "downloadBytes": 0, "temporarySnapshots": 1}})
    return {"backend": backend, "host": {"system": "Windows" if backend == "wsl2" else "Linux"},
            "completed": True, "language": case, "source": "a" * 40,
            "comparison": {"driver": plan.fingerprint("driver"), "runner": plan.fingerprint([backend, case]),
                           "candidateWheel": "1" * 64, "referenceSource": performance.BASE_SOURCE,
                           "referenceWheel": performance.WHEEL_HASH, "trials": trials}}


class InstalledCommands(unittest.TestCase):
    def test_handler_edit_preserves_size_and_timestamp(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "src").mkdir()
            source = folder / "src/handler.rs"
            source.write_bytes(b"Hello, ")
            before = source.stat()
            self.assertGreater(performance.marker(folder), 0)
            after = source.stat()
            self.assertEqual(source.read_bytes(), b"Howdy, ")
            self.assertEqual((before.st_mtime_ns, before.st_size), (after.st_mtime_ns, after.st_size))

    def test_all_twelve_jobs_require_match_within_each_host_language_pair(self):
        rows = [r for case in plan.GUESTS for backend in ("linux", "wsl2")
                for r in combine.installed(example(case, backend), "a" * 40, 5)]
        data = {"schema": "lsf.performance.pairs.v1", "candidate": "a" * 40, "pairs": 5, "rows": rows}
        metrics = ("unchanged_ms", "edit_ms")
        self.assertEqual(score.evaluate(data, family=metrics)["decision"], "partial")
        for side in ("reference", "candidate"):
            rows[-1][side]["machine"] = plan.fingerprint("other")
        self.assertEqual(score.evaluate(data, family=metrics)["decision"], "inconclusive")

    def test_different_driver_rebuild_download_stale_output_or_missing_arm_fails(self):
        for change in (
                lambda d: d["comparison"].update(driver="unknown"),
                lambda d: d["comparison"]["trials"][0]["unchanged"]["stages"].update(temporarySnapshots=1),
                lambda d: d["comparison"]["trials"][1]["edit"].update(componentChanged=False),
                lambda d: d["comparison"]["trials"][2]["edit"]["stages"].update(downloadBytes=1),
                lambda d: d["comparison"]["trials"].pop(),
                lambda d: d["comparison"]["trials"].reverse(),
                lambda d: d.update(completed=False)):
            record = example()
            change(record)
            with self.assertRaises(ValueError):
                combine.installed(record, "a" * 40, 5)
