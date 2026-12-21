"""Validate only the installed provider configuration, never inferred profiles."""
import copy
import json
from pathlib import Path
import re
import tempfile
import unittest

import jsonschema
from referencing import Registry, Resource

from tools.phase2_operator_process import write_json
from tools.phase3_management_scenario import configure_provider_node

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas/node-providers.schema.json").read_text(encoding="utf-8"))
STREAM_SCHEMA = json.loads((ROOT / "schemas/outbound-stream-provider.schema.json").read_text(encoding="utf-8"))
REGISTRY = Registry().with_resource(STREAM_SCHEMA["$id"], Resource.from_contents(STREAM_SCHEMA))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA, registry=REGISTRY)


class NodeProvidersSchema(unittest.TestCase):
    def test_scalar_aliases_are_closed_bounded_metadata_and_never_a_missing_installation(self):
        value = {"formatVersion": 1,
            "context": {"identity": {"id": "context", "tenant": "examples", "service": "runtime-host", "epoch": 1}},
            "scalarAliases": [{"source": "context", "identity": {
                "id": "foreign-context", "tenant": "foreign", "service": "foreign-runtime", "epoch": 1}}],
            "bindings": [{"name": "foreign-context", "tenant": "foreign", "consumerService": "server",
                "providerService": "foreign-runtime", "contract": "latent:context/context@0.1.0",
                "providerBinding": "foreign-installed"}]}
        VALIDATOR.validate(value)
        for limit in (1, 128):
            VALIDATOR.validate(dict(value, maximumSessionsPerTenant=limit))
        for limit in (0, 129, None, False, 1.5, "1"):
            self.assertFalse(VALIDATOR.is_valid(dict(value, maximumSessionsPerTenant=limit)))
        VALIDATOR.validate(dict(value, scalarAliases=value["scalarAliases"] * 13))
        for aliases in (None, [None], [{}], value["scalarAliases"] * 14,
                        [dict(value["scalarAliases"][0], grant="implicit")]):
            self.assertFalse(VALIDATOR.is_valid(dict(value, scalarAliases=aliases)))
        for source in ("..", "../escape", "", 1, None):
            changed = copy.deepcopy(value)
            changed["scalarAliases"][0]["source"] = source
            self.assertFalse(VALIDATOR.is_valid(changed))
        del value["context"]
        self.assertFalse(VALIDATOR.is_valid(value))

    def example(self):
        guide = (ROOT / "docs/reference/standalone-providers.md").read_text(encoding="utf-8")
        return json.loads(re.findall(r"```json\n(.*?)\n```", guide, re.S)[0])["providers"]

    def test_documented_blob_and_shared_real_workflow_http_configuration(self):
        VALIDATOR.check_schema(SCHEMA)
        VALIDATOR.validate(self.example())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture, node = root / "fixture", root / "node"
            fixture.mkdir()
            node.mkdir()
            write_json(fixture / "policy.json", {"formatVersion": 1})
            config = json.loads(configure_provider_node(node, fixture, 32123).read_bytes())
            VALIDATOR.validate(config["providers"])
            for field, value in (("credentials", []), ("credentialDirectory", None),
                                 ("profile", "streaming-http-v1"), ("authorization", "PRIVATE")):
                invalid = copy.deepcopy(config["providers"])
                invalid["http"][field] = value
                self.assertFalse(VALIDATOR.is_valid(invalid), field)

    def test_null_unknown_future_profiles_and_path_escape_are_rejected(self):
        valid = self.example()
        for enabled in (True, False):
            configured = copy.deepcopy(valid)
            configured["blob"]["durableRetention"] = enabled
            VALIDATOR.validate(configured)
        for enabled in (None, "true", 1):
            configured = copy.deepcopy(valid)
            configured["blob"]["durableRetention"] = enabled
            self.assertFalse(VALIDATOR.is_valid(configured))
        for value in (None, {}, dict(valid, extra=True), dict(valid, http=None),
                      dict(valid, blob=None), dict(valid, formatVersion=2), dict(valid, bindings=[]),
                      dict(valid, bindings=valid["bindings"] * 17)):
            self.assertFalse(VALIDATOR.is_valid(value))
        for field, value in (("id", "../escape"), ("id", ".."), ("epoch", 0), ("epoch", True),
                             ("epoch", 18446744073709551616), ("tenant", ""), ("token", "PRIVATE")):
            invalid = copy.deepcopy(valid)
            invalid["blob"]["identity"][field] = value
            self.assertFalse(VALIDATOR.is_valid(invalid), field)
        invalid = copy.deepcopy(valid)
        invalid["bindings"][0]["contract"] = "latent:http/streaming-client@0.1.0"
        self.assertFalse(VALIDATOR.is_valid(invalid))

    def test_guest_secrets_only_accept_bounded_file_references_and_no_plaintext(self):
        value = self.example()
        value["secrets"] = {"identity": {"id": "secrets", "tenant": "examples", "service": "secrets-host", "epoch": 1},
            "directory": "private-guest-secrets", "references": [{"reference": "dev-test", "file": "value", "expiresAtUnixMillis": 1}]}
        VALIDATOR.validate(value)
        for field, invalid in (("file", "../escape"), ("file", ".."), ("file", "ambient@env"),
                               ("expiresAtUnixMillis", None), ("expiresAtUnixMillis", True),
                               ("environment", "HOME"), ("value", "private-canary")):
            changed = copy.deepcopy(value)
            changed["secrets"]["references"][0][field] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        for references in ([], value["secrets"]["references"] * 9):
            changed = copy.deepcopy(value)
            changed["secrets"]["references"] = references
            self.assertFalse(VALIDATOR.is_valid(changed))

    def test_metrics_preserve_the_closed_bounded_descriptor_contract(self):
        value = self.example()
        value["metrics"] = {"identity": {"id": "metrics", "tenant": "examples", "service": "metric-host", "epoch": 1},
            "descriptors": [{"name": "dev.calls", "kind": "counter", "unit": "1", "labels": [], "histogramUpperBounds": []}]}
        VALIDATOR.validate(value)
        for field, invalid in (("name", "LATENT.internal"), ("kind", "unknown"), ("histogramUpperBounds", [1]),
                               ("labels", [{"key": "region", "values": ["east", "east"]}]), ("exporter", "https://ambient")):
            changed = copy.deepcopy(value)
            changed["metrics"]["descriptors"][0][field] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        for descriptors in ([], value["metrics"]["descriptors"] * 17):
            changed = copy.deepcopy(value)
            changed["metrics"]["descriptors"] = descriptors
            self.assertFalse(VALIDATOR.is_valid(changed))

    def test_event_publisher_selects_a_bounded_broker_user_with_a_file_credential(self):
        value = self.example()
        events = {"identity": {"id": "events", "tenant": "tests", "service": "event-host", "epoch": 1},
            "configuration": {"formatVersion": 1, "publicRoots": True, "extraRoots": [],
                "endpoint": {"serverName": "localhost", "peer": "127.0.0.1:4222", "allowNonPublicPeer": True},
                "topics": [{"tenant": "tests", "topic": "updates", "subject": "app.updates", "stream": "UPDATES",
                            "duplicateWindowMillis": 30000}],
                "idempotencyNamespace": "stateful", "maximumPayloadBytes": 1024, "timeoutMillis": 1000},
            "credentialDirectory": "event-credentials", "credentialReference": "publisher",
            "credentialFile": "publisher-value"}
        value["events"] = events
        VALIDATOR.validate(value)
        events["credentialUsername"] = "publish-only"
        VALIDATOR.validate(value)
        for invalid in (None, "", "x" * 129, "fake user"):
            self.assertFalse(VALIDATOR.is_valid(dict(value, events=dict(events, credentialUsername=invalid))))
        self.assertFalse(VALIDATOR.is_valid(dict(value, events=dict(events, password="inline-value"))))

    def test_local_service_configuration_has_no_remote_or_publication_grant_override(self):
        value = self.example()
        value["localService"] = {"identity": {"id": "local", "tenant": "examples", "service": "examples/callee", "epoch": 1},
                                 "deployment": "dev-callee", "contract": "examples:callee/api@1.0.0"}
        VALIDATOR.validate(value)
        for key, invalid in (("deployment", ""), ("contract", "latent:service/invoke@0.1.0"),
                             ("endpoint", "https://foreign"), ("publication", "implicit-grant")):
            changed = copy.deepcopy(value)
            changed["localService"][key] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed))

    def test_additional_local_targets_require_a_primary_and_the_same_closed_shape(self):
        value = self.example()
        leaf = {"identity": {"id": "leaf", "tenant": "examples", "service": "examples/leaf", "epoch": 1},
                "deployment": "leaf", "contract": "examples:leaf/api@1.0.0"}
        value["additionalLocalServices"] = [leaf]
        self.assertFalse(VALIDATOR.is_valid(value))
        value["localService"] = {"identity": {"id": "local", "tenant": "examples", "service": "examples/callee", "epoch": 1},
                                 "deployment": "dev-callee", "contract": "examples:callee/api@1.0.0"}
        VALIDATOR.validate(value)
        for invalid in ([dict(leaf, endpoint="https://foreign")], [leaf] * 14, None):
            self.assertFalse(VALIDATOR.is_valid(dict(value, additionalLocalServices=invalid)))

    def test_documented_development_streams_have_closed_bounded_configuration_without_secrets(self):
        jsonschema.Draft202012Validator.check_schema(STREAM_SCHEMA)
        guide = (ROOT / "docs/reference/standalone-streams.md").read_text(encoding="utf-8")
        value = json.loads(re.findall(r"```json\n(.*?)\n```", guide, re.S)[0])["providers"]
        VALIDATOR.validate(value)
        for field, invalid in (("trustRoots", "/private/roots"), ("clientKey", "/private/key"),
                               ("credential", "DO-NOT-ECHO"), ("environment", ["HOME"]),
                               ("profile", "future-profile"), ("destinations", [])):
            changed = copy.deepcopy(value)
            changed["outboundStreams"]["configuration"][field] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        for field, invalid in (("maximumConnections", 33), ("maximumConnections", 0),
                               ("maximumConnectionsPerTenant", 33), ("maximumConnectionsPerTenant", 0),
                               ("maximumConnectionsPerActivation", 3), ("maximumConnectionsPerActivation", None),
                               ("maximumTransferBytes", 1048577), ("idleTimeoutMillis", 2001),
                               ("absoluteTimeoutMillis", 10001), ("maximumTransferBytes", True)):
            changed = copy.deepcopy(value)
            changed["outboundStreams"]["configuration"]["limits"][field] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        for field, invalid in (("port", 0), ("transport", "host-tls"), ("host", "")):
            changed = copy.deepcopy(value)
            changed["outboundStreams"]["configuration"]["destinations"][0]["endpoint"][field] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        for invalid in (None, {"credential": "DO-NOT-ECHO"}):
            changed = copy.deepcopy(value)
            changed["outboundStreams"] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed))

    def test_core_context_and_log_installations_are_explicit_and_closed(self):
        for field, contract in (("context", "latent:context/context@0.1.0"),
                                ("log", "latent:log/log@0.1.0")):
            value = {"formatVersion": 1, field: {"identity": {
                "id": field, "tenant": "tests", "service": "runtime-host", "epoch": 1}},
                "bindings": [{"name": field + "-binding", "tenant": "tests",
                    "consumerService": "server", "providerService": "runtime-host",
                    "contract": contract, "providerBinding": field + "-installed"}]}
            VALIDATOR.validate(value)
            for replacement in (None, dict(value[field], profile="ambient"),
                                dict(value[field], callback="application")):
                invalid = copy.deepcopy(value)
                invalid[field] = replacement
                self.assertFalse(VALIDATOR.is_valid(invalid))
            for key, replacement in (("id", "../escape"), ("epoch", 0),
                                     ("epoch", True), ("credential", "PRIVATE")):
                invalid = copy.deepcopy(value)
                invalid[field]["identity"][key] = replacement
                self.assertFalse(VALIDATOR.is_valid(invalid))


