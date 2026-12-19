"""Shared application scenarios on the selected separate, authenticated node."""
from __future__ import annotations

import platform
import re
import time

from . import build, node_cancellation, node_deployment, node_fixtures, node_invocation, node_test_grants, node_test_profile, node_tests, node_transaction_command, node_transaction_query, paths, scenarios, service, state, transaction_binding
from .common import TRANSACTION_HOST_ABI, decode, digest, encode, integer, members, require


# Only recognized unsigned numeric budget fields can cross the argument
# boundary. Defaults and profile enforcement remain in the CLI budget parser.
_BUDGET_FIELDS = {
    "cpuFuel": 2**64 - 1, "memoryBytes": 2**64 - 1,
    "wallTimeLimitMillis": 2**64 - 1, "childCalls": 2**32 - 1,
    "outboundRequests": 2**32 - 1, "stateReadBytes": 2**64 - 1,
    "stateWriteBytes": 2**64 - 1, "blobReadBytes": 2**64 - 1,
    "blobWriteBytes": 2**64 - 1, "logBytes": 2**64 - 1,
    "effectCount": 2**32 - 1,
}


def _selected_budget(ceilings, timeout, execution):
    members(ceilings, set(), set(_BUDGET_FIELDS))
    budget = dict(ceilings)
    for name, value in budget.items():
        if name != "wallTimeLimitMillis" or value is not None:
            integer(value, 0, _BUDGET_FIELDS[name])
    budget["wallTimeLimitMillis"] = min(timeout, budget.get("wallTimeLimitMillis") or timeout)
    for key, target in (("fuel", "cpuFuel"), ("memoryBytes", "memoryBytes")):
        if execution is not None and key in execution:
            require(isinstance(execution[key], str)
                    and re.fullmatch(r"[1-9][0-9]{0,10}", execution[key]), "scenario-budget-format")
            budget[target] = integer(int(execution[key]), 0, 2**64 - 1)
    return budget


def command_budget(budget, node, selection):
    """Limit the request to what both the signed component and installed node support."""
    profile = node.get("budgetProfile", {})
    require(profile.get("mode") == "phase4", "transaction-command-requires-phase4-budgets")
    bounded = dict(budget)
    for field, cap in (("effectCount", "maximumEffectCount"), ("stateReadBytes", "maximumStateReadBytes"),
                       ("stateWriteBytes", "maximumStateWriteBytes"), ("outboundRequests", "maximumOutboundRequests")):
        if field in bounded:
            bounded[field] = min(bounded[field], integer(profile.get(cap, 0), 0, _BUDGET_FIELDS[field]))
    require(bounded.get("effectCount", 0) >= selection.get("expectedEffectCount", 0),
            "transaction-command-insufficient-effect-budget")
    return bounded


def _collect_node_observations(collector, client, selectors, deadline):
    """After original timed scenarios, inspect at most eight issued roots once."""
    from tools import guest_compatibility_outcomes
    import re
    require(len(selectors) <= guest_compatibility_outcomes.MAX_NODE_OBSERVATIONS,
            'compatibility-node-selector-bound')
    for case, activation, service in selectors:
        observed, reason = None, None
        remaining = deadline - time.monotonic()
        if type(activation) is not str or re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', activation) is None:
            reason = 'original-identifier-unavailable'
        elif remaining <= 5:
            reason = 'observation-deadline'
        else:
            try:
                # process.run owns up to five seconds of cleanup OUTSIDE its
                # child timeout. Reserve that inside the original deadline.
                execution = min(2, remaining - 5)
                rpc_millis = max(1, min(1500, int(execution * 1000)))
                observed = client.call('--rpc-timeout-ms', str(rpc_millis), 'activation', 'tree', activation,
                                       '--page-size', '1', timeout=execution)
            except Exception:
                reason = 'history-unavailable'
        collector.observe_node(case, observed, activation, service, unavailable=reason)


def apply_execution(root, descriptor, receipt, deployed, grants, installed, execution, cli, journal, deadline):
    from .helper import deploy

    recovery = None
    effective = {}
    if execution is not None:
        selected = node_test_grants.selection(root, descriptor, deployed["publication"], execution, installed, cli, journal)
        if grants != selected:
            # A lost reply is resolved against this deployment's original journal entry.
            recovery = node_deployment.switch(cli, journal,
                lambda: deploy(root, test_grants=selected, deadline=deadline), deadline)
    deployed, revision, grants = node_tests.target(root, descriptor, receipt, cli)
    if execution is not None:
        require(selected == grants, "test-effective-policy-selection-changed")
        effective = {grant["capability"]: {"policy": grant["policy"], "effect":
            "deny" if grant["capability"] in execution.get("deniedCapabilities", []) else "allow"}
            for grant in grants}
    return deployed, revision, grants, effective, recovery


