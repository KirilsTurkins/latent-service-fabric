"""Bounded HTTP timings and retirement checks on an owned order-draft node."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import re
import time
from threading import Barrier
from uuid import uuid4

from tools.java_transaction_qualification import http as web
from tools.java_transaction_qualification.inputs import decode, require
from tools.phase2_operator_scenario import NODE_ID
from tools.phase3_resource_profile import ACTIVE_COUNTERS, integer, quiescent
from tools.stateful_reference_deployment import HOST


class DraftHttp(web.Http):
    host = HOST.split(":")[0]


def version(value, kind):
    require(type(value) is list and len(value) == 67
            and all(type(b) is int and 0 <= b < 256 for b in value), "draft-version-shape")
    encoded = base64.b64encode(bytes(value)).decode("ascii")
    web.view_token(encoded, kind=kind)
    return encoded


def projection(query, entity="alice"):
    require(query["disposition"] == "query", "draft-expected-fresh-query")
    frame = decode(web.canonical_base64(query["result"]["body-base64"], 4096), 4096)
    require(type(frame) is list and len(frame) == 1 and set(frame[0]) == {"ok"}, "draft-query-result")
    value = frame[0]["ok"]
    require(set(value) == {"draft-id", "revision", "units", "namespace-view", "key-version"}
            and value["draft-id"] == entity and type(value["revision"]) is str
            and type(value["units"]) is int and 0 <= value["units"] <= 10000
            and version(value["namespace-view"], b"NV") == query["state-view"], "draft-query-view")
    key = value["key-version"]
    require(key == {"none": None} or isinstance(key, dict) and set(key) == {"some"}, "draft-key-version")
    match = "absent" if "none" in key else version(key["some"], b"SV")
    return integer(value["revision"]), value["units"], match


class InFlight:
    """Hold both responses until the two independent HTTP requests are on the wire."""

    def __init__(self):
        self.both = Barrier(2, timeout=5)

    def attach(self, _socket):
        self.both.wait()

    def detach(self):
        pass


def coherent(observed, prior, current):
    require(observed in (prior, current), "draft-mixed-view")
    return "before" if observed == prior else "after"


def retry_headers(stale, request):
    require(stale["disposition"] == "aborted" and stale["attempt-id"] == "1"
            and stale["abort-fence"] and not stale["effect-ids"], "draft-first-proven-abort-required")
    fence = json.dumps(stale["abort-fence"], separators=(",", ":"), sort_keys=True).encode()
    return [("Command-Retry-Key", request), ("Command-Abort-Fence", base64.b64encode(fence).decode("ascii"))]


class Workload:
    """One edit, one stale precondition and one business rejection per backend."""

    def __init__(self, users, deadline, *, overlap=False, concurrent_retry=False):
        require(not concurrent_retry or overlap, "draft-retry-requires-overlap")
        require(type(users) is list and len(users) == 2 and {u["subject"] for u in users} == {"alice", "bob"}
                and all(re.fullmatch(r"[A-Za-z0-9._~-]{16,512}", u["token"]) for u in users)
                and users[0]["token"] != users[1]["token"], "draft-private-users")
        self.tokens = {u["subject"]: u["token"] for u in users}
        self.http = DraftHttp(HOST, deadline, maximum_requests=120 if overlap else 108)
        self.reader = DraftHttp(HOST, deadline, maximum_requests=6) if overlap else None
        self.contender = DraftHttp(HOST, deadline, maximum_requests=6) if concurrent_retry else None

    def concurrent_edit(self, original, key, units):
        # The reader has its own connection and request budget. Only the controlling thread can mutate.
        pair = InFlight()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.call, "query?input=WyJhbGljZSJd", 200, transport=self.reader, pair=pair)
            commit, duration = self.call("edit", 200, key=key, edit=(original, units, False), pair=pair)
            snapshot, elapsed = future.result()
        return commit, duration, projection(snapshot), elapsed

    def competing_retries(self, key, edit, left, right):
        """Submit two distinct, deliberate requests against the same retired owner."""
        pair = InFlight()
        with ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(self.request, "edit", key=key, edit=edit, extra=right, transport=self.contender, pair=pair)
            attempts = [self.request("edit", key=key, edit=edit, extra=left, pair=pair), other.result()]
        statuses = [value["status"] for value, _ in attempts]
        require(sorted(statuses) == [409, 503], f"draft-retry-outcomes-{statuses[0]}-{statuses[1]}")
        winner = statuses.index(409)
        admitted, elapsed = attempts[winner]
        refused, refusal = attempts[1 - winner]
        require(refused["body"] == b"Unavailable\n"
                and not any(k.lower() == "set-cookie" for k, _ in refused["headers"]), "draft-retry-refusal")
        return (web.response(409, admitted["body"], admitted["headers"]), elapsed,
                {"winningIndex": winner, "competingStatus": 503, "competingNanos": refusal})

    def retry_stale(self, record, key, edit, original):
        request = "retry-" + uuid4().hex
        headers = retry_headers(original, request)
        saved = {"requestId": request, "clientKey": key, "fence": original["abort-fence"],
                 "expectedRevision": str(edit[0][0]), "ifMatch": edit[0][2], "units": edit[1]}
        if self.contender:
            saved["contenderId"] = "retry-" + uuid4().hex
            require(saved["contenderId"] != request, "draft-retry-request-identities")
            other = retry_headers(original, saved["contenderId"])
        record("retry", saved)
        competition = {}
        if self.contender:
            retried, duration, competition = self.competing_retries(key, edit, headers, other)
        else:
            retried, duration = self.call("edit", 409, key=key, edit=edit, extra=headers)
        require(retried["disposition"] == "aborted" and retried["command-id"] == original["command-id"]
                and retried["attempt-id"] == "2" and not retried["effect-ids"]
                and retried["abort-fence"]["owner-fence"] != original["abort-fence"]["owner-fence"],
                "draft-explicit-stale-retry")
        recovered, lookup = self.call("result", 409, key=key)
        require(all(recovered[name] == retried[name] for name in
                    ("command-id", "attempt-id", "disposition", "effect-ids", "abort-fence")),
                "draft-recovered-abort-fence")
        return {**competition, "attempt": retried["attempt-id"], "retryNanos": duration, "lookupNanos": lookup}

    def request(self, operation, *, key=None, edit=None, subject="alice", extra=(), transport=None, pair=None,
                entity="alice"):
        require(entity in ("alice", "bob"), "draft-entity")
        headers = [("Authorization", "Bearer " + self.tokens[subject])]
        if key is not None:
            headers.append(("Idempotency-Key", key))
        data = None
        if edit is not None:
            (revision, _, match), units, reject = edit
            headers.append(("If-Match", '"' + match + '"'))
            data = json.dumps([{"draft-id": entity, "expected-revision": str(revision), "units": units,
                                "reject": reject}], separators=(",", ":")).encode()
        began = time.monotonic_ns()
        response = (transport or self.http).request("GET" if data is None else "POST", f"/drafts/{entity}/" + operation,
                                                  body=data, headers=[*headers, *extra], owner=pair)
        return response, time.monotonic_ns() - began

    def call(self, operation, status, **arguments):
        response, elapsed = self.request(operation, **arguments)
        require(response["status"] == status,
                f"draft-{operation.split('?')[0]}-expected-{status}-received-{response['status']}")
        if status == 403:
            require(b"body-base64" not in response["body"], "draft-foreign-result-disclosure")
            return None, elapsed
        return web.response(status, response["body"], response["headers"]), elapsed

    def query(self, entity="alice"):
        encoded = base64.urlsafe_b64encode(json.dumps([entity]).encode()).rstrip(b"=").decode("ascii")
        value, elapsed = self.call("query?input=" + encoded, 200, subject=entity, entity=entity)
        return projection(value, entity), elapsed

    def run(self, record, observe):
        keys = {kind: "measure-" + uuid4().hex for kind in ("edit", "stale", "reject")}
        # Retain exact keys and prior preconditions even if the response is lost.
        prior, cold = self.query()
        before = []
        for _ in range(4):
            value, elapsed = self.query()
            require(value == prior, "draft-baseline-changed")
            before.append(elapsed)
        units = 37 if prior[1] != 37 else 38
        record("originals", {"clientKeys": keys, "expectedRevision": str(prior[0]), "ifMatch": prior[2], "units": units})
        if self.reader:
            commit, edit, snapshot, read_time = self.concurrent_edit(prior, keys["edit"], units)
        else:
            commit, edit = self.call("edit", 200, key=keys["edit"], edit=(prior, units, False))
        require(commit["disposition"] == "committed" and len(set(commit["effect-ids"])) == 2,
                "draft-committed-pair")
        after = []
        current = None
        for _ in range(5):
            value, elapsed = self.query()
            require(value[:2] == (prior[0] + 1, units) and value[2] != prior[2]
                    and (current is None or value == current), "draft-query-after-commit")
            after.append(elapsed)
            current = value
        replay, recovered = self.call("result", 200, key=keys["edit"])
        web.replay(commit, replay)
        success = observe()
        _, denied = self.call("result", 403, key=keys["edit"], subject="bob")
        stale, conflict = self.call("edit", 409, key=keys["stale"], edit=(prior, units, False))
        require(stale["disposition"] == "aborted" and stale["abort-fence"] and not stale["effect-ids"],
                "draft-stale-edit-not-aborted")
        controls = {}
        if self.reader:
            controls["concurrentQuery"] = {"observed": coherent(snapshot, prior, current), "elapsedNanos": read_time}
            controls["explicitRetry"] = self.retry_stale(record, keys["stale"], (prior, units, False), stale)
        unchanged, after_conflict = self.query()
        require(unchanged == current, "draft-stale-edit-wrote-state")
        record("rejection", {"clientKey": keys["reject"], "expectedRevision": str(current[0]),
                             "ifMatch": current[2], "units": units, "reject": True})
        rejected, rejection = self.call("edit", 422, key=keys["reject"], edit=(current, units, True))
        require(rejected["disposition"] == "rejected" and not rejected["effect-ids"], "draft-rejection-effects")
        retained, recovered_rejection = self.call("result", 422, key=keys["reject"])
        web.replay(rejected, retained)
        final, last = self.query()
        require(final == current, "draft-failure-wrote-state")
        return {**controls, "timingsNanos": {"firstPreparedQuery": cold, "before": before, "commit": edit, "after": after,
                                 "replay": recovered, "denied": denied, "stale": conflict, "reject": rejection,
                                 "afterStale": after_conflict, "replayRejection": recovered_rejection, "finalQuery": last},
                "commands": [c["command-id"] for c in (commit, stale, rejected)], "effectIds": commit["effect-ids"],
                "afterCommit": success, "afterFailures": observe()}


def ledger_deltas(before, after_commit, after_failures, *, overlap=False):
    """Count execution owners, independently of the HTTP result dispositions."""
    first, committed, last = (integer(row["retiredLedgers"]) for row in (before, after_commit, after_failures))
    # Ten serial queries, one optional concurrent query and one edit. Then two queries and a rejection.
    # Recovery, subject checks and a stale precondition cannot execute the guest.
    require((committed - first, last - committed) == (11 + int(overlap), 3), "draft-guest-execution-count")
    return last - first


def retired(client, probe, deployment):
    """Observe authenticated owners separately from process-wide memory and threads."""
    deadline = min(client.deadline, time.monotonic() + 8)
    for attempt in range(12):
        inventory = client.call("node", "get", NODE_ID)["data"]["inventory"]
        providers = client.call("capability", "list", "--deployment", deployment, "--include-node-usage")["data"]
        require(providers["nextPageToken"] is None and providers["nodeUsage"]["scope"] == "node",
                "draft-node-provider-inventory")
        topology = inventory["topology"]
        require(topology["available"] and topology["complete"] and topology["entries"], "draft-topology-unavailable")
        require(all(integer(row["configuredCount"]) == integer(row["activeCount"]) == 0
                    for row in topology["entries"] if row["ownership"] == "service-resident"),
                "draft-resident-service-owner")
        counters = providers["nodeUsage"]["counters"]
        require({"runtime_roots", "broker_memory_registered", "broker_memory_released",
                 "broker_stack_maps", "broker_stack_unmaps", "broker_stack_mapped_bytes",
                 "broker_stack_unmapped_bytes"} <= counters.keys(), "draft-requires-runtime-accounting")
        idle = (quiescent({"inventory": inventory, "capabilities": providers})
                and all(integer(value) == 0 for value in inventory["quotas"]["usage"].values())
                and all(integer(row["activeCount"]) == 0 for row in topology["entries"]
                        if row["ownership"] == "activation-scoped")
                and integer(counters["runtime_roots"]) == 0
                and integer(counters["broker_memory_registered"]) == integer(counters["broker_memory_released"])
                and integer(counters["broker_stack_maps"]) == integer(counters["broker_stack_unmaps"])
                and integer(counters["broker_stack_mapped_bytes"]) == integer(counters["broker_stack_unmapped_bytes"]))
        if idle:
            os_sample = probe.sample()
            if os_sample["treeComplete"]:
                metrics = os_sample["metrics"]
                require(metrics["processes"] == 1 and metrics["listeners"] == 2 and metrics["udpSockets"] == 0,
                        "draft-physical-owners")
                return {"settlingSamples": attempt + 1, "os": metrics, "cache": inventory["cacheSummary"],
                        "cellCapacity": inventory["cellCapacity"], "queued": inventory["queueDepth"],
                        "activeProviders": {k: counters[k] for k in ACTIVE_COUNTERS},
                        "retiredLedgers": counters["broker_memory_released"], "runtimeRoots": counters["runtime_roots"],
                        "stackUnmaps": counters["broker_stack_unmaps"]}
        require(time.monotonic() < deadline, "draft-retirement-deadline")
        time.sleep(0.05)
    raise ValueError("draft-retirement-observations-exhausted")
