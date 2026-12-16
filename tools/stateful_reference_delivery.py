"""Join the order-draft browser's durable effect IDs to both real fixture peers."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.java_transaction_qualification import current_recipient
from tools.java_transaction_qualification.inputs import decode, require
from tools.nats_test_support import Client
from tools.rust_capsule_project import read_file
from tools.stateful_reference_browser_protocol import LANGUAGES, identifier, integer
from tools.stateful_reference_browser_retirement import MAX_RECEIPT_BYTES

PAYLOAD = b"draft-change-v1:alice"
HTTP = "qualified-http-effect-v1"
EVENT = "nats-jetstream-effect-v1"
ACK = "EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED"


def document(path: Path, limit=8192):
    return decode(read_file(path, limit), limit)


def acknowledged_effects(report: dict) -> dict[str, dict[str, str]]:
    """Only original commits in a reaped, successful six-backend journey count."""
    require(report.get("schemaVersion") == "latent.stateful-reference.browser-conductor.v1"
            and report.get("scope") == "six-backend-matrix" and report.get("passed") is True
            and report.get("coreBrowserQualified") is True and report.get("browserProcessReaped") is True,
            "delivery-requires-completed-browser")
    browser = report["browser"]
    require(browser["schemaVersion"] == "latent.stateful-reference.browser.v2"
            and browser["passed"] is True and browser["transport"] == "real-node-http"
            and browser["scope"] == report["scope"], "delivery-browser-source")
    rows = browser["observations"]
    require(len(rows) == len(report["originals"]) == len(report["selections"]) == len(LANGUAGES)
            and {row["language"] for row in rows} == set(LANGUAGES), "delivery-requires-six-backends")
    expected = {HTTP: {}, EVENT: {}}
    commands = set()
    for row, original, selection in zip(rows, report["originals"], report["selections"], strict=True):
        backend = row["backendInput"]
        selected = [entry for entry in selection["selected"] if entry["backend"]["entity"] == "alice"]
        require(len(selected) == 1 and selected[0]["backend"] == backend
                and selected[0]["nodeSelectionObserved"] is True and selected[0]["httpTriggersSelected"] is True
                and original["language"] == row["language"] == backend["language"] == selection["language"]
                and backend["entity"] == "alice", "delivery-backend-identity")
        commits = [row["lostCommit"], *row["deliveredCommits"]]
        records = original["records"]
        require(len(commits) == 3 and len(records) == 4, "delivery-original-count")
        by_id = {entry["command"]["commandId"]: entry for entry in records}
        for item in [*commits, row["lostRejection"]]:
            command_id = item["commandId"]
            require(identifier(command_id) and command_id not in commands and command_id in by_id,
                    "delivery-original-identity")
            commands.add(command_id)
            entry = by_id[command_id]
            command = entry["command"]
            require(command["metadataDurable"] is True
                    and command["source"]["publicationId"] == backend["publication"]
                    and command["source"]["componentDigest"] == backend["componentDigest"]
                    and command["key"]["clientKey"] == item["clientKey"]
                    and command["key"]["entity"] == "alice"
                    and entry["browserResultDigest"] == item["resultDigest"], "delivery-original-source")
            effects = entry["effects"]
            if item is row["lostRejection"]:
                require(command["outcome"] == "COMMAND_OUTCOME_REJECTED"
                        and command["applicationStateCommitted"] is False
                        and effects == item["effectIds"] == [], "delivery-rejection-has-effects")
                continue
            require(command["applicationStateCommitted"] is True
                    and command["outcome"] == "COMMAND_OUTCOME_COMMITTED"
                    and len(effects) == 2 and {e["providerProfile"] for e in effects} == {HTTP, EVENT}
                    and command["commit"]["effectIds"] == item["effectIds"] == [e["effectId"] for e in effects],
                    "delivery-atomic-effect-pair")
            for effect in effects:
                effect_id = effect["effectId"]
                require(identifier(effect_id) and all(effect_id not in receipts for receipts in expected.values())
                        and effect["commandId"] == command_id
                        and effect["commandAttemptId"] == command["attemptId"]
                        and effect["dispatchAttempt"] == 1 and effect["disposition"] == ACK, "delivery-provider-acknowledgement")
                expected[effect["providerProfile"]][effect_id] = effect["providerReceipt"]
    return expected


def recipient_receipts(directory: Path, declaration: dict, session: int) -> dict[str, str]:
    """The retained HTTP records must be complete after the listener stops."""
    require(integer(session, 1, 3) and directory.is_dir() and not directory.is_symlink(),
            "delivery-recipient-input")
    incarnation = declaration["endpointIncarnation"]
    require(declaration == current_recipient.endpoint(declaration["origin"], incarnation, profile="order-draft")
            and declaration == document(directory / "current-endpoint.json"), "delivery-recipient-endpoint")
    stopped = current_recipient.stopped_observation(
        document(directory / f"current-recipient-stopped-{session}.json"), incarnation)
    require(stopped["retainedRecords"] == stopped["mutations"] == stopped["posts"] == 18
            and stopped["originalRecords"] == stopped["duplicatePosts"] == stopped["lostRepliesAfterAcceptance"] == 0,
            "delivery-recipient-posts")
    seen, sequences = {}, set()
    for ordinal, path in enumerate(directory.iterdir()):
        require(ordinal < current_recipient.MAXIMUM_RECORDS + 8, "delivery-recipient-inventory-bound")
        if not path.name.startswith("lsf-effect-"):
            continue
        row = current_recipient.retained_record(path, incarnation, profile="order-draft")
        require(base64.b64decode(row["payloadBase64"], validate=True) == PAYLOAD, "delivery-recipient-payload")
        identity = row["idempotencyKey"].removeprefix("lsf-effect-")
        seen[identity] = f"{incarnation}:{row['sequence']}:duplicate=0"
        sequences.add(row["sequence"])
    require(len(seen) == 18 and sequences == set(range(1, 19)), "delivery-recipient-sequences")
    return seen


def event_receipts(client: Client, created: str, previous: int) -> dict[str, str]:
    """Use only the original loopback fixture's read-only stream and message APIs."""
    require(integer(previous, 0, 2**64 - 19) and isinstance(created, str) and 10 <= len(created) <= 64,
            "delivery-broker-identity")
    seen = {}
    deadline = time.monotonic() + 60

    def inspect():
        stream = client.request("$JS.API.STREAM.INFO.DURABLE", {})
        config = stream["config"]
        require(stream["created"] == created and config["name"] == "DURABLE"
                and config["subjects"] == ["lsf.deferred.allowed"] and config["max_msgs"] == 64
                and config["discard"] == "new" and config["deny_delete"] is True and config["deny_purge"] is True
                and stream["state"]["last_seq"] == previous + 18, "delivery-stream-continuity")

    inspect()
    for sequence in range(previous + 1, previous + 19):
        require(time.monotonic() < deadline, "delivery-broker-deadline")
        message = client.request("$JS.API.STREAM.MSG.GET.DURABLE", {"seq": sequence})["message"]
        require(message["subject"] == "lsf.deferred.allowed" and message["seq"] == sequence
                and base64.b64decode(message["data"], validate=True) == PAYLOAD, "delivery-event-payload")
        header = base64.b64decode(message["hdrs"], validate=True)
        match = re.fullmatch(rb"NATS/1.0\r\nNats-Expected-Stream: DURABLE\r\n"
                             rb"Nats-Msg-Id: lsf-effect-([a-f0-9]{64})\r\n"
                             rb"Content-Type: application/octet-stream\r\n\r\n", header)
        require(match is not None, "delivery-event-headers")
        seen[match[1].decode("ascii")] = f"DURABLE@{created}:{sequence}:duplicate=0"
    inspect()
    require(len(seen) == 18 and time.monotonic() < deadline, "delivery-event-identities")
    return seen


