"""Correlate synthetic browser, durable command and provider records."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools import stateful_reference_delivery as delivery
from tools.tests.test_stateful_reference_browser_protocol import fixture, ident


CREATED = "2026-01-15T10:20:30.000000000Z"
ORIGIN = {"scheme": "https", "host": "localhost", "port": 443}
INCARNATION = ident(42)


def journey():
    sources, browser = fixture(6)
    report = {"schemaVersion": "latent.stateful-reference.browser-conductor.v1",
              "scope": browser["scope"], "passed": True, "browserProcessReaped": True,
              "coreBrowserQualified": True, "browser": browser, "originals": [], "selections": []}
    posted, published = {}, {}
    for backend, row in zip(sources, browser["observations"], strict=True):
        report["selections"].append({"language": row["language"], "selected": [
            {"backend": backend, "nodeSelectionObserved": True, "httpTriggersSelected": True}]})
        records = []
        for item in (row["lostCommit"], row["lostRejection"], *row["deliveredCommits"]):
            committed = bool(item["effectIds"])
            command = {"commandId": item["commandId"], "attemptId": "attempt", "metadataDurable": True,
                       "source": {"publicationId": backend["publication"], "componentDigest": backend["componentDigest"]},
                       "key": {"clientKey": item["clientKey"], "entity": "alice"},
                       "applicationStateCommitted": committed, "commit": {"effectIds": list(item["effectIds"])},
                       "outcome": "COMMAND_OUTCOME_" + ("COMMITTED" if committed else "REJECTED")}
            effects = []
            if committed:
                http, event = item["effectIds"]
                posted[http] = f"{INCARNATION}:{len(posted) + 1}:duplicate=0"
                published[event] = f"DURABLE@{CREATED}:{len(published) + 3}:duplicate=0"
                for eid, provider, receipt in ((http, delivery.HTTP, posted[http]),
                                               (event, delivery.EVENT, published[event])):
                    effects.append({"effectId": eid, "commandId": command["commandId"], "commandAttemptId": "attempt",
                                    "providerProfile": provider, "providerReceipt": receipt,
                                    "dispatchAttempt": 1, "disposition": delivery.ACK})
            records.append({"command": command, "effects": effects, "browserResultDigest": item["resultDigest"]})
        report["originals"].append({"language": row["language"], "records": records})
    return report, posted, published


def encode(data):
    return base64.b64encode(data).decode("ascii")


class Stream:
    def __init__(self, ids):
        self.ids = list(ids)
        self.inspections = 0

    def request(self, subject, request):
        if subject == "$JS.API.STREAM.INFO.DURABLE" and not request:
            self.inspections += 1
            return {"created": CREATED, "config": {"name": "DURABLE", "subjects": ["lsf.deferred.allowed"],
                    "max_msgs": 64, "discard": "new", "deny_delete": True, "deny_purge": True},
                    "state": {"last_seq": 20}}
        if subject != "$JS.API.STREAM.MSG.GET.DURABLE":
            raise AssertionError(subject)
        seq = request["seq"]
        header = ("NATS/1.0\r\nNats-Expected-Stream: DURABLE\r\nNats-Msg-Id: lsf-effect-"
                  + self.ids[seq - 3] + "\r\nContent-Type: application/octet-stream\r\n\r\n")
        return {"message": {"subject": "lsf.deferred.allowed", "seq": seq,
                            "data": encode(delivery.PAYLOAD), "hdrs": encode(header.encode("ascii"))}}


def recipient(directory, ids):
    declaration = delivery.current_recipient.endpoint(ORIGIN, INCARNATION, profile="order-draft")
    (directory / "current-endpoint.json").write_text(json.dumps(declaration))
    stopped = {"schemaVersion": "latent.synthetic.current-post-recipient.v1", "endpointIncarnation": INCARNATION,
               "recipientDeliveryQualified": False, "requests": 36, "posts": 18, "gets": 18, "profileProbes": 18,
               "mutations": 18, "retainedRecords": 18, "originalRecords": 0, "duplicatePosts": 0,
               "lostRepliesAfterAcceptance": 0, "connections": 36, "refusedConnections": 0,
               "activeConnections": 0, "workerThreads": 0, "listenerClosed": True}
    (directory / "current-recipient-stopped-1.json").write_text(json.dumps(stopped))
    for sequence, identity in enumerate(ids, 1):
        key = "lsf-effect-" + identity
        row = {"formatVersion": 1, "endpointIncarnation": INCARNATION, "idempotencyKey": key,
               "bodyDigest": hashlib.sha256(delivery.PAYLOAD).hexdigest(), "payloadBase64": encode(delivery.PAYLOAD),
               "sequence": sequence, "createdAtMillis": 1}
        (directory / (key + ".json")).write_text(json.dumps(row))
    return declaration


class DeliveryTests(unittest.TestCase):
    def test_exact_paired_receipts_and_stopped_recipient(self):
        report, posted, published = journey()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            declaration = recipient(directory, posted)
            actual = delivery.recipient_receipts(directory, declaration, 1)
            self.assertEqual(actual, posted)
            next(directory.glob("lsf-effect-*")).unlink()
            with self.assertRaisesRegex(ValueError, "sequences"):
                delivery.recipient_receipts(directory, declaration, 1)
        stream = Stream(published)
        events = delivery.event_receipts(stream, CREATED, 2)
        self.assertEqual(events, published)
        self.assertEqual(stream.inspections, 2)
        result = delivery.verify(report, actual, events)
        self.assertEqual((result["commits"], result["rejections"]), (18, 6))
        self.assertFalse(result["phase4ApplicationQualified"])
        with self.assertRaisesRegex(ValueError, "correlation"):
            delivery.verify(report, actual, delivery.event_receipts(Stream(reversed(published)), CREATED, 2))

    def test_stream_identity_sequence_and_message_ids(self):
        _, _, published = journey()
        for created, previous, ids in ((CREATED + "x", 2, published), (CREATED, 1, published),
                                       (CREATED, 2, [ident(77)] * 18)):
            with self.assertRaises(ValueError):
                delivery.event_receipts(Stream(ids), created, previous)

    def test_failures_wrong_publications_replays_and_cross_provider_substitutions(self):
        for fault in ("incomplete", "publication", "attempt", "duplicate", "rejection", "pending", "wrong-provider"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                report, posted, published = journey()
                records = report["originals"][2]["records"]
                effect = records[0]["effects"][0]
                if fault == "incomplete":
                    report["browserProcessReaped"] = False
                elif fault == "publication":
                    records[0]["command"]["source"]["publicationId"] = "other"
                elif fault == "attempt":
                    effect["commandAttemptId"] = "other"
                elif fault == "duplicate":
                    effect["dispatchAttempt"] = 2
                elif fault == "rejection":
                    records[1]["effects"].append(effect)
                elif fault == "pending":
                    effect["disposition"] = "EFFECT_DISPOSITION_PENDING"
                else:
                    posted, published = published, posted
                delivery.verify(report, posted, published)
