"""Synthetic input/refusal tests; these are not node or compiler qualification."""
from __future__ import annotations

import json
import copy
from pathlib import Path
import tempfile
import unittest

from tools import stateful_reference_conductor as conductor
from tools.stateful_reference_project import create

PUBLICATION = "publication:sha256:" + "1" * 64


def write(path: Path, value):
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())


def fixture(root: Path):
    project = create(root / "project", "java", draft_id="alice")
    directory = root / "artifact"
    directory.mkdir()
    component = b"\0asm\x0d\0\x01\0synthetic-byte-identity-fixture"
    source = b'{"source-only-fixture":true}'
    model = json.loads((project / "capsule-project.json").read_bytes())
    manifest = {"metadata": {"name": model["service"], "tenant": "examples"},
                "component": {"digest": conductor.digest(component), "world": conductor.WORLD}}
    deployment = {"metadata": {"name": model["name"], "tenant": "examples"},
                  "spec": {"service": model["service"], "release": conductor.digest(component), "grants": [],
                           "resources": model["limits"]}}
    observation = {"formatVersion": 1, "buildType": conductor.BUILD_TYPES["java"],
                   "source": {"snapshotDigest": conductor.digest(source)},
                   "componentDigest": conductor.digest(component), "componentSize": len(component),
                   "materials": [{"name": "synthetic-source-unit-fixture", "digest": "sha256:" + "2" * 64, "size": 1}],
                   "parameters": {"sourceOnlyFixture": True}}
    write(directory / "build-observation.json", observation)
    complete = {"formatVersion": 1, "packageAssembled": True,
                "observationDigest": conductor.digest((directory / "build-observation.json").read_bytes()),
                "sourceDigest": conductor.digest(source), "componentDigest": conductor.digest(component)}
    for name, value in (("BUILD-COMPLETE.json", complete), ("source-inputs.json", source),
                        ("component.wasm", component), ("capsule.json", manifest), ("deployment.json", deployment),
                        ("transaction-binding.json", (project / "transaction-binding.json").read_bytes())):
        write(directory / name, value)
    return directory


