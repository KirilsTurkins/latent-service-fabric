"""Cross-publication result recovery with the original dispatcher held."""
from __future__ import annotations

import time
from uuid import uuid4

from tools.java_transaction_qualification import http as web, pending_controls as dispatch
from tools.java_transaction_qualification.inputs import decode, require
from tools.phase2_operator_process import write_json
from tools.phase3_resource_profile import integer
from tools.stateful_reference_metrics import Workload, retired
from tools.stateful_reference_pressure import Controls, choose, held, namespace


def scope(plans, users):
    # The operator must explicitly share the result policy. Route similarity grants nothing.
    left = [plan["entities"]["alice"] for plan in plans]
    right = [plan["entities"]["bob"] for plan in plans]
    require(len(left) == 6 and len({row["publication"] for row in left}) == 6
            and len({row["resultPolicy"] for row in left}) == 1
            and left[0]["resultPolicy"] not in {row["resultPolicy"] for row in right},
            "rollout-independent-publications-shared-result-scope")
    alice, = [user for user in users if user["subject"] == "alice"]
    require(alice.get("rotatedToken") and alice["rotatedToken"] not in {user["token"] for user in users},
            "rollout-explicit-rotation")
    return [dict(user, token=alice["rotatedToken"]) if user is alice else user for user in users]


def redacted(reply, status):
    allowed = {403: b"Forbidden\n", 404: b"Not found\n", 409: b"Conflict\n"}
    require(reply["status"] == status and reply["body"] in (b"", allowed[status])
            and not any(k.lower() == "set-cookie" for k, _ in reply["headers"]),
            f"rollout-expected-redacted-{status}-received-{reply['status']}")


def pending(reply, identity):
    require(reply["status"] == 200 and
            [v for k, v in reply["headers"] if k.lower() == "cache-control"] == ["no-store"] and
            [v for k, v in reply["headers"] if k.lower() == "content-type"] == [web.RESULT_MEDIA] and
            not any(k.lower() == "set-cookie" for k, _ in reply["headers"]),
            f"rollout-effect-header-status-{reply['status']}")
    value = decode(reply["body"], web.MAX_BODY)
    require(set(value) == web.FIELDS | {"effect"}
            and value["profile"] == "transaction-http-v1" and value["representation"] == "effect-status"
            and value["disposition"] == "effect" and value["effect-ids"] == []
            and all(value[k] is None for k in web.FIELDS - {"profile", "representation", "disposition", "effect-ids"})
            and value["effect"] == {"effect-id": identity, "disposition": "pending", "dispatch-attempt": 0}
            and type(value["effect"]["dispatch-attempt"]) is int,
            "rollout-original-pending-effect")


def replay(original, retained, expired):
    if not expired:
        web.replay(original, retained)
        require(retained["representation"] == "application-result", "rollout-original-body")
        return
    require(retained["representation"] == "receipt-only" and retained["result"] is None
            and all(retained[field] == original[field]
                    for field in web.FIELDS - {"result", "representation", "delivery-failure"}),
            "rollout-expired-receipt-changed")


def ledger(client, probe, backend):
    return integer(retired(client, probe, backend.deployment["metadata"]["name"])["retiredLedgers"])


def counts(client, backend, pairs):
    state = namespace(client, backend)
    require(integer(state["commandCount"]) == pairs * 2 and integer(state["pendingEffectCount"]) == pairs * 2,
            "rollout-history-count")


