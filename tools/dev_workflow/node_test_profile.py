"""Explicit language profile selection for a stopped disposable test workspace."""
from __future__ import annotations

import copy
from pathlib import Path

from tools.guest_runtime_profiles import profiles
from . import activation_fixture, blob_fixture, event_fixture, local_service_fixture, metric_fixture, paths, secret_fixture, state
from .common import TRANSACTION_HOST_ABI, decode, digest, encode, require


def provider_service_name(name, fixtures):
    if name == "localService":
        return fixtures[name]["service"]
    return {"blob": blob_fixture.SERVICE, "secrets": secret_fixture.SERVICE,
            "metrics": metric_fixture.SERVICE, "events": event_fixture.SERVICE,
            "activationRuntime": activation_fixture.SERVICE,
            "nativeThreads": activation_fixture.SERVICE}.get(name, "runtime-host")


def scope(descriptor: dict) -> dict:
    selected = {name: descriptor[name] for name in ("language", "tenant", "service")}
    if descriptor.get("hostAbi") == TRANSACTION_HOST_ABI:
        selected["hostAbi"] = TRANSACTION_HOST_ABI
    return selected


def configuration(original: dict, descriptor: dict, fixtures: dict | None = None, *, root: Path | None = None,
                  local_service_refusal_observation: bool = False) -> tuple[dict, dict]:
    require(type(local_service_refusal_observation) is bool and (not local_service_refusal_observation
            or fixtures is not None and "localService" in fixtures), "explicit-local-service-observation-required")
    if descriptor.get("hostAbi") == TRANSACTION_HOST_ABI:
        installed = original.get("state")
        budget = original.get("budgetProfile")
        require(isinstance(installed, dict) and installed.get("formatVersion") == 2
                and isinstance(budget, dict) and budget.get("mode") == "phase4",
                "transaction-test-requires-configured-phase4-node")
        require(descriptor["tenant"] == "examples" and fixtures is None,
                "transaction-test-requires-installed-provider-authority")
        return copy.deepcopy(original), {}
    require("state" not in original, "stateless-test-will-not-replace-phase4-node-profile")
    require("developmentLocalServiceObservation" not in original, "test-profile-will-not-replace-existing-local-observation")
    require(original["securityProfile"] == "local-experimental-v1", "test-profile-requires-local-installation")
    require("providers" not in original, "test-profile-will-not-replace-existing-providers")
    selected = dict(profiles(descriptor["language"])) if descriptor["language"] in {"java", "dotnet", "go"} else {}
    value = copy.deepcopy(original)
    if descriptor["tenant"] != "examples":
        # Set the scope of the *one* new disposable operator. Never reuse
        # an already deployed, persistent, multi-tenant or remote node.
        from .common import identifier
        credentials = value.get("credentials", [])
        tenant = identifier(descriptor["tenant"])
        require(root and root.name.startswith("test-") and original.get("bind", "").startswith("127.0.0.1:")
                and not (root / "operations.json").exists() and not (root / "last-publication.json").exists()
                and len(credentials) == 1 and credentials[0].get("role") == "operator"
                and credentials[0].get("tenant") == "examples"
                and credentials[0].get("subject") == "installation-operator"
                and descriptor["service"].startswith(tenant + "/"), "new-single-tenant-test-workspace-required")
        credentials[0]["tenant"] = tenant
    if fixtures is not None:
        from . import node_fixtures
        from tools.guest_runtime_profiles import RUNTIME
        require("developmentTest" not in original, "test-profile-will-not-replace-existing-fixtures")
        node_fixtures.validate(fixtures)
        if "clock" in fixtures:
            value["developmentTest"] = node_fixtures.configuration(fixtures)
            selected.update({name: RUNTIME[name] for name in ("clockMonotonic", "clockWall")})
        if "runtimeClocks" in fixtures:
            selected.update(activation_fixture.clocks(fixtures["runtimeClocks"]))
        if "random" in fixtures:
            from . import random_fixture
            selected["random"] = random_fixture.provider(fixtures["random"])
        if "activationRuntime" in fixtures:
            selected["activationRuntime"] = activation_fixture.provider()
        if "nativeThreadProfile" in fixtures:
            profile = activation_fixture.thread_profile(fixtures, descriptor["language"])
            engine = value.setdefault("engine", {})
            require(engine.get("threadingProfile", profile) == profile, "test-threading-profile-conflict")
            engine["threadingProfile"] = profile
            selected["nativeThreads"] = activation_fixture.NATIVE
        if "http" in fixtures:
            from . import http_fixture
            require(root is not None, "http-fixture-workspace-required")
            selected["http"] = http_fixture.PROVIDER
        if "blob" in fixtures:
            selected["blob"] = blob_fixture.PROVIDER
        if "events" in fixtures:
            require(root is not None, "event-fixture-workspace-required")
            selected["events"] = event_fixture.PROVIDER
        if "log" in fixtures:
            from .compact_requirements import LOG
            selected["log"] = LOG
        if "secrets" in fixtures:
            require(root is not None, "secret-fixture-workspace-required")
            selected["secrets"] = secret_fixture.PROVIDER
        if "metrics" in fixtures:
            selected["metrics"] = metric_fixture.PROVIDER
        if "localService" in fixtures:
            require(root is not None and fixtures["localService"]["service"] != descriptor["service"],
                    "distinct-local-service-workspace-required")
            selected["localService"] = local_service_fixture.PROVIDER
    value["budgetProfile"] = {"mode": "phase3", "maximumOutboundRequests": 8,
                              "maximumBlobReadBytes": 65536, "maximumBlobWriteBytes": 65536}
    value["capabilityPolicies"] = {"formatVersion": 1, "maximumControlJobs": 2,
        "store": {"maximumRecords": 64, "maximumOutcomes": 128, "maximumCatalogBytes": 4194304,
                  "maximumReadOwners": 64, "maximumPageRecords": 16}}
    value["cells"] = [{"class": "standard", "capacity": 1, "queueCapacity": 2,
        "maximumMemoryBytes": 134217728 if descriptor["language"] in {"dotnet", "typescript"} else 67108864}]
    if "localService" in selected:
        value["cells"][0].update(capacity=2, queueCapacity=4)
        if local_service_refusal_observation:
            value["developmentLocalServiceObservation"] = {"formatVersion": 1, "consent": True,
                "purpose": "disposable-local-service-refusal-observation"}
        value["budgetProfile"].update(maximumChildCalls=16, maximumDepth=2,
                                      maximumLiveDescendants=2, maximumLiveChildren=1)
    value.setdefault("execution", {}).update(maximumWallTimeMillis=120000, maximumCpuFuel=10000000000)
    value.setdefault("engine", {})["javaGuest"] = descriptor["language"] == "java"
    value["audit"].update(records=4096, diskBytes=67108864)
    if selected:
        value["providers"] = {"formatVersion": 1, "bindings": []}
        for name, (capability, _profile, _operation, _kind) in selected.items():
            provider_service = provider_service_name(name, fixtures)
            if name != "nativeThreads":
                value["providers"][name] = {"identity": {"id": name, "tenant": descriptor["tenant"],
                    "service": provider_service, "epoch": 1}}
            if name == "activationRuntime":
                # This disposable profile has a single tenant. Match the
                # broker-wide 128 slots to expose per-root observations without
                # changing the admission ceiling or granting another provider.
                value["providers"]["maximumSessionsPerTenant"] = 128
                value["providers"][name]["limits"] = dict(fixtures[name])
                if "nativeThreads" in selected:
                    value["providers"][name]["nativeThreads"] = True
            if name == "http":
                value["providers"][name].update(http_fixture.installation(root, fixtures["http"]))
            if name == "events":
                value["providers"][name].update(event_fixture.installation(root, fixtures["events"], descriptor["tenant"]))
            if name == "blob":
                value["providers"][name].update(blob_fixture.validate(fixtures["blob"]))
            if name == "secrets":
                value["providers"][name].update(secret_fixture.installation(root, fixtures["secrets"]))
            if name == "metrics":
                value["providers"][name]["descriptors"] = metric_fixture.validate(fixtures["metrics"])
            if name == "localService":
                value["providers"][name].update({key: fixtures[name][key] for key in ("deployment", "contract")})
            value["providers"]["bindings"].append({"name": "dev-" + name,
                "tenant": descriptor["tenant"], "consumerService": descriptor["service"],
                "providerService": provider_service, "contract": capability, "providerBinding": "dev-" + name})
    return value, {name: list(profile) for name, profile in selected.items()}


