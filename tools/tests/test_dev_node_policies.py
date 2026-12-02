"""Recovery, configuration ownership and public policy association boundaries."""
from __future__ import annotations

import copy
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from tools.dev_workflow import common, effects, journal, node_cancellation, node_fixtures, node_test_profile, policy_operations, scenarios, state


class JournalRpcObservations(unittest.TestCase):
    def test_closed_rpc_failure_codes_preserve_uncertain_original_operation_without_replay(self):
        for code in ("cancelled", "unknown", "deadline-exceeded", "unimplemented", "internal",
                     "unavailable", "data-loss", "out-of-range", "resource-exhausted",
                     "invalid-argument", "not-found", "already-exists", "permission-denied",
                     "unauthenticated", "failed-precondition", "aborted"):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                controller = journal.Journal(root, "node", "tenant")
                response = {"category": "transport-failure", "outcomeKnown": False, "requestDispatched": True,
                    "error": {"code": "rpc-failed", "grpcCode": code, "message": "private-fixture-value"},
                    "data": {"secret": "private-fixture-value"}}
                execute = Mock(return_value=response)
                with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain"):
                    controller.execute("release", {"source": "source"}, execute)
                original = controller.read()["pending"]
                observed = state.load(root, "last-operation-observation.json")
                self.assertEqual(observed["grpcCode"], code)
                self.assertEqual((observed["id"], observed["kind"]), (original["id"], "release"))
                self.assertFalse(observed["outcomeKnown"])
                self.assertEqual(set(observed), {"id", "kind", "resultSha256", "outcomeKnown",
                    "requestDispatched", "category", "code", "grpcCode"})
                self.assertNotIn(b"private-fixture-value", (root / "last-operation-observation.json").read_bytes())
                with self.assertRaisesRegex(common.DevError, "recover-original-operation-before-new-mutation"):
                    controller.execute("release", {"source": "source"}, execute)
                execute.assert_called_once()
                self.assertEqual(controller.read()["pending"], original)

    def test_unknown_malformed_and_non_string_rpc_codes_are_not_retained_or_coerced(self):
        for code in (None, True, 3, {}, [], "ok", "UNAVAILABLE", "deadline_exceeded",
                     " unavailable", "unavailable\nprivate-fixture-value", "x" * 101):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                controller = journal.Journal(root, "node", "tenant")
                operation = controller.begin("release", {"source": "source"})
                response = {"category": "transport-failure", "outcomeKnown": False,
                    "error": {"code": "rpc-failed", "grpcCode": code}}
                with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain"):
                    controller.finish(operation, response)
                self.assertNotIn("grpcCode", state.load(root, "last-operation-observation.json"))
                self.assertEqual(controller.read()["pending"], operation)

    def test_rpc_token_requires_transport_failure_and_the_generic_rpc_public_code(self):
        for category, code in (("platform-failure", "rpc-failed"), ("not-found", "rpc-failed"),
                               ("success", "rpc-failed"), ("transport-failure", "rpc-timeout")):
            with self.subTest(category=category, code=code), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                controller = journal.Journal(root, "node", "tenant")
                operation = controller.begin("release", {"source": "source"})
                with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain"):
                    controller.finish(operation, {"category": category, "outcomeKnown": False,
                        "error": {"code": code, "grpcCode": "deadline-exceeded"}})
                self.assertNotIn("grpcCode", state.load(root, "last-operation-observation.json"))
                self.assertEqual(controller.read()["pending"], operation)


class RunningCancellation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "test-cancellation"
        self.root.mkdir(mode=0o700)
        self.cli = Mock()
        self.observer = node_cancellation.Cancellation(self.root, self.cli, "original", time.monotonic() + 60)

    def running(self, **changes):
        return {"category": "success", "outcomeKnown": True,
                "data": {"activationId": "original", "phase": "running", "terminalState": None, **changes}}

    def cancelled(self):
        return {"category": "platform-failure", "outcomeKnown": True, "error": {"code": "cancelled"},
                "data": {"activationId": "original", "terminalState": "cancelled"}}

    def test_cancel_requires_observed_running_and_terminal_original_result(self):
        def call(*arguments, **_options):
            if arguments[3] == "get":
                return self.running()
            prepared = state.load(self.root, "test-cancellation.json")
            self.assertEqual(prepared["disposition"], "prepared-original-cancel")
            self.assertEqual(prepared["activationId"], "original")
            return {"category": "success", "outcomeKnown": True,
                    "data": {"activationId": "original", "disposition": "accepted"}}
        self.cli.call.side_effect = call
        self.observer.check()
        for _ in range(4):
            self.observer.check()
        self.assertEqual(self.cli.call.call_count, 2)
        self.assertEqual(self.cli.call.call_args_list[1].args[2:5], ("activation", "cancel", "original"))
        self.assertFalse(self.observer.report["confirmed"])
        self.assertTrue(self.observer.finish(self.cancelled())["confirmed"])

    def test_lost_cancel_response_keeps_intent_and_never_dispatches_again(self):
        self.cli.call.side_effect = [self.running(), common.DevError("owned-process-command-deadline")]
        with self.assertRaises(common.DevError):
            self.observer.check()
        self.observer.check()
        report = self.observer.finish(self.cancelled())
        self.assertFalse(report["confirmed"])
        self.assertEqual(report["disposition"], "cancel-response-unavailable-no-replay")
        self.assertEqual(self.cli.call.call_count, 2)
        self.assertEqual(state.load(self.root, "test-cancellation.json"), report)

    def test_terminal_or_wrong_activation_is_never_cancelled(self):
        self.cli.call.return_value = self.running(terminalState="completed")
        self.observer.check()
        self.assertEqual(self.cli.call.call_count, 1)
        self.assertFalse(self.observer.finish(self.cancelled())["confirmed"])
        self.observer = node_cancellation.Cancellation(self.root, self.cli, "original", time.monotonic() + 60)
        self.cli.call.return_value = self.running(activationId="someone-else")
        with self.assertRaisesRegex(common.DevError, "status-unconfirmed"):
            self.observer.check()
        self.assertEqual(self.cli.call.call_count, 2)

    def test_unknown_status_allows_only_bounded_reads_of_original_identity(self):
        self.cli.call.return_value = {"category": "not-found", "outcomeKnown": False, "data": {}}
        with patch('tools.dev_workflow.node_cancellation.time.monotonic', return_value=1):
            self.observer.deadline = 10
            for _ in range(80):
                self.observer.next_read = 0
                self.observer.check()
        self.assertEqual(self.cli.call.call_count, 64)
        self.assertTrue(all(call.args[2:] == ("activation", "get", "original") for call in self.cli.call.call_args_list))
        self.assertEqual(self.observer.report["cancelCalls"], 0)
        self.assertFalse(self.observer.finish(self.cancelled())["confirmed"])

    def test_cancel_accepted_is_not_confirmation_of_terminal_cleanup(self):
        self.observer.report.update(runningObserved=True, cancelCalls=1, disposition="accepted")
        for mutation in (
            lambda result: result.update(outcomeKnown=False),
            lambda result: result["data"].update(activationId="different"),
            lambda result: result["data"].update(terminalState="deadline_exceeded"),
            lambda result: result.update(category="success"),
        ):
            result = self.cancelled()
            mutation(result)
            self.assertFalse(self.observer.finish(result)["confirmed"])

    def test_deadline_before_running_does_not_send_cancel(self):
        self.observer.deadline = 0
        self.observer.check()
        self.cli.call.assert_not_called()
        self.assertFalse(self.observer.finish(self.cancelled())["confirmed"])

    def test_shared_contract_requires_explicit_node_only_cancellation(self):
        case = {"id": "cancel", "service": "a/b", "contract": "a:b/c@1.0.0", "function": "spin",
                "input": "input.json", "mediaType": "application/json", "expect": {"category": "platform-failure"},
                "requires": ["running-cancellation"], "timeoutMillis": 5000, "required": True, "fixtures": [],
                "execution": {"grants": [], "cancelWhenRunning": True}}
        document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
        (self.root / "input.json").write_bytes(b"[]")
        _, unsupported = scenarios.prepare(document, self.root, "portable", [],
            supported=scenarios.PORTABLE, execution_controls=True)
        self.assertIn("running-cancellation", unsupported["cancel"]["missing"])
        adapter = Mock(return_value=self.cancelled())
        result = scenarios.run(document, self.root, "node", [], adapter, {},
                               supported={"running-cancellation"}, execution_controls=True)
        self.assertFalse(result["passed"], "matching cancelled result alone cannot prove the requested trigger")
        case["execution"]["cancelBeforeStart"] = True
        with self.assertRaisesRegex(common.DevError, "running-cancellation-required"):
            scenarios.validate(document, "node")


