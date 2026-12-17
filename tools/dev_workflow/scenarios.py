"""Byte-preserving application scenarios shared by node and portable adapters."""
from __future__ import annotations

import base64
from collections.abc import Callable
import re
from pathlib import Path
import time
import xml.etree.ElementTree as ET

from . import node_transaction_command, node_transaction_query, paths
from .common import DevError, MAX_DOCUMENT, decode, digest, encode, identifier, integer, members, require

OUTCOMES = {"success", "declared-error", "platform-failure", "transport-failure"}
NODE_ONLY = {"authentication", "deployment", "restart", "pressure", "compiler-isolation", "protected-files", "native-cache", "running-cancellation", "immutable-blob-fixture", "scoped-secret-fixture", "local-service-fixture", "immediate-event-fixture"}
NODE_ONLY.update({"transactional-state", "transactional-command", "activation-runtime"})
PORTABLE = {"context", "log", "clock", "random", "metrics", "buffered-http-fixture", "fresh-state", "fuel", "memory"}
ADMISSION_CURRENTNESS_REASONS = frozenset({
    "admission-authority-busy", "admission-authority-poisoned", "admission-control-busy",
    "admission-clock-lease-uncovered", "admission-clock-regression", "admission-durability-uncertain",
    "admission-owner-retired", "admission-restart-clock-floor", "admission-verification-busy",
    "signature-clock-regression", "signature-trust-conflict", "signature-stale-proof",
})


def _admission_reason(result: dict) -> str | None:
    """Keep one closed public observation; remote fields never become authority."""
    if result.get("category") != "platform-failure":
        return None
    error = result.get("error")
    details = error.get("details") if isinstance(error, dict) else None
    if not isinstance(details, list):
        return None
    reasons = set()
    for detail in details[:16]:
        if not isinstance(detail, dict) or detail.get("kind") != "admission.currentness":
            continue
        fields = detail.get("fields")
        reason = fields.get("reason") if isinstance(fields, dict) else None
        if type(reason) is str and reason in ADMISSION_CURRENTNESS_REASONS:
            reasons.add(reason)
    return next(iter(reasons)) if len(reasons) == 1 else None


