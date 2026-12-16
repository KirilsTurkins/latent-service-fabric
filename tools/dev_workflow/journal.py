"""Persist intent before one mutation; recover only by the original identity."""
from __future__ import annotations

import secrets
import re
from pathlib import Path

from . import operation_observation, state
from .common import DevError, digest, encode, members, require

MAX_HISTORY = 32
RPC_FAILURE_CODES = frozenset({
    "cancelled", "unknown", "deadline-exceeded", "unimplemented", "internal",
    "unavailable", "data-loss", "out-of-range", "resource-exhausted",
    "invalid-argument", "not-found", "already-exists", "permission-denied",
    "unauthenticated", "failed-precondition", "aborted",
})


class Journal:
    def __init__(self, root: Path, node: str, tenant: str, *, settle=None):
        self.root, self.node, self.tenant = root, node, tenant
        self.settle = settle

    def read(self) -> dict:
        if not (self.root / "operations.json").exists():
            return {"schemaVersion": "latent.dev.operations.v1", "node": self.node,
                    "tenant": self.tenant, "pending": None, "history": []}
        value = state.load(self.root, "operations.json")
        members(value, {"schemaVersion", "node", "tenant", "pending", "history"})
        require(value["schemaVersion"] == "latent.dev.operations.v1" and value["node"] == self.node
                and value["tenant"] == self.tenant, "operation-owner-mismatch")
        require(isinstance(value["history"], list) and len(value["history"]) <= MAX_HISTORY, "operation-history-limit")
        return value

    def begin(self, kind: str, intent: dict) -> dict:
        require(kind in {"release", "deployment", "invoke", "policy", "transaction-command", "aggregate-create"}, "operation-kind")
        value = self.read()
        if value["pending"] is not None:
            raise DevError("recover-original-operation-before-new-mutation", uncertain=True)
        operation = {"id": "dev-" + secrets.token_hex(16), "kind": kind, "intent": intent,
                     "requestDigest": digest(encode(intent)), "node": self.node, "tenant": self.tenant,
                     "state": "prepared"}
        value["pending"] = operation
        state.atomic(self.root, "operations.json", value)
        return operation

    def finish(self, operation: dict, result: dict, *, transaction=None) -> dict:
        value = self.read()
        require(value["pending"] == operation, "operation-journal-conflict")
        if result.get("outcomeKnown") is not True:
            error = result.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            category = result.get("category")
            rpc_code = error.get("grpcCode") if isinstance(error, dict) else None
            rpc_observation = ({"grpcCode": rpc_code}
                if code == "rpc-failed" and category == "transport-failure"
                and type(rpc_code) is str and rpc_code in RPC_FAILURE_CODES else {})
            observation = {
                "id": operation["id"], "kind": operation["kind"], "resultSha256": digest(encode(result)),
                "outcomeKnown": False, "requestDispatched": result.get("requestDispatched") is True,
                "category": category if category in {"transport-failure", "platform-failure", "not-found"} else "unknown",
                "code": code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,100}", code) else None,
                **rpc_observation,
            }
            detail = operation_observation.currentness(result)
            if detail is not None:
                observation["failureDetail"] = detail
            state.atomic(self.root, "last-operation-observation.json", observation)
            raise DevError("operation-outcome-uncertain-use-recover", uncertain=True)
        if operation["kind"] == "policy" and result.get("category") == "success":
            from .policy_operations import confirm
            try:
                confirm(operation, result)
            except DevError as error:
                raise DevError(error.code, uncertain=True) from None
        # Commit idempotent local consequences before releasing this intent. A
        # crash between the two writes recovers the same ID and repeats only the
        # local metadata write, never the remote operation.
        if self.settle is not None:
            try:
                self.settle(operation, result)
            except DevError as error:
                raise DevError(error.code, uncertain=True) from None
        record = {"id": operation["id"], "kind": operation["kind"], "requestDigest": operation["requestDigest"],
                  "category": result["category"], "resultSha256": digest(encode(result)),
                  "source": operation["intent"].get("source")}
        if transaction is not None:
            require(operation["kind"] == "transaction-command", "unexpected-transaction-selector")
            record["transaction"] = transaction
        require(len(encode(record)) <= 4096, "operation-receipt-byte-limit")
        value["history"] = (value["history"] + [record])[-MAX_HISTORY:]
        value["pending"] = None
        state.atomic(self.root, "operations.json", value)
        return result

    def execute(self, kind: str, intent: dict, call) -> dict:
        operation = self.begin(kind, intent)
        # There is deliberately no exception handler that resubmits this call.
        return self.finish(operation, call(operation["id"]))

    def recover(self, lookup) -> dict:
        value = self.read()
        pending = value["pending"]
        require(pending is not None, "no-pending-operation")
        try:
            return self._recover(pending, lookup)
        except DevError as error:
            # Any inconclusive validation still retains the original intent.
            raise DevError(error.code, uncertain=True) from None

    def _recover(self, pending: dict, lookup) -> dict:
        result = lookup(pending["kind"], pending["id"])
        data = result.get("data", {})
        if pending["kind"] in {"release", "deployment"} and result.get("category") == "success":
            prefix = {"release": "RELEASE", "deployment": "DEPLOYMENT"}[pending["kind"]] + "_OPERATION_LOOKUP_DISPOSITION_"
            disposition = data.get("lookup", data.get("disposition", ""))
            if disposition == prefix + "UNKNOWN":
                raise DevError("original-operation-unknown-or-expired-no-replay", uncertain=True)
            if disposition == prefix + "UNCERTAIN":
                raise DevError("original-operation-durability-uncertain-no-replay", uncertain=True)
        if pending["kind"] == "policy" and data.get("mutationOutcome") == "unknown":
            raise DevError("original-operation-unknown-or-expired-no-replay", uncertain=True)
        if result.get("outcomeKnown") is not True:
            raise DevError("recovery-transport-outcome-unknown", uncertain=True)
        if pending["kind"] == "aggregate-create":
            require(result.get("category") == "success", "original-namespace-receipt-unavailable-no-replay")
        elif pending["kind"] == "policy":
            require(result.get("category") == "success", "original-policy-receipt-unavailable-no-replay")
        elif pending["kind"] == "invoke":
            require(result.get("category") == "success", "original-activation-receipt-unavailable-no-replay")
            require(data.get("activationId") == pending["id"], "recovered-activation-identity")
            # Public status retains the last lifecycle phase (for example
            # running); completion is a separate terminal state, never a phase.
            require(data.get("phase") in {"received", "resolved", "admitted", "queued", "materializing", "running",
                                          "suspended", "preparing_commit", "committed", "effects_pending"}
                    and data.get("terminalState") in {
                "completed", "rejected", "cancelled", "deadline_exceeded", "resource_exhausted",
                "guest_trap", "state_conflict", "dependency_failed", "platform_failed"},
                    "activation-cleanup-not-terminal")
            outcome = data.get("terminalOutcome")
            completed_at = data.get("terminalAtUnixMillis")
            require(isinstance(outcome, dict) and outcome.get("kind") in {"success", "declared-error", "platform-failure"}
                    and isinstance(data.get("finalConsumption"), dict)
                    and isinstance(completed_at, str) and re.fullmatch(r"0|[1-9][0-9]{0,19}", completed_at)
                    and int(completed_at) <= 18446744073709551615
                    and (data["terminalState"] == "completed") == (outcome["kind"] in {"success", "declared-error"}),
                    "activation-terminal-outcome-required")
            result = {**result, "category": outcome["kind"]}
        else:
            disposition = data.get("lookup", data.get("disposition", ""))
            receipt = data.get("receipt")
            expected = {"release": "RELEASE_OPERATION_LOOKUP_DISPOSITION_FOUND",
                        "deployment": "DEPLOYMENT_OPERATION_LOOKUP_DISPOSITION_FOUND"}[pending["kind"]]
            if not isinstance(receipt, dict) or disposition != expected:
                raise DevError("original-operation-unknown-or-expired-no-replay", uncertain=True)
            require(receipt.get("operationId") == pending["id"] and receipt.get("tenant") == self.tenant,
                    "recovered-operation-identity")
            for name in ("expectedGeneration", "expectedStateVersion"):
                if name in pending["intent"]:
                    require(receipt.get(name) == pending["intent"][name], "recovered-precondition-mismatch")
            if pending["kind"] == "release" and receipt.get("disposition") == "RELEASE_OPERATION_DISPOSITION_REJECTED":
                result = {**result, "category": "platform-failure", "error": {"code": "original-publication-rejected"}}
        return self.finish(pending, result)