class PolicyRecovery(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "test-policies"
        self.root.mkdir(mode=0o700)
        self.controller = journal.Journal(self.root, "node", "examples",
            settle=lambda operation, result: effects.settle(self.root, operation, result))
        self.document = {"formatVersion": 1, "tenant": "examples", "rules": []}
        self.intent = {"policyId": "test-allow", "recordKind": "policy", "expectedGeneration": "0", "document": self.document}

    def response(self, operation):
        receipt = {"operationId": operation, "tenant": "examples", "id": "test-allow", "recordKind": "policy",
                   "generation": "2", "contentDigest": "sha256:" + "c" * 64, "revoked": False}
        return {"category": "success", "outcomeKnown": True,
            "data": {"receipt": receipt, "policy": {**receipt, "document": self.document}}}

    def test_lost_apply_looks_up_original_and_records_before_clearing_intent(self):
        calls = []
        def lost(operation):
            calls.append(operation)
            raise OSError("lost response")
        with self.assertRaises(OSError):
            self.controller.execute("policy", self.intent, lost)
        with self.assertRaisesRegex(common.DevError, "recover-original"):
            self.controller.execute("policy", self.intent, lost)
        response = self.response(calls[0])
        lookups = []
        def lookup(kind, operation):
            lookups.append((kind, operation))
            return response
        self.controller.recover(lookup)
        self.assertEqual(lookups, [("policy", calls[0])])
        self.assertEqual(len(calls), 1)
        self.assertIsNone(self.controller.read()["pending"])
        self.assertEqual(state.load(self.root, "test-policy-receipts.json")["policy:test-allow"], response["data"]["receipt"])
        self.assertFalse((self.root / "last-deployment.json").exists())

    def test_unknown_wrong_scope_and_changed_current_policy_retain_original(self):
        operation = self.controller.begin("policy", self.intent)
        unknown = {"category": "not-found", "outcomeKnown": False,
                   "data": {"operationId": operation["id"], "retained": False, "mutationOutcome": "unknown"}}
        with self.assertRaisesRegex(common.DevError, "unknown-or-expired"):
            self.controller.recover(lambda *_: unknown)
        for mutate in (
            lambda r: r["data"]["receipt"].update(tenant="other"),
            lambda r: r["data"]["receipt"].update(operationId="another-operation"),
            lambda r: r["data"]["receipt"].update(recordKind="provider-binding"),
            lambda r: r["data"]["policy"].update(generation="3"),
            lambda r: r["data"]["policy"].update(document={"rules": ["broader"]}),
            lambda r: r["data"]["receipt"].update(revoked=True),
        ):
            response = copy.deepcopy(self.response(operation["id"]))
            mutate(response)
            with self.assertRaises(common.DevError) as error:
                self.controller.recover(lambda *_: response)
            self.assertTrue(error.exception.uncertain)
            self.assertEqual(self.controller.read()["pending"], operation)

    def test_malformed_recovery_identity_and_noncanonical_generations_preserve_original_intent(self):
        self.document["rules"] = [{"requireAudit": True}]
        operation = self.controller.begin("policy", self.intent)
        before = (self.root / "operations.json").read_bytes()
        for field in ("revoked", "document-bool", "document-number", "unicode", "leading-zero", "overflow"):
            response = copy.deepcopy(self.response(operation["id"]))
            policy, receipt = response["data"]["policy"], response["data"]["receipt"]
            if field == "revoked": policy[field] = 0
            elif field == "document-bool": policy["document"]["rules"][0]["requireAudit"] = 1
            elif field == "document-number": policy["document"]["formatVersion"] = 1.0
            else:
                receipt["generation"] = policy["generation"] = {
                    "unicode": "\u0662", "leading-zero": "02", "overflow": str(2**64)}[field]
            with self.assertRaises(common.DevError) as caught:
                self.controller.recover(lambda *_: response)
            self.assertTrue(caught.exception.uncertain)
            self.assertEqual((self.root / "operations.json").read_bytes(), before)
            self.assertEqual(self.controller.read()["pending"], operation)
            self.assertFalse((self.root / "test-policy-receipts.json").exists())
        self.controller.recover(lambda *_: self.response(operation["id"]))
        self.assertIsNone(self.controller.read()["pending"])

    def test_idempotent_policy_read_requires_exact_retained_stamp_and_document_types(self):
        self.document["rules"] = [{"requireAudit": True}]
        response = self.response("original")
        original = copy.deepcopy(response["data"]["receipt"])
        for field in ("revoked", "document-bool", "document-number", "missing-both-stamps", "numeric-both-stamps"):
            receipt = copy.deepcopy(original)
            policy = copy.deepcopy(response["data"]["policy"])
            if field == "revoked": policy[field] = 0
            elif field == "document-bool": policy["document"]["rules"][0]["requireAudit"] = 1
            elif field == "document-number": policy["document"]["formatVersion"] = 1.0
            elif field == "missing-both-stamps":
                del receipt["revoked"];del policy["revoked"]
            else: receipt["revoked"] = policy["revoked"] = 0
            state.atomic(self.root, "test-policy-receipts.json", {"policy:test-allow": receipt})
            before = {p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}
            client = Mock()
            client.call.return_value = {**response, "data": {"policy": policy}}
            with self.subTest(field=field), self.assertRaisesRegex(common.DevError, "test-policy-changed-no-overwrite"):
                policy_operations.apply(self.root, client, self.controller, "test-allow", "policy", self.document)
            self.assertEqual(client.call.call_count, 1)
            self.assertEqual(client.call.call_args.args, ("policy", "--kind", "policy", "get", "--id", "test-allow"))
            self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}, before)
        state.atomic(self.root, "test-policy-receipts.json", {"policy:test-allow": original})
        client.call.return_value = response
        self.assertEqual(policy_operations.apply(self.root, client, self.controller,
                         "test-allow", "policy", self.document), "test-allow")
        self.assertIsNone(self.controller.read()["pending"])

    def test_existing_unowned_or_changed_policy_is_never_applied(self):
        client = Mock()
        client.call.return_value = self.response("unowned")
        with self.assertRaisesRegex(common.DevError, "not-owned-no-overwrite"):
            policy_operations.apply(self.root, client, self.controller, "test-allow", "policy", self.document)
        self.assertEqual(client.call.call_count, 1)
        self.assertIsNone(self.controller.read()["pending"])

    def test_new_test_grant_sends_the_journaled_bytes_even_if_review_file_changes(self):
        for kind in ("policy", "provider-binding"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary) / "test-intent"
                root.mkdir(mode=0o700)
                controller = journal.Journal(root, "node", "examples",
                    settle=lambda operation, result: policy_operations.settle(root, operation, result))
                document = {"formatVersion": 1, "tenant": "examples", "selected": kind}
                expected = common.encode(document)
                replacement = {"formatVersion": 1, "tenant": "examples", "selected": "replacement"}
                applied = []

                def call(*arguments, **options):
                    if "get" in arguments:
                        return {"category": "not-found", "outcomeKnown": True, "data": {}}
                    pending = controller.read()["pending"]
                    self.assertEqual(common.encode(pending["intent"]["document"]), expected)
                    state.atomic(root, "selected-test-policy.json", replacement)
                    document["selected"] = "caller-mutated"
                    path = arguments[arguments.index("--file") + 1]
                    payload = options["stdin"] if path == "-" else Path(path).read_bytes()
                    applied.append(payload)
                    receipt = {"operationId": pending["id"], "tenant": "examples", "id": "test-allow",
                        "recordKind": kind, "generation": "1", "contentDigest": "sha256:" + "c" * 64,
                        "revoked": False}
                    return {"category": "success", "outcomeKnown": True,
                        "data": {"receipt": receipt, "policy": {**receipt, "document": common.decode(payload)}}}

                client = Mock()
                client.call.side_effect = call
                failure = None
                try:
                    policy_operations.apply(root, client, controller, "test-allow", kind, document)
                except common.DevError as error:
                    failure = error
                self.assertEqual(applied, [expected])
                self.assertIsNone(failure)
                self.assertIsNone(controller.read()["pending"])
                self.assertEqual(client.call.call_count, 2)

    def test_lookup_queries_current_document_only_after_retained_operation(self):
        client = Mock()
        response = self.response("operation")
        client.call.side_effect = [{**response, "data": {"receipt": response["data"]["receipt"]}},
                                  {**response, "data": {"policy": response["data"]["policy"]}}]
        self.assertEqual(policy_operations.lookup(client, "operation"), response)
        self.assertEqual(client.call.call_args_list[0].args, ("policy", "operation", "--operation-id", "operation"))
        self.assertEqual(client.call.call_args_list[1].args, ("policy", "--kind", "policy", "get", "--id", "test-allow"))