def require_task_fixtures(root: Path, descriptor: dict, fixtures: dict | None) -> None:
    if descriptor.get("language") != "dotnet" or not (root / "last-build.json").exists():
        return
    from . import build
    source, _ = build.accepted(root, state.load(root, "project.json"))
    app = source / descriptor["build"]["workingDirectory"]
    if decode(paths.read(app, "capsule-project.json")).get("runtimeProfile") == "dotnet-managed-tasks-v1":
        require(fixtures and "activationRuntime" in fixtures and "random" in fixtures
                and "clockWall" in fixtures.get("runtimeClocks", ()),
                "dotnet-task-delay-requires-prepare-test-with-app-task-delay-fixtures-json")


FOREGROUND_LEASE_SECONDS = 2


def signed_target(root: Path, signer: Path, node: dict) -> bool:
    """Only the recorded foreground build can use the shorter enforced lease."""
    expected = {"mode": "enforced", "policyFile": str(signer / "test-signing/policy.json")}
    path = "test-profile-plan.json"
    if (root / path).exists():
        plan = state.load(root, path)
        if plan.get("foreground") is True:
            expected["clockLeaseSeconds"] = FOREGROUND_LEASE_SECONDS
            return (root == signer and plan.get("admission") == "signed-fixture"
                    and node.get("supplyChain") == expected
                    and node.get("engine", {}).get("optimization") == "fast-compile"
                    and digest(encode(node)) == plan["after"]
                    == state.load(root, "test-profile.json")["configurationSha256"])
    return node.get("supplyChain") == expected


