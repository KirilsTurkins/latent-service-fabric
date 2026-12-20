"""Version/feature negotiation precedes any backend mutation."""
from __future__ import annotations

import platform
import re
import secrets
import sys

from .common import PROTOCOL, HOST_ABI, members, require

FEATURES = frozenset({"doctor", "install", "install-tools", "up", "status", "logs", "down", "purge", "snapshot",
                      "build", "build-status", "executable-approval-request", "cancel-build", "deploy", "recover", "invoke", "test", "prepare-test",
                      "asset-begin", "asset-chunk", "asset-finish", "capture-begin", "capture-chunk", "capture-finish", "preflight"})

OPTIONAL = frozenset({"library", "web", "handoff", "editor"})

_ERROR_CODE = re.compile(r"[a-z][a-z0-9-]{0,100}")


def installer_error_code(message: str) -> str:
    # The installer uses dotted versions in these fixed host requirements.
    # Keep the wire format readable by earlier developer frontends.
    if message in {"supported-distribution-is-ubuntu-24.04", "kernel-6.8-or-newer-required",
                   "glibc-2.39-or-newer-required", "python-3.12-or-newer-required"}:
        return message.replace(".", "-")
    if _ERROR_CODE.fullmatch(message):
        return message
    return "native-installer-input-or-host-check-failed"


def hello() -> dict:
    return {"protocol": PROTOCOL, "helperVersion": "1", "hostAbi": HOST_ABI,
            "os": sys.platform, "architecture": platform.machine(), "python": platform.python_version(),
            "features": sorted(FEATURES | OPTIONAL)}


def negotiate(value: dict, *, architecture: str = "x86_64", host_abi: str = HOST_ABI) -> dict:
    members(value, {"protocol", "helperVersion", "hostAbi", "os", "architecture", "python", "features"})
    require(value["protocol"] == PROTOCOL and value["helperVersion"] == "1", "incompatible-backend-protocol")
    require(value["hostAbi"] == host_abi, "incompatible-host-abi")
    require(value["os"] == "linux" and value["architecture"] == architecture, "unsupported-backend-target")
    require(value["python"] == "3.13.17", "backend-requires-pinned-python-3-13-17")
    require(isinstance(value["features"], list) and len(value["features"]) == len(set(value["features"]))
            and FEATURES <= set(value["features"]) <= FEATURES | OPTIONAL, "incompatible-backend-features")
    return value


def request(operation: str, workspace: str, arguments: dict) -> dict:
    from .common import identifier
    require(operation in FEATURES | OPTIONAL | {"hello"}, "unsupported-operation")
    identifier(workspace)
    return {"protocol": PROTOCOL, "requestId": secrets.token_hex(16), "workspace": workspace,
            "operation": operation, "arguments": arguments}


def validate_request(value: dict) -> dict:
    from .common import identifier
    import re
    members(value, {"protocol", "requestId", "workspace", "operation", "arguments"})
    require(value["protocol"] == PROTOCOL, "incompatible-backend-protocol")
    require(isinstance(value["requestId"], str) and re.fullmatch(r"[a-f0-9]{32}", value["requestId"]),
            "invalid-request-id")
    identifier(value["workspace"])
    require(value["operation"] in FEATURES | OPTIONAL | {"hello"} and isinstance(value["arguments"], dict), "invalid-operation")
    return value


def response(request_value: dict, result: dict, *, code: str = "success", uncertain: bool = False) -> dict:
    return {"protocol": PROTOCOL, "requestId": request_value["requestId"], "workspace": request_value["workspace"],
            "code": code, "uncertain": uncertain, "result": result}


def result(value: dict, sent: dict) -> dict:
    from .common import DevError, validate_link_diagnostic
    members(value, {"protocol", "requestId", "workspace", "code", "uncertain", "result"})
    require(value["protocol"] == PROTOCOL and value["requestId"] == sent["requestId"]
            and value["workspace"] == sent["workspace"], "backend-response-identity")
    require(type(value["uncertain"]) is bool and isinstance(value["result"], dict), "backend-response-format")
    link_diagnostic = None
    if "linkDiagnostic" in value["result"]:
        try:
            # Validate before the success path too: a link refusal is only
            # meaningful for a known failed build with confirmed cleanup.
            require(sent["operation"] == "build" and value["code"] == "guest-build-failed-last-deployment-retained"
                    and not value["uncertain"], "backend-link-diagnostic-outcome")
            link_diagnostic = validate_link_diagnostic(value["result"]["linkDiagnostic"])
        except DevError as error:
            # An invalid response cannot establish safe cleanup. In particular,
            # never downgrade an uncertain reply so watch can continue mutating.
            raise DevError(error.code, uncertain=True) from error
    if value["code"] != "success" or value["uncertain"]:
        # Only bounded static protocol codes are rendered; never arbitrary stderr.
        code = value["code"]
        require(isinstance(code, str) and _ERROR_CODE.fullmatch(code), "backend-response-code")
        from .diagnostics import validate
        diagnostics = validate(value["result"].get("diagnostics", []))
        raise DevError(code, uncertain=value["uncertain"], diagnostics=diagnostics, link_diagnostic=link_diagnostic)
    return value["result"]