@unittest.skipUnless(os.name == "posix", "the installed node helper runs on Linux")
class NodeDeploymentInput(unittest.TestCase):
    def test_selected_deployment_replacement_cannot_change_the_sent_intent(self):
        from tools.dev_workflow import build, build_artifacts, build_cache, helper

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-deployment"
            source = root / "source"
            config = root / "runtime/config"
            for directory in (root, source, root / "runtime", config):
                directory.mkdir(mode=0o700)
            descriptor = {"tenant": "examples", "language": "go", "artifacts": {"deployment": "deployment.json"}}
            receipt = {"packager": "packager", "package": {"packageDigest": "package"},
                "artifacts": {"component": "component", "capsule": "capsule", "contracts": "contracts"},
                "attempt": "attempt", "buildKey": "build"}
            state.atomic(root, "project.json", {"descriptor": descriptor, "snapshot": "source"})
            state.atomic(root, "test-profile.json", {})
            state.atomic(config, "node.json", {"supplyChain": {"mode": "trusted-local"}})
            state.atomic(source, "deployment.json", {"metadata": {"name": "sample"}, "spec": {}})
            publication_input = common.digest(common.encode({"mode": "trusted-local", "package": "package",
                **receipt["artifacts"]}))
            state.atomic(root, "last-publication.json", {"publicationInput": publication_input, "publication": "published"})
            grants = [{"capability": "clock", "policy": "selected"}]
            expected = common.encode({"metadata": {"name": "sample"}, "spec": {
                "publication": "published", "grants": copy.deepcopy(grants)}})
            applied, intents = [], []
            controller = journal.Journal(root, "node", "examples", settle=lambda *_:
                state.atomic(root, "last-deployment.json", {"deployment": "sample", "generation": "1"}))

            class Client:
                binary = root / "bin/latent"
                def call(self, *arguments, **_options):
                    return {"outcomeKnown": True, "category": "not-found",
                            "data": {"deployment": None, "stateVersion": "0"}}
                def control(self, _language, *arguments, **options):
                    intents.append(controller.read()["pending"]["intent"])
                    replacement = {"metadata": {"name": "sample"}, "spec": {
                        "publication": "published", "grants": [{"capability": "other", "policy": "other"}]}}
                    state.atomic(root, "selected-deployment.json", replacement)
                    grants[0]["policy"] = "caller-mutated"
                    selected = arguments[arguments.index("apply") + 1]
                    applied.append(options["stdin"] if selected == "-" else Path(selected).read_bytes())
                    return {"outcomeKnown": True, "category": "success", "data": {}}

            with patch.object(build, "accepted", return_value=(source, receipt)), \
                    patch.object(helper, "client", return_value=(Client(), controller)), \
                    patch.object(helper.paths, "digest_file", return_value=("packager", 1)), \
                    patch.object(build_artifacts, "package", return_value=receipt["package"]), \
                    patch.object(build_cache, "monitor", return_value=None):
                result = helper.deploy(root, test_grants=grants)
            self.assertEqual(result["deployment"], "sample")
            self.assertEqual(applied, [expected])
            self.assertEqual(intents[0]["deploymentInput"], common.digest(expected))
            self.assertIsNone(controller.read()["pending"])


