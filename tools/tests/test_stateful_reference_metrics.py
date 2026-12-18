"""Control the guest workload's boundaries without manufacturing live receipts."""
import base64
import json
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from tools import stateful_reference_metrics as metrics
from tools.phase2_operator_process import WorkflowError


def query(revision="4"):
    token = b"NV\x02" + bytes(32) + (1).to_bytes(8, "little") * 4
    data = {"draft-id": "alice", "revision": revision, "units": 8, "namespace-view": list(token),
            "key-version": {"some": list(b"SV" + token[2:])}}
    return {"disposition": "query", "state-view": base64.b64encode(token).decode(),
            "result": {"body-base64": base64.b64encode(json.dumps([{"ok": data}]).encode()).decode()}}


def users():
    return [{"subject": "alice", "token": "a" * 24}, {"subject": "bob", "token": "b" * 24}]


class DraftMeasurements(unittest.TestCase):
    def test_execution_counts_pin_both_intervals_and_allow_an_existing_baseline(self):
        def sample(value):
            return {"retiredLedgers": str(value)}

        self.assertEqual(metrics.ledger_deltas(sample(42), sample(53), sample(56)), 14)
        for committed, last in ((52, 56), (54, 56), (53, 55), (53, 57), (0, 0)):
            with self.assertRaisesRegex(ValueError, "guest-execution-count"):
                metrics.ledger_deltas(sample(42), sample(committed), sample(last))

    def test_full_width_read_and_exact_view(self):
        value = query(str(2**64 - 1))
        revision, units, match = metrics.projection(value)
        self.assertEqual((revision, units), (2**64 - 1, 8))
        self.assertTrue(base64.b64decode(match).startswith(b"SV\x02"))
        value["state-view"] = match
        with self.assertRaisesRegex(ValueError, "query-view"):
            metrics.projection(value)
        for number in ("00", "1.5", str(2**64), True):
            with self.assertRaises((WorkflowError, ValueError)):
                metrics.projection(query(number))

    def test_overlapping_read_requires_one_complete_projection_and_an_extra_execution(self):
        old = (3, 10, "v1")
        new = (4, 20, "v2")
        self.assertEqual(metrics.coherent(old, old, new), "before")
        self.assertEqual(metrics.coherent(new, old, new), "after")
        for mixed in ((4, 10, "v1"), (3, 20, "v1"), (3, 10, "v2")):
            with self.assertRaisesRegex(ValueError, "mixed-view"):
                metrics.coherent(mixed, old, new)
        samples = [{"retiredLedgers": str(n)} for n in (10, 22, 25)]
        self.assertEqual(metrics.ledger_deltas(*samples, overlap=True), 15)
        with self.assertRaisesRegex(ValueError, "guest-execution-count"):
            metrics.ledger_deltas(*samples)

    def test_explicit_retry_retains_the_original_precondition_and_uses_the_returned_fence(self):
        workload = metrics.Workload(users(), time.monotonic() + 60, overlap=True)
        edit = ((5, 37, "original"), 42, False)
        first = {"disposition": "aborted", "command-id": "fixed", "attempt-id": "1",
                 "abort-fence": {"owner-fence": "prior"}, "effect-ids": []}
        second = dict(first, **{"attempt-id": "2", "abort-fence": {"owner-fence": "current"}})
        workload.call = Mock(side_effect=[(second, 7), (second, 8)])
        saved = {}
        workload.retry_stale(saved.__setitem__, "stale", edit, first)
        mutation, result = workload.call.call_args_list
        self.assertEqual(mutation.kwargs["edit"], edit)
        self.assertEqual(mutation.kwargs["key"], result.kwargs["key"])
        headers = dict(mutation.kwargs["extra"])
        self.assertEqual(headers["Command-Retry-Key"], saved["retry"]["requestId"])
        self.assertEqual(json.loads(base64.b64decode(headers["Command-Abort-Fence"])), first["abort-fence"])
        for invalid in (dict(first, disposition="in-progress"), second, dict(first, **{"abort-fence": None})):
            with self.assertRaisesRegex(ValueError, "proven-abort-required"):
                workload.retry_stale(saved.__setitem__, "stale", edit, invalid)
        self.assertEqual(workload.call.call_count, 2)

    def test_two_deliberate_retries_match_one_fence_and_only_one_new_owner(self):
        workload = metrics.Workload(users(), time.monotonic() + 60, overlap=True, concurrent_retry=True)
        edit = ((5, 37, "original"), 42, False)
        first = {"disposition": "aborted", "command-id": "fixed", "attempt-id": "1",
                 "abort-fence": {"owner-fence": "prior"}, "effect-ids": []}
        second = dict(first, **{"attempt-id": "2", "abort-fence": {"owner-fence": "current"}})
        saved, sent = {}, {}

        def send(operation, *, key, edit, extra, pair, transport=None):
            index = 0 if transport is None else 1
            self.assertIn("retry", saved)
            self.assertEqual((operation, key), ("edit", "stale"))
            sent[index] = (edit, dict(extra))
            pair.attach(None)
            return {"body": b"Unavailable\n" if not index else b"outcome", "headers": [],
                    "status": 409 if index else 503}, 17

        workload.request = send
        workload.call = Mock(return_value=(second, 21))
        with patch.object(metrics.web, "response", return_value=second) as parse:
            verdict = workload.retry_stale(saved.__setitem__, "stale", edit, first)
        parse.assert_called_once_with(409, b"outcome", [])
        self.assertEqual((verdict["attempt"], verdict["winningIndex"]), ("2", 1))
        self.assertEqual(len(sent), 2)
        for index, field in enumerate(("requestId", "contenderId")):
            actual, headers = sent[index]
            self.assertEqual(edit, actual)
            self.assertEqual(headers["Command-Retry-Key"], saved["retry"][field])
            self.assertEqual(json.loads(base64.b64decode(headers["Command-Abort-Fence"])), first["abort-fence"])
        self.assertNotEqual(sent[0], sent[1])
        workload.call.assert_called_once_with("result", 409, key="stale")

    def test_retry_competition_rejects_two_winners_and_disclosure(self):
        workload = metrics.Workload(users(), time.monotonic() + 60, overlap=True, concurrent_retry=True)
        for status, body, error in ((409, b"", "outcomes"), (202, b"", "outcomes"), (503, b"detail", "refusal")):
            def send(*args, transport=None, **kwargs):
                return {"status": status if transport else 409, "headers": [], "body": body}, 1
            workload.request = send
            with self.assertRaisesRegex(ValueError, error):
                workload.competing_retries("key", (), (), ())

    def test_unexpected_post_status_keeps_original_and_never_resubmits(self):
        workload = metrics.Workload(users(), time.monotonic() + 60)
        workload.query = Mock(return_value=((3, 37, "original"), 42))
        workload.http.request = Mock(return_value={"status": 503})
        output = {}
        with self.assertRaisesRegex(ValueError, "edit-expected-200-received-503"):
            workload.run(output.__setitem__, Mock())
        workload.http.request.assert_called_once()
        args, kwargs = workload.http.request.call_args
        self.assertEqual(args, ("POST", "/drafts/alice/edit"))
        self.assertEqual(dict(kwargs["headers"])["Idempotency-Key"], output["originals"]["clientKeys"]["edit"])
        self.assertEqual(dict(kwargs["headers"])["If-Match"], '"original"')
        self.assertEqual(json.loads(kwargs["body"])[0]["expected-revision"], "3")
        self.assertEqual(json.loads(kwargs["body"])[0]["units"], 38)
        self.assertNotIn(users()[0]["token"], json.dumps(output))

    def test_authority_is_fixed_and_java_fixture_is_unchanged(self):
        deadline = time.monotonic() + 60
        with self.assertRaises(ValueError):
            metrics.web.Http(metrics.HOST, deadline)
        with self.assertRaises(ValueError):
            metrics.DraftHttp("other.localhost:19092", deadline)
        with self.assertRaises(ValueError):
            metrics.Workload([users()[0], users()[0]], deadline)

    def test_prepared_schedule_keeps_original_preconditions_across_failures(self):
        workload = metrics.Workload(users(), time.monotonic() + 60)
        original, latest = (5, 6, "first"), (6, 37, "second")
        workload.query = Mock(side_effect=[(original, 5)] * 5 + [(latest, 7)] * 7)
        committed = {"command-id": "one", "disposition": "committed", "effect-ids": ["a", "b"]}
        aborted = {"command-id": "two", "disposition": "aborted", "effect-ids": [], "abort-fence": {"x": 1}}
        rejected = {"command-id": "three", "disposition": "rejected", "effect-ids": []}
        workload.call = Mock(side_effect=[(value, 8) for value in (committed, committed, None, aborted, rejected, rejected)])
        output = {}
        with patch.object(metrics.web, "replay") as replay:
            observed = workload.run(output.__setitem__, lambda: {"idle": True})
        self.assertEqual(replay.call_count, 2)
        self.assertEqual(observed["commands"], ["one", "two", "three"])
        self.assertEqual(workload.call.call_args_list[3].kwargs["edit"][0], original)
        self.assertEqual(workload.call.call_args_list[4].kwargs["edit"][0], latest)
        self.assertEqual(output["rejection"]["ifMatch"], "second")
        self.assertEqual(workload.query.call_count + workload.call.call_count, 18)

    def test_retirement_requires_complete_topology_and_memory_accounting(self):
        client = Mock(deadline=time.monotonic() + 60)
        inventory = {"topology": {"available": True, "complete": True, "entries": [
            {"ownership": "activation-scoped", "activeCount": "0"}]},
            "quotas": {"usage": {"bytes": "0"}}, "queueDepth": "0",
            "cellCapacity": [{"observationAvailable": True, "active": 0, "quarantined": 0, "queueDepth": 0}],
            "cacheSummary": {"available": True, "preparing": 0, "preparingSourceBytes": 0, "preparingMetadataBytes": 0}}
        counters = dict.fromkeys(metrics.ACTIVE_COUNTERS, "0")
        providers = {"nextPageToken": None, "nodeUsage": {"scope": "node", "unavailable": [], "counters": counters}}
        client.call.side_effect = lambda name, *args: {"data": {"inventory": inventory} if name == "node" else providers}
        probe = SimpleNamespace(sample=lambda: {"treeComplete": True, "metrics": {
            "processes": 1, "listeners": 2, "udpSockets": 0}})
        with self.assertRaisesRegex(ValueError, "requires-runtime-accounting"):
            metrics.retired(client, probe, "draft")
        counters.update(runtime_roots="0", broker_memory_registered="1", broker_memory_released="0",
                        broker_stack_maps="2", broker_stack_unmaps="2", broker_stack_mapped_bytes="100",
                        broker_stack_unmapped_bytes="100")
        with patch.object(metrics.time, "sleep", side_effect=lambda _: counters.update(broker_memory_released="1")):
            self.assertEqual(metrics.retired(client, probe, "draft")["settlingSamples"], 2)
        inventory["topology"]["complete"] = False
        with self.assertRaisesRegex(ValueError, "topology-unavailable"):
            metrics.retired(client, probe, "draft")
