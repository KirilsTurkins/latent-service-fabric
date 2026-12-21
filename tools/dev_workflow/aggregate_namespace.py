"""Journal the first namespace incarnation and recover only by its original operation."""
from __future__ import annotations

from . import state
from .client import successful
from .common import digest, encode, require, sha

NAMESPACE = "transactional-aggregate"
RECEIPT = "aggregate-creation.json"


def selector(intent):
    return ("--namespace", intent.get("namespace", NAMESPACE), "--incarnation", "1",
            "--authorization-publication", intent["publication"])


def create(root, client, journal, directory, publication, document):
    require(not (root / RECEIPT).exists(), "aggregate-namespace-create-already-confirmed")
    require(state.load(root, "last-deployment.json")["publication"] == publication,
            "original-aggregate-deployment-required")
    state.atomic(directory, "namespace.json", document)
    intent = {"publication": publication, "stateSchema": sha(document["stateSchema"]),
              "configurationSha256": digest(encode(document)), "expectedGeneration": "0"}
    if directory == root / 'counter':
        owner = state.load(directory, 'owner.json')
        require(owner['schema'] == intent['stateSchema'] and owner['namespace'].startswith('counter-'),
                'counter-namespace-owner-changed')
        intent['namespace'] = owner['namespace']
    result = journal.execute("aggregate-create", intent, lambda operation: client.call(
        "state", "create", *selector(intent), "--operation-id", operation, "--expected-generation", "0",
        "--configuration", directory / "namespace.json"))
    successful(result)
    return state.load(root, RECEIPT)


def settle(root, operation, result):
    intent, data = operation["intent"], result["data"]
    receipt = data.get("receipt")
    require(isinstance(receipt, dict) and receipt.get("operationId") == operation["id"]
            and receipt.get("namespace") == {"tenant": operation["tenant"], "namespace": intent.get("namespace", NAMESPACE), "incarnation": "1"}
            and receipt.get("mutation") == "NAMESPACE_MUTATION_KIND_CREATE"
            and receipt.get("status") == "NAMESPACE_STATUS_ACTIVE"
            and receipt.get("beforeGeneration") in (None, "0") and receipt.get("afterGeneration") == "1"
            and receipt.get("disposition") == "STATE_OPERATION_DISPOSITION_COMMITTED"
            and receipt.get("stateSchema") == intent["stateSchema"]
            and isinstance(data.get("auditAcknowledgement"), dict), "original-audited-namespace-receipt-required")
    value = {"operationId": operation["id"], "namespace": receipt["namespace"], "audited": True,
             "stateSchema": intent["stateSchema"], "publication": intent["publication"],
             "configurationSha256": intent["configurationSha256"]}
    if (root / RECEIPT).exists():
        require(state.load(root, RECEIPT) == value, "original-aggregate-namespace-required")
    else:
        state.atomic(root, RECEIPT, value)


def recover(client, journal, pending):
    def lookup(kind, key):
        require(kind == "aggregate-create" and key == pending["id"], "original-namespace-operation-required")
        result = client.call("state", "operation", *selector(pending["intent"]), "--operation-id", key)
        data = result["data"]
        # The read RPC has distinct receipt slots for state and namespace operations.
        return {**result, "data": {"receipt": data.get("namespaceReceipt"),
                                   "auditAcknowledgement": data.get("auditAcknowledgement")}}

    return journal.recover(lookup)