class TestProfile(unittest.TestCase):
    def setUp(self):
        signer = patch('tools.dev_workflow.node_test_signing.prepare', return_value={"trust": "isolated-short-lived-demo-only"})
        self.signer = signer.start()
        self.addCleanup(signer.stop)

    def prepare(self, root, descriptor, *, consent, fixtures=None):
        return node_test_profile.prepare(root, descriptor, consent=consent, admission="signed-fixture",
                                         tool_root=Path("/tools"), fixtures=fixtures)

    def fixture(self, root):
        for directory in (root, root / "runtime", root / "runtime/config"):
            directory.mkdir(mode=0o700)
        original = {"securityProfile": "local-experimental-v1", "dataDirectory": str(root / "runtime/data"),
                    "audit": {"mode": "durable"}, "credentials": [{"token": "private-test-canary"}]}
        state.atomic(root / "runtime/config", "node.json", original)
        descriptor = {"language": "go", "tenant": "examples", "service": "examples/my-greeting"}
        return original, descriptor

    def test_profile_requires_explicit_test_scope_and_preserves_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-owned"
            original, descriptor = self.fixture(root)
            with self.assertRaisesRegex(common.DevError, "consent"):
                self.prepare(root, descriptor, consent=False)
            selected = self.prepare(root, descriptor, consent=True)
            configured = state.load(root / "runtime/config", "node.json")
            self.assertEqual(configured["credentials"], original["credentials"])
            self.assertEqual(configured["execution"]["maximumCpuFuel"], 10000000000)
            self.assertFalse(selected["capabilitiesGranted"])
            self.assertNotIn(b"private-test-canary", common.encode(selected))
            self.assertEqual(len(configured["providers"]["bindings"]), 3)
            self.assertEqual(self.prepare(root, descriptor, consent=True), selected)
            configured["execution"] = {"maximumWallTimeMillis": 999}
            state.atomic(root / "runtime/config", "node.json", configured)
            with self.assertRaisesRegex(common.DevError, "configuration-changed"):
                self.prepare(root, descriptor, consent=True)

    def test_running_owner_and_existing_provider_configuration_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-owned"
            original, descriptor = self.fixture(root)
            with state.lock(root / "runtime", "run.lock"):
                with self.assertRaises((OSError, common.DevError)):
                    self.prepare(root, descriptor, consent=True)
            self.assertEqual(state.load(root / "runtime/config", "node.json"), original)
            original["providers"] = {"existing": True}
            state.atomic(root / "runtime/config", "node.json", original)
            with self.assertRaisesRegex(common.DevError, "existing-providers"):
                self.prepare(root, descriptor, consent=True)
            self.assertEqual(state.load(root / "runtime/config", "node.json"), original)

    def test_interrupted_configuration_resumes_only_exact_before_or_after_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-owned"
            _original, descriptor = self.fixture(root)
            atomic = state.atomic
            def interrupt(directory, name, value):
                if name == "node.json":
                    raise OSError("interrupted local configuration write")
                atomic(directory, name, value)
            with patch.object(state, "atomic", interrupt), self.assertRaises(OSError):
                self.prepare(root, descriptor, consent=True)
            result = self.prepare(root, descriptor, consent=True)
            self.assertEqual(result["configurationSha256"], common.digest((root / "runtime/config/node.json").read_bytes()))

    def test_selected_fixture_requires_binary_confirmation_before_replacing_configuration(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-clock"
            original, descriptor = self.fixture(root)
            selected = {"clock": {"monotonicNanos": "0", "wallUnixMillis": "18446744073709551615"}}
            before = (root / "runtime/config/node.json").read_bytes()
            with patch("tools.native_runtime.checks.current", return_value=root / "runtime/release"), \
                    patch.object(node_fixtures.process, "run", return_value=SimpleNamespace(returncode=2, stdout=b"")):
                with self.assertRaisesRegex(common.DevError, "does-not-support"):
                    self.prepare(root, descriptor, consent=True, fixtures=selected)
            self.assertEqual((root / "runtime/config/node.json").read_bytes(), before)
            self.assertFalse((root / "test-profile-plan.json").exists())

            def confirm(argv, cwd, **kwargs):
                proposed = common.decode(Path(argv[-1]).read_bytes())
                self.assertEqual((root / "runtime/config/node.json").read_bytes(), before)
                self.assertEqual(proposed["credentials"], original["credentials"])
                return SimpleNamespace(returncode=0, stdout=common.encode({
                    "schemaVersion": "latent.standalone.config-check.v1", "profile": "local-experimental-v1",
                    "protectedCredentialFile": True, "developmentGuestClock": selected["clock"]}))
            with patch("tools.native_runtime.checks.current", return_value=root / "runtime/release"), \
                    patch.object(node_fixtures.process, "run", side_effect=confirm) as check:
                receipt = self.prepare(root, descriptor, consent=True, fixtures=selected)
                self.assertEqual(self.prepare(root, descriptor, consent=True, fixtures=selected), receipt)
                check.assert_called_once()
            self.assertEqual(receipt["fixtures"], selected)
            self.assertEqual(receipt["fixtureCheck"]["configurationSha256"], receipt["configurationSha256"])
            self.assertFalse(list(root.glob(".fixture-check-*")))
            self.assertNotIn(b"private-test-canary", common.encode(receipt))
            with self.assertRaisesRegex(common.DevError, "fixture-selection-changed"):
                self.prepare(root, descriptor, consent=True)
            self.assertEqual(state.load(root / "runtime/config", "node.json")["developmentTest"]["guestClock"], selected["clock"])

    def test_invalid_or_unsigned_fixture_selection_starts_no_signer_and_keeps_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-clock"
            _original, descriptor = self.fixture(root)
            before = (root / "runtime/config/node.json").read_bytes()
            for reading in (0, None, True, "", "01", "-1", "1.0", "18446744073709551616"):
                with self.subTest(reading=reading), self.assertRaises(common.DevError):
                    self.prepare(root, descriptor, consent=True,
                                 fixtures={"clock": {"monotonicNanos": "0", "wallUnixMillis": reading}})
            with self.assertRaisesRegex(common.DevError, "signed-test-admission"):
                node_test_profile.prepare(root, {**descriptor, "language": "rust"}, consent=True,
                    fixtures={"clock": {"monotonicNanos": "0", "wallUnixMillis": "1"}})
            self.signer.assert_not_called()
            self.assertEqual((root / "runtime/config/node.json").read_bytes(), before)

    def test_only_matching_initialized_fixture_bytes_can_satisfy_scenarios(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            selected = {"clock": {"monotonicNanos": "0", "wallUnixMillis": "18446744073709551615"}}
            raw = common.encode(selected)
            (root / "clock.json").write_bytes(raw)
            fixture = {"id": "clock", "kind": "test-adapter", "configuration": "clock.json",
                       "identity": common.digest(raw)}
            cases = [{"fixtures": [fixture]}]
            self.assertEqual(node_fixtures.initialized(root, cases, selected), {"clock"})
            self.assertEqual(node_fixtures.initialized(root, cases, None), set())
            changed = copy.deepcopy(selected)
            changed["clock"]["wallUnixMillis"] = "1"
            self.assertEqual(node_fixtures.initialized(root, cases, changed), set())
            (root / "clock.json").write_bytes(common.encode(changed))
            with self.assertRaisesRegex(common.DevError, "fixture-identity"):
                node_fixtures.initialized(root, cases, selected)
            unknown = common.encode({"futureAdapter": {}})
            (root / "clock.json").write_bytes(unknown)
            fixture["identity"] = common.digest(unknown)
            self.assertEqual(node_fixtures.initialized(root, cases, selected), set())


class ScenarioTargets(unittest.TestCase):
    def test_preflight_freezes_the_input_and_expected_bytes_used_for_assertions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "input.json").write_bytes(b"[]")
            (root / "expected.json").write_bytes(b"[]")
            case = {"id": "selected", "service": "examples/test", "contract": "examples:test/api@1.0.0",
                "function": "run", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success", "payload": "expected.json"}, "requires": [],
                "timeoutMillis": 1000, "required": True, "fixtures": []}
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
            prepared, unsupported = scenarios.prepare(document, root, "portable", [], supported=set())
            (root / "input.json").write_bytes(b"changed source")
            (root / "expected.json").write_bytes(b"changed assertion")
            def invoke(_case, raw):
                self.assertEqual(raw, b"[]")
                return {"category": "success", "outcomeKnown": True, "data": {"payload": {
                    "encoding": "base64", "data": "W10=", "byteLength": "2", "mediaType": case["mediaType"]}}}
            result = scenarios.run_prepared(prepared, unsupported, "portable", invoke, {})
            self.assertTrue(result["passed"])
            self.assertEqual(result["results"][0]["inputSha256"], common.digest(b"[]"))

    def test_required_unsupported_case_prevents_all_invocation_and_optional_is_separate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "input.json").write_bytes(b"[]")
            case = {"id": "supported", "service": "examples/test", "contract": "examples:test/api@1.0.0",
                "function": "run", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success"}, "requires": [], "timeoutMillis": 1000, "required": True, "fixtures": []}
            unsupported = {**case, "id": "unsupported", "requires": ["restart"]}
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case, unsupported]}
            adapter = Mock(return_value={"category": "success", "outcomeKnown": True, "data": {}})
            result = scenarios.run(document, root, "portable", [], adapter, {}, supported=set())
            adapter.assert_not_called()
            self.assertEqual([row["status"] for row in result["results"]], ["not-run", "unsupported"])
            self.assertFalse(result["passed"])
            unsupported["required"] = False
            result = scenarios.run(document, root, "portable", [], adapter, {}, supported=set())
            adapter.assert_called_once()
            self.assertTrue(result["passed"])

    def test_unknown_or_failed_adapter_stops_subsequent_calls_and_redacts_exception(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "input.json").write_bytes(b"[]")
            case = {"id": "first", "service": "examples/test", "contract": "examples:test/api@1.0.0",
                "function": "run", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success"}, "requires": [], "timeoutMillis": 1000, "required": True, "fixtures": []}
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case, {**case, "id": "later"}]}
            for adapter in (Mock(side_effect=OSError("private-fixture-credential")),
                            Mock(return_value={"category": "transport-failure", "outcomeKnown": False, "data": {}})):
                result = scenarios.run(document, root, "node", [], adapter, {}, supported=set())
                adapter.assert_called_once()
                self.assertFalse(result["passed"])
                self.assertEqual([row["status"] for row in result["results"]], ["failed", "not-run"])
                self.assertNotIn(b"private-fixture-credential", common.encode(result))

    def test_cold_node_allowance_is_explicit_and_does_not_change_portable_deadline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "input.json").write_bytes(b"[]")
            case = {"id": "cold", "service": "examples/test", "contract": "examples:test/api@1.0.0",
                "function": "run", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success"}, "requires": [], "timeoutMillis": 5000,
                "nodeTimeoutMillis": 120000, "required": True, "fixtures": []}
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
            for environment, expected in (("node", 120000), ("portable", 5000)):
                def invoke(current, _raw):
                    self.assertEqual(current["timeoutMillis"], expected)
                    return {"category": "success", "outcomeKnown": True, "data": {}}
                result = scenarios.run(document, root, environment, [], invoke, {}, supported=set())
                self.assertTrue(result["passed"])
                self.assertEqual(result["results"][0]["timeoutMillis"], expected)
            case["nodeTimeoutMillis"] = 120001
            with self.assertRaises(common.DevError):
                scenarios.validate(document, "node")

    def test_each_policy_switch_requires_the_current_invocation_revision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "input.json").write_bytes(b"[]")
            original = {"publicationId": "publication", "releaseDigest": "sha256:" + "a" * 64,
                        "revisionId": "revision", "routeGeneration": "1"}
            selected = dict(original)
            case = {"id": "allowed", "service": "examples/test", "contract": "examples:test/api@1.0.0",
                "function": "run", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success"}, "requires": [], "timeoutMillis": 1000,
                "required": True, "fixtures": [], "execution": {"grants": []}}
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case, {**case, "id": "changed"}]}
            def invoke(current, _raw):
                if current["id"] == "changed":
                    selected["routeGeneration"] = "2"
                # A delayed response from the previous deployment must fail.
                return {"category": "success", "outcomeKnown": True, "data": {"resolvedRevision": original}}
            result = scenarios.run(document, root, "node", [], invoke, {}, supported=set(),
                                   execution_controls=lambda current: not current["execution"]["grants"],
                                   expected_revision=lambda: selected)
            self.assertEqual([row["status"] for row in result["results"]], ["passed", "failed"])
            self.assertFalse(result["passed"])
            self.assertFalse(result["results"][1]["targetMatches"])

    def test_elapsed_run_deadline_prevents_another_operator_process(self):
        from tools.dev_workflow.client import Client
        selected = Client(Path("operator"), Path("private-config"), Path("workspace"), deadline=1)
        with patch("tools.dev_workflow.client.time.monotonic", return_value=2), \
                patch("tools.dev_workflow.client.process.run") as execute:
            with self.assertRaisesRegex(common.DevError, "node-test-run-deadline"):
                selected.call("policy", "apply")
            execute.assert_not_called()

    def test_control_wait_uses_language_allowance_and_original_deadline_without_retry(self):
        from types import SimpleNamespace
        from tools.dev_workflow.client import Client
        response = {"schemaVersion": "latent.cli.result.v1", "category": "transport-failure",
                    "outcomeKnown": False, "data": {}, "error": {"code": "rpc-timeout"}}
        completed = SimpleNamespace(returncode=5, stdout=common.encode(response))
        for language, deadline, expected_rpc, expected_process in (
            ("typescript", 400, "125000", 130), ("typescript", 112, "11000", 12),
            ("rust", 400, "5000", 30),
        ):
            with self.subTest(language=language, deadline=deadline):
                selected = Client(Path("operator"), Path("private-config"), Path("workspace"), deadline=deadline)
                with patch("tools.dev_workflow.client.time.monotonic", return_value=100), \
                        patch("tools.dev_workflow.client.process.run", return_value=completed) as execute:
                    self.assertEqual(selected.control(language, "release", "publish-package"), response)
                    execute.assert_called_once()
                    argv = execute.call_args.args[0]
                    self.assertEqual(argv[argv.index("--rpc-timeout-ms") + 1], expected_rpc)
                    self.assertEqual(execute.call_args.kwargs["timeout"], expected_process)

    def test_unknown_control_observation_preserves_identity_and_excludes_response_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            controller = journal.Journal(root, "node", "tenant")
            operation = controller.begin("release", {"source": "source"})
            response = {"category": "transport-failure", "outcomeKnown": False, "requestDispatched": True,
                        "data": {"token": "private-fixture-value"},
                        "error": {"code": "rpc-timeout", "message": "private-fixture-value"}}
            with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain"):
                controller.finish(operation, response)
            observation = state.load(root, "last-operation-observation.json")
            self.assertEqual(controller.read()["pending"], operation)
            self.assertEqual((observation["id"], observation["code"]), (operation["id"], "rpc-timeout"))
            self.assertNotIn(b"private-fixture-value", (root / "last-operation-observation.json").read_bytes())

    def test_readiness_uses_requested_time_after_repeated_fast_connection_refusals(self):
        from contextlib import nullcontext
        from itertools import count
        from types import SimpleNamespace
        from tools.native_runtime import checks
        counter = count()
        result = {"schemaVersion": "latent.cli.result.v1", "category": "success", "data": {"inventory": {
            "node": {"id": "test-node", "attributes": {"lsf.security.profile": "local-experimental-v1"}},
            "health": {"ready": True}, "pressure": {"loadAvailable": True}}}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            layout = SimpleNamespace(cache=root, data=root)
            with patch.object(checks, "service_identity"), patch.object(checks, "load", return_value={
                    "nodeId": "test-node", "securityProfile": "local-experimental-v1"}), \
                    patch.object(checks, "validate_layout"), patch.object(checks, "current", return_value=root), \
                    patch.object(checks, "client_document", return_value={}), \
                    patch.object(checks.os, "geteuid", return_value=23001, create=True), \
                    patch.object(checks.files, "directory", return_value=nullcontext()), \
                    patch.object(checks.files, "create"), \
                    patch.object(checks.time, "monotonic", side_effect=lambda: next(counter) / 4), \
                    patch.object(checks.time, "sleep"), \
                    patch.object(checks, "execute", side_effect=[(4, b"")] * 11 + [(0, common.encode(result))]) as execute:
                self.assertTrue(checks.readiness(layout, timeout=20)["authenticated"])
                self.assertEqual(execute.call_count, 12)


class ControllerProvenance(unittest.TestCase):
    def test_actual_packaging_extends_unsigned_observation_and_preserves_compiler_bytes(self):
        from tools.dev_workflow import build_provenance
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "output"
            output.mkdir(mode=0o700)
            (output / "component.wasm").write_bytes(b"component")
            cli = root / "operator"
            cli.write_bytes(b"packager")
            descriptor = {"build": {"adapter": {}, "outputRoot": "output"}, "artifacts": {"component": "output/component.wasm"}}
            component, packager = common.digest(b"component"), common.digest(b"packager")
            observation = {"componentDigest": component, "componentSize": 9, "materials": [], "startedAt": 10, "finishedAt": 11}
            raw = common.encode(observation)
            (output / "build-observation.json").write_bytes(raw)
            marker = {"formatVersion": 1, "observationDigest": common.digest(raw), "componentDigest": component, "packageAssembled": False}
            (output / "BUILD-COMPLETE.json").write_bytes(common.encode(marker))
            package = {"componentDigest": component, "packageDigest": "sha256:" + "a" * 64}
            with patch("tools.dev_workflow.build_provenance.time.time", return_value=12):
                build_provenance.complete(root, descriptor, cli, packager, package)
            self.assertEqual((output / "compiler-build-observation.json").read_bytes(), raw)
            joined = common.decode((output / "build-observation.json").read_bytes())
            self.assertEqual(joined["materials"], [{"name": "packager", "digest": packager, "size": 8}])
            self.assertEqual(joined["finishedAt"], 12)
            self.assertEqual(state.load(output, "controller-packaging.json")["authority"], "observed-local-build")
            with self.assertRaisesRegex(common.DevError, "compiler-observation"):
                build_provenance.complete(root, descriptor, cli, packager, package)


class NodePortableComparison(unittest.TestCase):
    def reports(self):
        component = "sha256:" + "a" * 64
        artifacts = {key: component for key in ("component", "capsule", "contracts")}
        revision = {"publicationId": "publication", "releaseDigest": component, "routeGeneration": "1"}
        row = {"id": "greeting", "status": "passed", "required": True, "outcomeKnown": True,
            "category": "success", "inputSha256": component, "payloadSha256": component,
            "platformCode": None, "fixtures": [], "targetMatches": True}
        node = {"schemaVersion": "latent.dev.test-report.v1", "environment": "node", "passed": True,
            "selection": ["greeting"], "results": [{**row, "resolvedRevision": {**revision, "revisionId": "revision"}}],
            "cleanup": "invocation-results-received-node-retained", "pendingOperation": None,
            "identity": {"hostAbi": common.HOST_ABI, "os": "linux", "profile": "local-experimental-v1",
                "admission": "enforced", "artifacts": artifacts, "expectedRevision": revision,
                "runtime": {"engine": {"wasmtimeVersion": "48.0.10"}},
                "package": {"componentDigest": component}, "deployment": {"componentDigest": component}}}
        portable = {**node, "environment": "portable", "results": [{**row, "resolvedRevision": None}],
            "cleanup": "owned-native-host-reaped", "excludedChecks": sorted(scenarios.NODE_ONLY),
            "identity": {"hostAbi": common.HOST_ABI, "productionNode": False, "artifacts": dict(artifacts),
                "runtime": {"execution": "actual-component-production-wasmtime", "runs": [{
                    "schemaVersion": "latent.dev.portable-result.v1", "environment": "portable",
                    "productionNode": False, "os": "windows", "architecture": "x86_64", "component": component,
                    "wasmtime": "48.0.10"}]}}}
        return node, portable

    def test_exact_values_match_with_explicit_node_only_exclusions(self):
        from tools.compare_dev_node_portable import compare
        result = compare(*self.reports())
        self.assertTrue(result["passed"])
        self.assertFalse(result["qualificationComplete"])
        self.assertIn("deployment", result["portableExcludedChecks"])

    def test_only_declared_reviewed_resource_code_differences_can_compare(self):
        from tools.compare_dev_node_portable import compare
        for code in ("fuel-exhausted", "memory-exhausted"):
            node, portable = self.reports()
            mapping = {"node": "resource-exhausted", "portable": code}
            node["results"][0].update(category="platform-failure", platformCode="resource-exhausted", platformCodes=mapping)
            portable["results"][0].update(category="platform-failure", platformCode=code, platformCodes=dict(mapping))
            self.assertEqual(compare(node, portable)["results"][0]["platformCodes"], mapping)
            portable["results"][0]["platformCode"] = "guest-trap"
            with self.assertRaisesRegex(common.DevError, "code-difference-not-reviewed"):
                compare(node, portable)
            node["results"][0]["platformCodes"]["portable"] = "guest-trap"
            portable["results"][0]["platformCodes"]["portable"] = "guest-trap"
            with self.assertRaisesRegex(common.DevError, "code-difference-not-reviewed"):
                compare(node, portable)

    def test_clock_comparison_requires_actual_matching_fixture_and_explicit_native_host(self):
        from tools.compare_dev_node_portable import compare
        node, portable = self.reports()
        reading = {"monotonicNanos": "0", "wallUnixMillis": "18446744073709551615"}
        node["identity"]["fixtureConfiguration"] = {"clock": reading}
        node["identity"]["fixtureCheck"] = {"guestClock": reading, "ordinaryNodeClock": "unchanged"}
        run = portable["identity"]["runtime"]["runs"][0]
        run.update(fixtures={"clock": reading}, clock="fixed-guest-readings-fixture",
                   controlClock="system-clock-nondeterministic")
        self.assertTrue(compare(node, portable)["guestClockCompared"])
        run["os"] = "linux"
        with self.assertRaisesRegex(common.DevError, "native-platform"):
            compare(node, portable)
        self.assertEqual(compare(node, portable, native_os="linux")["nativeOs"], "linux")
        run["fixtures"] = {"clock": {**reading, "wallUnixMillis": "0"}}
        with self.assertRaisesRegex(common.DevError, "fixture-selection"):
            compare(node, portable, native_os="linux")

    def test_native_report_cannot_replace_node_or_change_component_outcome_or_cleanup(self):
        from tools.compare_dev_node_portable import compare
        for mutation in (lambda n, p: n.update(environment="portable"),
                         lambda n, p: p["identity"]["artifacts"].update(component="sha256:" + "b" * 64),
                         lambda n, p: p["results"][0].update(category="declared-error"),
                         lambda n, p: n.update(cleanup="client-cleanup-unconfirmed-node-retained"),
                         lambda n, p: p["results"][0].update(status="unsupported")):
            node, portable = self.reports()
            mutation(node, portable)
            with self.assertRaises(common.DevError):
                compare(node, portable)

    def test_policy_changes_keep_the_expected_revision_for_each_case(self):
        from tools.compare_dev_node_portable import compare
        node, portable = self.reports()
        original = dict(node["identity"]["expectedRevision"])
        node["results"][0]["expectedRevision"] = original
        node["identity"]["expectedRevision"] = {**original, "routeGeneration": "2"}
        self.assertTrue(compare(node, portable)["passed"])
        node["results"][0]["expectedRevision"] = {**original, "routeGeneration": "2"}
        with self.assertRaisesRegex(common.DevError, "selected-revision"):
            compare(node, portable)

    def test_different_denial_policies_cannot_count_as_the_same_scenario(self):
        from tools.compare_dev_node_portable import compare
        node, portable = self.reports()
        node["results"][0]["execution"] = {"grants": ["latent:clock/wall@0.1.0"],
            "deniedCapabilities": ["latent:clock/wall@0.1.0"]}
        portable["results"][0]["execution"] = {"grants": ["latent:clock/wall@0.1.0"]}
        with self.assertRaisesRegex(common.DevError, "typed-result-mismatch"):
            compare(node, portable)


@unittest.skipUnless(os.name == "posix", "Actual node probe uses Linux ownership")
class SourceNodeProbe(unittest.TestCase):
    def test_workspace_expiry_stimulus_waits_for_both_overlap_scenarios_and_changes_only_a(self):
        from tools import dev_workspace_isolation_probe as probe
        from tools.dev_workflow import paths
        from tools.tests.test_dev_contracts import descriptor

        # Exercise the real probe's control flow and private configuration
        # writes, with only compiler/node RPC boundaries modeled. Actual node
        # qualification remains the separate unmodified 900-second CI probe.
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            owner = parent / 'owners'; owner.mkdir(mode=0o700)
            supplied = parent / 'runtime'; supplied.mkdir()
            payload = parent / 'payload'; payload.mkdir()
            configuration_roots, prepared, tested = {}, {}, []

            class ExpiryBoundary(Exception):
                pass

            def author(_payload, destination, side):
                destination.mkdir(mode=0o700)
                (destination / 'app').mkdir()
                (destination / 'app/lib.rs').write_bytes(('// selected ' + side).encode())
                selected = descriptor()
                selected.update(inputRoots=['app', 'tests'], exclude=['.env'], scenarios=['tests/scenarios.json'])
                (destination / 'tests').mkdir(mode=0o700)
                (destination / 'tests/input.json').write_bytes(b'[]')
                state.atomic(destination / 'tests', 'scenarios.json', {'scenarios': [{
                    'service': selected['service'], 'contract': 'examples:greeting/api@1.0.0',
                    'function': 'greet', 'mediaType': 'application/vnd.latent.wit-values.v1+json',
                    'input': 'tests/input.json', 'expect': {'category': 'success'},
                    'fixtures': [], 'execution': {'grants': []}}]})
                return selected, {'secrets': {'references': []}}

            def stage(root, _supplied):
                configuration = root / 'runtime/config'
                (root / 'runtime').mkdir(mode=0o700)
                configuration.mkdir(mode=0o700)
                (configuration / 'client').mkdir(mode=0o700)
                state.atomic(configuration, 'node.json', {'retention': {'maximumTerminalReceipts': 64}})
                state.atomic(configuration / 'client', 'client.json', {'profiles': [{'token': 'private-token-' + root.name}]})
                side = root.name.split('-')[1]
                configuration_roots[side] = root
                return {'helperSha256': 'sha256:' + 'a' * 64}

            def build(root, *_arguments, **_options):
                return {'artifacts': {'component': common.digest(root.name.encode())}}

            class Backend:
                def __init__(self, _configuration, _name, root):
                    self.root = root

                def call(self, operation, _arguments, **_options):
                    if operation == 'prepare-test':
                        if self.root.name.split('-')[1] == 'expiry':
                            self_test.assertNotIn('fixtures', _arguments)
                        else:
                            configuration = state.load(self.root / 'runtime/config', 'node.json')
                            configuration['providers'] = {'secrets': {'fixture': True}}
                            state.atomic(self.root / 'runtime/config', 'node.json', configuration)
                        raw = paths.read(self.root / 'runtime/config', 'node.json')
                        prepared[self.root.name] = common.digest(raw)
                        state.atomic(self.root, 'test-profile.json', {'configurationSha256': prepared[self.root.name]})
                        return {}
                    if operation == 'up':
                        self_test.assertEqual(common.digest(paths.read(self.root / 'runtime/config', 'node.json')),
                                              prepared[self.root.name], 'prepared fixture configuration changed')
                        state.atomic(self.root, 'lifecycle.json', {'state': 'ready'})
                        return {'state': 'ready'}
                    if operation == 'status': return {'state': 'ready'}
                    if operation == 'deploy':
                        state.atomic(self.root, 'last-deployment.json', {'deployment': 'selected',
                            'publication': 'publication-' + self.root.name})
                        return {}
                    if operation == 'test':
                        for selected_root in configuration_roots.values():
                            node = state.load(selected_root / 'runtime/config', 'node.json')
                            self_test.assertNotEqual(node['retention'].get('terminalTtlMillis'), probe.TTL_MILLIS)
                        tested.append((self.root.name.split('-')[1], _arguments['selection']))
                        return {'passed': True, 'identity': {'node': self.root.name},
                                'results': [{'activationId': self.root.name + '-activation-' + str(index)}
                                            for index in range(9 if not _arguments['selection'] else 1)]}
                    if operation == 'down':
                        state.atomic(self.root, 'lifecycle.json', {'state': 'stopped'})
                        if self.root.name.split('-')[1] == 'expiry':
                            return {'reaped': True, 'cleanShutdown': True, 'providers': []}
                        return {'reaped': True, 'cleanShutdown': True, 'providers': [{'id': 'secrets'}],
                            'providerShutdown': {'clean': True,
                            **{name: 0 for name in (*probe.PROVIDER_COUNTERS, 'secretGenerations', 'secretReferences')}}}
                    raise AssertionError('unexpected probe RPC boundary ' + operation)

            class OwnClient:
                binary = Path('controlled-client-boundary')

                def __init__(self, root): self.root = root

                def lookup(self, _kind, activation):
                    if activation.startswith(self.root.name + '-'):
                        return {'category': 'success', 'outcomeKnown': True, 'data': {'activationId': activation}}
                    return {'category': 'not-found', 'outcomeKnown': True, 'data': {}}

            class ForeignClient:
                def __init__(self, *_arguments, **_options): pass

                def call(self, *_arguments):
                    return {'category': 'platform-failure', 'outcomeKnown': True, 'error': {'code': 'unauthenticated'}}

            def expiry_boundary(*_arguments, **options):
                self.assertIn(('a', []), tested)
                self.assertIn(('b', []), tested)
                self.assertIn(('a', ['cold-read']), tested)
                self.assertIn(('b', ['cold-read']), tested)
                self.assertEqual(state.load(configuration_roots['a'] / 'runtime/config', 'node.json')['retention'],
                                 {'maximumTerminalReceipts': 64})
                self.assertEqual(state.load(configuration_roots['b'] / 'runtime/config', 'node.json')['retention'],
                                 {'maximumTerminalReceipts': 64})
                self.assertEqual(state.load(configuration_roots['expiry'] / 'runtime/config', 'node.json')['retention'],
                                 {'maximumTerminalReceipts': 64, 'terminalTtlMillis': 3000})
                self.assertEqual(state.load(configuration_roots['a'], 'lifecycle.json')['state'], 'stopped')
                for selected_root in configuration_roots.values():
                    self.assertEqual(common.digest(paths.read(selected_root / 'runtime/config', 'node.json')),
                                     prepared[selected_root.name])
                self.assertEqual((options['timeout'], options['maximum']), (60, 262144))
                self.assertEqual(common.decode(options['stdin'])['input'], 'W10=')
                self.assertEqual(common.decode(options['stdin'])['function'], 'greet')
                raise ExpiryBoundary()

            self_test = self
            host = Mock()
            host.geteuid.return_value = os.geteuid() or 23001
            with patch.object(probe, 'os', host), patch.object(probe.helper, 'root_directory', return_value=owner), \
                    patch.object(probe, 'author', side_effect=author), patch.object(probe, 'stage_runtime', side_effect=stage), \
                    patch.object(probe, 'author_expiry', side_effect=lambda payload, destination: author(payload, destination, 'expiry')[0]), \
                    patch.object(probe.build, 'execute', side_effect=build), patch.object(probe.backend, 'Backend', Backend), \
                    patch.object(probe.secret_fixture, 'values', return_value=[]), \
                    patch.object(probe.helper, 'client', side_effect=lambda root, **_options: (OwnClient(root), None)), \
                    patch.object(probe.client, 'Client', ForeignClient), patch.object(probe.process, 'run', side_effect=expiry_boundary), \
                    self.assertRaises(ExpiryBoundary):
                probe.run(payload, supplied, parent / 'output')
            self.assertEqual(tested[:2], [('a', []), ('b', [])])
            self.assertEqual(state.load(parent / 'output', 'observation.json')['maximumSeconds'], 900)
            observation = state.load(parent / 'output', 'observation.json')
            self.assertEqual(set(observation['shutdown']), {'a', 'b', 'expiry'})
            self.assertNotIn('cleanupFailure', observation)
            self.assertEqual(observation['shutdown']['expiry']['providers'], [])
            self.assertNotIn('providerShutdown', observation['shutdown']['expiry'])
            # Configured provider ownership still requires every actual counter;
            # an absent report never stands in for eighteen zero values.
            configured = configuration_roots['b']
            pure = configuration_roots['expiry']
            base = {'reaped': True, 'cleanShutdown': True, 'providers': []}
            stopped = Mock()
            for response in ({**base, 'reaped': False}, {**base, 'cleanShutdown': False},
                             {**base, 'providers': [{'id': 'secrets'}]},
                             {**base, 'providerShutdown': {'clean': True}}):
                stopped.call.return_value = response
                with self.assertRaisesRegex(common.DevError, 'overlapping-workspace-cleanup-unconfirmed'):
                    probe.clean_stop(stopped, pure)
            stopped.call.return_value = base
            with self.assertRaisesRegex(common.DevError, 'overlapping-workspace-cleanup-unconfirmed'):
                probe.clean_stop(stopped, configured)
            complete = {'clean': True, **dict.fromkeys((*probe.PROVIDER_COUNTERS,
                'secretGenerations', 'secretReferences'), 0)}
            for name in complete:
                for failure in ('missing', 'nonzero', 'bool'):
                    counters = dict(complete)
                    if failure == 'missing':
                        del counters[name]
                    elif name == 'clean':
                        counters[name] = False if failure == 'nonzero' else 1
                    else:
                        counters[name] = 1 if failure == 'nonzero' else False
                    stopped.call.return_value = {**base, 'providerShutdown': counters}
                    with self.assertRaisesRegex(common.DevError, 'overlapping-workspace-cleanup-unconfirmed'):
                        probe.clean_stop(stopped, configured)
            stopped.call.return_value = base
            self.assertEqual(probe.clean_stop(stopped, pure), base)
            state.atomic(pure, 'lifecycle.json', {'state': 'ready'})
            with self.assertRaisesRegex(common.DevError, 'stopped-workspace-not-durable'):
                probe.clean_stop(stopped, pure)

    def test_uncertain_staging_keeps_an_explicit_private_cleanup_record(self):
        from tools import dev_node_application_probe as probe
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = parent / "test-owned"
            root.mkdir(mode=0o700)
            other = parent / "another-node"
            other.write_bytes(b"retain")
            host = Mock()
            host.name = "posix"
            host.geteuid.return_value = os.geteuid() or 23001
            with patch.object(probe, "os", host), \
                    patch.object(probe, "stage_runtime", side_effect=common.DevError("owned-process-cleanup-unconfirmed", uncertain=True)), \
                    patch.object(probe.service, "request") as stop, self.assertRaises(common.DevError):
                probe.run(root, parent / "runtime", parent / "tools", {"language": "rust"}, parent / "output")
            stop.assert_not_called()
            report = state.load(root, "source-node-probe.json")
            self.assertFalse(report["passed"])
            self.assertEqual(report["cleanup"], "unconfirmed-private-workspace-retained")
            self.assertEqual(other.read_bytes(), b"retain")


@unittest.skipUnless(os.name == "posix", "Actual source probe imports Linux ownership helpers")
class SourceNodeDiagnostics(unittest.TestCase):
    def test_only_failed_original_activation_is_observed_without_invocation_retry(self):
        from tools import dev_node_application_probe as probe
        activation = "dev-" + "a" * 32
        tree = {"schemaVersion": 1, "historyAvailable": True, "nodes": [{"activationId": activation,
            "diagnostic": {"stage": 5, "reason": 11}, "consumption": {"cpuFuel": "1000"}}]}
        client = Mock()
        client.call.return_value = {"category": "success", "outcomeKnown": True, "data": tree}
        scenarios = {"results": [{"status": "passed", "activationId": "dev-" + "b" * 32},
            {"status": "failed", "activationId": activation}, {"status": "failed", "activationId": activation}]}
        with patch.object(probe.helper, "client", return_value=(client, Mock())):
            actual = probe.failed_diagnostics(Path("test-owned"), scenarios, time.monotonic() + 30)
        self.assertEqual(actual, [{"activationId": activation, "state": "observed", "tree": tree}])
        client.call.assert_called_once_with("--rpc-timeout-ms", "1500", "activation", "tree", activation,
            "--page-size", "16", timeout=2)
        self.assertEqual(scenarios["results"][1]["status"], "failed")

    def test_unavailable_history_preserves_failure_without_raw_exception_or_retry(self):
        from tools import dev_node_application_probe as probe
        activation = "dev-" + "a" * 32
        client = Mock()
        client.call.side_effect = OSError("raw confidential producer message")
        with patch.object(probe.helper, "client", return_value=(client, Mock())):
            actual = probe.failed_diagnostics(Path("test-owned"), {"results": [
                {"status": "failed", "activationId": activation}]}, time.monotonic() + 30)
        self.assertEqual(actual, [{"activationId": activation, "state": "unavailable", "reason": "history-unavailable"}])
        client.call.assert_called_once()
        self.assertNotIn("confidential", str(actual))

    def test_observation_deadline_bound_and_invalid_id_start_no_operator_command(self):
        from tools import dev_node_application_probe as probe
        rows = [{"status": "failed", "activationId": "dev-" + format(index, "032x")} for index in range(10)]
        rows.insert(0, {"status": "failed", "activationId": "arbitrary external identity"})
        client = Mock()
        with patch.object(probe.helper, "client", return_value=(client, Mock())):
            actual = probe.failed_diagnostics(Path("test-owned"), {"results": rows}, time.monotonic() - 1)
        self.assertEqual(len(actual), 8)
        self.assertTrue(all(row["reason"] == "observation-deadline" for row in actual))
        client.call.assert_not_called()
        with patch.object(probe.helper, "client") as initialize:
            self.assertEqual(probe.failed_diagnostics(Path("test-owned"), {"results": [
                {"status": "passed", "activationId": rows[1]["activationId"]}]}, time.monotonic() + 30), [])
        initialize.assert_not_called()


class InvocationRecovery(unittest.TestCase):
    def test_fault_probe_selects_signed_control_calls_without_matching_argument_data(self):
        from tools.dev_node_fault_probe import mutation
        for prefix in ((), ("--rpc-timeout-ms", "5000")):
            for command in (("release", "publish"), ("release", "publish-package"), ("deployment", "apply"), ("invoke",)):
                self.assertEqual(mutation(prefix + command + ("arbitrary-path",)), command)
        for command in (("release", "operation", "invoke"), ("deployment", "get", "apply"),
                        ("--config", "release", "publish-package"), ("package", "check", "invoke")):
            self.assertEqual(mutation(command), ())

    def test_unconfirmed_client_cleanup_retains_intent_and_starts_no_other_process(self):
        from tools.dev_workflow import node_invocation
        with tempfile.TemporaryDirectory() as temporary:
            controller = journal.Journal(Path(temporary), "node", "examples")
            client = Mock()
            invoke = Mock(side_effect=common.DevError("owned-process-cleanup-unconfirmed", uncertain=True))
            result = node_invocation.execute(client, controller, {}, invoke, time.monotonic() + 5)
            invoke.assert_called_once()
            client.call.assert_not_called()
            self.assertEqual(result["data"]["recovery"]["clientCleanup"], "unconfirmed")
            self.assertEqual(result["data"]["activationId"], controller.read()["pending"]["id"])

    def test_lost_result_recovers_original_terminal_without_claiming_typed_output(self):
        from tools.dev_workflow import node_invocation
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            controller = journal.Journal(root, "node", "examples")
            calls = []
            def lost(identity):
                calls.append(identity)
                raise OSError("response lost after execution")
            def lookup(*arguments, **kwargs):
                self.assertEqual(arguments[-3:], ("activation", "get", calls[0]))
                return {"category": "success", "outcomeKnown": True, "data": {
                    "activationId": calls[0], "phase": "running", "terminalState": "guest_trap", "terminalAtUnixMillis": "1234",
                    "terminalOutcome": {"kind": "platform-failure"}, "finalConsumption": {"cpuFuel": "1"}}}
            client = Mock()
            client.call.side_effect = lookup
            result = node_invocation.execute(client, controller, {}, lost, time.monotonic() + 5)
            self.assertEqual(len(calls), 1)
            client.call.assert_called_once()
            self.assertFalse(result["outcomeKnown"])
            self.assertEqual(result["data"]["recovery"]["disposition"], "terminal-receipt-confirmed")
            self.assertEqual(result["data"]["recovery"]["outcome"], "platform-failure")
            self.assertIsNone(controller.read()["pending"])
            self.assertEqual(controller.read()["history"][-1]["category"], "platform-failure")

    def test_lifecycle_phase_alone_and_partial_or_contradictory_terminals_cannot_settle(self):
        with tempfile.TemporaryDirectory() as temporary:
            controller = journal.Journal(Path(temporary), "node", "examples")
            pending = controller.begin("invoke", {})
            valid = {"category": "success", "outcomeKnown": True, "data": {
                "activationId": pending["id"], "phase": "running", "terminalState": "completed",
                "terminalOutcome": {"kind": "success"}, "finalConsumption": {"cpuFuel": "1"},
                "terminalAtUnixMillis": "1234"}}
            for change in ({"terminalState": None}, {"phase": "terminal"}, {"phase": "future"},
                           {"terminalAtUnixMillis": None}, {"terminalAtUnixMillis": "18446744073709551616"},
                           {"finalConsumption": None}, {"terminalOutcome": None},
                           {"terminalOutcome": {"kind": "platform-failure"}}, {"terminalState": "cancelled"}):
                value = copy.deepcopy(valid)
                value["data"].update(change)
                with self.assertRaises(common.DevError) as caught:
                    controller.recover(lambda *_: value)
                self.assertTrue(caught.exception.uncertain)
                self.assertEqual(controller.read()["pending"], pending)
            self.assertEqual(controller.recover(lambda *_: valid)["category"], "success")
            self.assertIsNone(controller.read()["pending"])

    def test_unknown_receipt_retains_original_and_forbids_new_invocation(self):
        from tools.dev_workflow import node_invocation
        with tempfile.TemporaryDirectory() as temporary:
            controller = journal.Journal(Path(temporary), "node", "examples")
            client = Mock()
            client.call.return_value = {"category": "not-found", "outcomeKnown": True, "data": {}}
            invoke = Mock(return_value={"category": "transport-failure", "outcomeKnown": False, "data": {}})
            result = node_invocation.execute(client, controller, {}, invoke, time.monotonic() + 5)
            invoke.assert_called_once()
            client.call.assert_called_once()
            original = controller.read()["pending"]
            self.assertEqual(result["data"]["activationId"], original["id"])
            with self.assertRaisesRegex(common.DevError, "recover-original"):
                node_invocation.execute(client, controller, {}, invoke, time.monotonic() + 5)
            invoke.assert_called_once()
            self.assertEqual(controller.read()["pending"], original)

    @unittest.skipUnless(os.name == "posix", "Linux control socket")
    def test_socket_backlog_retries_only_connect_before_sending_one_command(self):
        import struct
        from tools.dev_workflow import service
        with tempfile.TemporaryDirectory() as temporary:
            connection = Mock()
            connection.connect.side_effect = [BlockingIOError(), None]
            connection.getsockopt.return_value = struct.pack("3i", 1, os.geteuid(), os.getegid())
            connection.recv.side_effect = [common.encode({"state": "ready"}), b""]
            manager = Mock()
            manager.__enter__ = Mock(return_value=connection)
            manager.__exit__ = Mock(return_value=False)
            with patch.object(service.socket, "socket", return_value=manager):
                result = service.request(Path(temporary), "status", timeout=1)
            self.assertEqual(result["state"], "ready")
            self.assertEqual(connection.connect.call_count, 2)
            connection.sendall.assert_called_once_with(common.encode({"operation": "status"}))

    @unittest.skipUnless(os.name == "posix", "Linux runtime ownership")
    def test_enforced_restart_requires_confirmed_cleanup_and_observes_clock_lease(self):
        from tools.dev_workflow import service
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "runtime").mkdir(mode=0o700)
            config = {"supplyChain": {"mode": "enforced"}}
            for disposition in ({"state": "starting"}, {"state": "stopped", "reaped": False}):
                state.atomic(root, "lifecycle.json", disposition)
                with patch.object(service.time, "sleep") as sleep, self.assertRaisesRegex(
                        common.DevError, "confirm-stopped-owner"):
                    service.wait_for_restart_lease(root, config)
                sleep.assert_not_called()
            state.atomic(root, "lifecycle.json", {"state": "stopped", "reaped": True})
            original = (root / "lifecycle.json").read_bytes()
            clock = [10.0]
            def wait(seconds):
                clock[0] += seconds
            with patch.object(service.time, "monotonic", side_effect=lambda: clock[0]), \
                    patch.object(service.time, "sleep", side_effect=wait):
                service.wait_for_restart_lease(root, config)
            self.assertGreaterEqual(clock[0], 15)
            self.assertEqual((root / "lifecycle.json").read_bytes(), original)


