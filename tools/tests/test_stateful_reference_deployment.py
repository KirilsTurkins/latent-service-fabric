"""Closed shared HTTP declarations preserve links and confer no authority."""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator
from tools import stateful_reference_deployment as deployment
from tools.stateful_reference_project import create


class StatefulReferenceDeployment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owned = tempfile.TemporaryDirectory()
        cls.project = create(Path(cls.owned.name) / "alice", "c", draft_id="alice",
                             http_profile="qualified-http-v1:" + "a" * 64, event_profile="js-window-v1:" + "b" * 64)
        cls.companion = (cls.project / "transaction-binding.json").read_bytes()
        cls.published = {"componentDigest": "sha256:" + "a" * 64,
            "publication": "publication:sha256:" + "b" * 64, "revision": "revision-v1:sha256:" + "c" * 64,
            "companionDigest": deployment.digest(cls.companion), "deploymentGeneration": 1}
        cls.schema = json.loads((deployment.ROOT / "schemas/trigger.schema.json").read_bytes())
        cls.validator = Draft202012Validator(cls.schema)

    @classmethod
    def tearDownClass(cls):
        cls.owned.cleanup()

    def derive(self, **changes):
        arguments = dict(entity="alice", incarnation="1", result_policy="alice-results", state_policies=["alice-state"])
        arguments.update(changes)
        return deployment.derive(self.companion, self.published, **arguments)

    def test_real_companion_produces_only_closed_exact_command_query_result_and_ssr_links(self):
        value = self.derive()
        self.assertEqual(value["namespace"], "order-drafts-alice")
        self.assertFalse(value["createsGrants"])
        self.assertFalse(value["signed"])
        self.assertFalse(value["nodeQualified"])
        self.assertEqual(len(value["triggers"]), 4)
        for trigger in value["triggers"]:
            self.validator.validate(trigger)
            self.assertEqual(trigger["spec"]["target"]["publication"], self.published["publication"])
            self.assertEqual(trigger["spec"]["configuration"]["companionDigest"], deployment.digest(self.companion))
            self.assertEqual(trigger["spec"]["configuration"]["pathMatch"], "exact")
        routes = [trigger["spec"]["configuration"] for trigger in value["triggers"]]
        self.assertEqual([(route["transactionMode"], route["method"]) for route in routes],
                         [("command", "POST"), ("query", "GET"), ("result", "GET"), ("query", "GET")])
        self.assertEqual(routes[3]["host"], "alice-read.test:19092")
        self.assertEqual(base64.b64decode(routes[0]["preconditionKey"], validate=True), b"drafts/alice/draft")
        self.assertEqual([(value["function"], value["entity"]) for value in value["stateOperations"]],
                         [("edit", "alice"), ("query", "alice")])

    def test_effect_pins_select_only_edit_and_keep_the_exact_assembled_bytes(self):
        from unittest.mock import patch

        assets, bindings = self.effect_source()
        protected = self.project / "effect-bindings.json"
        published = self.project / "publication-input.json"
        output = self.project / "deployment-output.json"
        protected.write_text(json.dumps(bindings), encoding="utf-8")
        published.write_text(json.dumps(self.published), encoding="utf-8")
        arguments = ["stateful_reference_deployment", "--companion", str(self.project / "transaction-binding.json"),
                     "--published", str(published), "--entity", "alice", "--incarnation", "1",
                     "--result-policy", "alice-results", "--state-policy", "alice-state", "--effect-bindings", str(protected),
                     "--output", str(output)]
        with patch("sys.argv", arguments):
            self.assertEqual(deployment.main(), 0)
        plan = json.loads(output.read_bytes())
        command, query = plan["stateOperations"]
        self.assertEqual(command["deferredHttp"], {**bindings["deferredHttp"],
                        "requirementsDigest": deployment.digest(assets[deployment.HTTP_REQUIREMENTS])})
        self.assertEqual(command["deferredEvent"], {**bindings["deferredEvent"],
                        "requirementsDigest": deployment.digest(assets[deployment.EVENT_REQUIREMENTS])})
        self.assertFalse({"deferredHttp", "deferredEvent"} & query.keys())
        self.assertFalse(plan["createsGrants"])

    def test_runtime_access_binds_the_requested_import_to_the_exact_publication_and_callers(self):
        capability = "latent:clock/monotonic@0.1.0"
        surface = {"world": deployment.REFERENCE_WORLD, "imports": [capability]}
        provider = {"tenant": "examples", "service": "runtime-host", "capability": capability,
                    "profile": "activation-monotonic-v1", "configurationDigest": "sha256:" + "d" * 64,
                    "configurationEpoch": "3"}
        target = self.derive()["triggers"][0]["spec"]["target"]
        access, = deployment.runtime_access("dotnet", surface, [provider], target, "alice")
        self.assertEqual(access["hostBinding"]["providerBinding"], access["providerBinding"]["id"])
        self.assertEqual(access["providerBinding"]["document"]["configurationDigest"], provider["configurationDigest"])
        self.assertEqual(access["providerBinding"]["document"]["configurationEpoch"], 3)
        self.assertEqual(access["grant"]["operations"], ["now-nanos"])
        rules = access["policy"]["document"]["rules"]
        self.assertEqual([rule["principals"] for rule in rules],
                         [[{"kind": "user", "subject": subject}] for subject in ("alice", "ref-ssr-alice")])
        self.assertTrue(all(rule["publications"] == [self.published["publication"]] for rule in rules))
        for owners in ([], [provider, provider], [{**provider, "profile": "different"}]):
            with self.subTest(providers=owners), self.assertRaisesRegex(ValueError, "provider"):
                deployment.runtime_access("dotnet", surface, owners, target, "alice")
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            deployment.runtime_access("typescript", surface, [provider], target, "alice")

    def test_effect_pins_refuse_wrong_companion_or_implicit_dispatch_authority(self):
        assets, bindings = self.effect_source()
        for name in assets:
            with self.subTest(asset=name), self.assertRaisesRegex(ValueError, "selected companion"):
                document = json.loads(assets[name])
                document["namespace"] = "order-drafts-bob"
                self.derive(effect_bindings=bindings, effect_assets={**assets, name: json.dumps(document).encode()})
        for field in ("dispatchAuthority", "stagingPolicies"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "closed order-draft provider"):
                invalid = copy.deepcopy(bindings)
                del invalid["deferredEvent"][field]
                self.derive(effect_bindings=invalid, effect_assets=assets)
        with self.assertRaisesRegex(ValueError, "closed order-draft provider"):
            invalid = copy.deepcopy(bindings)
            invalid["deferredHttp"]["credential"] = "unexpected-inline-value"
            self.derive(effect_bindings=invalid, effect_assets=assets)
        with self.assertRaisesRegex(ValueError, "require captured assets"):
            self.derive(effect_bindings=bindings)

    def test_native_provider_inspection_distinguishes_event_configuration_and_idempotency(self):
        assets, bindings = self.effect_source()
        for family, key, asset, identity in (
            ("http", "deferredHttp", deployment.HTTP_REQUIREMENTS, "endpointIncarnation"),
            ("event", "deferredEvent", deployment.EVENT_REQUIREMENTS, "configurationDigest"),
        ):
            requirement = json.loads(assets[asset])
            selected = bindings[key]
            incarnation = selected["providerIncarnation"]
            profile = {"provider": selected["providerId"], "adapter": requirement["adapter"],
                       "payload_format": requirement["payloadFormat"], "intent_format": 1,
                       "idempotency_profile": requirement["idempotencyProfile"]}
            adapter = {identity: ("sha256:" if family == "event" else "") + incarnation, "profile": profile}
            report = {"schemaVersion": f"latent.configured-{family}-effect-inspection.v1", "adapters": [adapter]}
            deployment.verify_effect_inspection(family, json.dumps(report).encode(), selected, requirement)
            wrong_identity = dict(selected, providerIncarnation=requirement["idempotencyProfile"].split(":", 1)[1])
            with self.subTest(family=family), self.assertRaisesRegex(ValueError, "selected provider incarnation"):
                deployment.verify_effect_inspection(family, json.dumps(report).encode(), wrong_identity, requirement)
            report["adapters"].append(adapter)
            with self.subTest(family=family), self.assertRaisesRegex(ValueError, "match one"):
                deployment.verify_effect_inspection(family, json.dumps(report).encode(), selected, requirement)

    def effect_source(self):
        assets = {name: (self.project / name).read_bytes() for name in
                  (deployment.HTTP_REQUIREMENTS, deployment.EVENT_REQUIREMENTS)}
        bindings = {name: {"providerId": family, "providerIncarnation": letter * 64,
                           "credentialReference": f"{family}-reference", "stagingBinding": f"{family}-stage",
                           "dispatchBinding": f"{family}-dispatch", "stagingPolicies": [f"{family}-stage-policy"],
                           "dispatchPolicies": [f"{family}-dispatch-policy"],
                           "dispatchAuthority": {"formatVersion": 1, "mode": "signed-service-integration"}}
                    for name, family, letter in (("deferredHttp", "http", "c"), ("deferredEvent", "event", "d"))}
        return assets, bindings

    def test_identity_mismatch_and_non_u64_incarnation_refuse_before_emitting_constraints(self):
        for incarnation in ("0", "01", "+1", "-1", "18446744073709551616", "1\n", 1, True):
            with self.subTest(incarnation=incarnation), self.assertRaises(ValueError):
                self.derive(incarnation=incarnation)
        with self.assertRaisesRegex(ValueError, "another draft"):
            self.derive(entity="bob")
        with self.assertRaisesRegex(ValueError, "companion"):
            published = dict(self.published, companionDigest="sha256:" + "d" * 64)
            deployment.derive(self.companion, published, entity="alice", incarnation="1",
                              result_policy="alice-results", state_policies=["alice-state"])
        self.validator.validate(self.derive(incarnation="18446744073709551615")["triggers"][0])

    def test_renderer_documents_match_the_pinned_publication_and_have_exact_paths(self):
        selection = {key: self.published[key] for key in ("publication", "revision", "deploymentGeneration")}
        routes = [trigger for entity in deployment.ENTITIES
                  for trigger in deployment.renderer_triggers(selection, entity)]
        for trigger in routes:
            self.validator.validate(trigger)
            self.assertEqual(trigger["spec"]["target"]["publication"], selection["publication"])
            self.assertEqual(trigger["spec"]["target"]["contract"], "latent:web/application@0.1.0")
            self.assertEqual(trigger["spec"]["configuration"]["pathMatch"], "exact")
        self.assertEqual([(route["spec"]["configuration"]["path"], route["spec"]["configuration"]["method"])
                          for route in routes],
                         [(f"/drafts/{entity}", method) for entity in deployment.ENTITIES for method in ("GET", "HEAD")])
        with self.assertRaises(ValueError):
            deployment.renderer_triggers(dict(selection, deploymentGeneration=True), "alice")

    def test_renderer_access_keeps_read_origins_publication_and_provider_epoch_scoped(self):
        owner = {"id": "http", "tenant": "examples", "service": "runtime-host",
                 "capability": "latent:http/client@0.2.0", "profile": "bounded-http-v1",
                 "configurationDigest": "sha256:" + "a" * 64, "configurationEpoch": str(deployment.MAX_U64)}
        publication = self.published["publication"]
        access = deployment.renderer_access(owner, publication)
        binding = access["providerBinding"]["document"]
        self.assertEqual(binding["configurationDigest"], owner["configurationDigest"])
        self.assertEqual(binding["configurationEpoch"], deployment.MAX_U64)
        self.assertEqual(access["grant"]["policy"], access["policy"]["id"])
        rules = access["policy"]["document"]["rules"]
        self.assertEqual(len(rules), 2)
        for rule, entity in zip(rules, deployment.ENTITIES, strict=True):
            self.assertEqual(rule["principals"], [{"kind": "user", "subject": entity}])
            self.assertEqual(rule["publications"], [publication])
            self.assertEqual(rule["resources"], {"kind": "http", "methods": ["GET"], "pathPrefixes": [],
                "origins": [{"scheme": "http", "host": entity + "-read.test", "port": 19092}],
                "paths": [f"/drafts/{entity}/query"]})
        for wrong in (dict(owner, tenant="other"), dict(owner, profile="streaming-http-v1"),
                      dict(owner, configurationEpoch="0"), dict(owner, configurationEpoch=1),
                      dict(owner, configurationEpoch=str(deployment.MAX_U64 + 1)), dict(owner, extra=True)):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                deployment.renderer_access(wrong, publication)

    def test_inbox_source_uses_the_same_fixed_edit_target_and_rejects_an_override(self):
        source = {
            "id": "alice-order-input", "principalSubject": "alice-order-producer",
            "stream": "ORDER_INPUT", "consumer": "ORDER_NODE", "filterSubject": "drafts.alice.edit",
            "processingScope": "alice-edits", "duplicateWindowMillis": 30_000,
            "qualification": {
                "formatVersion": 1, "serverVersion": "2.14.6", "streamCreated": "2026-10-06T00:00:00Z",
                "maximumMessages": 1_000, "maximumBytes": 8_388_608, "maximumAgeMillis": 0,
                "maximumMessageBytes": 16_384,
            },
            "budget": {
                "cpuFuel": 1_000_000, "memoryBytes": 16_777_216, "wallTimeMillis": 500,
                "childCalls": 0, "outboundRequests": 0, "blobReadBytes": 0, "blobWriteBytes": 0, "logBytes": 512,
            },
        }
        self.assertNotIn("transactionalTrigger", self.derive())
        derived = self.derive(incarnation="8", inbox_source=source)
        inbox = derived["transactionalTrigger"]
        target = derived["triggers"][0]["spec"]["target"]
        for key in ("service", "contract", "function", "route"):
            self.assertEqual(inbox[key], target[key])
        self.assertEqual(inbox["tenant"], "examples")
        self.assertEqual(inbox["filterSubject"], "drafts.alice.edit")
        self.assertEqual(inbox["transaction"], {
            "namespace": "order-drafts-alice", "incarnation": 8, "entity": "alice",
            "processingScope": "alice-edits", "qualification": source["qualification"],
            "duplicateWindowMillis": 30_000, "stateReadBytes": 1024 * 1024, "stateWriteBytes": 64 * 1024, "effectCount": 2,
        })
        approved = {
            "streamSequence": str(deployment.MAX_U64), "attemptGeneration": "2",
            "commandId": "a" * 64, "transactionId": "b" * 64, "ownerFence": "c" * 64,
            "requestId": "operator-approved-attempt",
        }
        retry = self.derive(incarnation="8", inbox_source=dict(source, approvedRetry=approved))["transactionalTrigger"]
        self.assertEqual(retry, {**inbox, "transaction": {**inbox["transaction"], "approvedRetry": approved}})
        for proof in (None, {}, dict(approved, entity="bob"), dict(approved, streamSequence=1),
                      dict(approved, streamSequence=str(deployment.MAX_U64 + 1)),
                      dict(approved, attemptGeneration="02"), dict(approved, commandId="0" * 64),
                      dict(approved, ownerFence="C" * 64), dict(approved, requestId="a" * 257)):
            with self.subTest(proof=proof), self.assertRaisesRegex(ValueError, "approved inbox retry"):
                self.derive(inbox_source=dict(source, approvedRetry=proof))
        with self.assertRaisesRegex(ValueError, "closed"):
            self.derive(inbox_source=dict(source, entity="bob"))
        with self.assertRaisesRegex(ValueError, "filterSubject"):
            self.derive(inbox_source=dict(source, filterSubject="drafts.*.edit"))
        with self.assertRaisesRegex(ValueError, "activation budget"):
            self.derive(inbox_source=dict(source, budget=dict(source["budget"], outboundRequests=1)))

    def test_shared_profile_rejects_wrong_methods_profiles_links_and_extra_fields(self):
        originals = self.derive()["triggers"]
        for index, method in ((0, "GET"), (1, "POST"), (2, "HEAD")):
            value = copy.deepcopy(originals[index])
            value["spec"]["configuration"]["method"] = method
            self.assertTrue(list(self.validator.iter_errors(value)))
        for key, replacement in (("profile", "transaction-http-v2"), ("companionDigest", "sha256:short"),
                                 ("incarnation", "18446744073709551616"), ("futureAuthority", True)):
            value = copy.deepcopy(originals[0]); value["spec"]["configuration"][key] = replacement
            with self.subTest(field=key):
                self.assertTrue(list(self.validator.iter_errors(value)))
        value = copy.deepcopy(originals[0]); del value["spec"]["target"]["publication"]
        self.assertTrue(list(self.validator.iter_errors(value)))
        value = copy.deepcopy(originals[1]); value["spec"]["configuration"]["preconditionKey"] = "YQ=="
        self.assertTrue(list(self.validator.iter_errors(value)))

    def test_result_delegation_requires_both_subjects_and_the_exact_result_mode(self):
        command, query, result, _ = self.derive()["triggers"]
        for route in (command, query):
            route["spec"]["configuration"].update(resultOwner="alice", resultDelegate="bob")
            self.assertFalse(self.validator.is_valid(route))
        config = result["spec"]["configuration"]
        config["resultOwner"] = "alice"
        self.assertFalse(self.validator.is_valid(result))
        config["resultDelegate"] = "bob"
        self.validator.validate(result)
        del config["resultOwner"]
        self.assertFalse(self.validator.is_valid(result))

    def test_precondition_key_has_an_exact_1024_byte_boundary_and_canonical_bits(self):
        original = self.derive()["triggers"][0]
        for size in (1, 2, 3, 1022, 1023, 1024):
            value = copy.deepcopy(original)
            value["spec"]["configuration"]["preconditionKey"] = base64.b64encode(b"a" * size).decode()
            with self.subTest(size=size):
                self.validator.validate(value)
        for encoded in (base64.b64encode(b"a" * 1025).decode(), "YR==", "YWJ=", "", "YQ", "YQ==="):
            value = copy.deepcopy(original); value["spec"]["configuration"]["preconditionKey"] = encoded
            with self.subTest(encoded=encoded[:12]):
                self.assertTrue(list(self.validator.iter_errors(value)))


if __name__ == "__main__":
    unittest.main()
