"""Publish narrowly scoped test policy data through the ordinary operator API."""
from __future__ import annotations

from . import paths, policy_operations, state
from .common import decode, digest, encode, require


def selection(root, descriptor, publication, execution, installed, client, journal):
    by_capability = {entry["capability"]: (name, entry) for name, entry in installed.items()}
    require(set(execution["grants"]) <= by_capability.keys(), "test-capability-profile-unsupported")
    node = decode(paths.read(root / "runtime/config", "node.json"))
    operators = [item for item in node["credentials"] if item["tenant"] == descriptor["tenant"] and item["role"] == "operator"]
    require(len(operators) == 1, "test-requires-exact-scoped-operator")
    from tools.guest_runtime_profiles import RUNTIME
    from . import blob_fixture, event_fixture, http_fixture, local_service_fixture, metric_fixture, random_fixture, secret_fixture
    from .compact_requirements import LOG
    profiles = {**RUNTIME, "log": LOG, "http": http_fixture.PROVIDER, "blob": blob_fixture.PROVIDER,
                "secrets": secret_fixture.PROVIDER, "metrics": metric_fixture.PROVIDER,
                "localService": local_service_fixture.PROVIDER, "events": event_fixture.PROVIDER}
    if "activationRuntime" in installed:
        from . import activation_fixture
        activation = state.load(root, "test-profile.json")["fixtures"]
        activation_fixture.validate(activation["activationRuntime"])
        profiles["activationRuntime"] = activation_fixture.provider()
        if "nativeThreads" in installed:
            activation_fixture.thread_profile(activation, descriptor["language"])
            profiles["nativeThreads"] = activation_fixture.NATIVE
    selected_random = None
    if any(by_capability[capability][0] == "random" for capability in execution["grants"]):
        fixtures = state.load(root, "test-profile.json").get("fixtures") or {}
        if "random" in fixtures:
            selected_random = random_fixture.validate(fixtures["random"])
            profiles["random"] = random_fixture.provider(selected_random)
    grants = []
    for capability in sorted(execution["grants"]):
        name, entry = by_capability[capability]
        _capability, profile, operation, kind = profiles[name]
        operations = [operation] if isinstance(operation, str) else list(operation)
        binding = {"formatVersion": 1, "tenant": descriptor["tenant"], "capability": capability,
            "providerProfile": profile, "configurationDigest": entry["configurationDigest"],
            "configurationEpoch": 1, "restriction": {"operations": operations}}
        policy_operations.apply(root, client, journal, "dev-" + name, "provider-binding", binding)
        policy = {"formatVersion": 1, "tenant": descriptor["tenant"], "rules": [{
            "id": "runtime", "effect": "deny" if capability in execution.get("deniedCapabilities", []) else "allow",
            "principals": [{"kind": "administrator", "subject": operators[0]["subject"]}],
            "services": [descriptor["service"]], "publications": [publication], "capability": capability,
            "operations": operations, "resources": {"kind": kind},
            "ceiling": {"operations": 4096, "inputBytes": 8 if kind == "random" else 0,
                        "outputBytes": 32768, "wallTimeMillis": 5000}}]}
        if name == "random" and selected_random is not None:
            policy["rules"][0]["ceiling"] = random_fixture.ceiling(selected_random)
        if kind == "log":
            from .compact_requirements import levels
            selected = levels(state.load(root, "test-profile.json")["fixtures"]["log"])
            policy["rules"][0].update(resources={"kind": "log", "levels": selected},
                ceiling={"operations": 64, "inputBytes": 16384, "outputBytes": 0, "wallTimeMillis": 5000})
        if kind == "http":
            fixture = state.load(root, "test-profile.json")["fixtures"]["http"]
            http_fixture.credential(root, fixture)
            if 'httpIngress' in node:
                from .web_assembly import ingress
                web = state.load(root, 'test-profile.json')['signing']['web']
                require(web['api'] and web['routes']['fixture'] and node['httpIngress'] == ingress(web['port']),
                        'web-fixture-principal-not-approved')
                policy['rules'][0]['principals'].append({'kind': 'trigger', 'subject': 'site-browser'})
            policy["rules"][0].update(resources=http_fixture.resources(fixture),
                ceiling={"operations": 8, "inputBytes": 32768, "outputBytes": 65536, "wallTimeMillis": 5000})
        if kind == "blob":
            fixture = blob_fixture.validate(state.load(root, "test-profile.json")["fixtures"]["blob"])
            policy["rules"][0].update(resources={"kind": "blob", "namespaces": [fixture["namespace"]]},
                ceiling={"operations": 32, "inputBytes": 65536, "outputBytes": 65536, "wallTimeMillis": 5000})
        if kind == "events":
            fixture = event_fixture.validate(state.load(root, "test-profile.json")["fixtures"]["events"])
            event_fixture.material(root, fixture)
            policy["rules"][0].update(resources={"kind": "events", "subjects": [entry["topic"] for entry in fixture["exchanges"]]},
                ceiling={"operations": 8, "inputBytes": 65536, "outputBytes": 65536, "wallTimeMillis": 5000})
        if kind == "secrets":
            fixture = state.load(root, "test-profile.json")["fixtures"]["secrets"]
            secret_fixture.values(root, fixture)
            policy["rules"][0].update(resources={"kind": "secrets", "references": [
                entry["name"] for entry in fixture["references"]]},
                ceiling={"operations": 8, "inputBytes": 4096, "outputBytes": 32768, "wallTimeMillis": 5000})
        if kind == "telemetry":
            fixture = metric_fixture.validate(state.load(root, "test-profile.json")["fixtures"]["metrics"])
            policy["rules"][0].update(resources={"kind": "telemetry", "names": [entry["name"] for entry in fixture]},
                ceiling={"operations": 1, "inputBytes": 32768, "outputBytes": 1, "wallTimeMillis": 5000})
        if kind == "service":
            dependency = local_service_fixture.observe(root, client)
            policy["rules"][0].update(resources={"kind": "service", "services": [dependency["fixture"]["service"]],
                "publications": [dependency["deployment"]["publication"]]},
                ceiling={"operations": 8, "inputBytes": 65536, "outputBytes": 65536,
                         "wallTimeMillis": dependency["fixture"].get("timeoutMillis", 5000)})
        identity = "dev-runtime-" + digest(encode(policy))[7:39]
        policy_operations.apply(root, client, journal, identity, "policy", policy)
        grants.append({"capability": capability, "policy": identity})
    return grants
