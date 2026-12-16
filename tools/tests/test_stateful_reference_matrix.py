"""Cross-run comparison controls. Synthetic rows do not qualify an installation."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import stateful_reference_matrix as matrix


def idle():
    return {"os": {"processes": 1, "listeners": 2, "threads": 19}, "queued": "0", "runtimeRoots": "0",
            "cellCapacity": [{"active": 0, "quarantined": 0, "queueDepth": 0, "available": 3, "total": 3}],
            "activeProviders": {"broker_sessions": "0", "pool_workers": "0", "io_calls": "0"},
            "retiredLedgers": "11"}


def held():
    return {"pendingEffects": 12, "retainedBytes": 100,
            "physicalOwners": {"acceptedEffects": "0", "physicalOwners": "0", "retainedAttemptBytes": "0"}}


def handover():
    languages = matrix.LANGUAGES
    builds = {(lang, "alice"): {"publication": lang} for lang in languages}
    original, boots = {}, [{"phase": "original", "verification": held()}]
    for i, lang in enumerate(languages):
        original[f"{lang}-original.json"] = {
            "source": builds[lang, "alice"],
            "edit": {"disposition": "committed", "attempt-id": "1", "command-id": f"{i:064x}",
                     "effect-ids": [f"{i + 20:064x}", f"{i + 40:064x}"]},
            "reject": {"disposition": "rejected", "attempt-id": "1", "command-id": f"{i + 60:064x}", "effect-ids": []}}
    for offset, phase in enumerate(("replacement", "expired"), 1):
        routes = []
        for i, lang in enumerate(languages):
            row = original[f"{lang}-original.json"]
            routes.append({"original": row["source"], "selected": builds[languages[(i + offset) % 6], "alice"],
                           "pending": list(row["edit"]["effect-ids"]),
                           "commandIds": [row["edit"]["command-id"], row["reject"]["command-id"]]})
        boots.append({"phase": phase, "verification": {"dispatcher": held(), "routes": routes,
                                                       "receiptOnly": offset == 2}})
    return original, builds, {"boots": boots, "guestExecutions": 36, "requests": 126,
                              "retainedCommands": 12, "pendingEffects": 12}


class CrossRunComparison(unittest.TestCase):
    def test_guest_costs_require_actual_grants_and_complete_shared_cache(self):
        def counters(grants):
            value = idle()
            value["os"].update(rssBytes=42, highWaterRssBytes=52, handles=20, tcpConnections=1)
            value["cellCapacity"][0].update(observationAvailable=True, granted=grants, totalWaitMicros=grants)
            value["retiredLedgers"] = str(10 + grants)
            value["cache"] = {"available": True, "preparing": 0}
            for field in ("entries", "sourceBytes", "metadataBytes", "compiledImageBytes"):
                value["cache"][field] = 4
                value["cache"]["maximum" + field[0].upper() + field[1:]] = 10
            return value

        sample = {"before": counters(0), "afterCommit": counters(12), "afterFailures": counters(15),
                  "selectionAndPreparationNanos": 12, "concurrentQuery": {"elapsedNanos": 5},
                  "explicitRetry": {"competingNanos": 1, "retryNanos": 2, "lookupNanos": 3},
                  "timingsNanos": dict(firstPreparedQuery=8, commit=3, replay=7, denied=8, stale=1,
                                       reject=2, afterStale=4, replayRejection=9, finalQuery=6,
                                       before=[1, 2, 3, 4], after=[5, 6, 7, 8, 9])}
        self.assertEqual(matrix.costs(sample, 15)["warmSerialQueryNs"]["median"], 5)
        for group, change in (("cellCapacity", {"granted": 11}), ("cellCapacity", {"observationAvailable": False}),
                              ("cache", {"compiledImageBytes": 11}), ("cache", {"preparing": 1})):
            changed = deepcopy(sample)
            target = changed["afterCommit"][group]
            (target[0] if isinstance(target, list) else target).update(change)
            with self.assertRaises(RuntimeError):
                matrix.costs(changed, 15)

    def test_idle_process_still_rejects_live_provider_guest_and_queue_owners(self):
        self.assertEqual(matrix.owners(idle()), 11)
        for field, key in (("cellCapacity", "queueDepth"), ("cellCapacity", "quarantined"),
                           ("activeProviders", "pool_workers"), ("activeProviders", "broker_sessions"),
                           ("os", "processes"), ("os", "listeners")):
            with self.subTest(field=field, key=key), self.assertRaises(RuntimeError):
                sample = idle()
                target = sample[field][0] if field == "cellCapacity" else sample[field]
                target[key] = 4
                matrix.owners(sample)

    def test_changed_workload_source_refuses_before_emitting_any_row(self):
        with self.assertRaisesRegex(RuntimeError, "workload-source"):
            matrix.campaign({"publication": "a"}, {"source": {"publication": "b"}}, {}, {}, 1)

    def test_handover_pins_both_identities_and_the_pending_pair_across_expiry(self):
        original, builds, baseline = handover()
        with patch.object(matrix, "read", side_effect=lambda _, name: original[name]):
            matrix.handovers(baseline, builds, matrix.LANGUAGES, None)
            for key, value in (("commandIds", ["1" * 64, "2" * 64]), ("pending", ["3" * 64, "4" * 64]),
                               ("selected", builds["rust", "alice"]), ("original", builds["java", "alice"])):
                with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "original-command-binding"):
                    sample = deepcopy(baseline)
                    sample["boots"][2]["verification"]["routes"][0][key] = value
                    matrix.handovers(sample, builds, matrix.LANGUAGES, None)

    def test_same_publication_and_command_cannot_cover_two_roles(self):
        original, builds, sample = handover()
        pair = original["rust-original.json"]
        pair["reject"]["command-id"] = pair["edit"]["command-id"]
        with patch.object(matrix, "read", side_effect=lambda _, name: original[name]):
            with self.assertRaisesRegex(RuntimeError, "distinct-identities"):
                matrix.handovers(sample, builds, matrix.LANGUAGES, None)

    def test_read_refuses_duplicate_fields_and_excess_bytes(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            (path / "summary.json").write_bytes(b'{"clean":false,"clean":true}')
            with self.assertRaisesRegex(RuntimeError, "duplicate-app-build-field"):
                matrix.read(path)
            with self.assertRaisesRegex(RuntimeError, "app-build-input-byte-limit"):
                matrix.read(path, limit=8)

    def test_error_output_never_contains_private_values(self):
        args = ["compare"]
        for key in ("inputs", "browser", "delivery", "retry", "limits", "backlog", "rollout"):
            args.extend(["--" + key, "synthetic-input"])
        stream = io.StringIO()
        with patch.object(matrix.sys, "argv", args), patch.object(matrix.sys, "stdout", stream), \
                patch.object(matrix, "compare", side_effect=ValueError("private-canary")):
            with self.assertRaises(SystemExit) as exc:
                matrix.main()
        self.assertEqual(stream.getvalue(), "")
        self.assertNotIn("private-canary", str(exc.exception))