class StatefulReferenceConductor(unittest.TestCase):
    def test_browser_matrix_requires_six_guest_languages_and_two_distinct_entity_plans(self):
        from tools.run_stateful_reference_browser import validate_inputs
        entity = {"directory": "/private/app", "publication": PUBLICATION, "resultPolicy": "draft-result",
                  "statePolicies": ["draft-state"], "grants": []}
        source = {"schemaVersion": "latent.stateful-reference.conductor-input.v1", "scope": "single-backend",
                  "cli": "/private/latent", "node": "/public/node", "operatorConfiguration": "/private/operator.json",
                  "aliceConfiguration": "/private/alice.json", "backends": [{"language": "java",
                      "entities": {name: dict(entity) for name in ("alice", "bob")}}],
                  "browser": {"origin": "http://stateful.localhost:19092", "toolchain": "/public/browser", "chrome": "/public/chrome",
                              "frontend": {}, "users": []}}
        self.assertEqual(validate_inputs(source)[0], "single-backend")
        matrix = copy.deepcopy(source)
        matrix["scope"] = "six-backend-matrix"
        matrix["backends"] = [{"language": language, "entities": copy.deepcopy(source["backends"][0]["entities"])}
                              for language in conductor.BUILD_TYPES]
        self.assertEqual(len(validate_inputs(matrix)[1]), 6)
        for count in range(2, 6):
            partial = dict(matrix, scope="partial-backend-matrix", backends=matrix["backends"][:count])
            self.assertEqual(len(validate_inputs(partial)[1]), count)
        changes = []
        missing = copy.deepcopy(matrix); missing["backends"].pop(); changes.append(missing)
        duplicate = copy.deepcopy(matrix); duplicate["backends"][1]["language"] = duplicate["backends"][0]["language"]; changes.append(duplicate)
        omitted = copy.deepcopy(source); del omitted["backends"][0]["entities"]["bob"]; changes.append(omitted)
        unexpected = dict(source, permissions="synthetic-not-a-grant"); changes.append(unexpected)
        escaped = dict(source, node="/public/node\x00other"); changes.append(escaped)
        changes.extend(dict(matrix, scope="partial-backend-matrix", backends=matrix["backends"][:count])
                       for count in (1, 6))
        changes.append(dict(duplicate, scope="partial-backend-matrix", backends=duplicate["backends"][:2]))
        for candidate in changes:
            with self.subTest(candidate=candidate["scope"]), self.assertRaises(RuntimeError):
                validate_inputs(candidate)

    def test_byte_identity_refuses_relabelled_compiler_component_and_unassembled_artifact(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = fixture(Path(temporary))
            selected = conductor.Backend.read("java", "alice", directory, PUBLICATION)
            self.assertEqual(selected.entity, "alice")
            self.assertEqual(selected.component_digest, conductor.digest((directory / "component.wasm").read_bytes()))
            with self.assertRaisesRegex(RuntimeError, "compiler-and-source"):
                conductor.Backend.read("rust", "alice", directory, PUBLICATION)
            with self.assertRaisesRegex(RuntimeError, "entity-namespace"):
                conductor.Backend.read("java", "bob", directory, PUBLICATION)
            original = (directory / "component.wasm").read_bytes()
            (directory / "component.wasm").write_bytes(original + b"changed")
            with self.assertRaisesRegex(RuntimeError, "component-identity"):
                conductor.Backend.read("java", "alice", directory, PUBLICATION)
            (directory / "component.wasm").write_bytes(original)
            complete = json.loads((directory / "BUILD-COMPLETE.json").read_bytes())
            complete["packageAssembled"] = False
            write(directory / "BUILD-COMPLETE.json", complete)
            with self.assertRaisesRegex(RuntimeError, "assembled-app-build"):
                conductor.Backend.read("java", "alice", directory, PUBLICATION)

    def test_closed_json_and_byte_bounds_refuse_before_any_operator_request(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'[]'):
            with self.subTest(raw=raw), self.assertRaises((RuntimeError, ValueError)):
                conductor.decode(raw)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write(root / "input", b"12345")
            with self.assertRaisesRegex(RuntimeError, "byte-limit"):
                conductor.regular(root, "input", 4)
            self.assertEqual(conductor.regular(root, "input", 5), b"12345")

    def test_browser_selection_keeps_the_installed_deployment_and_switches_only_triggers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            backend = conductor.Backend.read("java", "alice", fixture(root), PUBLICATION)
            grants = [{"capability": conductor.STATE_CAPABILITY, "policy": "draft-state",
                       "operations": ["acquire-query", "get-query", "query-info"]},
                      {"capability": conductor.INTENT_CAPABILITY, "policy": "draft-intent"}]
            manifest = copy.deepcopy(backend.deployment)
            manifest["spec"]["grants"] = list(reversed(copy.deepcopy(grants)))
            manifest["spec"]["grants"][1]["operations"].reverse()

            class Client:
                directory = root

                def __init__(self):
                    self.calls = 0
                    self.arguments = []

                def call(self, *arguments, **kwargs):
                    self.calls += 1
                    self.arguments.append(arguments)
                    if arguments[:2] == ("release", "get"):
                        return {"data": {"release": {"publication": {"id": PUBLICATION, "tenant": "examples"},
                            "digest": backend.component_digest, "world": conductor.WORLD,
                            "service": conductor.decode(backend.companion)["capsule"], "admitted": True,
                            "packageDigest": "sha256:" + "3" * 64}}}
                    if arguments[:2] == ("deployment", "get"):
                        return {"data": {"deployment": {"generation": "9", "manifest": manifest,
                                                        "publication": {"id": PUBLICATION}}}}
                    if arguments[:2] == ("route", "get"):
                        return {"data": {"snapshot": {"services": [{"routeId": backend.deployment["metadata"]["name"],
                            "revisions": [{"revisionId": "revision-v1:sha256:" + "7" * 64}]}]}}}
                    if arguments[:2] == ("release", "lifecycle"):
                        return {"outcomeKnown": True, "data": {"status": {
                            "eligibility": "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE", "record": {
                                "publication": {"id": PUBLICATION, "tenant": "examples"},
                                "componentDigest": backend.component_digest, "generation": "9",
                                "state": "RELEASE_LIFECYCLE_STATE_ADMITTED"}}}}
                    if arguments[2:4] == ("release", "prepare"):
                        return {"outcomeKnown": True, "data": {
                            "publication": {"id": PUBLICATION, "tenant": "examples"},
                            "lifecycleGeneration": "9", "componentDigest": backend.component_digest,
                            "prepared": True, "executionAuthorized": False}}
                    if arguments[:2] == ("trigger", "get"):
                        return {"data": {"stateVersion": "12", "trigger": None}}
                    if arguments[:2] == ("trigger", "apply"):
                        return {"outcomeKnown": False, "data": {}}
                    raise AssertionError(arguments)

            client = Client()
            selected = conductor.select(client, backend, result_policy="draft-result", state_policies=["draft-state"],
                                        grants=grants, install_triggers=False)
            self.assertEqual(selected["published"]["deploymentGeneration"], 9)
            self.assertEqual(selected["triggerReceipts"], [])
            self.assertEqual(client.calls, 3)
            self.assertFalse(any(args[2:4] == ("release", "prepare") for args in client.arguments))
            self.assertFalse(any("apply" in arguments for arguments in client.arguments))

            operation_ids = []
            for _ in range(2):
                client = Client()
                with self.assertRaisesRegex(RuntimeError, "mutation-uncertain"):
                    conductor.select(client, backend, result_policy="draft-result", state_policies=["draft-state"],
                                     grants=grants)
                self.assertEqual(client.calls, 7)
                self.assertLess(next(index for index, args in enumerate(client.arguments) if args[2:4] == ("release", "prepare")),
                                next(index for index, args in enumerate(client.arguments) if args[:2] == ("trigger", "apply")))
                [apply] = [args for args in client.arguments if args[:2] == ("trigger", "apply")]
                operation_ids.append(apply[apply.index("--operation-id") + 1])
            self.assertNotEqual(*operation_ids)

            manifest["spec"]["grants"][1].pop("operations")
            client = Client()
            with self.assertRaisesRegex(RuntimeError, "selected-app-deployment-identity"):
                conductor.select(client, backend, result_policy="draft-result", state_policies=["draft-state"],
                                 grants=grants)
            self.assertEqual(client.calls, 2)

    def test_browser_frontend_preparation_checks_exact_current_publication_and_component(self):
        identity = {"id": PUBLICATION, "tenant": "examples"}
        component = "sha256:" + "2" * 64

        class Client:
            def __init__(self):
                self.arguments = []
                self.component = component

            def call(self, *arguments, **kwargs):
                self.arguments.append(arguments)
                if arguments[:2] == ("web", "get"):
                    return {"outcomeKnown": True, "data": {"record": {"publication": identity, "generation": "7",
                        "state": "RELEASE_LIFECYCLE_STATE_ADMITTED"}, "eligibility": "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE",
                        "renderer": {"componentDigest": component, "profile": "WEB_RENDERER_PROFILE_ANGULAR_SSR_COMPONENT_V1"}}}
                return {"outcomeKnown": True, "data": {"publication": identity, "lifecycleGeneration": "7",
                    "componentDigest": self.component, "prepared": True, "executionAuthorized": False}}

        client = Client()
        frontend = {"publication": PUBLICATION}
        self.assertEqual(conductor.prepare_frontend(client, frontend)["componentDigest"], component)
        self.assertEqual(client.arguments[0], ("web", "get", "--publication", PUBLICATION))
        self.assertIn("--lifecycle-generation", client.arguments[1])
        self.assertEqual(client.arguments[1][client.arguments[1].index("--lifecycle-generation") + 1], "7")
        client.component = "sha256:" + "3" * 64
        with self.assertRaisesRegex(RuntimeError, "prepared-app-frontend-identity"):
            conductor.prepare_frontend(client, frontend)

    def test_original_attestation_refuses_cross_publication_and_requires_explicit_entity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            backend = conductor.Backend.read("java", "alice", fixture(root), PUBLICATION)
            class Client:
                arguments = []
                def call(self, *arguments, codes):
                    self.arguments.append(arguments)
                    return {"data": {"command": {"commandId": "command", "metadataDurable": True,
                        "outcome": "COMMAND_OUTCOME_COMMITTED", "applicationStateCommitted": True,
                        "source": {"publicationId": "publication:sha256:" + "4" * 64,
                                   "componentDigest": backend.component_digest}, "key": {"clientKey": "original"}}}}
            client = Client()
            with self.assertRaisesRegex(RuntimeError, "original-app-command"):
                conductor.attest_originals(client, backend, {"language": "java", "deliveredCommits": [{}, {}], "lostRejection": {}, "lostCommit": {
                    "clientKey": "original", "commandId": "command", "effectIds": [], "resultDigest": "sha256:" + "5" * 64}})
            self.assertEqual(len(client.arguments), 1)
            args = client.arguments[0]
            self.assertEqual(args[args.index("--entity") + 1], "alice")
            self.assertEqual(args[args.index("--client-key") + 1], "original")


    def test_original_attestation_accepts_the_declared_error_exit_for_rejection(self):
        import base64

        with tempfile.TemporaryDirectory() as temporary:
            backend = conductor.Backend.read("java", "alice", fixture(Path(temporary)), PUBLICATION)
            payloads = (b'[{"ok":{}}]', b'[{"err":"stale-edit"}]', b'[{"ok":1}]', b'[{"ok":2}]')
            outcomes = ["COMMAND_OUTCOME_COMMITTED" if i != 1 else "COMMAND_OUTCOME_REJECTED" for i in range(4)]
            commands = [{"clientKey": f"original-{i}", "commandId": f"command-{i}",
                         "effectIds": [f"{i * 2 + j:064x}" for j in (1, 2)] if i != 1 else [],
                         "resultDigest": conductor.digest(body)} for i, body in enumerate(payloads)]
            observed = {"language": "java", "lostCommit": commands[0], "lostRejection": commands[1],
                        "deliveredCommits": commands[2:]}

            class Client:
                def __init__(self):
                    self.lookup_codes = []

                def call(self, *args, codes=(0,)):
                    if args[1] == "effect":
                        original, = [c for c in commands if args[-1] in c["effectIds"]]
                        return {"data": {"effect": {"effectId": args[-1], "commandId": original["commandId"],
                                                    "commandAttemptId": "1"}}}
                    i = len(self.lookup_codes)
                    self.lookup_codes.append(codes)
                    body = base64.b64encode(payloads[i]).decode()
                    source = {"publicationId": backend.publication, "componentDigest": backend.component_digest,
                              "stateSchema": conductor.decode(backend.companion)["stateSchema"]}
                    result = {"kind": "success" if i != 1 else "business-rejection",
                              "value": {"payload": {"encoding": "base64", "data": body}}}
                    return {"data": {"command": {"metadataDurable": True, "applicationStateCommitted": i != 1,
                        "commandId": f"command-{i}", "attemptId": "1", "outcome": outcomes[i], "source": source,
                        "key": {"entity": "alice", "clientKey": f"original-{i}"}, "retainedResult": result,
                        "commit": {"effectIds": commands[i]["effectIds"]} if i != 1 else None}}}

            client = Client()
            attested = conductor.attest_originals(client, backend, observed)
            self.assertEqual(client.lookup_codes, [(0,), (3,), (0,), (0,)])
            self.assertEqual([len(c["effects"]) for c in attested], [2, 0, 2, 2])
            self.assertEqual(len(attested[0]["effects"]), 2)
            self.assertEqual(attested[1]["effects"], [])