def prepare_invocation(root, saved):
    """Apply the authenticated application profile without invoking any test inputs."""
    from . import node_test_signing
    from .helper import client

    descriptor = saved["descriptor"]
    require(root.name.startswith("test-") and descriptor["hostAbi"] != TRANSACTION_HOST_ABI
            and "transactionProfile" not in descriptor and len(descriptor["scenarios"]) == 1,
            "stateless-test-application-required")
    source, receipt = build.accepted(root, saved)
    node_test_signing.selected(root, receipt)
    installed = node_test_profile.installed(root, descriptor, service.request(root, "status"))
    # Select the normal application grants from the accepted projection. A
    # caller cannot provide policy data, select a denial case or add a provider.
    cases = scenarios.validate(decode(paths.read(source, descriptor["scenarios"][0])), "node")["scenarios"]
    require(cases and cases[0]["service"] == descriptor["service"]
            and not cases[0]["id"].endswith(("-runtime-denied", "-after-runtime-denial")),
            "application-execution-profile-required")
    execution = cases[0].get("execution", {"grants": []})
    deadline = time.monotonic() + 150
    cli, journal = client(root, deadline=deadline)
    deployed, _, grants = node_tests.target(root, descriptor, receipt, cli)
    deployed, revision, _, effective, _ = apply_execution(
        root, descriptor, receipt, deployed, grants, installed, execution, cli, journal, deadline)
    return {"publication": deployed["publication"], "generation": deployed["generation"],
            "revision": revision, "grants": effective,
            "providers": {row["capability"]: row["profile"] for row in installed.values()}}