class ActivationRuntimeProviderSchema(unittest.TestCase):
    def example(self):
        guide = (ROOT / "docs/reference/standalone-providers.md").read_text(encoding="utf-8")
        documents = [json.loads(raw) for raw in re.findall(r"```json\n(.*?)\n```", guide, re.S)]
        return next(item["providers"] for item in documents if "activationRuntime" in item.get("providers", {}))

    def test_documented_runtime_has_exact_interface_and_explicit_separate_limits(self):
        value = self.example()
        VALIDATOR.validate(value)
        self.assertEqual(value["bindings"][0]["contract"], "latent:runtime/activation@0.1.0")
        self.assertEqual(sum(value["activationRuntime"]["limits"].values()), 58)
        self.assertEqual(set(value["activationRuntime"]["limits"]),
                         {"tasks", "executors", "queuedWork", "waits", "timers", "results", "nativeOwners"})
        disabled = NodeProvidersSchema().example()
        VALIDATOR.validate(disabled)
        self.assertNotIn("activationRuntime", disabled)

    def test_native_thread_binding_requires_explicit_activation_runtime_selection(self):
        value = self.example()
        binding = dict(value["bindings"][0], name="c-native", contract="latent:runtime-native/threads@0.1.0")
        value["activationRuntime"]["nativeThreads"] = False
        VALIDATOR.validate(value)
        value["bindings"].append(binding)
        self.assertFalse(VALIDATOR.is_valid(value))
        value["activationRuntime"]["nativeThreads"] = True
        VALIDATOR.validate(value)
        for selection in (None, 1, "true"):
            value["activationRuntime"]["nativeThreads"] = selection
            self.assertFalse(VALIDATOR.is_valid(value))
        del value["activationRuntime"]["nativeThreads"]
        self.assertFalse(VALIDATOR.is_valid(value))
        del value["activationRuntime"]
        self.assertFalse(VALIDATOR.is_valid(value))

    def test_runtime_rejects_missing_null_noninteger_and_unbounded_categories(self):
        value = self.example()
        for field in ("activationRuntime", "limits"):
            changed = copy.deepcopy(value)
            (changed if field == "activationRuntime" else changed["activationRuntime"])[field] = None
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        for category in value["activationRuntime"]["limits"]:
            for invalid in (True, -1, 8193, "8", None):
                changed = copy.deepcopy(value)
                changed["activationRuntime"]["limits"][category] = invalid
                self.assertFalse(VALIDATOR.is_valid(changed), (category, invalid))
            changed = copy.deepcopy(value)
            del changed["activationRuntime"]["limits"][category]
            self.assertFalse(VALIDATOR.is_valid(changed), category)
        changed = copy.deepcopy(value)
        changed["activationRuntime"]["limits"] = {key: 0 for key in value["activationRuntime"]["limits"]}
        self.assertFalse(VALIDATOR.is_valid(changed))

    def test_runtime_cannot_override_profile_authority_executor_or_contract_version(self):
        value = self.example()
        for field, invalid in (("profile", "future-profile"), ("grants", ["implicit"]),
                               ("executor", "ambient-threadpool"), ("configurationDigest", "forged")):
            changed = copy.deepcopy(value)
            changed["activationRuntime"][field] = invalid
            self.assertFalse(VALIDATOR.is_valid(changed), field)
        changed = copy.deepcopy(value)
        changed["activationRuntime"]["limits"]["memoryBytes"] = 1
        self.assertFalse(VALIDATOR.is_valid(changed))
        changed = copy.deepcopy(value)
        changed["bindings"][0]["contract"] = "latent:runtime/activation@0.2.0"
        self.assertFalse(VALIDATOR.is_valid(changed))


