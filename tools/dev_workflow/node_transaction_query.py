"""Run one fresh query against the selected authenticated Phase 4 deployment."""
from __future__ import annotations

import base64
import re
import unicodedata

from . import state
from .common import DevError, integer, members, require

MEDIA_TYPE = "application/vnd.latent.wit-values.v1+json"


def validate_scope(case: dict, mode: str, optional: set[str]) -> dict:
    selection = members(case[mode], {"namespace", "incarnation"}, {"route", "entity"} | optional)
    label = "transaction-query" if mode == "transactionQuery" else "transaction-command"
    for key in ("namespace", "route", "entity"):
        if key in selection:
            value = selection[key]
            require(isinstance(value, str) and 0 < len(value.encode("utf-8")) <= 256
                    and not any(unicodedata.category(char) == "Cc" for char in value),
                    label + "-scope")
    incarnation = selection["incarnation"]
    require(isinstance(incarnation, str) and re.fullmatch(r"[1-9][0-9]{0,19}", incarnation),
            label + "-incarnation")
    integer(int(incarnation), 1, 2**64 - 1)
    require(case["mediaType"] == MEDIA_TYPE and "transactional-state" in case["requires"]
            and "execution" not in case, label + "-profile")
    return selection


def canonical_bytes(value: str, maximum: int, code: str) -> bytes:
    require(isinstance(value, str) and 0 < len(value) <= ((maximum + 2) // 3) * 4, code)
    try:
        raw = base64.b64decode(value, validate=True)
    except ValueError:
        raise DevError(code) from None
    require(0 < len(raw) <= maximum and base64.b64encode(raw).decode("ascii") == value, code)
    return raw


def validate(case: dict) -> None:
    selection = validate_scope(case, "transactionQuery", {"minimumViewVersion"})
    if "minimumViewVersion" in selection:
        canonical_bytes(selection["minimumViewVersion"], 256, "transaction-query-view")


def execute(root, cli, case: dict, raw: bytes, budget: dict) -> dict:
    selection = case["transactionQuery"]
    state.atomic(root, "test-budget.json", {**budget, "stateWriteBytes": 0, "effectCount": 0})
    optional = []
    for key, option in (("route", "--route"), ("entity", "--entity"),
                        ("minimumViewVersion", "--minimum-view-version")):
        if key in selection:
            optional.extend([option, selection[key]])
    result = cli.call(
        "--phase4", "transaction", "query", "--service", case["service"], "--contract", case["contract"],
        "--function", case["function"], "--namespace", selection["namespace"], "--incarnation",
        selection["incarnation"], "--input", "-", "--budget", str(root / "test-budget.json"),
        "--rpc-timeout-ms", str(case["timeoutMillis"] + 1000), *optional, stdin=raw,
        timeout=case["timeoutMillis"] / 1000 + 5,
    )
    data = result["data"]
    if not isinstance(data.get("invocation"), dict):
        return result
    return {**result, "data": {**project_invocation(data["invocation"], data["source"]),
                              "transactionView": data["view"]}}


def project_invocation(invocation: dict, source: dict) -> dict:
    result_data = {"activationId": invocation["activationId"], "consumption": invocation["consumption"],
                   "resolvedRevision": {
                       "publicationId": source["publicationId"], "revisionId": source["revisionId"],
                       "releaseDigest": source["componentDigest"], "routeGeneration": source["routeGeneration"],
                   }}
    body = invocation["result"]
    if body["kind"] in {"success", "business-rejection"}:
        value = body["value"]
        payload = value["payload"]
        projected = {**payload, "mediaType": value["mediaType"],
                     "byteLength": str(len(base64.b64decode(payload["data"], validate=True)))}
        if body["kind"] == "success":
            result_data["payload"] = projected
        else:
            result_data["declaredError"] = {"code": value["code"], "payload": projected}
    return result_data