def validate(value: dict, environment: str) -> dict:
    members(value, {"schemaVersion", "scenarios"})
    require(value["schemaVersion"] == "latent.dev.scenarios.v1" and environment in {"node", "portable"}, "scenario-environment")
    require(len(encode(value)) <= MAX_DOCUMENT, "scenario-document-byte-limit")
    require(isinstance(value["scenarios"], list) and 0 < len(value["scenarios"]) <= 128, "scenario-count-limit")
    names = set()
    fixtures_by_id = {}
    for case in value["scenarios"]:
        members(case, {"id", "service", "contract", "function", "input", "mediaType", "expect", "requires",
                       "timeoutMillis", "required", "fixtures"},
                {"execution", "nodeTimeoutMillis", "transactionQuery", "transactionCommand"})
        identifier(case["id"])
        require(case["id"] not in names, "duplicate-scenario")
        names.add(case["id"])
        for key in ("service", "contract", "function", "mediaType"):
            require(isinstance(case[key], str) and 0 < len(case[key]) <= 512 and "\0" not in case[key], "scenario-selector")
        paths.relative(case["input"])
        expected = members(case["expect"], {"category"}, {"payload", "platformCode", "platformCodes"})
        require(expected["category"] in OUTCOMES, "scenario-expected-outcome")
        if "platformCodes" in expected:
            codes = members(expected["platformCodes"], {"node", "portable"})
            require("platformCode" not in expected and expected["category"] == "platform-failure"
                    and all(isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,100}", code)
                            for code in codes.values()), "scenario-platform-codes")
        if "payload" in expected:
            paths.relative(expected["payload"])
        require(type(case["required"]) is bool, "scenario-required-flag")
        if "execution" in case:
            execution = members(case["execution"], {"grants"}, {"fuel", "memoryBytes", "cancelBeforeStart", "cancelWhenRunning", "deniedCapabilities"})
            require(isinstance(execution["grants"], list) and len(execution["grants"]) <= 32
                    and all(isinstance(item, str) and 0 < len(item) <= 512 for item in execution["grants"])
                    and len(set(execution["grants"])) == len(execution["grants"]),
                    "scenario-explicit-grants")
            require(isinstance(execution.get("deniedCapabilities", []), list)
                    and len(execution.get("deniedCapabilities", [])) <= 32
                    and all(item in execution["grants"] for item in execution.get("deniedCapabilities", []))
                    and len(set(execution.get("deniedCapabilities", []))) == len(execution.get("deniedCapabilities", [])),
                    "scenario-explicit-denied-capabilities")
            for key in {"fuel", "memoryBytes"} & execution.keys():
                require(isinstance(execution[key], str) and re.fullmatch(r"[1-9][0-9]{0,10}", execution[key]),
                        "scenario-budget-format")
            require(type(execution.get("cancelBeforeStart", False)) is bool, "scenario-cancellation-format")
            require(type(execution.get("cancelWhenRunning", False)) is bool, "scenario-cancellation-format")
            if execution.get("cancelWhenRunning", False):
                require(not execution.get("cancelBeforeStart", False)
                        and "running-cancellation" in case["requires"], "scenario-running-cancellation-required")
        integer(case["timeoutMillis"], 1, 30000)
        if "nodeTimeoutMillis" in case:
            integer(case["nodeTimeoutMillis"], 1, 120000)
        require(isinstance(case["requires"], list) and len(case["requires"]) <= 32
                and len(set(case["requires"])) == len(case["requires"])
                and set(case["requires"]) <= NODE_ONLY | PORTABLE, "scenario-requirements")
        require(not {"transactionQuery", "transactionCommand"} <= case.keys(), "transaction-scenario-mode")
        if "transactionQuery" in case:
            node_transaction_query.validate(case)
        if "transactionCommand" in case:
            node_transaction_command.validate(case)
        require(isinstance(case["fixtures"], list) and len(case["fixtures"]) <= 8, "scenario-fixtures")
        for fixture in case["fixtures"]:
            members(fixture, {"id", "kind", "identity"}, {"configuration"})
            identifier(fixture["id"])
            require(fixture["kind"] in {"real-provider", "controlled-peer", "test-adapter"}, "fixture-kind")
            require(isinstance(fixture["identity"], str) and 0 < len(fixture["identity"]) <= 512, "fixture-identity")
            if "configuration" in fixture:
                paths.relative(fixture["configuration"])
            previous = fixtures_by_id.setdefault(fixture["id"], fixture)
            require(previous == fixture, "fixture-id-has-conflicting-definitions")
    return value


def check_selection(document: dict, selection: list[str], location: str = "latent.project.json") -> None:
    available = sorted(case["id"] for case in document["scenarios"])
    if len(selection) > 128 or not set(selection).issubset(available):
        # The validated document has at most 128 identifiers of at most 48
        # characters. Keep each diagnostic within the existing protocol limit.
        raise DevError("unknown-test-selection", diagnostics=[
            {"path": location, "line": 1, "column": 1, "severity": "error", "code": "unknown-test-selection",
             "message": "Available test IDs include " + ", ".join(available[i:i + 16]) + "."}
            for i in range(0, len(available), 16)])


def check_watch(descriptor: dict, content: dict[str, bytes], selection: list[str]) -> None:
    """Resolve selectors from the exact snapshot about to be built."""
    cases = []
    for name in descriptor["scenarios"]:
        require(name in content, "scenario-file-outside-project-inputs")
        cases.extend(validate(decode(content[name]), "node")["scenarios"])
    merged = validate({"schemaVersion": "latent.dev.scenarios.v1", "scenarios": cases}, "node")
    check_selection(merged, selection, descriptor["scenarios"][0])