class ScenarioCurrentnessObservations(unittest.TestCase):
    @staticmethod
    def result(details, *, category="platform-failure"):
        return {"category": category, "outcomeKnown": True,
                "error": {"code": "unavailable", "details": details, "message": "private-remote-message"},
                "data": {"activationId": "original-operation"}}

    @staticmethod
    def report(result):
        case = {"id": "retained", "service": "examples", "contract": "examples:caller/service@1.0.0",
                "function": "greet", "mediaType": "application/json", "timeoutMillis": 1000,
                "required": True, "fixtures": [], "expect": {"category": "success"}}
        adapter = Mock(return_value=result)
        report = scenarios.run_prepared([(case, b"[]", None)], {}, "node", adapter, {})
        adapter.assert_called_once()
        return report

    def test_failed_scenario_retains_each_closed_reason_without_replaying_or_passing(self):
        for reason in sorted(scenarios.ADMISSION_CURRENTNESS_REASONS):
            with self.subTest(reason=reason):
                report = self.report(self.result([{"kind": "admission.currentness",
                    "fields": {"reason": reason, "credential": "private-fixture-secret"},
                    "message": "private-provider-body"}]))
                self.assertFalse(report["passed"])
                observed = report["results"][0]
                self.assertEqual(observed["status"], "failed")
                self.assertEqual(observed["category"], "platform-failure")
                self.assertEqual(observed["platformCode"], "unavailable")
                self.assertTrue(observed["outcomeKnown"])
                self.assertEqual(observed["activationId"], "original-operation")
                self.assertEqual(observed["timeoutMillis"], 1000)
                self.assertEqual(observed["admissionReason"], reason)
                self.assertNotIn("private-", common.encode(report).decode())

    def test_unknown_private_and_non_string_reasons_never_enter_reports(self):
        class Private:
            def __str__(self):
                raise AssertionError("remote object must not be coerced")
        for reason in ("private-" + "x" * 65536, "unknown", None, 1, True, ["admission-authority-busy"],
                       {"reason": "admission-authority-busy"}, Private()):
            with self.subTest(kind=type(reason).__name__):
                report = self.report(self.result([{"kind": "admission.currentness", "fields": {"reason": reason}}]))
                self.assertNotIn("admissionReason", report["results"][0])
                self.assertNotIn("private-", common.encode(report).decode())

    def test_wrong_categories_kinds_and_shapes_do_not_add_currentness_diagnostics(self):
        valid = {"kind": "admission.currentness", "fields": {"reason": "admission-authority-busy"}}
        for category in ("success", "declared-error", "transport-failure"):
            self.assertNotIn("admissionReason", self.report(self.result([valid], category=category))["results"][0])
        for details in (None, {}, "private-remote-message", [None, 1, "private-body"],
                        [{"kind": "private-kind", "fields": valid["fields"]}],
                        [{"kind": "admission.currentness", "fields": "private-fields"}]):
            self.assertNotIn("admissionReason", self.report(self.result(details))["results"][0])

    def test_examined_detail_count_is_bounded(self):
        valid = {"kind": "admission.currentness", "fields": {"reason": "admission-authority-busy"}}
        unknown = {"kind": "private-kind", "fields": {"reason": "private-body"}}
        beyond = self.report(self.result([unknown] * 16 + [valid]))
        self.assertNotIn("admissionReason", beyond["results"][0])
        last = self.report(self.result([unknown] * 15 + [valid]))
        self.assertEqual(last["results"][0]["admissionReason"], "admission-authority-busy")

    def test_conflicting_public_reasons_are_not_reported_as_one_cause(self):
        details = [{"kind": "admission.currentness", "fields": {"reason": reason}}
                   for reason in ("admission-authority-busy", "admission-owner-retired")]
        self.assertNotIn("admissionReason", self.report(self.result(details))["results"][0])
        repeated = self.report(self.result([details[0], details[0]]))
        self.assertEqual(repeated["results"][0]["admissionReason"], "admission-authority-busy")

    def test_diagnostic_vocabulary_matches_authoritative_closed_public_reasons(self):
        import re
        source = (Path(__file__).resolve().parents[2] / "crates/latent-core/src/error.rs").read_text()
        declaration = source.split("pub const ADMISSION_CURRENTNESS_REASONS: &[&str] = &[", 1)[1].split("];", 1)[0]
        self.assertEqual(scenarios.ADMISSION_CURRENTNESS_REASONS, set(re.findall(r'"([a-z-]+)"', declaration)))