def foreground_engine(config):
    """The supervised process exits after one command. Prefer a short compile."""
    engine = config["engine"]
    require("optimization" not in engine and "isolatedAot" not in config,
            "foreground-requires-default-compiler")
    engine["optimization"] = "fast-compile"
    policy = config["supplyChain"]
    if policy["mode"] == "enforced":
        # A shorter valid lease limits the delay before the next start. The
        # runtime still persists and enforces the full anti-rollback ceiling.
        policy.setdefault("clockLeaseSeconds", FOREGROUND_LEASE_SECONDS)


def prepare(root: Path, descriptor: dict, *, consent: bool, admission: str = "trusted-local",
            tool_root: Path | None = None, fixtures: dict | None = None,
            local_service_refusal_observation: bool = False, web=None, foreground=False) -> dict:
    require(type(foreground) is bool and (not foreground or (
        web is None and fixtures is None and descriptor.get("hostAbi") != TRANSACTION_HOST_ABI)),
        "foreground-requires-standalone-stateless-test")
    require(type(local_service_refusal_observation) is bool and (not local_service_refusal_observation
            or fixtures is not None and "localService" in fixtures), "explicit-local-service-observation-required")
    if web is not None:
        require(admission == 'signed-fixture' and descriptor['language'] == 'typescript'
                and descriptor['tenant'] == 'examples' and not local_service_refusal_observation
                and not (set(fixtures or {}) - {'http'}), 'private-web-profile-required')
    require(consent is True and root.name.startswith("test-"), "explicit-disposable-test-fixture-consent-required")
    require(admission in {"trusted-local", "signed-fixture"}, "explicit-test-admission-required")
    if descriptor.get("hostAbi") == TRANSACTION_HOST_ABI:
        require(admission == "signed-fixture" and fixtures is None,
                "transaction-test-requires-signed-fixture-and-installed-authority")
    require(admission == "signed-fixture" or descriptor["language"] not in {"java", "dotnet", "go"},
            "managed-runtime-bindings-require-signed-fixture-package")
    if fixtures is not None:
        from . import node_fixtures
        node_fixtures.validate(fixtures)
        require(admission == "signed-fixture", "node-fixtures-require-signed-test-admission")
    if admission == "signed-fixture":
        require_task_fixtures(root, descriptor, fixtures)
    lifecycle = state.load(root, "lifecycle.json") if (root / "lifecycle.json").exists() else {"state": "stopped"}
    require(lifecycle["state"] == "stopped", "stop-test-node-before-profile-configuration")
    require(not (root / "last-deployment.json").exists(), "prepare-test-profile-before-first-deployment")
    if (root / "operations.json").exists():
        require(state.load(root, "operations.json")["pending"] is None, "recover-original-operation-before-test-setup")
    runtime = root / "runtime"
    with state.lock(root, "supervisor.lock"), state.lock(runtime, "run.lock"):
        if descriptor.get("hostAbi") == TRANSACTION_HOST_ABI:
            current = decode(paths.read(runtime / "config", "node.json"))
            configuration(current, descriptor)
        if fixtures is not None and "events" in fixtures:
            require(tool_root is not None, "pinned-event-fixture-tool-required")
            event_fixture.prepare(root, descriptor, tool_root, fixtures["events"])
        if fixtures is not None and "localService" in fixtures:
            node_fixtures.validate(fixtures)
            require(admission == "signed-fixture" and tool_root is not None,
                    "local-fixture-requires-signed-pair-and-pinned-tools")
            local_service_fixture.prepare(root, descriptor, tool_root, fixtures["localService"])
        signing = None
        if admission == "signed-fixture":
            from . import node_test_signing
            require(tool_root is not None, "pinned-test-signer-tool-root-required")
            if web is not None and not web['api']:
                from .web_assembly import sign_site
                signing = sign_site(root, descriptor, tool_root, web)
            else:
                signing = node_test_signing.prepare(root, descriptor, tool_root, **({'web': web} if web else {}))
        raw = paths.read(runtime / "config", "node.json")
        if (root / "test-profile-plan.json").exists():
            plan = state.load(root, "test-profile-plan.json")
            require(plan["scope"] == scope(descriptor) and plan["admission"] == admission,
                    "test-profile-is-owned-by-another-project")
            require(plan.get("fixtures") == fixtures, "test-fixture-selection-changed")
            require(plan.get("foreground", False) is foreground, "test-foreground-selection-changed")
            require(plan.get("web") == web, "web-profile-selection-changed")
            require(plan.get("localServiceRefusalObservation", False) is local_service_refusal_observation,
                    "local-service-observation-selection-changed")
            require(digest(raw) == plan["after"] or "configuration" in plan and digest(raw) == plan["before"],
                    "test-node-configuration-changed")
        else:
            original = decode(raw)
            require(original["dataDirectory"] == str(runtime / "data"), "test-node-data-owner")
            value, selected = configuration(original, descriptor, fixtures, root=root,
                local_service_refusal_observation=local_service_refusal_observation)
            if web is not None:
                from .web_assembly import ingress
                value['httpIngress'] = ingress(web['port'])
                value.setdefault('limits', {}).update(maximumPayloadBytes=2097152, maximumComponentBytes=33554432)
                value.setdefault('cache', {}).update(sourceBytes=134217728, compiledImageBytes=268435456)
            if signing is not None:
                value["supplyChain"] = {"mode": "enforced", "policyFile": str(root / "test-signing/policy.json")}
            if foreground:
                foreground_engine(value)
            fixture_check = node_fixtures.check_configuration(root, value) if fixtures is not None else None
            plan = {"scope": scope(descriptor), "before": digest(raw), "after": digest(encode(value)),
                    "configuration": value, "providers": selected, "profile": value["securityProfile"],
                    "admission": admission, "signing": signing, "fixtures": fixtures, "fixtureCheck": fixture_check}
            if foreground:
                plan["foreground"] = True
            if descriptor["tenant"] != "examples":
                from tools.native_runtime.configuration import client_document
                client = runtime / "config/client"
                before = state.load(client, "client.json")
                require(before == client_document(original), "test-client-identity-changed")
                plan.update(clientBefore=digest(encode(before)), clientAfter=client_document(value))
            if web is not None:
                plan['web'] = web
            if local_service_refusal_observation:
                plan["localServiceRefusalObservation"] = True
            # This plan contains the existing private node configuration and
            # stays in the private workspace. It is never included in a report.
            state.atomic(root, "test-profile-plan.json", plan)
        if "clientAfter" in plan:
            client = runtime / "config/client"
            previous = state.load(client, "client.json")
            require(previous == plan["clientAfter"] or digest(encode(previous)) == plan["clientBefore"],
                    "test-client-identity-changed")
            if previous != plan["clientAfter"]:
                state.atomic(client, "client.json", plan["clientAfter"])
        if digest(raw) != plan["after"]:
            state.atomic(runtime / "config", "node.json", plan["configuration"])
        if "clientBefore" in plan:
            from tools.native_runtime.configuration import client_document
            require(state.load(runtime / "config/client", "client.json") ==
                    client_document(state.load(runtime / "config", "node.json")), "test-client-identity-changed")
        receipt = {"scope": plan["scope"], "configurationSha256": plan["after"],
            "providers": plan["providers"], "profile": plan["profile"],
            "admission": plan["admission"], "signing": plan["signing"],
            "capabilitiesGranted": False, "state": "configured-node-stopped"}
        if fixtures is not None:
            receipt.update(fixtures=fixtures, fixtureCheck=plan["fixtureCheck"])
        state.atomic(root, "test-profile.json", receipt)
        # Recovery no longer needs another copy of the node's private tokens.
        state.atomic(root, "test-profile-plan.json", {key: value for key, value in plan.items() if key not in ("configuration", "clientAfter")})
        return receipt