def prepare(document: dict, root: Path, environment: str, selection: list[str], *, supported: set[str],
            initialized_fixtures: set[str] | None = None,
            execution_controls: bool | Callable[[dict], bool] = False) -> tuple[list, dict]:
    validate(document, environment)
    require(environment in {"node", "portable"}, "explicit-test-environment-required")
    check_selection(document, selection)
    selected = [case for case in document["scenarios"] if not selection or case["id"] in selection]
    require(selected, "empty-test-selection")
    # Validate and read all inputs before the first call.
    prepared = [(case, paths.read(root, case["input"], 1048576),
                 paths.read(root, case["expect"]["payload"], 1048576) if "payload" in case["expect"] else None)
                for case in selected]
    require(sum(len(raw) + len(expected or b"") for _case, raw, expected in prepared) <= 16 * 1024 * 1024,
            "scenario-input-byte-limit")
    fixtures = initialized_fixtures or set()
    unsupported = {}
    for case, raw, expected_payload in prepared:
        missing = set(case["requires"]) - supported
        if "transactional-state" in supported and not {"transactionQuery", "transactionCommand"} & case.keys():
            missing.add("transaction-query-selector")
        if "execution" in case and not (execution_controls(case) if callable(execution_controls) else execution_controls):
            missing.add("per-invocation-execution-controls")
        if environment == "portable":
            missing |= set(case["requires"]) & NODE_ONLY
        missing_fixtures = {entry["id"] for entry in case["fixtures"]} - fixtures
        if missing or missing_fixtures:
            unsupported[case["id"]] = {"id": case["id"], "status": "unsupported", "required": case["required"],
                "missing": sorted(missing), "unavailableFixtures": sorted(missing_fixtures)}
    return prepared, unsupported


def run(document: dict, root: Path, environment: str, selection: list[str], adapter,
        identity: dict, *, supported: set[str], initialized_fixtures: set[str] | None = None,
        execution_controls: bool | Callable[[dict], bool] = False,
        expected_revision: dict | Callable[[], dict] | None = None) -> dict:
    require(expected_revision is None or environment == "node", "portable-has-no-node-revision")
    prepared, unsupported = prepare(document, root, environment, selection, supported=supported,
        initialized_fixtures=initialized_fixtures, execution_controls=execution_controls)
    return run_prepared(prepared, unsupported, environment, adapter, identity, expected_revision=expected_revision)


