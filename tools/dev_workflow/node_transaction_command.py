"""Execute a declared test command and recover only the original durable outcome."""
from __future__ import annotations

from . import state
from .common import DevError, digest, encode, integer, members, require
from .node_transaction_query import canonical_bytes, project_invocation, validate_scope

COMMITTED = "COMMAND_OUTCOME_COMMITTED"
REJECTED = "COMMAND_OUTCOME_REJECTED"
ABORTED = "COMMAND_OUTCOME_ABORTED"
TERMINAL_DISPOSITIONS = {COMMITTED, REJECTED, ABORTED}


def validate(case: dict) -> None:
    scope = validate_scope(case, "transactionCommand", {"expectedVersions", "expectedEffectCount"})
    require("transactional-command" in case["requires"], "transaction-command-scenario-requirement")
    expected = scope.get("expectedVersions", [])
    require(isinstance(expected, list) and len(expected) <= 128, "transaction-command-expectations")
    keys = set()
    for row in expected:
        members(row, {"key"}, {"absent", "version"})
        key = canonical_bytes(row["key"], 1024, "transaction-command-expectation-key")
        require(key not in keys, "transaction-command-duplicate-expected-key")
        keys.add(key)
        if "version" in row:
            require("absent" not in row, "transaction-command-expectation-choice")
            canonical_bytes(row["version"], 256, "transaction-command-expectation-version")
        else:
            require(row.get("absent") is True, "transaction-command-expectation-choice")
    if "expectedEffectCount" in scope:
        integer(scope["expectedEffectCount"], 0, 128)


def require_installation(case: dict, tenant: str, deployed: dict, configuration: dict, companion: bytes) -> None:
    from .common import decode
    from .transaction_binding import validate as validate_binding

    scope = case["transactionCommand"]
    declaration = decode(companion)
    validate_binding(companion, capsule=case["service"], deployment=deployed["deployment"], binding=declaration["binding"])
    require(scope["namespace"] == declaration["namespace"] and any(
        item["operation"] == case["function"] and item["mode"] == "strict-command"
        for item in declaration["operations"]), "transaction-command-scenario-outside-signed-companion")
    expected = {"tenant": tenant, "contract": case["contract"], "function": case["function"],
                "deployment": deployed["deployment"], "publication": deployed["publication"],
                "componentDigest": deployed["componentDigest"], "companionDigest": digest(companion),
                "binding": declaration["binding"], "incarnation": int(scope["incarnation"]),
                "entity": scope.get("entity"), "route": scope.get("route")}
    installed = configuration.get("operations", [])
    matches = [row for row in installed if all(row.get(key) == value for key, value in expected.items())]
    require(len(matches) == 1, "transaction-command-scenario-installation-mismatch")


def execute(root, cli, journal, case: dict, raw: bytes, budget: dict, revision: dict) -> dict:
    if journal.read()["pending"] is not None:
        raise DevError("recover-original-operation-before-new-mutation", uncertain=True)
    scope = case["transactionCommand"]
    expected = scope.get("expectedVersions", [])
    state.atomic(root, "test-budget.json", budget)
    versions = root / "test-expected-versions.json"
    if expected:
        state.atomic(root, versions.name, expected)
    intent = {"case": case["id"], "service": case["service"], "contract": case["contract"],
              "operation": case["function"], "namespace": scope["namespace"], "incarnation": scope["incarnation"],
              "entity": scope.get("entity"), "route": scope.get("route"), "publication": revision["publicationId"],
              "inputSha256": digest(raw), "budgetSha256": digest(encode(budget)),
              "expectedVersionsSha256": digest(encode(expected))}
    operation = journal.begin("transaction-command", intent)
    options = []
    for field in ("entity", "route"):
        if field in scope:
            options.extend(["--" + field, scope[field]])
    if expected:
        options.extend(["--expected-versions", str(versions)])
    reply = cli.call("--phase4", "transaction", "invoke", "--service", case["service"], "--contract", case["contract"],
                     "--function", case["function"], "--namespace", scope["namespace"], "--incarnation", scope["incarnation"],
                     "--client-key", operation["id"], "--input", "-", "--budget", str(root / "test-budget.json"),
                     "--rpc-timeout-ms", str(case["timeoutMillis"] + 1000), *options, stdin=raw,
                     timeout=case["timeoutMillis"] / 1000 + 5)
    data = reply["data"]
    command = data.get("command")
    if reply.get("outcomeKnown") is not True or reply.get("requestDispatched") is False:
        return journal.finish(operation, reply)
    if not isinstance(command, dict) or not confirmed_disposition(command):
        # A decoded RPC response can describe an unresolved command. Keep
        # the original intent until lookup proves a durable disposition.
        return journal.finish(operation, {**reply, "outcomeKnown": False})
    try:
        command = select_command(operation, command)
    except DevError as error:
        raise DevError(error.code, uncertain=True) from None
    invocation = data["invocation"]
    projected = project_invocation(invocation, invocation)
    projected["transactionCommand"] = summarize(command)
    return journal.finish(operation, {**reply, "data": projected})