def installed(root: Path, descriptor: dict, status: dict) -> dict:
    profile = state.load(root, "test-profile.json")
    require(profile["scope"] == scope(descriptor) and status.get("state") == "ready", "test-profile-scope-or-readiness")
    require(digest(paths.read(root / "runtime/config", "node.json")) == profile["configurationSha256"],
            "test-node-configuration-changed")
    actual = status.get("providers", [])
    require(len(actual) == len(profile["providers"]), "test-provider-installation-count")
    result = {}
    for name, (capability, provider_profile, _operation, _kind) in profile["providers"].items():
        # Native starts and logical work share a provider identity. Their
        # capabilities, configuration digests and policy bindings are distinct.
        identity = "activationRuntime" if name == "nativeThreads" else name
        rows = [entry for entry in actual if entry.get("id") == identity and entry.get("capability") == capability]
        require(len(rows) == 1, "test-provider-installation-identity")
        entry = rows[0]
        provider_service = provider_service_name(name, profile.get("fixtures"))
        require(entry.get("tenant") == descriptor["tenant"] and entry.get("service") == provider_service
                and entry.get("capability") == capability and entry.get("profile") == provider_profile
                and entry.get("configurationEpoch") == "1", "test-provider-installation-scope")
        from .common import sha
        sha(entry.get("configurationDigest"))
        result[name] = entry
    return result