def run_prepared(prepared: list, unsupported: dict, environment: str, adapter, identity: dict, *,
                 expected_revision: dict | Callable[[], dict] | None = None) -> dict:
    """Run only the in-memory inputs returned by prepare, without reopening files."""
    require(expected_revision is None or environment == "node", "portable-has-no-node-revision")
    results = []
    deadline = time.monotonic() + 300
    required_failed = any(item["required"] for item in unsupported.values())
    stopped = "required-scenario-unsupported" if required_failed else None
    for case, raw, expected_payload in prepared:
        if case["id"] in unsupported:
            results.append(unsupported[case["id"]])
            continue
        remaining = int((deadline - time.monotonic()) * 1000)
        if remaining <= 0:
            stopped = "test-run-deadline"
        if stopped is not None:
            results.append({"id": case["id"], "status": "not-run", "required": case["required"], "reason": stopped})
            required_failed = True
            continue
        requested_timeout = case.get("nodeTimeoutMillis", case["timeoutMillis"]) if environment == "node" else case["timeoutMillis"]
        timeout = min(requested_timeout, remaining)
        try:
            result = adapter({**case, "timeoutMillis": timeout}, raw)
        except (DevError, OSError, ValueError, KeyboardInterrupt) as error:
            # Only static error codes reach reports; exception text can contain
            # credentials, paths or provider response bodies. The adapter owns
            # bounded cleanup and preserves any original uncertain operation.
            reason = error.code if isinstance(error, DevError) else type(error).__name__
            results.append({"id": case["id"], "status": "failed", "required": case["required"],
                            "reason": reason, "outcomeKnown": False, "cleanup": "adapter-must-confirm"})
            required_failed = True
            stopped = "earlier-adapter-failure"
            continue
        if result.get("outcomeKnown") is not True:
            stopped = "earlier-outcome-unknown-no-new-invocation"
        matched = result.get("category") == case["expect"]["category"] and result.get("outcomeKnown") is True
        revision = result.get("data", {}).get("resolvedRevision")
        revision_keys = {"publicationId", "releaseDigest", "revisionId", "routeGeneration"}
        if (not isinstance(revision, dict) or set(revision) != revision_keys
                or not all(isinstance(value, str) and 0 < len(value) <= 256 for value in revision.values())):
            revision = None
        expected_target = expected_revision() if callable(expected_revision) else expected_revision
        target_matches = (expected_target is None or revision is not None
                          and all(revision.get(key) == value for key, value in expected_target.items()))
        matched &= target_matches
        if "transactionCommand" in case:
            matched &= node_transaction_command.matches_durable_outcome(
                case["expect"], result.get("data", {}).get("transactionCommand"))
        expected_effects = case.get("transactionCommand", {}).get("expectedEffectCount")
        if expected_effects is not None:
            effect_ids = result.get("data", {}).get("transactionCommand", {}).get("effectIds")
            matched &= isinstance(effect_ids, list) and len(effect_ids) == expected_effects
        payload_identity = None
        if expected_payload is not None:
            data = result.get("data", {})
            payload = data.get("payload") or (data.get("declaredError") or {}).get("payload", {})
            try:
                actual = base64.b64decode(payload.get("data", ""), validate=True)
            except (ValueError, TypeError):
                actual = None
            if actual is not None:
                payload_identity = digest(actual)
            matched &= (payload.get("encoding") == "base64" and actual == expected_payload
                        and payload.get("byteLength") == str(len(expected_payload))
                        and payload.get("mediaType") == case["mediaType"])
        error = result.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        code = code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,100}", code) else None
        if "platformCode" in case["expect"]:
            matched &= code == case["expect"]["platformCode"]
        if "platformCodes" in case["expect"]:
            matched &= code == case["expect"]["platformCodes"][environment]
        cancellation = result.get("data", {}).get("cancellation")
        if case.get("execution", {}).get("cancelWhenRunning", False):
            matched &= isinstance(cancellation, dict) and cancellation.get("confirmed") is True
        status = "passed" if matched else "failed"
        required_failed |= not matched
        results.append({"id": case["id"], "status": status, "required": case["required"],
                        "timeoutMillis": timeout,
                        "category": result.get("category"), "outcomeKnown": result.get("outcomeKnown"),
                        "activationId": result.get("data", {}).get("activationId"), "inputSha256": digest(raw),
                        "payloadSha256": payload_identity,
                        "fixtures": case["fixtures"], "platformCode": code,
                        "execution": decode(encode(case["execution"])) if "execution" in case else None,
                        "resolvedRevision": revision, "targetMatches": target_matches,
                        "expectedRevision": dict(expected_target) if expected_target is not None else None})
        for name in ("transactionView", "transactionCommand"):
            if name in result.get("data", {}):
                results[-1][name] = result["data"][name]
        if environment == "node" and (not matched or identity.get("testSigning")):
            try:
                from .node_diagnostics import original_result
                diagnostic = original_result(result)
                consumption = diagnostic.get("consumption")
                if consumption:
                    results[-1]["consumption"] = consumption
                if not matched:
                    for field in ("guestTrapCode", "guestTrapKind", "guestRuntimePhase"):
                        if field in diagnostic:
                            results[-1][field] = diagnostic[field]
            except Exception:
                pass  # Diagnostic collection cannot replace the original outcome.
        admission_reason = _admission_reason(result)
        if admission_reason is not None:
            results[-1]["admissionReason"] = admission_reason
        recovery = result.get("data", {}).get("recovery")
        if recovery is not None:
            results[-1]["recovery"] = recovery
        if cancellation is not None:
            results[-1]["cancellation"] = cancellation
        if "platformCodes" in case["expect"]:
            results[-1]["platformCodes"] = dict(case["expect"]["platformCodes"])
    return {"schemaVersion": "latent.dev.test-report.v1", "environment": environment,
            "identity": identity, "selection": [case["id"] for case, _raw, _expected in prepared], "results": results,
            "passed": not required_failed, "cleanup": "adapter-must-confirm",
            "excludedChecks": sorted(NODE_ONLY) if environment == "portable" else []}


def junit(report: dict) -> bytes:
    results = report["results"]
    failures = sum(item["status"] in {"failed", "not-run"} or item["status"] == "unsupported" and item["required"] for item in results)
    root = ET.Element("testsuite", name="latent-" + report["environment"], tests=str(len(results)), failures=str(failures))
    for item in results:
        case = ET.SubElement(root, "testcase", name=item["id"])
        if item["status"] in {"failed", "not-run"} or item["status"] == "unsupported" and item["required"]:
            ET.SubElement(case, "failure", message=item["status"])
        elif item["status"] == "unsupported":
            ET.SubElement(case, "skipped", message="optional unsupported scenario")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
