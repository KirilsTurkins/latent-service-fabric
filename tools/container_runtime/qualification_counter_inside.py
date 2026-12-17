"""Private container controller. Only public, authenticated fixtures go in the image."""

from pathlib import Path
import os
import secrets
import sys
import time

LAB = Path(__file__).resolve().parent
RELEASE = Path("/opt/lsf/release")
WORK = Path("/srv/controller")
DATA = Path("/var/lib/lsf")
sys.path[:0] = [str(LAB), "/opt/lsf/runtime"]

import native_vm_guest as guest
from native_vm_counter import Counter
from native_runtime.configuration import client_document
from native_runtime.common import InstallError
from probe import observe
from storage import transfer


def initialize(counter):
    _, evidence = guest.run([sys.executable, "-I", LAB / "qualification_primitives.py", DATA], timeout=30)
    node = {"formatVersion": 1, "securityProfile": "local-experimental-v1", "dataDirectory": str(DATA),
            "bind": "127.0.0.1:50051", "nodeId": "lsf-" + secrets.token_hex(8),
            "shutdownGraceMillis": 5000, "execution": {"maximumWallTimeMillis": 5000},
            "audit": {"mode": "durable"}, "supplyChain": {"mode": "trusted-local"},
            "limits": {"maximumPayloadBytes": 2097152},
            "httpIngress": {"formatVersion": 1, "bind": "127.0.0.1:18080", "transport": {"mode": "loopback"},
                            "authentication": {"mode": "public-origins", "origins": [{
                                "authority": "frontend.example.test", "subject": "frontend-browser", "tenant": "examples"}]},
                            "limits": {"maximumConnections": 4, "maximumExchanges": 2, "maximumBufferBytes": 25165824,
                                       "maximumRequestsPerConnection": 8, "headerTimeoutMillis": 8000}},
            "credentials": [{"token": secrets.token_urlsafe(32), "subject": "installation-operator",
                             "tenant": "examples", "role": "operator"}]}
    guest.write(counter.node, node)
    guest.write(counter.operator, client_document(node))
    counter.configure()
    for name in ("state", "state-checkpoint"):
        (DATA / name).mkdir(mode=0o700)
    sys.stdout.buffer.write(evidence)


def wait_ready(counter):
    node_id = guest.value(counter.node)["nodeId"]
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            if observe(node_id) == (True, True):
                return
        except InstallError as error:
            if str(error) != "probe-node-unavailable":
                raise
        time.sleep(0.5)
    raise guest.Failure("authenticated-probe-never-ready")


def copy_stopped():
    source, backup, restored = Path("/srv/owner"), Path("/srv/archive/copy"), Path("/srv/archive/restored")
    saved = transfer(source, backup, "snapshot")
    entries = guest.value(backup / "SNAPSHOT-COMPLETE.json")["entries"]
    guest.require(entries["data/state/transaction-state.redb"]["size"] > 0
                  and entries["data/state-checkpoint"]["kind"] == "directory", "counter-state-missing-from-snapshot")
    reopened = transfer(backup, restored, "restore")
    guest.require(saved["entries"] == reopened["entries"] == len(entries), "snapshot-entry-count-mismatch")


def exercise(action):
    if action == "copy":
        return copy_stopped()
    if action == "allocate":
        for name in ("data", "cache", "config"):
            (Path("/srv/owner") / name).mkdir(mode=0o700)
        return
    plan = {"inputDirectory": str(WORK), "counterFixture": str(LAB / "counter"),
            "admissionPolicy": str(LAB / "policy.json")}
    counter = Counter(plan, guest, release_directory=RELEASE)
    counter.operator = guest.CONFIG / "client.json"
    if action == "initialize":
        return initialize(counter)
    if action in ("publish", "deploy", "create", "commit", "verify"):
        wait_ready(counter)
    if action == "publish":
        return guest.write(WORK / "selected.json", counter.publish())
    selected = guest.value(WORK / "selected.json")
    if action == "inspect":
        guest.write(WORK / "hosts.json", counter.inspect(selected))
    elif action == "deploy":
        counter.deploy(selected, guest.value(WORK / "hosts.json"))
    elif action == "activate":
        counter.replace_node(counter.active(selected))
    elif action == "create":
        counter.create(selected)
    elif action == "commit":
        guest.write(WORK / "original.json", counter.commit(selected))
    elif action == "verify":
        counter.verify(guest.value(WORK / "original.json"), "container-replacement")
    else:
        raise guest.Failure("unexpected-controller-action")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        guest.require(os.geteuid() == os.getegid() == 10001, "expected-unprivileged-controller")
        exercise(sys.argv[1])
    except (guest.Failure, InstallError) as error:
        print(guest.LAST, str(error), file=sys.stderr)
        sys.exit(1)
