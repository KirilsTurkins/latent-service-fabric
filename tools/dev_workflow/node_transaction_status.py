"""Read the original application command and optionally one linked effect."""
from __future__ import annotations

import re

from . import node_transaction_command as tx
from .common import integer, members, require

_LOOKUP = "transaction-status-lookup-unavailable"
_MISMATCH = "transaction-status-identity-mismatch"


def validate(arguments):
    members(arguments, {"clientKey"}, {"effectId"})
    key = arguments["clientKey"]
    require(isinstance(key, str) and re.fullmatch(r"dev-[0-9a-f]{32}", key),
            "transaction-status-original-client-key-required")
    if "effectId" in arguments:
        _hex(arguments["effectId"], "transaction-status-effect-id-required")


def _hex(value, reason=_MISMATCH):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value), reason)
    return value


def _decimal(value):
    require(isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,19}", value), _MISMATCH)
    integer(int(value), 0, 2**64 - 1)
    return value


def _lookup(app, action, selector, *args):
    reply = app.call("transaction", action, *selector, *args)
    require(reply.get("outcomeKnown") is True and isinstance(reply.get("data"), dict), _LOOKUP)
    data = reply["data"]
    # The native CLI returns exit 3 for a successful lookup of a business
    # rejection. That is a durable result, even after its body expires.
    rejected = (action == "lookup" and isinstance(data.get("command"), dict)
                and data["command"].get("outcome") == tx.REJECTED)
    require(reply.get("category") == ("declared-error" if rejected else "success"), _LOOKUP)
    return data


def _command(command, record):
    require(tx.confirmed_disposition(command) and command.get("commandId") == record["commandId"]
            and command.get("attemptId") == record["attemptId"], _MISMATCH)
    commit = command.get("commit")
    committed = command["outcome"] == tx.COMMITTED
    require(command.get("applicationStateCommitted") is committed, _MISMATCH)
    effects, receipt = [], None
    if committed:
        require(isinstance(commit, dict) and commit.get("commandId") == command["commandId"]
                and commit.get("attemptId") == command["attemptId"], _MISMATCH)
        receipt = _hex(commit.get("receiptId"))
        effects = commit.get("effectIds")
        require(isinstance(effects, list) and len(effects) <= 128
                and len({_hex(e) for e in effects}) == len(effects), _MISMATCH)
    else:
        require(commit is None, _MISMATCH)
    retention = command.get("retention")
    require(isinstance(retention, dict) and type(retention.get("payloadAvailable")) is bool, _LOOKUP)
    timing = {field: None if retention.get(field) is None else _decimal(retention[field])
              for field in ("payloadExpiresAtUnixMillis", "identityExpiresAtUnixMillis", "remainingRecoveryMillis")}
    return {"clientKey": command["key"]["clientKey"], "commandId": command["commandId"],
            "attemptId": command["attemptId"], "disposition": command["outcome"],
            "applicationStateCommitted": committed, "receiptId": receipt, "effectIds": effects,
            "payloadAvailable": retention["payloadAvailable"], **timing}


def _effect(effect, parent, effect_id):
    require(isinstance(effect, dict) and effect.get("effectId") == effect_id
            and effect.get("commandId") == parent["commandId"]
            and effect.get("commandAttemptId") == parent["attemptId"], _MISMATCH)
    disposition = effect.get("disposition")
    require(isinstance(disposition, str) and re.fullmatch(r"EFFECT_DISPOSITION_[A-Z_]{1,48}", disposition)
            and disposition != "EFFECT_DISPOSITION_UNSPECIFIED", _LOOKUP)
    return {"effectId": effect_id, "disposition": disposition,
            "dispatchAttempt": integer(effect.get("dispatchAttempt"), 0, 2**32 - 1),
            "occurredAtUnixMillis": _decimal(effect.get("occurredAtUnixMillis"))}


def inspect(root, operator, journal, arguments):
    from .transaction_profile import application_client

    validate(arguments)
    key = arguments["clientKey"]
    history = journal.read()
    pending = history["pending"]
    require(pending is None or pending["id"] != key, "transaction-status-pending-use-recover")
    matches = [r for r in history["history"] if r["id"] == key and r["kind"] == "transaction-command"]
    require(len(matches) == 1 and isinstance(matches[0].get("transaction"), dict),
            "transaction-status-saved-selector-unavailable")
    record = members(matches[0]["transaction"], {"intent", "commandId", "attemptId"})
    intent = members(record["intent"], set(tx.HISTORY_FIELDS))
    _hex(record["commandId"])
    _decimal(record["attemptId"])
    require(all(isinstance(value, str) and value and not value.startswith("-") and "\0" not in value
                and len(value.encode()) <= 256 for field, value in intent.items()
                if field != "entity" or value is not None), _MISMATCH)
    # This verifies the live application subject even after credential rotation.
    # No operator fallback and no lookup of a different (e.g. latest) attempt.
    app, _ = application_client(root, operator, original=intent["caller"])
    operation = {"id": key, "tenant": journal.tenant, "intent": intent}
    selector = tx.lookup_selector(operation)
    data = _lookup(app, "lookup", selector, "--attempt-id", record["attemptId"])
    command = _command(tx.select_command(operation, data.get("command")), record)
    result = {"transactionCommand": command}
    if "effectId" in arguments:
        effect_id = arguments["effectId"]
        require(effect_id in command["effectIds"], "transaction-status-effect-not-in-original-commit")
        data = _lookup(app, "effect", selector, "--effect-id", effect_id)
        result["effect"] = _effect(data.get("effect"), command, effect_id)
    return result
