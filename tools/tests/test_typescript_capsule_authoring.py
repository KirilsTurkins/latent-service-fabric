"""Closed editable inputs; actual pinned compiler and host operations run in CI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.typescript_guest import project
from tools.typescript_guest.build import build
from tools.build_typescript_guest_capsules import NAMES, project as sdk_project


class TypeScriptControlWaitTests(unittest.TestCase):
    def test_selected_wait_preserves_ordinary_defaults_and_shorter_overall_deadline(self):
        from tools.rust_capsule_node import RecordingClient
        response = {"schemaVersion": "latent.cli.result.v1", "category": "success",
                    "outcomeKnown": True, "data": {}}
        for wait, expected_deadline in ((15000, 35), (125000, 40)):
            with self.subTest(wait=wait), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                client = RecordingClient("unused", root, Mock(), 40, evidence=root / "evidence",
                                         control_timeout_millis=wait)
                process = Mock()
                process.complete.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(response).encode())
                with patch("tools.phase2_operator_process.Process", return_value=process) as launch, \
                     patch("tools.phase2_operator_process.time.monotonic", return_value=10), \
                     patch("tools.rust_capsule_node.time.monotonic_ns", side_effect=(100, 125)):
                    self.assertEqual(client.call("node", "get", "example"), response)
                argv = launch.call_args.args[0]
                self.assertEqual(argv, ["unused", "--output", "json"]
                    + (["--rpc-timeout-ms", "125000"] if wait == 125000 else [])
                    + ["node", "get", "example"])
                process.complete.assert_called_once_with(expected_deadline)
                process.close.assert_called_once_with()
                self.assertEqual(json.loads((root / "evidence/001.json").read_text()), response)
                self.assertEqual(json.loads((root / "evidence/timing-001.json").read_text()), {
                    "schemaVersion": "latent.authoring-control-timing.v1", "attempt": 1,
                    "elapsedNanos": "25", "rpcTimeoutMillis": wait,
                    "processTimeoutMillis": 130000 if wait == 125000 else 25000})

    def test_uncertain_apply_remains_one_attempt_with_separate_bounded_diagnostics(self):
        from tools.phase2_operator_process import Client, WorkflowError
        from tools.rust_capsule_node import RecordingClient
        requests = []
        def invoke(client, *arguments, **kwargs):
            self.assertEqual(arguments[:2], ("--rpc-timeout-ms", "125000"))
            self.assertEqual(kwargs["timeout"], 130)
            arguments = arguments[2:]
            requests.append(arguments)
            client.calls += 1
            return {"category": "transport-failure", "outcomeKnown": False, "data": {},
                    "error": {"code": "rpc-failed", "grpcCode": "cancelled" if client.calls == 1 else "resource-exhausted"}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            client = RecordingClient("unused", root, None, 0, evidence=root / "evidence",
                                     control_timeout_millis=125000)
            with patch.object(Client, "call", invoke), self.assertRaisesRegex(WorkflowError, "authoring-control-1-5"):
                client.call("deployment", "apply", "public.json", "--operation-id", "test-operation")
            self.assertEqual([args[:2] for args in requests], [
                ("deployment", "apply"), ("deployment", "operation"), ("audit", "query")])
            failed = json.loads((root / "evidence/001.json").read_text())
            self.assertFalse(failed["outcomeKnown"])
            self.assertNotIn("elapsedNanos", failed)
            diagnostics = json.loads((root / "evidence/unexpected-control-diagnostics.json").read_text())
            self.assertFalse(diagnostics["auditComplete"])
            self.assertEqual(len(list((root / "evidence").glob("timing-*.json"))), 3)
            self.assertEqual(client.control_attempts, 3)

    def test_invalid_wait_count_and_output_bounds_fail_closed(self):
        from tools.phase2_operator_process import Client, WorkflowError
        from tools.rust_capsule_node import MAX_CALLS, RecordingClient
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for invalid in (True, 0, 15000.0, 120000, 125001, float("inf")):
                with self.subTest(wait=invalid), self.assertRaisesRegex(WorkflowError, "authoring-control-watchdog"):
                    RecordingClient("unused", root, None, 0, evidence=root / "evidence",
                                    control_timeout_millis=invalid)
            self.assertFalse((root / "evidence").exists())
            client = RecordingClient("unused", root, None, 0, evidence=root / "evidence",
                                     control_timeout_millis=125000)
            for field in ("calls", "control_attempts"):
                setattr(client, field, MAX_CALLS)
                with patch.object(Client, "call") as invoke, self.assertRaisesRegex(WorkflowError, "authoring-control-count"):
                    client.call("node", "get", "example")
                invoke.assert_not_called()
                setattr(client, field, 0)
            with patch.object(Client, "call", return_value={"category": "success", "data": "x" * (4 * 1024 * 1024)}), \
                 self.assertRaisesRegex(WorkflowError, "authoring-control-retention"):
                client.call("node", "get", "example")
            self.assertFalse((root / "evidence/000.json").exists())
            self.assertEqual(len(list((root / "evidence").glob("timing-*.json"))), 1)

    def test_process_deadline_keeps_one_timed_attempt_and_never_retries(self):
        from tools.phase2_operator_process import WorkflowError
        from tools.rust_capsule_node import RecordingClient
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            client = RecordingClient("unused", root, Mock(), 11, evidence=root / "evidence",
                                     control_timeout_millis=125000)
            process = Mock()
            process.complete.side_effect = WorkflowError("process-deadline")
            with patch("tools.phase2_operator_process.Process", return_value=process) as launch, \
                 patch("tools.phase2_operator_process.time.monotonic", return_value=10), \
                 self.assertRaisesRegex(WorkflowError, "process-deadline"):
                client.call("deployment", "apply", "public.json", "--operation-id", "test-operation")
            launch.assert_called_once()
            process.complete.assert_called_once_with(11)
            process.close.assert_called_once_with()
            self.assertEqual(client.control_attempts, 1)
            self.assertTrue((root / "evidence/timing-001.json").exists())
            self.assertFalse((root / "evidence/001.json").exists())


class TypeScriptAuthoringTests(unittest.TestCase):
    def test_qualification_watchdogs_remain_explicit_and_finite(self):
        from tools.rust_capsule_build import Commands
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for overall, command in [(True, 1), (900, True), (0, 1), (7201, 1), (3600, 1801), (60, 61)]:
                with self.subTest(overall=overall, command=command), self.assertRaisesRegex(ValueError, "finite"):
                    Commands(root, root, {}, deadline_seconds=overall, command_seconds=command)
            self.assertFalse((root / "logs").exists())
            owner = Commands(root, root, {}, deadline_seconds=3600, command_seconds=1800)
            self.assertEqual(owner.command_seconds, 1800)

    def test_import_identity_follows_selected_world_and_never_arena_indexes(self):
        from tools.typescript_guest.compiler import import_identities
        graph = {"packages": [{"name": "latent:http@0.2.0"}, {"name": "tests:app@1.0.0"}],
                 "interfaces": [{"name": "client", "package": 0}],
                 "worlds": [{"name": "service", "package": 1, "imports": {"interface-0": {"interface": {"id": 0}}}},
                            {"name": "other", "package": 1, "imports": {}}]}
        self.assertEqual(import_identities(graph, "tests:app/service@1.0.0"), ["latent:http/client@0.2.0"])
        self.assertEqual(import_identities(graph, "tests:app/other@1.0.0"), [])
        graph["worlds"][0]["imports"] = {"alias": {"interface": {"id": 0}}}
        with self.assertRaisesRegex(ValueError, "unsupported named"):
            import_identities(graph, "tests:app/service@1.0.0")

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="typescript-authoring-tests-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = project.create(Path(cls.temporary.name) / "project", "greeting")
        cls.files = project.snapshot(cls.root)

    def test_every_template_captures_editable_sources_and_exact_sdk(self):
        for template in project.TEMPLATES:
            with self.subTest(template=template), tempfile.TemporaryDirectory() as temporary:
                files = project.snapshot(project.create(Path(temporary) / "project", template))
                value, lock, _pins = project.validate(files)
                self.assertEqual(value["world"], f"examples:{template}/service@1.0.0")
                self.assertEqual(value["limits"]["outboundRequests"], int(template == "http-status"))
                self.assertEqual(lock["template"]["sourceDigest"], project.digest(files["src/main.ts"]))
                self.assertEqual(
                    sorted(path for path in files if path.startswith("vendor/lsf/sdk/typescript-guest/runtime/")),
                    ["vendor/lsf/sdk/typescript-guest/runtime/buffer-globals.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/buffer.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/crypto.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/events.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/fs.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/net.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/node-crypto-notices.txt",
                     "vendor/lsf/sdk/typescript-guest/runtime/node-library-types.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/node-stream-notices.txt",
                     "vendor/lsf/sdk/typescript-guest/runtime/node-url-notices.txt",
                     "vendor/lsf/sdk/typescript-guest/runtime/node-util-notices.txt",
                     "vendor/lsf/sdk/typescript-guest/runtime/node-zlib-notices.txt",
                     "vendor/lsf/sdk/typescript-guest/runtime/path.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/querystring.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/stream-promises.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/stream.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/text.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/timers-promises.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/timers.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/tls.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/url.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/util.d.ts",
                     "vendor/lsf/sdk/typescript-guest/runtime/zlib.d.ts"])
                self.assertEqual(files["vendor/lsf/sdk/typescript-guest/runtime/buffer.d.ts"],
                                 (project.ROOT / "sdk/typescript-guest/runtime/buffer.d.ts").read_bytes())
                self.assertEqual(files["vendor/lsf/sdk/typescript-guest/runtime/buffer-globals.d.ts"],
                                 (project.ROOT / "sdk/typescript-guest/runtime/buffer-globals.d.ts").read_bytes())
                self.assertEqual(files["vendor/lsf/sdk/typescript-guest/runtime/net.d.ts"],
                                 (project.ROOT / "sdk/typescript-guest/runtime/net.d.ts").read_bytes())
                for name in ("stream.d.ts", "events.d.ts", "node-stream-notices.txt", "path.d.ts",
                             "node-library-types.d.ts", "node-util-notices.txt", "util.d.ts"):
                    path = "sdk/typescript-guest/runtime/" + name
                    self.assertEqual(files["vendor/lsf/" + path], (project.ROOT / path).read_bytes())
                self.assertFalse(any("tests/model" in path for path in files))
                files["src/main.ts"] += b"\n// application edit\n"
                files["wit/world.wit"] += b"\n// contract edit\n"
                project.validate(files)

    def test_installed_project_generator_can_declare_standard_tcp(self):
        from tools.dev_tool_distribution import recipe
        from tools.typescript_guest.runtime_profile import IMPORT_PROFILE
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            toolkit = root / 'toolkit'
            recipe(toolkit, 'typescript')
            app = root / 'client'
            subprocess.run([sys.executable, '-I', '-B', str(toolkit / 'recipe/tools/typescript_capsule.py'),
                            'new', str(app), '--template', 'tcp-client'], cwd=root, check=True)
            files = project.snapshot(app)
            config, lock, _pins = project.validate(files)
            self.assertEqual(config['runtimeProfile'], IMPORT_PROFILE)
            self.assertEqual(config['limits']['outboundRequests'], 1)
            self.assertEqual(lock['template']['name'], 'tcp-client')
            self.assertIn(b'echo-byte: async func(', files['wit/world.wit'])
            self.assertIn(b"from 'node:net'", files['src/main.ts'])
            self.assertIn(b'import latent:network/streams@0.1.0;', files['wit/world.wit'])
            self.assertIn('wit/deps/network/package.wit', files)
            self.assertNotIn('package.json', files)

    def test_stream_example_declares_the_published_dependency_without_granting_a_destination(self):
        from tools.typescript_guest.runtime_profile import IMPORT_PROFILE
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            app = project.create(root / "port-check", "stream-reachability", "port-check")
            descriptor = json.loads((app / "capsule-project.json").read_bytes())
            self.assertEqual(descriptor["runtimeProfile"], IMPORT_PROFILE)
            self.assertEqual(descriptor["limits"]["outboundRequests"], 1)
            self.assertEqual(descriptor["service"], "examples/port-check")
            self.assertEqual(json.loads((app / "package.json").read_bytes())["dependencies"],
                             {"is-port-reachable": "4.0.0"})
            self.assertIn("timeout: 5000", (app / "src/main.ts").read_text(encoding="utf-8"))
            self.assertEqual((app / "wit/deps/network/package.wit").read_bytes(),
                             (project.ROOT / "wit/platform/network/package.wit").read_bytes())
            self.assertFalse((app / "latent.dependencies.lock.json").exists())
            with self.assertRaisesRegex(ValueError, "network import profile"):
                project.create(root / "wrong", "stream-reachability", runtime_profile="spidermonkey-public-sync-v1")
            self.assertFalse((root / "wrong").exists())

    def test_sdk_wit_and_compiler_lock_drift_are_rejected(self):
        for name in ("sdk/typescript-guest/runtime/net.d.ts",
                     "sdk/typescript-guest/capabilities/owner.ts", "tools/toolchain.toml",
                     "wit/platform/http-v2/package.wit", "sdk/typescript-guest/tools/package-lock.json"):
            files = dict(self.files)
            files["vendor/lsf/" + name] += b"\n"
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "vendored SDK changed"):
                project.validate(files)

    def test_fresh_project_and_safe_names_never_overwrite_source(self):
        with self.assertRaisesRegex(ValueError, "fresh"):
            project.create(self.root, "shipping")
        self.assertEqual(project.snapshot(self.root), self.files)
        for name in ("../escape", "Name", "a--b", "x" * 65):
            with tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "project"
                with self.assertRaises(ValueError):
                    project.create(output, "greeting", name)
                self.assertFalse(output.exists())

    def test_source_and_compiler_directory_overlap_is_rejected_before_execution(self):
        for output in (self.root, self.root.parent, self.root / "output"):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "build output"):
                build(self.root, output, Path("missing"), Path("missing"),
                      "https://example.invalid/source", tools=Path("missing-tools"))
        for compiler in (self.root, self.root.parent, self.root / "compiler"):
            with self.subTest(compiler=compiler), self.assertRaisesRegex(ValueError, "compiler installation"):
                build(self.root, self.root.parent / "output", Path("missing"), Path("missing"),
                      "https://example.invalid/source", tools=compiler)

    def test_public_contract_rejection_precedes_guest_compiler_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "rejected"
            with patch("tools.typescript_guest.build.file_identity", return_value={}), \
                 patch("tools.typescript_guest.build.Commands.run", side_effect=ValueError("unsupported-resource-identity")) as run, \
                 patch("tools.typescript_guest.build.Compiler") as compiler, \
                 self.assertRaisesRegex(ValueError, "unsupported-resource-identity"):
                build(self.root, output, Path("contracts-tool"), Path("packager"),
                      "https://example.invalid/source", tools=Path(temporary) / "compiler")
            compiler.assert_not_called()
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0], "contracts")
            failure = json.loads((output / "BUILD-FAILED.json").read_text())
            self.assertEqual(failure["stage"], "contracts")
            self.assertFalse((output / "BUILD-COMPLETE.json").exists())

    def test_identity_budget_and_lock_formats_are_closed(self):
        for name, mutate in (
            ("capsule-project.json", lambda value: value.update(formatVersion=True)),
            ("capsule-project.json", lambda value: value.update(extra=1)),
            ("capsule-project.json", lambda value: value.update(name="../escape")),
            ("capsule-project.json", lambda value: value.update(tenant=True)),
            ("capsule-project.json", lambda value: value["limits"].update(cpuFuel=True)),
            ("capsule-project.json", lambda value: value["limits"].update(memoryBytes=2**64)),
            ("capsule-project.json", lambda value: value["limits"].update(wallTimeLimitMillis=None)),
            ("sdk-lock.json", lambda value: value.update(language="rust")),
        ):
            files = dict(self.files)
            value = json.loads(files[name])
            mutate(value)
            files[name] = json.dumps(value).encode()
            with self.subTest(name=name), self.assertRaises(ValueError):
                project.validate(files)

    def test_uncaptured_application_dependency_or_config_overrides_fail_closed(self):
        for name in ("package.json", "src/package-lock.json", "tsconfig.json"):
            files = dict(self.files, **{name: b"{}\n"})
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "reviewed dependency capture"):
                project.validate(files)

    def test_all_current_capability_fixtures_are_editable_typed_projects(self):
        from tools.rust_capsule_build import package_inputs
        from jsonschema import Draft202012Validator
        for name in NAMES:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = sdk_project(Path(temporary) / "project", name)
                files = project.snapshot(root)
                value, _, _ = project.validate(files)
                self.assertEqual(value["limits"]["memoryBytes"], 134217728)
                self.assertEqual(value["limits"]["wallTimeLimitMillis"], 240000 if name == "service" else 120000)
                self.assertEqual(value["tenant"], None if name in {"service", "callee"} else "tests")
                self.assertIn(b"typeof Contract", files["src/main.ts"])
                output = Path(temporary) / "packaged"
                output.mkdir()
                package_inputs(output, value, {"imports": [], "exports": []}, files, b"component")
                metadata = json.loads((output / "capsule.json").read_text())["metadata"]
                schema = json.loads((project.ROOT / "schemas/capsule-manifest.schema.json").read_text())
                Draft202012Validator(schema["properties"]["metadata"]).validate(metadata)
                self.assertEqual("tenant" in metadata, value["tenant"] is not None)


if __name__ == "__main__":
    unittest.main()
