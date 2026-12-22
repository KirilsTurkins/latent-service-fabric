"""Closed policy examples and independent WIT/operation contract parity."""
import copy
import json
from pathlib import Path
import re
import unittest

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("capability-policy", "capability-provider-binding", "capability-policy-resource", "capability-policy-config")
SCHEMAS = {name: json.loads((ROOT / "schemas" / (name + ".schema.json")).read_text(encoding="utf-8")) for name in NAMES}
REGISTRY = Registry().with_resources((schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values())


class CapabilityPolicySchemaTests(unittest.TestCase):
    def validator(self, name):
        schema = SCHEMAS[name]
        Draft202012Validator.check_schema(schema)
        return Draft202012Validator(schema, registry=REGISTRY)

    def test_published_examples_and_closed_required_fields(self):
        guide = (ROOT / "docs/runtime/capability-policies.md").read_text(encoding="utf-8")
        examples = [json.loads(value) for value in re.findall(r"```json\n(.*?)\n```", guide, re.S)]
        self.assertEqual(len(examples), len(NAMES))
        for name, example in zip(NAMES, examples):
            validator = self.validator(name)
            validator.validate(example)
            self.assertFalse(validator.is_valid(dict(example, unexpected=True)))
            for key in example:
                self.assertFalse(validator.is_valid(dict(example, **{key: None})), (name, key))

    def test_capability_operation_and_resource_kinds_cannot_be_mixed(self):
        validator = self.validator("capability-policy")
        rule = {"id": "allow", "effect": "allow", "principals": [{"kind": "user", "subject": "alice"}],
                "services": ["echo"], "publications": ["publication:sha256:" + "1" * 64],
                "capability": "latent:secrets/reader@0.1.0", "operations": ["read"],
                "resources": {"kind": "secrets", "references": ["test-key"]},
                "ceiling": {"operations": 1, "inputBytes": 0, "outputBytes": 128, "wallTimeMillis": 100}}
        good = {"formatVersion": 1, "tenant": "a", "rules": [rule]}
        validator.validate(good)
        for change in ({"operations": ["send"]}, {"operations": ["read", "read"]},
                       {"capability": "latent:secrets/reader@0.2.0"}, {"resources": {"kind": "random"}},
                       {"ceiling": {**rule["ceiling"], "outputBytes": 67108865}}):
            self.assertFalse(validator.is_valid({**good, "rules": [{**rule, **change}]}))
        for key in ("principals", "services", "publications", "operations"):
            empty = copy.deepcopy(good)
            empty["rules"][0][key] = []
            validator.validate(empty)  # Legal data; evaluator tests prove default deny.

    def test_policy_operation_table_matches_each_frozen_wit_interface(self):
        matrix = json.loads((ROOT / "wit/host-abi-phase3-v5.json").read_text(encoding="utf-8"))
        native = json.loads((ROOT / "wit/host-abi-phase3-v6.json").read_text(encoding="utf-8"))
        transactions = json.loads((ROOT / "wit/host-abi-phase4-v1.json").read_text(encoding="utf-8"))
        phase = json.loads((ROOT / "wit/host-abi-phase3-v7.json").read_text(encoding="utf-8"))
        native_threads = "latent:runtime-native/threads@0.1.0"
        self.assertNotIn(native_threads, {entry["interface"] for entry in matrix["interfaces"]})
        self.assertIn(native_threads, {entry["interface"] for entry in native["interfaces"]})
        rust = (ROOT / "crates/latent-policy/src/capability.rs").read_text(encoding="utf-8")
        code = re.sub(r"//[^\n]*", "", rust)
        actual = {}
        # Multiple interfaces may share an operation list in a Rust or-pattern.
        for labels, operations in re.findall(
                r'("latent:[^"]+"(?:\s*\|\s*"latent:[^"]+")*)\s*=>\s*&\[(.*?)\]', code, re.S):
            for cap in re.findall(r'"(latent:[^"]+)"', labels):
                self.assertNotIn(cap, actual)
                actual[cap] = set(re.findall(r'"([a-z0-9-]+)"', operations))
        # The hot state vocabulary uses a literal match. Check both the
        # dispatch arm and the entire expression, including the host labels.
        dispatch = re.findall(r'"(latent:[^"]+)"\s*=>\s*return\s+state_operation\(name\),', code)
        self.assertEqual(dispatch, ["latent:state/key-value@0.2.0"])
        self.assertNotIn(dispatch[0], actual)
        state = re.search(
            r'fn state_operation\(name: &str\) -> bool\s*\{\s*matches!\(\s*name,\s*'
            r'("[a-z0-9-]+"(?:\s*\|\s*"[a-z0-9-]+")*)\s*,?\s*\)\s*\}', code)
        self.assertIsNotNone(state)
        actual[dispatch[0]] = set(re.findall(r'"([a-z0-9-]+)"', state[1]))
        expected = {}
        for entry in matrix["interfaces"] + native["interfaces"] + transactions["interfaces"] + phase["interfaces"]:
            interface = entry["interface"].split("/")[1].split("@")[0]
            text = (ROOT / entry["source"]).read_text(encoding="utf-8")
            active = False
            depth = 0
            operations = set()
            for raw in text.splitlines():
                line = raw.split("//", 1)[0]
                if not active:
                    if re.match(r"\s*interface\s+" + re.escape(interface) + r"\s*\{", line):
                        active = True
                        depth = 1
                    continue
                if depth == 1:
                    function = re.match(r"\s*([a-z0-9-]+):\s*(?:async\s+)?func\b", line)
                    if function:
                        operations.add(function[1])
                depth += line.count("{") - line.count("}")
                if depth == 0:
                    break
            self.assertTrue(operations, entry["interface"])
            if entry["interface"] in expected:
                self.assertEqual(operations, expected[entry["interface"]], entry["interface"])
            expected[entry["interface"]] = operations
        # These independently enumerated host-domain labels are current policy
        # operations, never extra guest WIT imports or guest commit authority.
        host_operations = {"commit", "read-result", "read-delegated-result", "inspect-effect", "cancel-command",
                           "namespace-create", "namespace-inspect", "namespace-list",
                           "namespace-quiesce", "namespace-retire", "namespace-destroy", "namespace-recreate",
                           "namespace-snapshot", "namespace-inspect-restore", "namespace-restore",
                           "namespace-schema-migrate", "namespace-review-recovery", "namespace-resume",
                           "namespace-enroll-inbox-source",
                           "effect-plan", "effect-reconcile", "effect-redrive", "effect-terminate",
                           "state-checkpoint", "purge-expired-payload", "reclaim-retired-payload"}
        self.assertTrue(expected["latent:state/key-value@0.2.0"].isdisjoint(host_operations))
        expected["latent:state/key-value@0.2.0"].update(host_operations)
        # The opt-in hostname interface charges the original stream capability.
        named = json.loads((ROOT / "wit/host-abi-phase3-v9.json").read_text(encoding="utf-8"))
        companion = next(entry for entry in named["interfaces"]
                         if entry["interface"] == "latent:network-named-ipv4/addresses@0.1.0")
        source = (ROOT / companion["source"]).read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^\s*([a-z0-9-]+):\s*async func", source, re.M)),
                         {"resolve", "connect", "begin-connect"})
        self.assertNotIn(companion["interface"], expected)
        expected["latent:network/streams@0.1.0"].add("resolve-ipv4")
        self.assertEqual(actual, expected)
        constraints = SCHEMAS["capability-policy"]["$defs"]["rule"]["allOf"]
        self.assertEqual({v["if"]["properties"]["capability"]["const"]:
                          set(v["then"]["properties"]["operations"]["items"]["enum"]) for v in constraints}, expected)
        bindings = SCHEMAS["capability-provider-binding"]["allOf"]
        self.assertEqual({v["if"]["properties"]["capability"]["const"]:
                          set(v["then"]["properties"]["restriction"]["properties"]["operations"]["items"]["enum"])
                          for v in bindings}, expected)

    def test_native_threads_require_exact_start_operation_and_context_resource(self):
        rule = {"id": "native-start", "effect": "allow",
                "principals": [{"kind": "user", "subject": "alice"}],
                "services": ["thread-fixture"], "publications": ["publication:sha256:" + "1" * 64],
                "capability": "latent:runtime-native/threads@0.1.0", "operations": ["start"],
                "resources": {"kind": "context"},
                "ceiling": {"operations": 1, "inputBytes": 128, "outputBytes": 128, "wallTimeMillis": 100}}
        policy = self.validator("capability-policy")
        binding = self.validator("capability-provider-binding")
        provider = {"formatVersion": 1, "tenant": "a", "capability": rule["capability"],
                    "providerProfile": "native-fixture", "configurationDigest": "sha256:" + "2" * 64,
                    "configurationEpoch": 1,
                    "restriction": {key: copy.deepcopy(rule[key]) for key in ("operations", "resources", "ceiling")}}
        policy.validate({"formatVersion": 1, "tenant": "a", "rules": [rule]})
        binding.validate(provider)
        for changed in (["observe"], ["start", "observe"], ["start", "start"], ["thread-new"]):
            with self.subTest(operations=changed):
                self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "a",
                                                 "rules": [{**rule, "operations": changed}]}))
                self.assertFalse(binding.is_valid({**provider, "restriction": {
                    **provider["restriction"], "operations": changed}}))
        for changed in ({"kind": "clock"}, {"kind": "random"}, {"kind": "context", "extra": True}):
            with self.subTest(resources=changed):
                self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "a",
                                                 "rules": [{**rule, "resources": changed}]}))
                self.assertFalse(binding.is_valid({**provider, "restriction": {
                    **provider["restriction"], "resources": changed}}))
        unknown = "latent:runtime-native/threads@0.2.0"
        self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "a",
                                         "rules": [{**rule, "capability": unknown}]}))
        self.assertFalse(binding.is_valid({**provider, "capability": unknown}))

    def test_state_scopes_require_explicit_entity_and_bounded_exact_policy_tuple(self):
        scope = {"namespace": "orders", "incarnation": 1, "entity": None,
                 "recoveryKind": "original-caller", "recoveryScope": "recovery:sha256:" + "1" * 64,
                 "resultPolicy": "visibility-v1"}
        rule = {"id": "state", "effect": "allow", "principals": [{"kind": "user", "subject": "alice"}],
                "services": ["echo"], "publications": ["publication:sha256:" + "1" * 64],
                "capability": "latent:state/key-value@0.2.0", "operations": ["put"],
                "resources": {"kind": "state", "scopes": [scope]},
                "ceiling": {"operations": 1, "inputBytes": 1024, "outputBytes": 1024, "wallTimeMillis": 100}}
        policy = self.validator("capability-policy")
        policy.validate({"formatVersion": 1, "tenant": "a", "rules": [rule]})
        for operation in ("effect-plan", "effect-reconcile", "effect-redrive", "effect-terminate",
                          "state-checkpoint", "purge-expired-payload", "namespace-enroll-inbox-source"):
            with self.subTest(operation=operation):
                policy.validate({"formatVersion": 1, "tenant": "a",
                                 "rules": [{**rule, "operations": [operation]}]})
        for change in ({"operations": ["effect-confirm"]},
                       {"capability": "latent:intents/staging@0.1.0", "operations": ["effect-reconcile"]}):
            self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "a", "rules": [{**rule, **change}]}))
        resource = self.validator("capability-policy-resource")
        request = {"kind": "state", **scope}
        resource.validate(request)
        for key in scope:
            changed = copy.deepcopy(request)
            del changed[key]
            self.assertFalse(resource.is_valid(changed), key)
        for change in ({"namespace": ""}, {"namespace": "x" * 257}, {"namespace": "orders\n"},
                       {"incarnation": 0}, {"incarnation": 2 ** 64}, {"entity": "e" * 257},
                       {"recoveryKind": "claimed-admin"}, {"resultPolicy": ""}, {"unexpected": True}):
            self.assertFalse(resource.is_valid({**request, **change}), change)
        for scopes in ([scope, scope], [dict(scope, namespace=f"n-{index}") for index in range(17)]):
            changed = {**rule, "resources": {"kind": "state", "scopes": scopes}}
            self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "a", "rules": [changed]}))
        self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "a",
                                         "rules": [{**rule, "capability": "latent:state/key-value@0.1.0"}]}))

    def test_identifiers_and_paths_reject_trailing_newlines_and_dot_segments(self):
        policy = self.validator("capability-policy")
        self.assertFalse(policy.is_valid({"formatVersion": 1, "tenant": "acme\n", "rules": []}))
        resource = self.validator("capability-policy-resource")
        self.assertFalse(resource.is_valid({"kind": "secrets", "reference": "key\n"}))
        request = {"kind": "http", "origin": {"scheme": "https", "host": "example.test", "port": 443},
                   "method": "GET", "path": "/api/"}
        resource.validate(request)
        for path in ("/api\n", "/.", "/../", "/a/../b", "/a/./b", "/percent%2f", "/query?q=1", "/caf\u00e9"):
            self.assertFalse(resource.is_valid({**request, "path": path}), path)
        for path in ("/", "/api/", "/a..", "/api/item"):
            resource.validate({**request, "path": path})


if __name__ == "__main__":
    unittest.main()