def run(root, arguments, *, deadline: float | None = None, diagnostic_observer=None):
    from tools import guest_compatibility_outcomes
    from .helper import client, installation
    members(arguments, {"environment", "selection"}, {"allowTransactionCommands", "measureRuntime"})
    measure = arguments.get("measureRuntime", False)
    require(type(measure) is bool, "runtime-measurement-invalid")
    measurements = {}
    allow_commands = arguments.get("allowTransactionCommands", False)
    require(isinstance(arguments["selection"], list) and type(allow_commands) is bool
            and (not allow_commands or arguments["selection"]),
            "explicit-transaction-command-scenario-selection-required")
    require(arguments["environment"] == "node", "linux-test-cannot-fallback-to-portable")
    require(root.name.startswith("test-"), "explicit-disposable-test-workspace-required")
    saved = state.load(root, "project.json")
    source, build_receipt = build.accepted(root, saved)
    descriptor = saved["descriptor"]
    phase4 = descriptor.get("hostAbi") == TRANSACTION_HOST_ABI
    require(not allow_commands or phase4, "transaction-command-scenario-requires-phase4")
    compatibility_outcomes = guest_compatibility_outcomes.from_build(source, descriptor, build_receipt)
    deadline = min(deadline if deadline is not None else float("inf"), time.monotonic() + 300)
    cli, journal = client(root, deadline=deadline)
    # The stateless runner can change test grants and journal mutations.
    # Phase 4 scenarios use the preconfigured deployment and current authority.
    if not phase4:
        cli.require_scenario_budget_support()
    deployed, revision, current_grants = node_tests.target(root, descriptor, build_receipt, cli, phase4=phase4)
    installed = None
    fixture_runtime = {}
    if not phase4 and (root / "test-profile.json").exists():
        actual = service.request(root, "status")
        installed = node_test_profile.installed(root, descriptor, actual)
        fixture_runtime = actual.get("fixtures", {})
    cases = []
    for name in descriptor["scenarios"]:
        cases.extend(scenarios.validate(decode(paths.read(source, name)), "node")["scenarios"])
    require(all(case["service"] == descriptor["service"] for case in cases),
            "scenario-service-outside-test-project")
    require(not phase4 or all("transactional-state" in case["requires"] for case in cases),
            "phase4-scenario-requires-transactional-state")
    manifest = decode(paths.read(source, descriptor["artifacts"]["capsule"]))
    ceilings = manifest["execution"]["limits"]
    layout, current = installation(root)
    node = decode(paths.read(layout.node.parent, layout.node.name))
    app, caller = cli, None
    if "transactionProfile" in descriptor:
        from .transaction_profile import application_client, ensure_prepared
        app, caller = application_client(root, cli)
        ensure_prepared(cli, deployed)
    companion = (paths.read(source, descriptor["artifacts"]["transactionBinding"], transaction_binding.MAX_BINDING)
                 if phase4 else None)
    deployment_recoveries = []
    invocation_micros = {}
    node_selectors = []
    def controls(case):
        execution = case["execution"]
        return (installed is not None and not execution.get("cancelBeforeStart", False)
                and set(execution["grants"]) <= {entry["capability"] for entry in installed.values()})
    effective = {}
    def invoke(case, raw):
        nonlocal deployed, revision, current_grants, effective
        require(case["service"] == descriptor["service"], "scenario-service-outside-test-project")
        if phase4:
            deployed, revision, current_grants = node_tests.target(root, descriptor, build_receipt, cli, phase4=True)
            budget = _selected_budget(ceilings, case["timeoutMillis"], None)
            command = "transactionCommand" in case
            require(not command or allow_commands, "explicit-transaction-command-scenario-selection-required")
            transaction_binding.require_installation(case, descriptor["tenant"], deployed, node["state"], companion)
            if command:
                budget = command_budget(budget, node, case["transactionCommand"])
                return node_transaction_command.execute(root, app, journal, case, raw, budget, revision, caller=caller)
            return node_transaction_query.execute(root, app, case, raw, budget)
        execution = case.get("execution", {"grants": []}) if installed is not None else None
        deployed, revision, current_grants, effective, recovery = apply_execution(
            root, descriptor, build_receipt, deployed, current_grants, installed, execution, cli, journal, deadline)
        if recovery is not None:
            deployment_recoveries.append({"case": case["id"], **recovery})
        path = root / "test-input.json"
        if path.exists():
            paths.read(root, path.name, 1048576)
            path.unlink()
        paths.write_new(path, raw)
        budget = _selected_budget(ceilings, case["timeoutMillis"], execution)
        # Freeze both the document and its journal identity before dispatch.
        # No file, caller-owned mapping, or unvalidated string is reopened.
        budget_json = encode(budget).removesuffix(b"\n").decode("ascii")
        budget_digest = digest(budget_json.encode("ascii"))
        budget_profile = "phase3" if installed is not None else "phase1"
        state.atomic(root, "test-budget.json", budget)
        if measure:
            if has_ledger:
                before = runtime_measurement.boundary(cli, deployed, revision)
            process_before = runtime_measurement.process_sample(root)
        cancellation = None
        original_client_reaped = False
        issued_activation = None
        def call(activation):
            nonlocal cancellation, original_client_reaped, issued_activation
            issued_activation = activation
            if execution is not None and execution.get("cancelWhenRunning", False):
                cancellation = node_cancellation.Cancellation(root, cli, activation, deadline)
            # The input file is a review copy. The private stdin is the same
            # opaque payload whose digest was recorded in the original intent.
            began = time.monotonic_ns()
            result = cli.call("invoke", "--service", case["service"], "--contract", case["contract"],
                "--function", case["function"], "--input", "-", "--media-type", case["mediaType"], "--activation-id", activation,
                "--budget-json", budget_json, "--budget-profile", budget_profile,
                "--rpc-timeout-ms", str(case["timeoutMillis"] + 1000), timeout=case["timeoutMillis"] / 1000 + 5,
                check=cancellation.check if cancellation is not None else None, stdin=raw)
            # Client.call returns only after its owned process is positively
            # reaped. The observer receives no environment or raw process logs.
            original_client_reaped = True
            if signing is not None:
                invocation_micros[case["id"]] = (time.monotonic_ns() - began) // 1000
            return result
        result = node_invocation.execute(cli, journal,
            {"case": case["id"], "inputSha256": digest(raw), "budgetSha256": budget_digest,
             "budgetProfile": budget_profile, "expectedRevision": revision}, call, deadline)
        if diagnostic_observer is not None:
            diagnostic_observer(case["id"], result, original_client_reaped)
        if compatibility_outcomes is not None:
            compatibility_outcomes.observe(case["id"], result, original_client_reaped, expected_revision=revision)
        if cancellation is not None:
            result["data"]["cancellation"] = cancellation.finish(result)
        if measure:
            interval = runtime_measurement.process_interval(process_before, runtime_measurement.process_sample(root))
            if has_ledger:
                observation = runtime_measurement.finish(cli, deployed, revision, before)
                observation["nodeProcess"] = interval
            else:
                observation = {**interval, "tenantAccounting": "not-configured"}
            measurements[case["id"]] = observation
        if compatibility_outcomes is not None:
            if issued_activation is None or not original_client_reaped:
                compatibility_outcomes.observe_node(case['id'], None, None, case['service'],
                                                    unavailable='original-identifier-unavailable')
            elif len(node_selectors) >= guest_compatibility_outcomes.MAX_NODE_OBSERVATIONS:
                compatibility_outcomes.observe_node(case['id'], None, issued_activation, case['service'],
                                                    unavailable='observation-limit')
            else:
                # This fixed tiny selector list is not a result/authority
                # ledger. Read-only queries run AFTER the timed scenarios.
                node_selectors.append((case['id'], issued_activation, case['service']))
        return result
    signing = None
    if (root / "test-signing-receipt.json").exists():
        from .node_test_signing import selected
        signing = selected(root, build_receipt)
    if measure:
        from . import runtime_measurement
        runtime_measurement.prepare(cli, arguments["selection"], signing, phase4)
        has_ledger = "activationRuntime" in node.get("providers", {})
    supported = {"context", "log", "fresh-state", "fuel", "memory", "running-cancellation"}
    if installed is not None:
        if any(name.startswith("clock") for name in installed):
            supported.add("clock")
        if "random" in installed:
            supported.add("random")
        if "activationRuntime" in installed:
            supported.add("activation-runtime")
        if "http" in installed:
            supported.add("buffered-http-fixture")
        if "events" in installed:
            supported.add("immediate-event-fixture")
        if "blob" in installed:
            supported.add("immutable-blob-fixture")
        if "secrets" in installed:
            supported.add("scoped-secret-fixture")
        if "metrics" in installed:
            supported.add("metrics")
        if "localService" in installed:
            from . import local_service_fixture
            fixture_runtime["localService"] = local_service_fixture.observe(root, cli)
            supported.add("local-service-fixture")
    if phase4:
        supported.clear()
        state_configuration = node.get("state")
        if isinstance(state_configuration, dict) and state_configuration.get("formatVersion") == 2:
            supported.add("transactional-state")
            if allow_commands:
                supported.add("transactional-command")
    fixture_profile = state.load(root, "test-profile.json") if installed is not None else {}
    fixtures = fixture_profile.get("fixtures")
    initialized = node_fixtures.initialized(source, cases, fixtures, fixture_runtime, installed)
    report = scenarios.run({"schemaVersion": "latent.dev.scenarios.v1", "scenarios": cases}, source, "node",
        arguments["selection"], invoke, {"source": build_receipt["source"], "artifacts": build_receipt["artifacts"],
        "deployment": deployed, "expectedRevision": revision, "hostAbi": descriptor["hostAbi"],
        "package": build_receipt["package"], "fixtureProviders": installed or {}, "fixtureConfiguration": fixtures,
        "fixtureCheck": fixture_profile.get("fixtureCheck"),
        "fixtureRuntime": fixture_runtime,
        "admission": node["supplyChain"]["mode"], "testSigning": signing,
        "runtime": decode(paths.read(current, "release-source.json")), "node": node["nodeId"],
        "profile": node["securityProfile"], "os": "linux", "architecture": platform.machine(), "kernel": platform.release()},
        supported=supported,
        initialized_fixtures=initialized, execution_controls=controls, expected_revision=lambda: revision)
    if compatibility_outcomes is not None:
        _collect_node_observations(compatibility_outcomes, cli, node_selectors, deadline)
    for peer in (name for name in ("http", "events") if name in fixture_runtime):
        actual = service.request(root, "status")
        after = actual.get("fixtures", {}).get(peer, {})
        require(actual.get("state") == "ready" and after.get("state") == "ready"
                and after.get("failure") is None
                and after.get("configurationSha256") == fixture_runtime[peer]["configurationSha256"],
                peer + "-fixture-execution-not-confirmed")
        report["identity"].setdefault("fixtureRuntimeAfter", {})[peer] = after
    pending = journal.read()["pending"]
    if any(item.get("recovery", {}).get("clientCleanup") == "unconfirmed" for item in report["results"]):
        report["cleanup"] = "client-cleanup-unconfirmed-node-retained"
    elif pending:
        report["cleanup"] = "original-operation-unresolved-node-retained"
    elif any(item.get("outcomeKnown") is False for item in report["results"]):
        report["cleanup"] = "original-result-unavailable-node-retained"
    elif any(item.get("activationId") for item in report["results"]):
        report["cleanup"] = "invocation-results-received-node-retained"
    else:
        report["cleanup"] = "no-invocations-node-retained"
    report["pendingOperation"] = {key: pending[key] for key in ("id", "kind", "requestDigest")} if pending else None
    if deployment_recoveries:
        report["deploymentRecoveries"] = deployment_recoveries
    if invocation_micros:
        report["invocationClientMicros"] = invocation_micros
    if measure:
        report["runtimeMeasurements"] = measurements
    if installed is not None:
        report["identity"]["access"] = {"publication": deployed["publication"], "grants": effective,
            "providers": {row["capability"]: row["profile"] for row in installed.values()}}
    report["identity"]["deployment"] = deployed
    report["identity"]["expectedRevision"] = revision
    state.atomic(root, "test-report.json", report)
    if compatibility_outcomes is not None:
        try:
            state.atomic(root, 'compatibility-outcomes.json', compatibility_outcomes.snapshot())
        except (ValueError, OSError):
            # A diagnostic sink cannot change the original scenario outcome or
            # confer retry rights. The original test report remains retained.
            pass
    return report
