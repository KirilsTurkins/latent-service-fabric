"""Deterministic corruption and ordering tests, independent of Linux or a node."""
import copy
from pathlib import Path
import tempfile
import unittest

from tools.performance import installed, state_model as model
from tools.performance.plan import fingerprint


def history(count=16, mode="mixed"):
    rows = []
    audit = []
    values = [0] * 16
    generation = 1
    for (warmup, i), (kind, entity) in model.trace(mode, count).items():
        write = kind == "update"
        if write:
            values[entity] += 1
            generation += 2
        ok = dict(value=values[entity], version=generation, identity=fingerprint(generation) if write else None,
                  replayed=False)
        time = i * 25_000_000
        row = dict(index=i, entity=entity, kind=kind, warmup=warmup, minimum=0 if write else generation,
                   intended_ns=time, dispatch_ns=time + 250, finished_ns=time + 900, result={"Ok": ok})
        rows.append(row)
        if write:
            audit.append(dict(copy.deepcopy(row), kind="lookup"))
    namespace = dict(generation=generation, commandCount=len(audit), pendingEffectCount=0,
                     status="NAMESPACE_STATUS_ACTIVE")
    duplicate = copy.deepcopy(rows[0])
    duplicate["result"]["Ok"]["replayed"] = True
    audit.append(duplicate)
    for i, value in enumerate(values):
        answer = dict(value=value, version=generation, identity=None, replayed=False)
        audit.append(dict(index=i, entity=i, kind="query", warmup=False, minimum=generation, result={"Ok": answer}))
    return rows, namespace, audit