@unittest.skipUnless(os.name == "posix", "the installed node helper runs on Linux")
class InvocationInputOwnership(unittest.TestCase):
    def test_original_invocation_bytes_and_target_survive_review_file_replacement(self):
        import base64
        from tools.dev_workflow import helper

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = b"original\x00\xff-input"
            arguments = {"service": "service-a", "contract": "a:b/c@1.0.0", "function": "run",
                         "mediaType": "application/octet-stream", "input": base64.b64encode(raw).decode("ascii")}
            request = {"operation": "invoke", "workspace": "owned", "arguments": arguments}
            controller = journal.Journal(root, "node", "examples")
            original_begin = controller.begin
            sent = []

            def replace_after_journal(kind, intent):
                operation = original_begin(kind, intent)
                (root / "invoke-input.json").write_bytes(b"replacement")
                arguments.update(service="service-b", contract="x:y/z@1.0.0", function="other",
                                 mediaType="text/plain")
                return operation

            def call(*args, **kwargs):
                selected = args[args.index("--input") + 1]
                payload = kwargs.get("stdin") if selected == "-" else Path(selected).read_bytes()
                sent.append((args, payload))
                return {"category": "transport-failure", "outcomeKnown": False,
                        "requestDispatched": True, "error": {"code": "rpc-failed", "grpcCode": "unavailable"}}

            with patch.object(helper, "root_directory", return_value=root), \
                    patch.object(state, "workspace", return_value=root), \
                    patch.object(helper, "client", return_value=(type("Cli", (), {"call": staticmethod(call)})(), controller)), \
                    patch.object(controller, "begin", side_effect=replace_after_journal):
                with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain"):
                    helper.dispatch(request)

            pending = controller.read()["pending"]
            self.assertEqual(len(sent), 1)
            args, payload = sent[0]
            self.assertEqual(payload, raw)
            self.assertEqual(args[args.index("--input") + 1], "-")
            self.assertEqual(args[args.index("--activation-id") + 1], pending["id"])
            for name, expected in (("service", "service-a"), ("contract", "a:b/c@1.0.0"),
                                   ("function", "run"), ("mediaType", "application/octet-stream")):
                flag = "--media-type" if name == "mediaType" else "--" + name
                self.assertEqual(args[args.index(flag) + 1], expected)
                self.assertEqual(pending["intent"][name], expected)
            self.assertEqual(pending["intent"]["inputSha256"], common.digest(raw))


if __name__ == "__main__":
    unittest.main()
