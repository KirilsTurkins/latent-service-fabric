"""Source-bound build trust, one-shot operation recovery and qualification gates."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_workflow import assets, backend, bundle, common, effects, journal, node_tests, paths, portable, project, qualification, scenarios, state, wsl


def descriptor():
    return {"schemaVersion": "latent.dev.project.v1", "name": "sample", "tenant": "examples", "service": "examples/sample",
            "language": "rust", "template": {"ownerIssue": 544, "revision": "a" * 40, "sha256": "sha256:" + "b" * 64},
            "hostAbi": common.HOST_ABI, "inputRoots": ["src"], "exclude": [],
            "build": {"argv": ["cargo", "build", "--locked"], "workingDirectory": "src", "outputRoot": "output",
                      "tools": [{"name": "cargo", "path": "bin/cargo", "version": "1.97.1", "sha256": "sha256:" + "c" * 64}],
                      "target": "wasm-component", "hostTargets": ["linux-x86_64"], "timeoutSeconds": 300, "maximumOutputBytes": 4096},
            "artifacts": {"component": "output/capsule.wasm", "capsule": "output/capsule.json", "contracts": "output/contracts.json",
                          "deployment": "output/deployment.json", "packageSource": "output/package-source.json",
                          "packageRoot": "output/package"}, "scenarios": ["src/tests.json"]}


def example_project(source):
    source.mkdir()
    folder = source / "src"
    folder.mkdir()
    (source / "latent.project.json").write_bytes(common.encode(descriptor()))
    (folder / "tests.json").write_bytes(common.encode({"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [{
        "id": "greeting-0", "service": "examples/sample", "contract": "examples:greeting/api@1.0.0",
        "function": "greet", "input": "src/in.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
        "expect": {"category": "success", "payload": "src/expected.json"}, "requires": [],
        "timeoutMillis": 1000, "required": True, "fixtures": []}]}))
    (folder / "in.json").write_bytes(b'["Kit"]')
    (folder / "expected.json").write_bytes(b'["Hi Kit"]')
    (folder / "source.rs").write_bytes(b'fn greet() {}')


class NodeTestIdentity(unittest.TestCase):
    def test_explicit_project_selects_exact_accepted_source_and_recipe_before_fixtures(self):
        from tools.dev_workflow import aggregate_operator, build_client, cli, helper, node_scenarios
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root, source, other = base / "controller", base / "greeting", base / "shipping"
            paths.new_directory(root)
            workspace = state.workspace(root, "test-sample", create=True)
            example_project(source)
            example_project(other)
            (other / "src/source.rs").write_bytes(b'fn ship() {}')
            recipe, snapshot = build_client.selection(source)
            expected = {"recipe": recipe, "source": snapshot}
            calls = []

            class Connection:
                def call(self, operation, arguments, **options):
                    calls.append((operation, arguments))
                    return helper.test(workspace, arguments)

            def select(*extra):
                name = "transactional-aggregate-update" if "--with-aggregate-peer" in extra else "greeting-0"
                return cli.dispatch(cli.parser().parse_args(["--state-root", str(root), "dev", "test",
                    "--workspace", "test-sample", "--environment", "node", "--select", name, *extra]))

            explicit = ["--project", str(source)]
            arguments = {"environment": "node", "selection": ["greeting-0"]}
            mismatch = "test-project-mismatch-rebuild-and-deploy"
            with patch.object(cli, "_backend", return_value=(workspace, Connection())), \
                    patch.object(aggregate_operator, "exercise") as fixture, patch.object(node_scenarios, "run") as run:
                with self.assertRaisesRegex(common.DevError, mismatch) as absent:
                    select(*explicit)
                self.assertIn("dev deploy", absent.exception.diagnostics[0]["message"])
                state.atomic(workspace, "project.json", {"trust": recipe, "snapshot": snapshot})
                state.atomic(workspace, "last-build.json", {"receipt": {**expected, "recipe": common.digest(b"old")}})
                with self.assertRaisesRegex(common.DevError, mismatch):
                    select(*explicit)
                state.atomic(workspace, "last-build.json", {"receipt": expected})
                with self.assertRaisesRegex(common.DevError, mismatch):
                    select("--project", str(other))
                for name in ("src/source.rs", "src/expected.json", "latent.project.json"):
                    file = source / name
                    original = file.read_bytes()
                    if name == "latent.project.json":
                        changed = descriptor()
                        changed["build"]["timeoutSeconds"] += 1
                        file.write_bytes(common.encode(changed))
                        self.assertEqual(build_client.selection(source)[1], snapshot)
                    else:
                        file.write_bytes(original + b" ")
                    with self.assertRaisesRegex(common.DevError, mismatch):
                        select(*explicit, "--with-aggregate-peer", "--allow-transaction-commands")
                    file.write_bytes(original)
                with patch.object(helper.build, "accepted", side_effect=common.DevError("build-receipt-modified")):
                    with self.assertRaisesRegex(common.DevError, "build-receipt-modified"):
                        select(*explicit, "--with-aggregate-peer", "--allow-transaction-commands")
                for extra in (["--artifacts", str(source)], ["--portable-bundle", "a" * 64], ["--controlled-development"]):
                    with self.assertRaisesRegex(common.DevError, "portable-inputs-require-portable-environment"):
                        select(*extra)
                fixture.assert_not_called()
                run.assert_not_called()
                with self.assertRaises(common.DevError):
                    helper.test(workspace, {**arguments, "expectedProject": {"recipe": recipe}})
                select(*explicit)
                self.assertEqual(calls[-1], ("test", {**arguments, "expectedProject": expected}))
                run.assert_called_once_with(workspace, arguments)
                select()
                self.assertEqual(calls[-1], ("test", arguments))
                self.assertEqual(run.call_count, 2)
                self.assertEqual({name for name, _ in calls}, {"test"})

    def test_confirmed_target_uses_the_observed_route_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            deployed = {"source": "source", "componentDigest": "component", "deployment": "sample",
                        "generation": "2", "publication": "publication-a"}
            state.atomic(root, "last-deployment.json", deployed)
            current = {"generation": "2", "manifest": {"metadata": {"tenant": "examples", "name": "sample"},
                "spec": {"service": "examples/sample", "publication": "publication-a", "release": "component",
                         "grants": [{"capability": "clock", "policy": "retained-policy"}]}}}
            class Client:
                def call(self, *args):
                    return {"outcomeKnown": True, "category": "success", "data": {"deployment": current, "routeGeneration": "9"}}
            receipt = {"source": "source", "artifacts": {"component": "component"}}
            self.assertEqual(node_tests.target(root, descriptor(), receipt, Client()),
                             (deployed, {"publicationId": "publication-a", "releaseDigest": "component", "routeGeneration": "9"},
                              [{"capability": "clock", "policy": "retained-policy"}]))
            current["manifest"]["metadata"]["tenant"] = "another-tenant"
            with self.assertRaisesRegex(common.DevError, "test-deployment-target-mismatch"):
                node_tests.target(root, descriptor(), receipt, Client())

    def test_new_build_cannot_label_an_older_deployments_test(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state.atomic(root, "last-deployment.json", {"source": "old-source", "componentDigest": "old-component"})
            class Client:
                def call(self, *args):
                    raise AssertionError("stale test reached the node")
            with self.assertRaisesRegex(common.DevError, "test-build-is-not-confirmed-deployment"):
                node_tests.target(root, descriptor(), {"source": "new-source", "artifacts": {"component": "new-component"}}, Client())

    def test_concurrent_deployment_is_rejected_before_invocation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            deployed = {"source": "source", "componentDigest": "component", "deployment": "sample", "generation": "2"}
            state.atomic(root, "last-deployment.json", deployed)
            calls = []
            class Client:
                def call(self, *args):
                    calls.append(args)
                    return {"outcomeKnown": True, "category": "success", "data": {"deployment": {"generation": "3"}}}
            with self.assertRaisesRegex(common.DevError, "test-deployment-changed-no-invocation"):
                node_tests.target(root, descriptor(), {"source": "source", "artifacts": {"component": "component"}}, Client())
            self.assertEqual(calls, [("deployment", "get", "sample", "--operation-snapshot")])

    def test_identical_output_from_another_revision_cannot_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths.write_new(root / "input.json", b"[]")
            case = {"id": "same-output", "service": "examples/sample", "contract": "examples:sample/api@1.0.0",
                "function": "run", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success"}, "requires": [], "timeoutMillis": 1000, "required": True, "fixtures": []}
            expected = {"publicationId": "publication-a", "releaseDigest": "component-a", "routeGeneration": "2"}
            exact = {**expected, "revisionId": "revision-a"}
            for revision, passed in ((exact, True), (None, False), ({**exact, "publicationId": "publication-b"}, False),
                                     ({**exact, "routeGeneration": "3"}, False)):
                with self.subTest(revision=revision):
                    report = scenarios.run({"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}, root,
                        "node", [], lambda *_: {"category": "success", "outcomeKnown": True,
                        "data": {"resolvedRevision": revision}}, {}, supported=set(), expected_revision=expected)
                    self.assertEqual(report["passed"], passed)
                    self.assertEqual(report["results"][0]["targetMatches"], passed)


class Projects(unittest.TestCase):
    def test_six_owner_mapping_and_compiler_host_boundary(self):
        for language, owner in project.LANGUAGES.items():
            value = descriptor()
            value.update(language=language)
            value["template"]["ownerIssue"] = owner
            project.validate(value)
            value["build"]["hostTargets"] = ["linux-aarch64"]
            with self.assertRaisesRegex(common.DevError, "unsupported"):
                project.validate(value)

    def test_recipe_and_tool_changes_invalidate_trust(self):
        value = descriptor()
        before = project.trust_identity(value)
        value["build"]["argv"].append("--release")
        self.assertNotEqual(before, project.trust_identity(value))
        before = project.trust_identity(value)
        value["build"]["tools"][0]["sha256"] = "sha256:" + "d" * 64
        self.assertNotEqual(before, project.trust_identity(value))

    def test_descriptor_rejects_unknown_fields_abi_and_output_loops(self):
        values = [dict(descriptor(), unknown=True), dict(descriptor(), hostAbi="older")]
        loop = descriptor()
        loop["build"]["outputRoot"] = "src/output"
        values.append(loop)
        for value in values:
            with self.assertRaises(common.DevError):
                project.validate(value)


class Recovery(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.journal = journal.Journal(self.root, "node-a", "tenant-a")

    def test_lost_response_restart_looks_up_original_id_without_replay(self):
        calls = []
        def lost(operation):
            calls.append(operation)
            raise OSError("response lost after commit")
        with self.assertRaises(OSError):
            self.journal.execute("deployment", {"expectedGeneration": "1", "expectedStateVersion": "2"}, lost)
        restarted = journal.Journal(self.root, "node-a", "tenant-a")
        with self.assertRaisesRegex(common.DevError, "recover-original"):
            restarted.execute("deployment", {}, lost)
        lookups = []
        def lookup(kind, operation):
            lookups.append((kind, operation))
            return {"category": "success", "outcomeKnown": True, "data": {
                "disposition": "DEPLOYMENT_OPERATION_LOOKUP_DISPOSITION_FOUND", "receipt": {
                    "operationId": operation, "tenant": "tenant-a", "expectedGeneration": "1", "expectedStateVersion": "2"}}}
        restarted.recover(lookup)
        self.assertEqual(calls, [lookups[0][1]])
        self.assertIsNone(restarted.read()["pending"])

    def test_unknown_expired_wrong_tenant_and_conflicts_never_release_intent(self):
        intent = self.journal.begin("release", {"expectedGeneration": "0"})
        for data in ({"lookup": "RELEASE_OPERATION_LOOKUP_DISPOSITION_UNKNOWN", "receipt": None},
                     {"lookup": "RELEASE_OPERATION_LOOKUP_DISPOSITION_UNCERTAIN", "receipt": None},
                     {"lookup": "RELEASE_OPERATION_LOOKUP_DISPOSITION_FOUND", "receipt": {
                         "operationId": intent["id"], "tenant": "other", "expectedGeneration": "0"}},
                     {"lookup": "RELEASE_OPERATION_LOOKUP_DISPOSITION_FOUND", "receipt": {
                         "operationId": intent["id"], "tenant": "tenant-a", "expectedGeneration": "9"}}):
            with self.assertRaises(common.DevError):
                self.journal.recover(lambda *_: {"outcomeKnown": True, "category": "success", "data": data})
            self.assertEqual(self.journal.read()["pending"], intent)

    def test_unknown_and_uncertain_operator_receipts_are_not_transport_failures(self):
        intent = self.journal.begin("release", {"expectedGeneration": "0"})
        for disposition, expected in (("UNKNOWN", "original-operation-unknown-or-expired-no-replay"),
                                      ("UNCERTAIN", "original-operation-durability-uncertain-no-replay")):
            result = {"category": "success", "outcomeKnown": False, "requestDispatched": True,
                      "data": {"lookup": "RELEASE_OPERATION_LOOKUP_DISPOSITION_" + disposition, "receipt": None}}
            with self.assertRaisesRegex(common.DevError, expected) as error:
                self.journal.recover(lambda *_: result)
            self.assertTrue(error.exception.uncertain)
            self.assertEqual(self.journal.read()["pending"], intent)
        with self.assertRaisesRegex(common.DevError, "recovery-transport-outcome-unknown"):
            self.journal.recover(lambda *_: {"category": "transport-failure", "outcomeKnown": False, "data": {}})
        self.assertEqual(self.journal.read()["pending"], intent)

    def test_bounded_history_and_no_cross_workspace_identity(self):
        for _ in range(40):
            self.journal.execute("invoke", {}, lambda _: {"category": "success", "outcomeKnown": True, "data": {}})
        self.assertEqual(len(self.journal.read()["history"]), journal.MAX_HISTORY)
        with self.assertRaisesRegex(common.DevError, "owner-mismatch"):
            journal.Journal(self.root, "different-node", "tenant-a").read()

    def test_large_invocation_result_does_not_overflow_durable_history(self):
        result = {"category": "success", "outcomeKnown": True, "data": {"payload": "x" * 200000}}
        self.assertEqual(self.journal.execute("invoke", {}, lambda _: result), result)
        self.assertLess((self.root / "operations.json").stat().st_size, 2048)

    def test_crash_after_local_publication_write_recovers_original_without_republish(self):
        controller = journal.Journal(self.root, "node-a", "tenant-a",
            settle=lambda operation, result: effects.settle(self.root, operation, result))
        intent = {"source": "sha256:" + "a" * 64, "componentDigest": "sha256:" + "b" * 64, "expectedGeneration": "0"}
        calls, receipts = [], []
        def publish(operation):
            calls.append(operation)
            receipt = {"operationId": operation, "tenant": "tenant-a", "expectedGeneration": "0",
                "componentDigest": intent["componentDigest"], "publication": {"id": "test-publication", "tenant": "tenant-a"},
                "disposition": "RELEASE_OPERATION_DISPOSITION_COMMITTED"}
            receipts.append(receipt)
            return {"category": "success", "outcomeKnown": True, "data": {"operation": receipt}}
        original = state.atomic
        def crash(root, name, value):
            if name == "operations.json" and value["pending"] is None:
                raise OSError("controller interrupted before final journal write")
            original(root, name, value)
        with patch.object(state, "atomic", crash), self.assertRaises(OSError):
            controller.execute("release", intent, publish)
        saved = state.load(self.root, "last-publication.json")
        self.assertEqual(saved["operation"], calls[0])
        controller.recover(lambda kind, operation: {"category": "success", "outcomeKnown": True,
            "data": {"lookup": "RELEASE_OPERATION_LOOKUP_DISPOSITION_FOUND", "receipt": receipts[0]}})
        self.assertEqual(len(calls), 1)
        self.assertEqual(state.load(self.root, "last-publication.json"), saved)
        self.assertIsNone(controller.read()["pending"])

    def test_recovered_deployment_cannot_change_selected_publication_or_generation(self):
        controller = journal.Journal(self.root, "node-a", "tenant-a",
            settle=lambda operation, result: effects.settle(self.root, operation, result))
        intent = {"source": "sha256:" + "a" * 64, "componentDigest": "sha256:" + "b" * 64,
            "deployment": "sample", "publication": "selected", "expectedGeneration": "1", "expectedStateVersion": "2"}
        operation = controller.begin("deployment", intent)
        receipt = {"operationId": operation["id"], "tenant": "tenant-a", "expectedGeneration": "1",
            "expectedStateVersion": "2", "componentDigest": intent["componentDigest"], "deploymentId": "sample",
            "publication": {"id": "other", "tenant": "tenant-a"}, "objectGeneration": "3", "routeGeneration": "3",
            "stateVersion": "3", "action": "DEPLOYMENT_OPERATION_ACTION_APPLY"}
        result = {"category": "success", "outcomeKnown": True, "data": {
            "disposition": "DEPLOYMENT_OPERATION_LOOKUP_DISPOSITION_FOUND", "receipt": receipt,
            "durability": "DEPLOYMENT_DURABILITY_CONFIRMED"}}
        with self.assertRaises(common.DevError):
            controller.recover(lambda *_: result)
        self.assertIsNotNone(controller.read()["pending"])
        receipt["publication"]["id"] = "selected"
        receipt["routeGeneration"] = "4"
        with self.assertRaisesRegex(common.DevError, "confirmed-deployment-generation"):
            controller.recover(lambda *_: result)
        receipt["routeGeneration"] = "3"
        controller.recover(lambda *_: result)
        self.assertEqual(state.load(self.root, "last-deployment.json")["generation"], "3")


class Transports(unittest.TestCase):
    def test_ssh_identity_options_and_constant_command(self):
        config = {"kind": "ssh", "helperSha256": "sha256:" + "a" * 64, "host": "node.example", "port": 22,
                  "user": "developer", "ssh": str(Path("ssh").absolute()),
                  "identityFile": str(Path("explicit key").absolute()), "knownHosts": str(Path("known hosts").absolute())}
        command = backend.command(config)
        for required in ("StrictHostKeyChecking=yes", "BatchMode=yes", "IdentitiesOnly=yes", "ForwardAgent=no", "ProxyCommand=none"):
            self.assertIn(required, command)
        import shlex
        remote = shlex.split(command[-1])
        self.assertEqual(remote[:4], ["/usr/local/bin/python3.13", "-I", "-B", "-c"])
        self.assertEqual(remote[-3:], ["/opt/latent-dev/helper.pyz", config["helperSha256"], "rpc"])
        self.assertIn("hashlib.file_digest", remote[4])
        with self.assertRaises(common.DevError):
            backend.command({**config, "host": "node;do-bad-things"})

    def test_helper_digest_is_checked_before_hello(self):
        import subprocess
        config = {"kind": "linux", "python": str(Path("python").absolute()), "helper": str(Path("helper.pyz").absolute()),
                  "helperSha256": "sha256:" + "c" * 64}
        with patch.object(backend, "command", return_value=["wsl-test"]), patch.object(backend.process, "run",
              return_value=subprocess.CompletedProcess([], 126, b"", b"")) as run:
            with self.assertRaisesRegex(common.DevError, "identity-mismatch"):
                backend.Backend(config, "test", Path.cwd()).call("hello", {})
            self.assertEqual(run.call_count, 1)

    @unittest.skipUnless(sys.platform == "linux", "Linux verified descriptor execution")
    def test_actual_helper_digest_and_parent_checks_precede_execution(self):
        import zipfile
        from tools.dev_workflow import process
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executable = root / "helper.pyz"
            with zipfile.ZipFile(executable, "w") as archive:
                archive.writestr("tools/__init__.py", "")
                archive.writestr("tools/dev_workflow/__init__.py", "")
                archive.writestr("tools/dev_workflow/helper.py",
                                 "def main():\n import proof,sys; print(proof.answer); print(sys.argv[0])\n return 0\n")
                archive.writestr("proof.py", "answer='executed-verified-bytes'")
            identity = common.digest(executable.read_bytes())
            argv = backend.guest_command(sys.executable, str(executable), identity, "rpc")
            completed = process.run(argv, root)
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(completed.stdout.decode().splitlines(), ["executed-verified-bytes", str(executable)])
            with executable.open("ab") as stream:
                stream.write(b"changed")
            rejected = process.run(argv, root)
            self.assertEqual(rejected.returncode, 126)
            self.assertEqual(rejected.stdout, b"")
            identity = common.digest(executable.read_bytes())
            unsafe = root / "alias"
            unsafe.symlink_to(root, target_is_directory=True)
            rejected = process.run(backend.guest_command(sys.executable, str(unsafe / executable.name), identity, "rpc"), root)
            self.assertEqual(rejected.returncode, 126)
            self.assertEqual(rejected.stdout, b"")


class SupervisorCompilerInventory(unittest.TestCase):
    def test_busy_port_reuses_only_the_live_supervisor_without_contacting_the_listener(self):
        import select
        import socket
        from tools.dev_workflow import service

        with tempfile.TemporaryDirectory() as temporary, socket.socket() as listener:
            root = Path(temporary)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            config = common.encode({"bind": "127.0.0.1:" + str(listener.getsockname()[1])})
            ready = {"state": "ready"}
            with (patch.object(service, "require_start"), patch.object(service.checks, "preflight"),
                  patch.object(service, "request", side_effect=[ready, FileNotFoundError()]),
                  patch.object(service, "disconnected"), patch.object(service.paths, "read", return_value=config),
                  patch.object(service.state, "atomic") as write, patch.object(service.subprocess, "Popen") as spawn):
                self.assertEqual(service.start(root, root / "helper.pyz"), ready)
                with self.assertRaisesRegex(common.DevError, "loopback-port-in-use"):
                    service.start(root, root / "helper.pyz")
            write.assert_not_called()
            spawn.assert_not_called()
            self.assertFalse(select.select([listener], [], [], 0)[0])

    def test_actual_supervisor_start_disables_bytecode_in_an_isolated_child(self):
        import subprocess
        import zipfile
        from tools.dev_workflow import service

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            helper = root / "helper.pyz"
            with zipfile.ZipFile(helper, "w") as archive:
                archive.writestr("__main__.py",
                    "import json,sys\nprint(json.dumps([sys.flags.isolated,sys.dont_write_bytecode,sys.argv[1:]]))\n")
            ready = {"state": "ready"}
            with patch.object(service.checks, "preflight"), \
                    patch.object(service, "request", side_effect=[FileNotFoundError(), ready]), \
                    patch.object(service, "disconnected"), \
                    patch.object(service, "wait_for_restart_lease"), patch.object(service, "check_port"), \
                    patch.object(service, "guest_instance", return_value={"bootId": "control"}), \
                    patch.object(service.paths, "read", return_value=b'{"securityProfile":"local-experimental-v1","bind":"127.0.0.1:50051"}'), \
                    patch.object(service.state, "atomic"), \
                    patch.object(service.subprocess, "Popen") as spawn:
                spawn.return_value.poll.return_value = None
                self.assertEqual(service.start(root, helper), ready)
            spawn.assert_called_once()
            argv = spawn.call_args.args[0]
            self.assertEqual(argv, [sys.executable, "-I", "-B", str(helper), "supervise", str(root)])
            cache = root / "untrusted-cache-prefix"
            completed = subprocess.run(argv, cwd=root, check=True, capture_output=True, text=True, timeout=10,
                env={**spawn.call_args.kwargs["env"], "PYTHONPATH": str(root / "ambient-modules"),
                     "PYTHONPYCACHEPREFIX": str(cache)})
            self.assertEqual(json.loads(completed.stdout), [1, True, ["supervise", str(root)]])
            self.assertFalse(cache.exists())

    def test_interrupted_install_blocks_ordinary_startup_before_runtime_preflight(self):
        from tools.dev_workflow import service
        from tools.native_runtime.layout import Layout

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            layout = Layout.local(root / "runtime")
            layout.prefix.mkdir()
            layout.transaction.write_bytes(b"{}")
            with patch.object(service.checks, "preflight") as preflight:
                with self.assertRaisesRegex(common.DevError, "workspace-start-installation-state-refused"):
                    service.start(root, root / "helper.pyz")
                preflight.assert_not_called()

    def test_explicit_recovery_validates_the_predecessor_and_selects_the_owned_supervisor(self):
        from tools.dev_workflow import service
        from tools.native_runtime.common import InstallError

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            helper = root / "helper.pyz"
            ready = {"state": "ready", "originalAfterRefusedUpgrade": True}
            with (patch.object(service, "node_identity", return_value=(1000, 1000)),
                  patch.object(service.lifecycle, "require_local_start") as validate,
                  patch.object(service.checks, "preflight") as preflight,
                  patch.object(service, "request", side_effect=[FileNotFoundError(), ready]),
                  patch.object(service, "disconnected"), patch.object(service, "wait_for_restart_lease"), patch.object(service, "check_port"),
                  patch.object(service, "guest_instance", return_value={"bootId": "control"}),
                  patch.object(service.paths, "read", return_value=b'{"securityProfile":"local-experimental-v1","bind":"127.0.0.1:50051"}'),
                  patch.object(service.state, "atomic"), patch.object(service.subprocess, "Popen") as spawn):
                validate.side_effect = InstallError("no-refused-rootless-upgrade")
                with self.assertRaisesRegex(common.DevError, "workspace-start-installation-state-refused"):
                    service.start(root, helper, original_after_refused_upgrade=True)
                preflight.assert_not_called()
                spawn.assert_not_called()
                validate.side_effect = None
                spawn.return_value.poll.return_value = None
                self.assertEqual(service.start(root, helper, original_after_refused_upgrade=True), ready)
            self.assertTrue(validate.call_args.kwargs["original_after_refused_upgrade"])
            self.assertEqual(spawn.call_args.args[0][-2:], [str(root), "--original-after-refused-upgrade"])


class OfflineInputs(unittest.TestCase):
    def test_interrupted_transfer_verifies_each_prefix_and_sends_only_missing_bytes(self):
        import base64

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = root / "compiler"
            payload.write_bytes(b"01234567" * assets.CHUNK + b"tail")
            attestation = root / "attestation"
            attestation.write_bytes(b"signed")
            sources = {"release/attestation": attestation, "release/compiler": payload}
            received = {}
            sent = []

            class Connection:
                def call(inner, operation, arguments, **options):
                    identity = arguments["identity"]
                    if operation == "asset-begin":
                        return {"identity": identity, "complete": False, "maxChunkBytes": assets.MAX_CHUNK,
                                "received": {name: {"size": len(data), "sha256": common.digest(data)}
                                             for name, data in received.items()}}
                    if operation == "asset-finish":
                        return {"identity": identity, "complete": True, "directory": "/verified"}
                    self.assertEqual(operation, "asset-chunk")
                    name = arguments["path"]
                    data = received.setdefault(name, bytearray())
                    self.assertEqual(arguments["offset"], len(data))
                    data.extend(base64.b64decode(arguments["bytes"], validate=True))
                    sent.append((name, arguments["offset"], len(data)))
                    if len(sent) == 2:
                        raise TimeoutError("lost reply after write")
                    return {"identity": identity, "path": name, "offset": len(data)}

            with self.assertRaises(TimeoutError):
                assets.transfer(Connection(), sources)
            self.assertEqual(sent, [("release/attestation", 0, 6), ("release/compiler", 0, assets.MAX_CHUNK)])
            partial = received["release/compiler"]
            # An interrupted append may leave any number of durable bytes.
            offset = assets.MAX_CHUNK - 17
            del partial[offset:]
            partial[0] ^= 1
            with self.assertRaisesRegex(common.DevError, "conflicting-replay"):
                assets.transfer(Connection(), sources)
            self.assertEqual(len(sent), 2)
            partial[0] ^= 1
            assets.transfer(Connection(), sources)
            self.assertEqual(sent[2:], [("release/compiler", offset, payload.stat().st_size)])
            self.assertEqual(partial, payload.read_bytes())

    def test_older_helper_keeps_one_mib_chunk_limit(self):
        import base64

        with tempfile.TemporaryDirectory() as temporary:
            payload = Path(temporary) / "runtime"
            payload.write_bytes(b"R" * (2 * assets.CHUNK + 1))
            sizes = []

            class Legacy:
                def call(inner, operation, arguments, **options):
                    identity = arguments["identity"]
                    if operation == "asset-begin":
                        return {"identity": identity, "complete": False}
                    if operation == "asset-chunk":
                        size = len(base64.b64decode(arguments["bytes"], validate=True))
                        self.assertLessEqual(size, assets.CHUNK)
                        sizes.append(size)
                        return {"identity": identity, "path": arguments["path"], "offset": sum(sizes)}
                    self.assertEqual(operation, "asset-finish")
                    return {"identity": identity, "complete": True, "directory": "/verified"}

            self.assertTrue(assets.transfer(Legacy(), {"release/runtime": payload})["complete"])
            self.assertEqual(sizes, [assets.CHUNK, assets.CHUNK, 1])

    def test_resume_rejects_bad_offsets_unknown_paths_and_unbounded_chunks(self):
        record = {"identity": "input", "files": [{"path": "trust/key", "size": 6}]}
        initial = {"identity": "input", "complete": False}
        prefix = {"size": 6, "sha256": common.digest(b"signed")}
        for extra in ({"maxChunkBytes": True}, {"maxChunkBytes": 0}, {"maxChunkBytes": assets.MAX_CHUNK + 1},
                      {"received": []}, {"received": {"release/key": prefix}}, {"complete": 1},
                      {"received": {"trust/key": prefix}, "complete": True},
                      *({"received": {"trust/key": dict(prefix, size=size)}} for size in (True, -1, 7)),
                      {"received": {"trust/key": dict(prefix, sha256="fake")}}):
            with self.subTest(extra=extra), self.assertRaises(common.DevError):
                assets.resume_plan({**initial, **extra}, record)

    def test_manifest_rejects_oversized_aliases_and_paths(self):
        for names in (("release/A", "release/a"), ("trust/../escape",), ("unrelated/input",)):
            files = [{"path": name, "size": 1, "sha256": common.digest(b"a"), "executable": False} for name in names]
            value = {"schemaVersion": "latent.dev.inputs.v1", "files": files}
            value["identity"] = common.digest(common.encode(value))
            with self.assertRaises(common.DevError):
                assets.manifest(value)

    @unittest.skipUnless(sys.platform == "linux", "Linux private input transfer")
    def test_transfer_replays_only_identical_bytes_and_rechecks_completed_cache(self):
        import base64
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = b"first-second"
            value = {"schemaVersion": "latent.dev.inputs.v1", "files": [{"path": "trust/gh", "size": len(raw),
                "sha256": common.digest(raw), "executable": True}]}
            value["identity"] = common.digest(common.encode(value))
            start = assets.receive(root, "asset-begin", value)
            self.assertEqual(assets.resume_plan(start, value), (assets.MAX_CHUNK, {}))
            first = {"identity": value["identity"], "path": "trust/gh", "offset": 0,
                     "bytes": base64.b64encode(raw[:6]).decode()}
            assets.receive(root, "asset-chunk", first)
            self.assertEqual(assets.receive(root, "asset-chunk", first)["offset"], 6)
            resumed = assets.receive(root, "asset-begin", value)
            self.assertEqual(resumed["received"], {"trust/gh": {"size": 6, "sha256": common.digest(raw[:6])}})
            with self.assertRaisesRegex(common.DevError, "conflicting-replay"):
                assets.receive(root, "asset-chunk", {**first, "bytes": base64.b64encode(b"wrong!").decode()})
            with self.assertRaisesRegex(common.DevError, "chunk-gap"):
                assets.receive(root, "asset-chunk", {**first, "offset": 7, "bytes": "YQ=="})
            with self.assertRaisesRegex(common.DevError, "content-mismatch"):
                assets.receive(root, "asset-finish", {"identity": value["identity"]})
            assets.receive(root, "asset-chunk", {**first, "offset": 6, "bytes": base64.b64encode(raw[6:]).decode()})
            result = assets.receive(root, "asset-finish", {"identity": value["identity"]})
            path = Path(result["directory"]) / "trust/gh"
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
            self.assertTrue(assets.receive(root, "asset-begin", value)["complete"])
            path.write_bytes(b"tampered")
            with self.assertRaisesRegex(common.DevError, "content-mismatch"):
                assets.receive(root, "asset-finish", {"identity": value["identity"]})


class WslOwnership(unittest.TestCase):
    def test_recovery_observes_original_registration_and_user_nonce_without_reimport(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            distribution = "LSF-Dev-" + "a" * 16
            identity = {"workspace": "test-a", "user": "lsfd-" + "b" * 12,
                        "helperSha256": "sha256:" + "c" * 64, "nonce": "d" * 32}
            record = {"schemaVersion": "latent.dev.wsl.v1", "distribution": distribution,
                "directory": str(root / distribution), "helperSha256": identity["helperSha256"],
                "state": "provisioning", "registration": None,
                "workspaces": {"test-a": {"owner": identity, "state": "creating"}}}
            state.atomic(root, "wsl.json", record)
            registration = {distribution: {"path": str(root / distribution), "version": 2, "registration": "original"}}
            with patch.object(wsl, "registrations", return_value=registration), patch.object(wsl, "_user_call",
                return_value={"user": identity["user"], "state": "ready"}) as user_call, patch.object(wsl.process, "run") as external:
                result = wsl.recover(root, distribution)
                self.assertEqual(result["state"], "provisioned")
                self.assertEqual(user_call.call_args.args[2:], ("user-status", identity))
                external.assert_not_called()
                config = {"kind": "wsl2", "distribution": distribution, "user": identity["user"], "helperSha256": identity["helperSha256"]}
                wsl.verify_workspace(root, "test-a", config)
                registration[distribution]["registration"] = "replacement"
                with self.assertRaisesRegex(common.DevError, "registration-replaced"):
                    wsl.verify_workspace(root, "test-a", config)
                with self.assertRaises(common.DevError):
                    wsl.purge(root, "docker-desktop")
                external.assert_not_called()


class EditorDiagnostics(unittest.TestCase):
    def test_maintained_build_negotiates_link_failure_and_preserves_old_adapters(self):
        import subprocess
        import time
        from tools.dev_workflow import build

        detail = {"kind": "missing-declared-import", "interface": "outside:weather/forecast@1.0.0",
                  "hostAbiProfile": "lsf-host-abi-phase3-v5"}
        value = descriptor()
        value["language"] = "go"
        value["template"]["ownerIssue"] = project.LANGUAGES["go"]
        value["build"].update(argv=project.guest_recipe_arguments("go"), workingDirectory="app", outputRoot="output",
                              adapter={"language": "go", "ownerIssue": project.LANGUAGES["go"], "version": "1"})
        for fields in ({}, {"linkDiagnostic": detail}):
            with self.subTest(fields=fields), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "source"
                (source / "app").mkdir(parents=True)
                tools = {"python": root / "python", "recipe": root / "recipe.py"}
                response = {"schemaVersion": "latent.dev.compiler-result.v1", "language": "go",
                            "ownerIssue": project.LANGUAGES["go"], "cleanup": "reaped",
                            "code": "compiler-input-or-build-failed", **fields}
                result = subprocess.CompletedProcess([], 1, common.encode(response), b"")
                with patch.object(build.process, "run", return_value=result) as run, self.assertRaises(common.DevError) as error:
                    build.compile_recipe(root, source, value, {"files": [], "identity": common.digest(b"input")},
                                         tools, time.monotonic() + 20, lambda: None)
                self.assertEqual(run.call_args.kwargs["env"]["LSF_DEV_LINK_DIAGNOSTIC"], "1")
                self.assertEqual(error.exception.code, "guest-build-failed-last-deployment-retained")
                self.assertEqual(error.exception.link_fields(), fields)

    def test_watch_diagnostic_batches_finish_on_failure_success_and_untrusted_input(self):
        from contextlib import redirect_stderr
        import io
        import re
        from tools.dev_workflow import build_client, diagnostics, editor
        with tempfile.TemporaryDirectory(prefix="lsf editor-") as temporary:
            root = Path(temporary)
            workspace, source = root / "controller", root / "project"
            paths.new_directory(workspace)
            paths.new_directory(source)
            paths.new_directory(source / "src")
            selected = descriptor()
            paths.write_new(source / "latent.project.json", common.encode(selected))
            paths.write_new(source / "src/fail.rs", b"invalid source\r\n")
            state.atomic(workspace, "trust.json", {"project": str(source), "recipe": project.trust_identity(selected)})
            calls = []
            failure = common.DevError("guest-build-failed-last-deployment-retained", diagnostics=[{
                "path": "src/fail.rs", "line": 1, "column": 2, "severity": "error", "code": "E100", "message": "controlled failure"}])
            class Connection:
                fail = True
                def call(self, operation, arguments, **options):
                    calls.append(operation)
                    if operation == "build" and self.fail:
                        raise failure
                    return {"diagnostics": []}
            connection = Connection()
            output = io.StringIO()
            with redirect_stderr(output), self.assertRaises(common.DevError) as raised:
                build_client.run(workspace, connection, source, "/reviewed/tools", editor_diagnostics=True)
            self.assertIs(raised.exception, failure)
            configured = editor.configuration(root / "frontend.exe", workspace, "test-editor", None)
            task = next(task for task in configured["tasks"] if task["label"] == "LSF: watch")
            self.assertTrue(task["isBackground"])
            matcher = task["problemMatcher"][0]
            lines = output.getvalue().splitlines()
            self.assertIsNotNone(re.fullmatch(matcher["background"]["beginsPattern"], lines[0]))
            self.assertIsNotNone(re.fullmatch(matcher["pattern"]["regexp"], lines[1]))
            self.assertIsNotNone(re.fullmatch(matcher["background"]["endsPattern"], lines[2]))
            self.assertEqual(calls, ["snapshot", "build"])
            connection.fail = False
            output = io.StringIO()
            with redirect_stderr(output):
                build_client.run(workspace, connection, source, "/reviewed/tools", editor_diagnostics=True)
            self.assertEqual(output.getvalue().splitlines(), [diagnostics.BUILD_START, diagnostics.BUILD_END])
            state.atomic(workspace, "trust.json", {"project": str(source), "recipe": "sha256:" + "0" * 64})
            before = list(calls)
            for enabled in (True, False):
                output = io.StringIO()
                with redirect_stderr(output), self.assertRaisesRegex(common.DevError, "workspace-recipe-trust-required"):
                    build_client.run(workspace, connection, source, None, editor_diagnostics=enabled)
                self.assertEqual(output.getvalue().splitlines(), [diagnostics.BUILD_START, diagnostics.BUILD_END] if enabled else [])
            self.assertEqual(calls, before)

    def test_crlf_unicode_locations_match_host_files_and_ignore_outside_inputs(self):
        from tools.dev_workflow import diagnostics, editor
        import re
        with tempfile.TemporaryDirectory(prefix="lsf spaces-") as temporary:
            root = Path(temporary)
            working = root / "src"
            inputs = {"src/GrÃƒÆ’Ã‚Â¼ÃƒÆ’Ã…Â¸e.rs", "src/business.cs"}
            rust = {"reason": "compiler-message", "message": {"level": "error", "message": "wrong type\nsecond line",
                "code": {"code": "E0308"}, "spans": [{"file_name": "GrÃƒÆ’Ã‚Â¼ÃƒÆ’Ã…Â¸e.rs", "line_start": 12, "column_start": 3, "is_primary": True}]}}
            output = ("\x1b[31mbusiness.cs(7,2): error CS1002: expected semicolon\x1b[0m\r\n"
                      "../../secret.rs:1:1: error: unrelated\r\n" + json.dumps(rust, ensure_ascii=False) + "\r\n").encode()
            records = diagnostics.collect(b"", output, root, working, inputs)
            self.assertEqual([(record["path"], record["line"], record["column"]) for record in records],
                             [("src/business.cs", 7, 2), ("src/GrÃƒÆ’Ã‚Â¼ÃƒÆ’Ã…Â¸e.rs", 12, 3)])
            for record, line in zip(records, diagnostics.editor_lines(diagnostics.for_host(records, root))):
                match = re.fullmatch(editor.PATTERN, line)
                self.assertIsNotNone(match)
                self.assertEqual(match[1], str(root / record["path"]))
                self.assertNotIn("\x1b", line)
                self.assertNotIn("\r", line)

    def test_process_tasks_do_not_start_automatically_or_replace_editor_configuration(self):
        from tools.dev_workflow import editor
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            frontend = root / "frontend with spaces.exe"
            paths.write_new(frontend, b"fixture-never-executed")
            value = editor.configuration(frontend, root, "test-a", "/home/guest/tools with spaces;literal")
            for task in value["tasks"]:
                self.assertEqual(task["type"], "process")
                self.assertEqual(task["command"], str(frontend))
                self.assertEqual(task["runOptions"]["runOn"], "default")
                self.assertNotIn("dependsOn", task)
            self.assertIn("/home/guest/tools with spaces;literal", next(task for task in value["tasks"] if task["label"] == "LSF: build")["args"])
            editor.generate(root, frontend, root, "test-a", None)
            configured = json.loads((root / ".vscode/tasks.json").read_bytes())
            self.assertFalse(any(item["id"] == "lsfToolRoot" for item in configured["inputs"]))
            self.assertTrue(all("--tool-root" not in task["args"] for task in configured["tasks"]))
            before = (root / ".vscode/tasks.json").read_bytes()
            with self.assertRaisesRegex(common.DevError, "existing-editor-tasks-preserved"):
                editor.generate(root, frontend, root, "test-a", None)
            self.assertEqual((root / ".vscode/tasks.json").read_bytes(), before)

    def test_real_failed_compiler_preserves_last_build_and_maps_diagnostics(self):
        from tools.dev_workflow import build, snapshot
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            controller, source = directory / "controller", directory / "source"
            paths.new_directory(controller)
            paths.new_directory(source)
            paths.new_directory(source / "src")
            paths.write_new(source / "src/fail.py", b"import sys\nprint('fail.py:7:2: error E100: controlled failure', file=sys.stderr)\nsys.exit(1)\n")
            selected = descriptor()
            executable = Path(sys.executable).resolve()
            selected["build"].update(argv=["python", "-I", "fail.py"], hostTargets=["windows-x86_64", "linux-x86_64"],
                tools=[{"name": "python", "path": executable.name, "version": "3.13.17",
                        "sha256": paths.digest_file(executable.parent, executable.name, 268435456)[0]}])
            record, _content = snapshot.observe(source, ["src"])
            paths.write_new(source / "snapshot.json", common.encode(record))
            accepted = {"sourceDirectory": "previous-accepted", "receipt": {"source": "previous"}}
            state.atomic(controller, "last-build.json", accepted)
            with self.assertRaises(common.DevError) as failure:
                build.execute(controller, source, selected, executable.parent,
                              trusted=project.trust_identity(selected), cli=executable)
            self.assertEqual(failure.exception.code, "guest-build-failed-last-deployment-retained")
            self.assertEqual(failure.exception.diagnostics[0]["path"], "src/fail.py")
            self.assertEqual(failure.exception.diagnostics[0]["line"], 7)
            self.assertEqual(state.load(controller, "last-build.json"), accepted)


class ScenarioReports(unittest.TestCase):
    def test_native_rejection_preserves_only_a_bounded_static_code(self):
        from subprocess import CompletedProcess
        for code, allowed in (("http-fixture-port-unavailable", True), ("x" * 97, False),
                              ("credential=private-value\n", False), ({"secret": "private"}, False)):
            response = CompletedProcess([], 2, common.encode({"code": code, "message": "private"}), b"private")
            with self.assertRaisesRegex(common.DevError, "portable-host-rejected-input") as failure:
                portable.runtime_result(response, {"runtimeProfile": "standard-v1"}, b"component")
            self.assertEqual(failure.exception.diagnostics,
                [{"stage": "native-portable-host", "code": code}] if allowed else [])

    def test_native_result_requires_success_and_exact_component_profile_environment(self):
        from subprocess import CompletedProcess
        value = {"schemaVersion": "latent.dev.portable-result.v1", "environment": "portable",
                 "productionNode": False, "component": common.digest(b"component"), "runtimeProfile": "standard-v1"}
        request = {"runtimeProfile": "standard-v1"}
        self.assertEqual(portable.runtime_result(CompletedProcess([], 0, common.encode(value)), request, b"component"), value)
        for changed, status in ((value, 2), ({**value, "component": common.digest(b"other")}, 0),
                ({**value, "runtimeProfile": "other"}, 0), ({**value, "environment": "node"}, 0),
                ({**value, "productionNode": True}, 0), ([], 0)):
            with self.assertRaisesRegex(common.DevError, "portable-host-rejected-input"):
                portable.runtime_result(CompletedProcess([], status, common.encode(changed)), request, b"component")

    def test_platform_error_codes_survive_reports_and_unexpected_success_is_a_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths.write_new(root / "input.json", b"[]")
            case = {"id": "denied", "service": "examples/echo", "contract": "examples:echo/api@0.1.0",
                "function": "echo", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "platform-failure", "platformCode": "permission-denied"}, "requires": [],
                "timeoutMillis": 1000, "required": True, "fixtures": []}
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
            for result, passed, code in (({"category": "platform-failure", "error": {"code": "permission-denied"}}, True, "permission-denied"),
                                         ({"category": "success", "error": None}, False, None)):
                report = scenarios.run(document, root, "node", [], lambda *_: {**result, "outcomeKnown": True}, {}, supported=set())
                self.assertEqual(report["passed"], passed)
                self.assertEqual(report["results"][0]["platformCode"], code)

    def test_node_declared_error_payload_is_asserted_as_exact_bytes(self):
        import base64
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = b'[{"err":"controlled application error"}]'
            paths.write_new(root / "input.json", b'[]')
            paths.write_new(root / "expected.json", raw)
            case = {"id": "application-error", "service": "examples/echo", "contract": "examples:echo/api@0.1.0",
                "function": "echo", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "declared-error", "payload": "expected.json"}, "requires": [],
                "timeoutMillis": 1000, "required": True, "fixtures": []}
            result = {"category": "declared-error", "outcomeKnown": True, "data": {"payload": None,
                "declaredError": {"payload": {"encoding": "base64", "data": base64.b64encode(raw).decode(),
                    "byteLength": str(len(raw)), "mediaType": case["mediaType"]}}}}
            report = scenarios.run({"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]},
                root, "node", [], lambda *_: result, {}, supported=set())
            self.assertTrue(report["passed"])

    def test_portable_fixture_identity_and_kind_are_checked_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = common.encode({"entropy": "AQID"})
            paths.write_new(root / "fixture.json", raw)
            fixture = {"id": "entropy", "kind": "test-adapter", "identity": common.digest(raw), "configuration": "fixture.json"}
            self.assertEqual(portable.fixture_inputs(root, [fixture]), {"entropy": "AQID"})
            with self.assertRaisesRegex(common.DevError, "fixture-identity"):
                portable.fixture_inputs(root, [{**fixture, "identity": "sha256:" + "0" * 64}])
            with self.assertRaisesRegex(common.DevError, "fixture-kind"):
                portable.fixture_inputs(root, [{**fixture, "kind": "controlled-peer"}])
            with self.assertRaisesRegex(common.DevError, "duplicate-portable"):
                portable.fixture_inputs(root, [fixture, fixture])
            self.assertIsNone(portable.fixture_inputs(root, [{"id": "external", "kind": "real-provider", "identity": "external"}]))

    def test_portable_required_linux_checks_fail_without_invoking(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths.write_new(root / "input.json", b'["18446744073709551615"]')
            document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [{
                "id": "retained-deployment", "service": "examples/echo", "contract": "examples:echo/api@0.1.0",
                "function": "echo", "input": "input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success"}, "requires": ["restart"], "timeoutMillis": 1000, "required": True, "fixtures": []}]}
            calls = []
            report = scenarios.run(document, root, "portable", [], lambda *_: calls.append(1), {}, supported={"restart"})
            self.assertFalse(report["passed"])
            self.assertFalse(calls)
            self.assertIn(b'<failure message="unsupported"', scenarios.junit(report))

    def test_clock_fixture_preserves_u64_and_rejects_invalid_readings_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for ordinal, reading in enumerate(("0", "18446744073709551615", "01", "-1", "+1", "", "18446744073709551616", 1, 1.0)):
                value = {"clock": {"monotonicNanos": reading, "wallUnixMillis": "0"}}
                raw = common.encode(value)
                name = f"fixture-{ordinal}.json"
                paths.write_new(root / name, raw)
                fixture = {"id": "clock", "kind": "test-adapter", "identity": common.digest(raw), "configuration": name}
                if ordinal < 2:
                    self.assertEqual(portable.fixture_inputs(root, [fixture]), value)
                else:
                    with self.assertRaisesRegex(common.DevError, "invalid-guest-clock"):
                        portable.fixture_inputs(root, [fixture])

    def test_missing_qualification_never_passes(self):
        with self.assertRaisesRegex(common.DevError, "receipts-missing"):
            qualification.validate({"schemaVersion": "latent.dev.qualification.v1", "scope": "windows-only",
                "sourceCommit": "a" * 40, "receipts": [], "failedAttempts": [], "newcomerReview": "executed-and-reviewed"})

    def test_arbitrary_candidate_policy_is_not_runtime_release_approval(self):
        policy = {"schemaVersion": "latent.native-publisher-policy.v1", "repository": "KirilsTurkins/latent-service-fabric",
                  "workflow": bundle.WORKFLOW, "sourceRef": "refs/heads/feat/example", "sourceCommit": "a" * 40,
                  "version": "0.1.0-alpha.4", "purpose": "candidate"}
        with self.assertRaises(common.DevError):
            bundle.policy(policy, "0.1.0-alpha.4", allow_candidate=False)
        bundle.policy(policy, "0.1.0-alpha.4", allow_candidate=True)
        for replacement in ({"purpose": "release"}, {"sourceCommit": "development"}, {"workflow": "unreviewed.yml"}):
            with self.assertRaises(common.DevError):
                bundle.policy({**policy, **replacement}, "0.1.0-alpha.4", allow_candidate=True)


class BackendCompilerInventory(unittest.TestCase):
    def test_headless_sdk_omits_tk_native_extension_and_preserves_other_extensions(self):
        from tools import dev_tool_distribution as distribution

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix, payload = root / "prefix", root / "payload"
            library = Path("lib/python3.13")
            extensions = library / "lib-dynload"
            kept = "_ssl.cpython-313-x86_64-linux-gnu.so"
            tk = ("_tkinter.cpython-313-x86_64-linux-gnu.so", "_tkinter.so")
            for name in (Path("bin/python3.13"), Path("lib/libpython3.so"), Path("lib/libpython3.13.so.1.0"),
                         library / "LICENSE.txt", library / "os.py", library / "tkinter/__init__.py",
                         *(extensions / module for module in (*tk, kept))):
                path = prefix / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.as_posix().encode())

            distribution.python(payload, prefix)
            shipped = payload / "sdk/python"
            self.assertFalse((shipped / library / "tkinter").exists())
            self.assertEqual({p.name for p in (shipped / extensions).iterdir()}, {kept})
            self.assertEqual((shipped / extensions / kept).read_bytes(), (prefix / extensions / kept).read_bytes())

    @unittest.skipUnless(sys.platform == "linux", "Linux delivered CPython compiler inventory")
    def test_actual_helper_preserves_delivered_python_inventory_and_old_command_is_rejected(self):
        from tools import dev_tool_distribution as distribution
        from tools.build_dev_frontend import helper as build_helper
        from tools.dev_workflow import protocol, tool_inventory
        import subprocess
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = root / "payload"
            payload.mkdir()
            for name in distribution.python(payload, Path(sys.prefix)):
                (payload / name).chmod(0o700)
            revision = "1" * 40
            distribution.compiler_inventory(payload, revision, "java")
            descriptor = {"language": "java", "hostAbi": common.HOST_ABI,
                "template": {"ownerIssue": project.LANGUAGES["java"], "revision": revision},
                "build": {"inventory": {"path": "guest-tools.json",
                    "sha256": common.digest((payload / "guest-tools.json").read_bytes())}, "tools": []}}
            before = tool_inventory.check(payload, descriptor, "linux-x86_64")
            helper = root / "helper.pyz"
            identity = build_helper(helper)
            argv = backend.guest_command(str(payload / "sdk/bin/python"), str(helper), identity, "rpc")
            sent = protocol.request("hello", "test-python-inventory", {})
            environment = {"PATH": "/nonexistent", "HOME": str(root), "LANG": "C.UTF-8",
                "PYTHONPYCACHEPREFIX": str(root / "ambient-bytecode")}
            observed = subprocess.run(argv, input=common.encode(sent), capture_output=True,
                cwd=root, env=environment, timeout=30)
            self.assertEqual(observed.returncode, 0, observed.stderr)
            protocol.negotiate(protocol.result(common.decode(observed.stdout), sent))
            self.assertEqual(tool_inventory.check(payload, descriptor, "linux-x86_64"), before)
            self.assertFalse(list(payload.rglob("__pycache__")))
            self.assertFalse((root / "ambient-bytecode").exists())
            original = argv.copy()
            original.remove("-B")
            control = subprocess.run(original, input=common.encode(sent), capture_output=True,
                cwd=root, env=environment, timeout=30)
            self.assertEqual(control.returncode, 0, control.stderr)
            protocol.negotiate(protocol.result(common.decode(control.stdout), sent))
            self.assertTrue(list(payload.rglob("__pycache__")))
            with self.assertRaisesRegex(common.DevError, "guest-tool-unrecorded-directory"):
                tool_inventory.check(payload, descriptor, "linux-x86_64")


if __name__ == "__main__":
    unittest.main()