class CounterTests(unittest.TestCase):
    def test_matched_lookup_is_not_a_second_commit(self):
        rows, namespace, audit = history()
        summary = model.measure(rows[::-1], "mixed", 16, 40)
        self.assertTrue(summary["stable"])
        self.assertEqual(summary["by_operation"]["query"]["offers"], 12)
        proof = model.verify(rows[::-1], namespace, audit, namespace)
        self.assertEqual(proof["lookups"], 20)
        self.assertEqual(sum(proof["values"]), 20)

    def test_rejects_wrong_value_minimum_identity_and_schedule(self):
        for index, field, invalid in ((17, "value", 100), (16, "replayed", True), (2, "identity", "foreign"),
                                      (16, "version", 5), (17, "identity", fingerprint("write"))):
            rows, namespace, _ = history()
            rows[index]["result"]["Ok"][field] = invalid
            with self.subTest(field=field), self.assertRaises(ValueError):
                model.reconcile(rows, namespace)
        rows, namespace, _ = history()
        rows[17]["minimum"] += 1
        with self.assertRaises(ValueError):
            model.reconcile(rows, namespace)
        rows[20]["intended_ns"] += 1
        with self.assertRaises(ValueError):
            model.measure(rows, "mixed", 16, 40)

    def test_rejects_missing_or_different_original_and_new_effect(self):
        for change in (
                lambda a: a.pop(0),
                lambda a: a.append(a[-1]),
                lambda a: a[3]["result"]["Ok"].update(identity=fingerprint("different")),
                lambda a: a[20]["result"]["Ok"].update(replayed=False),
                lambda a: a[-1]["result"]["Ok"].update(value=99),
        ):
            rows, namespace, audit = history()
            change(audit)
            with self.assertRaises(ValueError):
                model.verify(rows, namespace, audit, namespace)
        rows, namespace, audit = history()
        with self.assertRaises(ValueError):
            model.verify(rows, namespace, audit, dict(namespace, pendingEffectCount=1))

    def test_one_missing_command_must_be_confirmed_absent(self):
        rows, namespace, audit = history(1023, "commands")
        refused = dict(rows[-1], index=1023, entity=4, result={"Err": "conflict"})
        for field in ("intended_ns", "dispatch_ns", "finished_ns"):
            refused[field] += 25_000_000
        rows.append(refused)
        audit.append(dict(refused, kind="lookup", result={"Err": "absent"}))
        summary = model.measure(rows, "commands", 1024, 40)
        self.assertTrue(summary["stable"])
        self.assertEqual(summary["useful"], 1023)
        self.assertEqual(model.verify(rows, namespace, audit, namespace)["absent"], 1)
        audit[-1]["result"]["Err"] = "timeout"
        with self.assertRaises(ValueError):
            model.verify(rows, namespace, audit, namespace)
        refused["result"] = {"Err": "uncertain"}
        self.assertFalse(model.measure(rows, "commands", 1024, 40)["stable"])

    def test_conflict_with_retained_attempt_is_never_an_empty_slot(self):
        rows, namespace, _ = history(1024, "commands")
        rows[-1]["result"] = {"Err": "conflict"}
        sample = model.measure(rows, "commands", 1024, 40)
        model.check_history(sample, rows, namespace)
        self.assertFalse(sample["stable"])
        self.assertIn("retained-conflict", sample["limits"])

    def test_contention_counts_original_once_and_separates_reservation_failures(self):
        def row(kind, entity, outcome):
            return dict(intended_ns=0, finished_ns=1200, kind=kind, entity=entity, result=outcome)
        original = dict(identity=fingerprint("one"), version=3, value=1, replayed=False)
        owner = row("update", 0, {"Ok": original})
        replay = row("update", 0, {"Ok": dict(original, replayed=True)})
        denied = row("update", 0, {"Err": "capacity"})
        other = row("query", 1, {"Ok": dict(value=0, version=7)})
        lookup = row("lookup", 0, {"Ok": original})
        changed = row("query", 0, {"Ok": dict(value=1, version=7)})
        conflict = row("update", 1, {"Err": "conflict"})
        namespace = dict(commandCount=2, generation=7, pendingEffectCount=0, status="NAMESPACE_STATUS_ACTIVE")
        measured = dict(simultaneous=[owner, replay, denied, other],
                        settled=[lookup, replay, conflict, changed, other],
                        post_burst=row("query", 1, {"Ok": dict(value=0, version=3)}),
                        abort_ns=10, retry_ns=20, replay_ns=30)
        self.assertEqual(model.contention(measured, 3, namespace)["duplicates"],
                         dict(original=1, replayed=1, capacity=1))
        for replacement in (owner, row("update", 0, {"Err": "conflict"}),
                            row("update", 0, {"Ok": dict(original, replayed=True, value=2)})):
            with self.assertRaises(ValueError):
                model.contention(dict(measured, simultaneous=[owner, replacement, denied, other]), 3, namespace)
        with self.assertRaises(ValueError):
            model.contention(measured, 3, dict(namespace, generation=9))

    def test_recovery_requires_same_result_and_no_other_mutation(self):
        original = dict(identity=fingerprint("1"), version=3, value=1, replayed=False)
        def lookup(item):
            return dict(intended_ns=0, finished_ns=14, result={"Ok": item})
        mismatch = {"result": {"Err": "conflict"}}
        lost = [{"result": {"Err": "lost-after-commit"}}]
        before = dict(commandCount=1, generation=3, encodedStateBytes=45, pendingEffectCount=0)
        after = dict(before, commandCount=2, generation=5)
        recovered = [lookup(original), lookup(dict(original, replayed=True)), mismatch, mismatch, mismatch,
                     *(dict(lookup(dict(value=n, version=5, identity=None, replayed=False)), minimum=3)
                       for n in (1, 0)), lookup(original)]
        self.assertEqual(model.lost_reply(lost, before, recovered, after)["commits"], 1)
        for index in (1, 2, 4, 7):
            changed = list(recovered)
            changed[index] = lookup(dict(original, value=2))
            with self.assertRaises(ValueError):
                model.lost_reply(lost, before, changed, after)
        with self.assertRaises(ValueError):
            model.lost_reply(lost, before, recovered, dict(after, encodedStateBytes=55))

    def test_portable_first_call_requires_a_blank_cache(self):
        from tools.performance import portable
        summary = dict(available=True, entries=0, hits="0", misses=0, preparing=0,
                       compiledImageBytes=0, maximumConcurrentPreparations=1)
        self.assertTrue(portable.empty(dict(cacheSummary=summary, cacheEntries=[])))
        for key in ("entries", "hits", "misses", "preparing", "compiledImageBytes"):
            self.assertFalse(portable.empty(dict(cacheSummary={**summary, key: "1"}, cacheEntries=[])))

    def test_replacement_retains_both_arms_and_their_order(self):
        from types import SimpleNamespace
        from tools.performance import campaign
        from tools.performance.plan import assignment
        with tempfile.TemporaryDirectory() as work:
            args = SimpleNamespace(mode="state", pairs=2, output=Path(work) / "report.json")
            data = {"trials": []}
            visited = []
            for index in campaign.repeated_pairs(args, data):
                visited.append(index)
                for side in assignment(index):
                    status = "unstable" if len(visited) == 1 and side == "reference" else "bracketed"
                    data["trials"].append({"side": side, "commands": {"status": status}})
            self.assertEqual(visited, [0, 0, 1])
            self.assertEqual(len(data["invalid_pairs"][0]["arms"]), 2)
            self.assertEqual(len(data["trials"]), 4)
            with self.assertRaises(ValueError):
                campaign.faults([{"search": {"status": "bracketed"},
                                  "fixed": {"stable": False, "limits": ["tail"]}}])

    def test_installed_trial_cannot_target_an_operator_store(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with self.assertRaises(ValueError):
                installed.clone(folder / "service", folder, state=True)
