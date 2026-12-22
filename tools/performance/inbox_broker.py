"""An authenticated, single-outstanding-message JetStream input for the counter."""
import secrets
import time

from tools import dev_packaged_transaction_peer as peer
from tools.dev_workflow import paths, state
from tools.native_vm_counter import CONTRACT, NAME, NAMESPACE, SERVICE

INPUT = "counter-input"
SUBJECT = "counter-ingress"
TOPIC = "lsf.trigger.a"
ACK = "$JS.ACK.INBOX.INPUT.>"


def provision(directory, archive, signer):
    directory.mkdir(mode=0o700)
    if archive.stat().st_size > 8 * 1024**2:
        raise ValueError("unexpected broker archive size")
    peer.install(directory, archive.read_bytes())
    tls = peer.initialize(directory, signer)["configuration"]
    password = secrets.token_hex(32)
    paths.write_new(directory / "input-password", password.encode("ascii"))
    config = state.load(directory, "nats.conf")
    users = config["authorization"]["users"]
    operator, = (user for user in users if user["user"] == "operator")
    operator["permissions"]["publish"].append(TOPIC)
    # Withhold only the source acknowledgement. All inspection, pull, policy
    # and result-read checks on the real node remain in force.
    users.append({"user": "input", "password": password, "permissions": {
        "publish": ["$JS.API.STREAM.INFO.INBOX", "$JS.API.CONSUMER.INFO.INBOX.INPUT",
                    "$JS.API.CONSUMER.MSG.NEXT.INBOX.INPUT"],
        "subscribe": ["_INBOX.LSF.>"]}})
    state.atomic(directory, "nats.conf", config)
    with peer.running(directory) as client:
        qualification = client.create_input()
    budget = {"cpuFuel": 100000000, "memoryBytes": 67108864, "wallTimeMillis": 1000,
              "childCalls": 0, "outboundRequests": 0, "blobReadBytes": 0, "blobWriteBytes": 0, "logBytes": 0}
    transaction = {"processingScope": "counter", "namespace": NAMESPACE, "incarnation": 1,
                   "qualification": qualification, "duplicateWindowMillis": 30000,
                   "stateReadBytes": 4194304, "stateWriteBytes": 2097152, "effectCount": 0}
    binding = {"id": INPUT, "tenant": "examples", "principalSubject": SUBJECT,
               "service": SERVICE, "contract": CONTRACT, "function": "update", "route": NAME,
               "stream": "INBOX", "consumer": "INPUT", "filterSubject": TOPIC,
               "budget": budget, "transaction": transaction}
    state.atomic(directory, "incoming.json", {
        "formatVersion": 1, "endpoint": tls["endpoint"], "publicRoots": False,
        "extraRoots": tls["extraRoots"], "bindings": [binding], "maximumPayloadBytes": 1024,
        "operationTimeoutMillis": 1000, "pollIntervalMillis": 10, "maximumDeliveries": 3,
        "ackWaitMillis": 6000, "redeliveryDelayMillis": 100})
    return {"id": "incoming", "epoch": 1, "configurationFile": str(directory / "incoming.json"),
            "credentialDirectory": str(directory), "startPaused": False,
            "credentials": [{"tenant": "examples", "reference": "input-credential",
                             "file": "input-password", "username": "input"}]}


def restore_ack(directory):
    config = state.load(directory, "nats.conf")
    account, = (user for user in config["authorization"]["users"] if user["user"] == "input")
    account["permissions"]["publish"].append(ACK)
    state.atomic(directory, "nats.conf", config)


def inspect(client):
    status = client.request("$JS.API.CONSUMER.INFO.INBOX.INPUT", {})
    return {"delivered": status["delivered"]["consumer_seq"], "stream": status["delivered"]["stream_seq"],
            "acknowledged": status["ack_floor"]["stream_seq"], "pending": status["num_ack_pending"],
            "redelivered": status["num_redelivered"], "created": status["created"]}


def wait_for(client, *, acknowledged, delivered):
    until = time.monotonic() + 4
    while True:
        observed = inspect(client)
        if observed["acknowledged"] == acknowledged and observed["delivered"] == delivered:
            return observed
        if time.monotonic() > until:
            raise TimeoutError(f"unexpected durable consumer state {observed}")
        time.sleep(.025)