def select_command(operation: dict, command: dict) -> dict:
    intent = operation["intent"]
    require(isinstance(command, dict), "original-transaction-receipt-unavailable")
    key = command.get("key")
    require(isinstance(key, dict) and key.get("clientKey") == operation["id"]
            and key.get("operation") == intent["operation"] and key.get("entity") == intent["entity"]
            and key.get("namespace") == {"tenant": operation["tenant"], "namespace": intent["namespace"],
                                         "incarnation": intent["incarnation"]}, "original-transaction-selector-mismatch")
    return command


def confirmed_disposition(command: dict) -> bool:
    return command.get("metadataDurable") is True and command.get("outcome") in TERMINAL_DISPOSITIONS


def summarize(command: dict) -> dict:
    commit = command.get("commit")
    effects = commit.get("effectIds", []) if commit is not None else []
    return {"clientKey": command["key"]["clientKey"], "commandId": command["commandId"],
            "attemptId": command["attemptId"], "disposition": command["outcome"],
            "metadataDurable": command.get("metadataDurable"),
            "applicationStateCommitted": command.get("applicationStateCommitted"),
            "receiptId": commit.get("receiptId") if commit is not None else None,
            "committedVersion": commit.get("committedVersion") if commit is not None else None,
            "effectIds": effects}


def matches_durable_outcome(category: str, receipt: object) -> bool:
    if category not in {"success", "declared-error"}:
        return True
    if not isinstance(receipt, dict) or receipt.get("metadataDurable") is not True:
        return False
    if category == "success":
        return (receipt.get("disposition") == COMMITTED and receipt.get("applicationStateCommitted") is True
                and isinstance(receipt.get("receiptId"), str) and bool(receipt["receiptId"]))
    return (receipt.get("disposition") == REJECTED and receipt.get("applicationStateCommitted") is False
            and receipt.get("receiptId") is None and receipt.get("committedVersion") is None
            and receipt.get("effectIds") == [])


def recover(cli, journal, operation: dict) -> dict:
    intent = operation["intent"]
    entity = [] if intent["entity"] is None else ["--entity", intent["entity"]]
    result = cli.call("--phase4", "transaction", "lookup", "--namespace", intent["namespace"],
                      "--incarnation", intent["incarnation"], "--operation", intent["operation"],
                      "--authorization-publication", intent["publication"], "--client-key", operation["id"], *entity)
    try:
        command = select_command(operation, result["data"].get("command"))
        require(result.get("outcomeKnown") is True and confirmed_disposition(command),
                "original-transaction-pending-or-unknown-no-replay")
    except DevError as error:
        raise DevError(error.code, uncertain=True) from None
    if command["outcome"] == ABORTED:
        result = {**result, "category": "platform-failure"}
    return journal.finish(operation, result)