def verify(report: dict, posted: dict[str, str], published: dict[str, str]) -> dict:
    expected = acknowledged_effects(report)
    require(expected[HTTP] == posted and expected[EVENT] == published, "delivery-provider-correlation")
    return paired_summary(posted, published)


def paired_summary(posted, published) -> dict:
    """Bind the effect ID sets separately from the actual receipt verification."""
    return {"schemaVersion": "latent.stateful-reference.paired-delivery.v1", "backends": len(LANGUAGES),
            "commits": 18, "rejections": 6, "httpPosts": len(posted), "jetStreamMessages": len(published),
            "effectSetDigest": "sha256:" + hashlib.sha256(
                "\n".join(sorted(posted) + sorted(published)).encode("ascii")).hexdigest(),
            "phase4ApplicationQualified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("browser-receipt", "recipient-root", "declaration", "ca"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--session", type=int, default=1)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--server-name", choices=("127.0.0.1", "localhost"), required=True)
    parser.add_argument("--stream-created", required=True)
    parser.add_argument("--previous-sequence", type=int, required=True)
    args = parser.parse_args()
    client = Client(args.port, args.ca, False, server_name=args.server_name)
    report = document(args.browser_receipt, MAX_RECEIPT_BYTES)
    posted = recipient_receipts(args.recipient_root, document(args.declaration), args.session)
    published = event_receipts(client, args.stream_created, args.previous_sequence)
    print(json.dumps(verify(report, posted, published), sort_keys=True))


if __name__ == "__main__":
    main()