class StreamingProviderSchema(unittest.TestCase):
    def setUp(self):
        guide = (ROOT / "docs/reference/standalone-providers.md").read_text(encoding="utf-8")
        documents = [json.loads(raw) for raw in re.findall(r"```json\n(.*?)\n```", guide, re.S)]
        self.value = next(item["providers"] for item in documents if "httpStreaming" in item.get("providers", {}))

    def test_documented_streaming_installation_uses_the_exact_current_contract(self):
        VALIDATOR.validate(self.value)
        self.assertEqual(self.value["bindings"][0]["contract"], "latent:http/streaming@0.3.0")
        self.assertNotIn("http", self.value)
        self.assertNotIn("outboundStreams", self.value)

    def test_null_unknown_missing_and_unbounded_stream_limits_are_rejected(self):
        for key, changed in (("maximumInputBytes", 66060289), ("maximumOutputBytes", 0),
                             ("maximumChunkBytes", 65537), ("maximumOutstandingChunks", 33),
                             ("maximumChunkBytes", True), ("timeoutMillis", 5000)):
            value = copy.deepcopy(self.value)
            value["httpStreaming"]["limits"][key] = changed
            self.assertFalse(VALIDATOR.is_valid(value), key)
        for field in ("httpStreaming", "limits", "configuration", "credentialDirectory"):
            value = copy.deepcopy(self.value)
            selected = value if field == "httpStreaming" else value["httpStreaming"]
            selected[field] = None
            self.assertFalse(VALIDATOR.is_valid(value), field)
        value = copy.deepcopy(self.value)
        del value["httpStreaming"]["limits"]
        self.assertFalse(VALIDATOR.is_valid(value))

    def test_credentials_are_bounded_file_references_and_cannot_override_profile(self):
        value = copy.deepcopy(self.value)
        value["httpStreaming"]["credentialDirectory"] = "private-provider-credentials"
        value["httpStreaming"]["credentials"] = [{"reference": "test", "file": "authorization",
                                                 "destination": 0, "header": "authorization"}]
        VALIDATOR.validate(value)
        for field, changed in (("profile", "buffered-http"), ("authorization", "PRIVATE"),
                               ("credentials", []), ("credentials", value["httpStreaming"]["credentials"] * 9)):
            damaged = copy.deepcopy(value)
            damaged["httpStreaming"][field] = changed
            self.assertFalse(VALIDATOR.is_valid(damaged), field)
        damaged = copy.deepcopy(value)
        del damaged["httpStreaming"]["credentialDirectory"]
        self.assertFalse(VALIDATOR.is_valid(damaged))
        damaged = copy.deepcopy(value)
        damaged["httpStreaming"]["credentials"][0]["file"] = "../escape"
        self.assertFalse(VALIDATOR.is_valid(damaged))


if __name__ == "__main__":
    unittest.main()