class Rollout:
    def __init__(self, client, plans, users):
        self.plans = plans
        self.client = client
        self.rotated = Workload(scope(plans, users), client.deadline)
        self.writer = Workload(users, client.deadline)
        self.originals = []
        self.final = None

    def seed(self, probe):
        initial = dispatch.inspect_dispatcher(self.client)
        require(not initial["paused"] and not initial["pendingControl"] and initial["pendingEffects"] == "0",
                "rollout-empty-active-dispatcher")
        self.client.evidence = Controls(self.client.directory)
        dispatch.control_dispatcher(self.client, "pause", "rollout-pause-" + uuid4().hex)
        held(self.client, 0)
        writer = self.writer
        for index, plan in enumerate(self.plans):
            backend = choose(self.client, plan, "alice")
            counts(self.client, backend, index)
            before = ledger(self.client, probe, backend)
            prior, _ = writer.query()
            require(not index or prior == self.final, "rollout-mixed-projection")
            units = 41 + index
            keys = {kind: "rollout-" + uuid4().hex for kind in ("edit", "reject")}
            write_json(self.client.directory / (backend.language + "-requests.json"),
                       {"keys": keys, "revision": prior[0], "ifMatch": prior[2], "units": units})
            headers = [("Authorization", "Bearer " + writer.tokens["alice"]), ("Idempotency-Key", keys["edit"])]
            for method in ("GET", "HEAD"):
                redacted(writer.http.request(method, "/drafts/alice/edit", headers=headers), 404)
            rejected, _ = writer.call("edit", 422, key=keys["reject"], edit=(prior, units, True))
            committed, _ = writer.call("edit", 200, key=keys["edit"], edit=(prior, units, False))
            require(rejected["disposition"] == "rejected" and not rejected["effect-ids"]
                    and committed["disposition"] == "committed" and len(committed["effect-ids"]) == 2
                    and committed["attempt-id"] == rejected["attempt-id"] == "1"
                    and all(v["representation"] == "application-result" for v in (committed, rejected)),
                    "rollout-original-terminal")
            original = {"keys": keys, "source": backend.observation(), "edit": committed, "reject": rejected}
            write_json(self.client.directory / (backend.language + "-original.json"), original)
            self.originals.append(original)
            changed, _ = writer.request("edit", key=keys["edit"], edit=(prior, units + 1, False))
            redacted(changed, 409)
            self.final, _ = writer.query()
            require(self.final[:2] == (prior[0] + 1, units) and self.final[2] != prior[2],
                    "rollout-original-projection")
            counts(self.client, backend, index + 1)
            require(ledger(self.client, probe, backend) == before + 4, "rollout-original-execution-count")
        require(len({o[k]["command-id"] for o in self.originals for k in ("edit", "reject")}) == 12
                and len({i for o in self.originals for i in o["edit"]["effect-ids"]}) == 12,
                "rollout-distinct-history")
        return held(self.client, 12)

    def check(self, probe, *, expired):
        held(self.client, 12)
        target = self.rotated
        routes = []
        offset = 2 if expired else 1
        for plan, original in zip(self.plans[offset:] + self.plans[:offset], self.originals, strict=True):
            backend = choose(self.client, plan, "alice")
            before = ledger(self.client, probe, backend)
            for name, status in (("edit", 200), ("reject", 422)):
                key = original["keys"][name]
                result, _ = target.call("result", status, key=key)
                replay(original[name], result, expired)
                other, _ = target.request("result", key=key, subject="bob")
                redacted(other, 403)
            for identity in original["edit"]["effect-ids"]:
                response, _ = target.request("result", key=original["keys"]["edit"], extra=[("Effect-Id", identity)])
                pending(response, identity)
            require(target.query()[0] == self.final, "rollout-overwrote-draft")
            counts(self.client, backend, 6)
            require(ledger(self.client, probe, backend) == before + 1, "rollout-lookup-ran-guest")
            routes.append({"original": original["source"], "selected": backend.observation(),
                           "commandIds": [original[name]["command-id"] for name in ("edit", "reject")],
                           "pending": original["edit"]["effect-ids"]})
        return {"routes": routes, "receiptOnly": expired, "dispatcher": held(self.client, 12)}

    def wait_for_expiry(self):
        # Wait against the recorded deadline, never alter the host clock or issue a probing mutation.
        until = max(integer(o[k]["result-expires-at"]) for o in self.originals for k in ("edit", "reject")) / 1000
        remaining = until - time.time()
        require(remaining <= 185, "rollout-select-short-result-window")
        cutoff = min(self.client.deadline, time.monotonic() + 190)
        while time.time() <= until + 0.1:
            self.client.cancellation.check()
            require(time.monotonic() < cutoff, "rollout-expiry-deadline")
            time.sleep(0.5)

    def totals(self):
        require((self.writer.http.requests, self.rotated.http.requests) == (42, 84), "rollout-bounded-requests")
        return {"requests": 126, "guestExecutions": 36, "retainedCommands": 12, "pendingEffects": 12,
                "guestCount": 6, "dispatcherLeftPaused": True, "providerDeliveryMeasured": False}
