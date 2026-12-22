"""Stopped-node enrollment and application reads for the private inbox test."""
import base64
import copy
import json
import subprocess
import time

from tools.dev_workflow import paths
from tools.native_vm_counter import CONTRACT, DATA, NAME, NAMESPACE, POLICY, SERVICE
from . import inbox_broker as broker
from . import installed


def grant(document, hosts, publication):
    caller, = hosts["configuredTriggerCallers"]
    if (caller["subject"], caller["tenant"], caller["ownerKind"], caller["recoveryKind"]) != (
            broker.SUBJECT, "examples", "trigger", "original-caller"):
        raise ValueError("unexpected trigger caller")
    policy = copy.deepcopy(document)
    user, admin = policy["rules"]
    if (user["principals"] != [{"kind": "user", "subject": "counter-user"}]
            or admin["principals"] != [{"kind": "administrator", "subject": "installation-operator"}]
            or user["publications"] != [publication] or set(user["operations"]) != set(DATA)):
        raise ValueError("original test policy required")
    trigger = copy.deepcopy(user)
    trigger.update(id="trigger", principals=[{"kind": "trigger", "subject": broker.SUBJECT}])
    scope, = trigger["resources"]["scopes"]
    scope.update(recoveryKind=caller["recoveryKind"], recoveryScope=caller["recoveryScope"])
    admin["operations"].append("namespace-enroll-inbox-source")
    policy["rules"].append(trigger)
    return policy


class Inbox:
    def __init__(self, path, source, node, control, profile, resources):
        self.node, self.control = node, control
        self.fixture = installed.clone(source, path, state=True)
        self.path = path
        self.publication = self.fixture.deployed["publication"]
        self.active = path / "inbox-node.json"
        installed.write(self.active, dict(self.fixture.settings, transactionalTriggers=profile))
        installed.write(path / "read.json", dict(resources, stateWriteBytes=0, wallTimeLimitMillis=20000))
        installed.write(path / "query.json", [1])
        operator, = installed.read(path / "operator.json")["profiles"]
        self.credential = path / "operator-token"
        paths.write_new(self.credential, operator["token"].encode())
        self.sequence = 0

    def serve(self):
        return installed.serve(self.node, self.control, self.fixture,
                               enforce=False, cpus=None, client_cpus=None)

    def enroll(self):
        p = subprocess.run([self.node, "inspect-transaction-hosts", "--config", self.active],
                           timeout=90, check=True, capture_output=True)
        hosts = json.loads(p.stdout)
        if hosts["schemaVersion"] != "latent.transaction-host-inspection.v1":
            raise ValueError("expected native host inspection")
        # Let the protected admission clock lease elapse before each new owner.
        time.sleep(6)
        with self.serve():
            policy = installed.call(self.control, self.fixture, ["policy", "--kind", "policy",
                                                                 "get", "--id", POLICY])["policy"]
            path = self.path / "policy.json"
            installed.write(path, grant(policy["document"], hosts, self.publication))
            applied = installed.call(self.control, self.fixture, [
                "policy", "--kind", "policy", "apply", "--id", POLICY, "--file", path,
                "--operation-id", "inbox-policy", "--expected-generation", str(policy["generation"])])
            if applied["receipt"]["operationId"] != "inbox-policy":
                raise ValueError("missing inbox grant receipt")
        self.fixture.node = self.active
        source = self.recover("inspect-inbox-source")
        if source["enrolled"]:
            raise ValueError("new unenrolled source required")
        accepted = self.recover("enroll-inbox-source", expectedScope=source["inputBinding"],
                                expectedView=source["view"], expectedCheckpointGeneration=source["checkpointGeneration"])
        if (not accepted["enrolled"] or accepted["inputBinding"] != source["inputBinding"]
                or accepted["checkpointGeneration"] != source["checkpointGeneration"] + 1):
            raise ValueError("inbox enrollment did not advance exactly once")
        time.sleep(6)
        return accepted["inputBinding"]

    def recover(self, action, **fields):
        self.sequence += 1
        path = self.path / f"request-{self.sequence}.json"
        installed.write(path, {"publication": self.publication,
                               "request": dict(action=action, binding=broker.INPUT, **fields)})
        time.sleep(6)
        result = subprocess.run([self.node, "transaction-recovery", "--config", self.active,
                                 "--credential-file", self.credential, "--tenant", "examples",
                                 "--request-file", path], timeout=90, check=True, capture_output=True)
        doc = json.loads(result.stdout)
        if (doc["schemaVersion"] != "latent.native-transaction-recovery.v2"
                or not doc["operationSucceeded"] or not doc["catalogsRetired"]
                or not doc["retirement"]["physicallyRetired"] or not doc["retirement"]["clean"]
                or doc["retirement"]["liveWorkers"] or doc["retirement"]["acceptedJobs"]
                or doc["result"]["action"] != action or doc["result"]["binding"] != broker.INPUT):
            raise ValueError("inbox recovery or physical retirement failed")
        return doc["result"]

    def query(self):
        data = installed.call(self.control, self.fixture, [
            "transaction", "query", "--namespace", NAMESPACE, "--incarnation", "1",
            "--service", SERVICE, "--contract", CONTRACT, "--function", "query", "--route", NAME,
            "--input", self.path / "query.json", "--budget", self.path / "read.json"], app=True)
        invocation = data["invocation"]
        if (invocation["publicationId"] != self.publication or invocation["result"]["kind"] != "success"
                or invocation["componentDigest"] != self.fixture.deployed["componentDigest"]):
            raise ValueError("wrong counter or failed query")
        payload = invocation["result"]["value"]["payload"]
        if payload["encoding"] != "base64":
            raise ValueError("unexpected counter payload")
        return json.loads(base64.b64decode(payload["data"], validate=True))

    def status(self):
        log = self.path / f"server-{self.fixture.launches}.log"
        if log.stat().st_size > 1024**2:
            raise ValueError("unexpected server output size")
        stopped = json.loads(log.read_bytes().splitlines()[-1])
        report = stopped["report"]
        triggers = report["triggers"]
        if (stopped["event"] != "stopped" or not stopped["clean"] or not report["clean"]
                or not triggers["joined"] or not triggers["clean"] or triggers["status"]["activeDeliveries"]
                or report["activeActivations"] or report["activeRpcs"] or report["liveStores"]
                or report["activeLeases"] or report["instanceReservations"]):
            raise ValueError("inbox resources still live after shutdown")
        return triggers["status"]
