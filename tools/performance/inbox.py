"""Transactional JetStream delivery, a lost acknowledgement and retained recovery."""
import argparse
import json
from pathlib import Path
import tempfile
import time

from . import counter, inbox_broker as broker, installed
from .inbox_node import Inbox
from .plan import file_id, ROOT


def validate(status, *, recovered):
    step = status["lastStep"]
    expected = "accepted" if recovered else "uncertain"
    if (status["executions"] != 1 or status["backendStarts"] != int(not recovered)
            or status["recoveredTerminalDeliveries"] != int(recovered)
            or status["acknowledged"] != int(recovered)
            or status["uncertainAcknowledgements"] != int(not recovered)
            or status["inboxHoldCount"] != int(not recovered)
            or step["recoveredTerminal"] is not recovered or step["terminal"] != "succeeded"
            or step["acknowledgement"] != expected or step["deliveryCount"] != 1 + int(recovered)
            or step["streamSequence"] != "1"):
        raise ValueError(f"unexpected inbox disposition on {expected} acknowledgement")
    if recovered:
        if step["error"] is not None or step.get("inboxHoldReason") is not None:
            raise ValueError("unresolved acknowledgement")
    elif (step["error"] != "uncertain" or not status["deliveryErrors"]
          or step.get("inboxHoldReason") != "acknowledgement-unconfirmed"):
        raise ValueError("failed source acknowledgement not accounted")
    return {key: status[key] for key in ("pulls", "executions", "backendStarts", "recoveredTerminalDeliveries",
                                          "deliveryErrors", "acknowledged", "uncertainAcknowledgements")}


def retained(report, scope):
    selected = report["selectedDelivery"]
    if (report["inputBinding"] != scope or not report["enrolled"]
            or selected["history"] != "retained-commit" or selected["streamSequence"] != "1"
            or selected["retention"]["attemptGeneration"] != "1" or selected["retention"]["effectCount"] != "0"):
        raise ValueError("first committed inbox delivery required")
    return selected


def exercise(inbox, directory):
    scope = inbox.enroll()
    with broker.peer.running(directory) as client:
        with inbox.serve():
            start = time.monotonic_ns()
            receipt = client.request(broker.TOPIC, [1, 7, False])
            published = time.monotonic_ns()
            if receipt.get("stream") != "INBOX" or receipt.get("seq") != 1:
                raise ValueError("unexpected stream or message sequence")
            first = broker.wait_for(client, acknowledged=0, delivered=1)
            if first["pending"] != 1 or first["stream"] != 1:
                raise ValueError("one outstanding delivery required")
            until = time.monotonic() + 3
            while inbox.query() != [{"ok": "7"}]:
                if time.monotonic() >= until:
                    raise TimeoutError("committed counter not visible")
                time.sleep(.01)
            visible = time.monotonic_ns()
            # Allow the original, bounded acknowledgement exchange to finish
            # before stopping. The durable consumer cannot redeliver for 6s.
            time.sleep(1.1)
            if broker.inspect(client) != first:
                raise ValueError("source changed before restart")
        initial = validate(inbox.status(), recovered=False)
    delivery = inbox.recover("inspect-inbox-delivery", streamSequence="1")
    original = retained(delivery, scope)
    broker.restore_ack(directory)
    time.sleep(6)
    with broker.peer.running(directory) as client:
        if broker.inspect(client) != first:
            raise ValueError("durable consumer changed across restart")
        restart = time.monotonic_ns()
        with inbox.serve():
            observed = broker.wait_for(client, acknowledged=1, delivered=2)
            confirmed = time.monotonic_ns()
            if (observed["created"] != first["created"] or observed["stream"] != 1 or observed["pending"]
                    or inbox.query() != [{"ok": "7"}]):
                raise ValueError("redelivery changed the counter or the input source")
        recovery = validate(inbox.status(), recovered=True)
        report = inbox.recover("inspect-inbox-broker", streamSequence="1")
        progress = report["brokerProgress"]
        if (retained(report, scope) != dict(original, streamPosition="within-observed-range")
                or progress["consumerCreated"] != first["created"]
                or progress["deliveredConsumerSequence"] != "2" or progress["deliveredStreamSequence"] != "1"
                or progress["acknowledgementFloorConsumerSequence"] != "2"
                or progress["acknowledgementFloorStreamSequence"] != "1"
                or progress["acknowledgementPending"] != "0" or progress["pending"] != "0"
                or progress["streamRetainedMessages"] != "1"):
            raise ValueError("broker and retained command diverged")
    return {"publish_ns": published - start, "publish_ack_to_visible_ns": visible - published,
            "restart_to_source_ack_ns": confirmed - restart, "first": initial, "recovery": recovery,
            "distinct_commits": 1, "deliveries": 2, "counter": 7}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("installation", "node", "control", "archive", "signer", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    args = parser.parse_args()
    helper = ROOT / "tools/native-fixture/target/release/latent-native-vm-fixture"
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="inbox-") as work:
        root = Path(work).resolve()
        package = counter.build(root / "build", ROOT / "target/release/examples/capsule_contracts")
        release = args.installation.resolve(strict=True)
        source = counter.setup(root, release, package, helper)
        directory = root / "broker"
        profile = broker.provision(directory, args.archive, args.signer)
        path = root / "trial"
        path.mkdir(mode=0o700)
        resources = json.loads((package / "deployment.json").read_bytes())["spec"]["resources"]
        inbox = Inbox(path, source, args.node, args.control, profile, resources)
        result = exercise(inbox, directory)
        result.update(node=file_id(args.node), control=file_id(args.control), broker=broker.peer.SERVER,
                      component=inbox.fixture.deployed["componentDigest"], publication=inbox.publication)
    installed.write(args.output, result)


if __name__ == "__main__":
    main()
