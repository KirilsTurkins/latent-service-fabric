#!/usr/bin/env python3
"""Attest the common browser flow against actual preinstalled node publications."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.java_transaction_qualification.evidence import Evidence, RecordingClient
from tools.phase2_operator_process import Process, require, write_json
from tools.rust_capsule_project import fresh
from tools.stateful_reference_conductor import Backend, attest_originals, decode, prepare_frontend, regular, select
from tools.stateful_reference_deployment import HOST
from tools.stateful_reference_browser_protocol import BrowserEvidence, BrowserProtocolError, read_message
from tools.stateful_reference_browser_retirement import finalize, write_receipt

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ("rust", "c", "typescript", "go", "java", "dotnet")
BACKEND_COUNTS = {"single-backend": range(1, 2), "partial-backend-matrix": range(2, 6),
                  "six-backend-matrix": range(6, 7)}


class OriginalEvidence:
    """Keep the two CLI counters independent under one file and byte budget."""

    def __init__(self, evidence: Evidence):
        self.evidence = evidence

    def stream(self, name, data):
        return self.evidence.stream("alice-" + name, data)

    def record(self, name, value):
        return self.evidence.record("alice-" + name, value)


def validate_inputs(inputs: dict) -> tuple[str, list[dict]]:
    require(set(inputs) == {"schemaVersion", "scope", "cli", "node", "operatorConfiguration",
                           "aliceConfiguration", "backends", "browser"}
            and inputs["schemaVersion"] == "latent.stateful-reference.conductor-input.v1",
            "closed-app-conductor-input")
    for name in ("cli", "node", "operatorConfiguration", "aliceConfiguration"):
        require(isinstance(inputs[name], str) and 0 < len(inputs[name]) <= 4096
                and not any(ord(char) < 32 or ord(char) == 127 for char in inputs[name]),
                "bounded-app-conductor-path")
    scope, plans = inputs["scope"], inputs["backends"]
    require(isinstance(scope, str) and scope in BACKEND_COUNTS and isinstance(plans, list)
            and len(plans) in BACKEND_COUNTS[scope], "finite-app-browser-scope")
    for plan in plans:
        require(isinstance(plan, dict) and set(plan) == {"language", "entities"}
                and isinstance(plan["entities"], dict) and set(plan["entities"]) == {"alice", "bob"},
                "closed-two-entity-app-plan")
        for entity in plan["entities"].values():
            require(isinstance(entity, dict) and set(entity) == {
                "directory", "publication", "resultPolicy", "statePolicies", "grants"},
                "closed-app-publication-plan")
    languages = [plan["language"] for plan in plans]
    require(all(isinstance(language, str) for language in languages)
            and len(set(languages)) == len(languages) and set(languages) <= set(LANGUAGES)
            and (scope != "six-backend-matrix" or set(languages) == set(LANGUAGES)), "exact-app-guest-matrix")
    require(isinstance(inputs["browser"], dict) and set(inputs["browser"]) == {
        "origin", "toolchain", "chrome", "frontend", "users"}, "closed-app-browser-configuration")
    require(inputs["browser"]["origin"] == f"http://{HOST}", "local-app-browser-origin")
    return scope, plans


def run(source: Path, output: Path) -> dict:
    require(sys.platform == "linux", "real-browser-conductor-requires-linux-process-ownership")
    inputs = decode(regular(source.parent, source.name, 32768))
    scope, plans = validate_inputs(inputs)
    languages = [plan["language"] for plan in plans]
    output = output.absolute()
    require(output != ROOT and ROOT not in output.parents, "app-browser-output-outside-checkout")
    output = fresh(output)
    evidence = Evidence(output / "evidence")
    deadline = time.monotonic() + 900
    report = {"schemaVersion": "latent.stateful-reference.browser-conductor.v1", "scope": scope,
              "coreBrowserQualified": False, "phase4ApplicationQualified": False,
              "source": [], "selections": [], "originals": [], "passed": False}
    browser = None
    completed, primary_error = False, None
    stage, active_language = "source-attestation", None
    with owned_cancellation() as cancellation:
        operator = RecordingClient(Path(inputs["cli"]), output, cancellation, deadline, evidence,
                                   phase4=True, profile=None)
        operator.environment = build_environment(output)
        operator.config = Path(inputs["operatorConfiguration"])
        user = RecordingClient(Path(inputs["cli"]), output, cancellation, deadline, OriginalEvidence(evidence),
                               phase4=True, profile=None)
        user.environment = build_environment(output)
        user.config = Path(inputs["aliceConfiguration"])
        # The observer does not derive or replace any credential. Existing
        # protected node configuration supplies the operator and Alice profiles.
        backends = {}
        try:
            for plan in plans:
                active_language = plan["language"]
                require(set(plan["entities"]) == {"alice", "bob"}, "two-distinct-app-entity-publications")
                pair = {}
                for entity in ("alice", "bob"):
                    selected = plan["entities"][entity]
                    backend = Backend.read(plan["language"], entity, Path(selected["directory"]), selected["publication"])
                    pair[entity] = backend
                    report["source"].append(backend.observation())
                    # Check all installed publications and policies before the
                    # browser deadline begins. Each phase switches its HTTP triggers.
                    select(operator, backend, result_policy=selected["resultPolicy"],
                           state_policies=selected["statePolicies"], grants=selected["grants"], install_triggers=False)
                require(pair["alice"].publication != pair["bob"].publication,
                        "distinct-app-namespace-publications")
                backends[plan["language"]] = pair
            browser_inputs = dict(inputs["browser"], scope=scope,
                                  schemaVersion="latent.stateful-reference.browser-input.v1")
            browser_inputs["backends"] = [backends[language]["alice"].observation() for language in languages]
            protocol = BrowserEvidence(scope, browser_inputs["backends"],
                                       browser_inputs["frontend"]["client"]["digest"])
            stage, active_language = "browser-startup", None
            path = output / "browser-inputs.json"
            write_json(path, browser_inputs)
            path.chmod(0o600)
            browser = Process([inputs["node"], str(ROOT / "tools/check_stateful_reference.mjs"), str(path)],
                              output, build_environment(output), cancellation, maximum=262144)
            browser_deadline = min(deadline, time.monotonic() + 240)
            for plan in plans:
                language = plan["language"]
                active_language, stage = language, "backend-selection"
                waiting = protocol.waiting(read_message(browser, browser_deadline))
                evidence.record("browser-" + language + "-waiting", waiting)
                pair = backends[language]
                selections = []
                for entity in ("alice", "bob"):
                    selected = plan["entities"][entity]
                    selections.append(select(operator, pair[entity], result_policy=selected["resultPolicy"],
                                             state_policies=selected["statePolicies"], grants=selected["grants"]))
                # The node's prepared images are process-local. Warm the exact
                # frontend and selected pair before opening each bounded journey.
                frontend = prepare_frontend(operator, inputs["browser"]["frontend"])
                require(time.monotonic() < deadline and not browser.owner.exited(),
                        "original-live-browser-leader")
                browser_deadline = min(deadline, time.monotonic() + 240)
                stage = "browser-journey"
                os.kill(browser.owner.process.pid, signal.SIGUSR1)
                complete = protocol.complete(read_message(browser, browser_deadline))
                evidence.record("browser-" + language + "-complete", complete)
                report["selections"].append({"language": language, "selected": selections,
                                             "preparedFrontend": frontend,
                                             "browserOriginalCommandIds": complete["originalCommandIds"]})
            stage = "browser-receipt"
            observed = protocol.receipt(read_message(browser, browser_deadline))
            evidence.record("browser-receipt", observed)
            stage = "browser-retirement"
            actual = browser.complete(browser_deadline)
            require(actual.returncode == 0, "actual-browser-exit")
            require(actual.stdout == b"", "browser-unexpected-trailing-output")
            require(browser.owner.finished is True, "browser-process-not-reaped")
            stage = "original-attestation"
            for observation in observed["observations"]:
                active_language = observation["language"]
                report["originals"].append({"language": observation["language"],
                    "records": attest_originals(user, backends[observation["language"]]["alice"], observation)})
            report.update(browser=observed,
                          qualificationBoundary="real browser flow, three committed edits and one recovered rejection per backend")
            completed = True
        except BaseException as error:
            primary_error = error
            report.update(failureType=type(error).__name__, failureStage=stage,
                          failureLanguage=active_language, retryAuthorized=False)
            if type(error) is BrowserProtocolError:
                report["failureCode"] = str(error)  # Only this module's fixed reason tokens.
            raise
        finally:
            report["remainingApplicationGates"] = ["transactional-inbox-real-broker", "restart-before-dispatch",
                "policy-blocked-and-uncertain-reconciliation", "schema-rollout-and-retention", "physical-dormancy",
                "packaged-create-build-sign-admit-run-cleanup"]
            finalize(browser, report, evidence, output / "receipt.json", write_receipt,
                     completed=completed, primary_error=primary_error)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.inputs, args.output)
    print(json.dumps({"passed": result["passed"], "coreBrowserQualified": result["coreBrowserQualified"],
                      "phase4ApplicationQualified": False, "receipt": str(args.output / "receipt.json")}))


if __name__ == "__main__":
    main()
