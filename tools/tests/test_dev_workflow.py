"""Security and ownership regressions for the standalone development controller."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_workflow import assets, common, paths, process, protocol, snapshot, state


class Documents(unittest.TestCase):
    def test_duplicate_and_unknown_fields_are_rejected(self):
        with self.assertRaisesRegex(common.DevError, "duplicate"):
            common.decode(b'{"a":1,"a":2}')
        with self.assertRaisesRegex(common.DevError, "unknown"):
            common.members({"a": 1, "execute": "bad"}, {"a"})

    def test_link_diagnostic_survives_a_known_build_failure(self):
        request = protocol.request("build", "workspace", {})
        code = "guest-build-failed-last-deployment-retained"
        detail = {"hostAbiProfile": "lsf-host-abi-phase3-v5", "kind": "missing-declared-export",
                  "interface": "outside:weather/reading@1.2.3"}
        for fields in ({}, {"linkDiagnostic": detail}):
            with self.subTest(fields=fields), self.assertRaises(common.DevError) as result:
                protocol.result(protocol.response(request, fields, code=code), request)
            self.assertEqual(result.exception.code, code)
            self.assertFalse(result.exception.uncertain)
            self.assertEqual(result.exception.link_fields(), fields)
        for invalid in ({**detail, "interface": "/tmp/unrelated"}, {**detail, "kind": "unknown"},
                        {**detail, "hostAbiProfile": "../profile"}, {**detail, "log": "extra"}):
            with self.subTest(invalid=invalid), self.assertRaises(common.DevError) as result:
                protocol.result(protocol.response(request, {"linkDiagnostic": invalid}, code=code), request)
            self.assertNotEqual(result.exception.code, code)
            self.assertEqual(result.exception.link_fields(), {})
        with self.assertRaisesRegex(common.DevError, "backend-link-diagnostic-outcome"):
            protocol.result(protocol.response(request, {"linkDiagnostic": detail}, code=code, uncertain=True), request)

    def test_protocol_target_abi_and_response_association(self):
        # The desktop running this test can differ from the Linux helper.
        hello = {**protocol.hello(), "os": "linux", "architecture": "x86_64", "python": "3.13.17"}
        protocol.negotiate(hello)
        for changed in ({"hostAbi": "old"}, {"architecture": "aarch64"}, {"features": []},
                        {"python": "3.13.16"}, {"python": "3.12.3"}):
            with self.assertRaises(common.DevError):
                protocol.negotiate({**hello, **changed})
        request = protocol.request("status", "workspace", {})
        response = protocol.response(request, {"state": "stopped"})
        self.assertEqual(protocol.result(response, request), {"state": "stopped"})
        with self.assertRaises(common.DevError):
            protocol.result(response, {**request, "requestId": "0" * 32})

    def test_installer_host_requirements_survive_the_existing_wire_format(self):
        request = protocol.request("up", "workspace", {})
        cases = {
            "supported-distribution-is-ubuntu-24.04": "supported-distribution-is-ubuntu-24-04",
            "kernel-6.8-or-newer-required": "kernel-6-8-or-newer-required",
            "glibc-2.39-or-newer-required": "glibc-2-39-or-newer-required",
            "python-3.12-or-newer-required": "python-3-12-or-newer-required",
            "cpu-sse2-required": "cpu-sse2-required",
            "unreviewed.1": "native-installer-input-or-host-check-failed",
            "failed at /private/input": "native-installer-input-or-host-check-failed",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                reply = protocol.response(request, {}, code=protocol.installer_error_code(message))
                with self.assertRaises(common.DevError) as refused:
                    protocol.result(reply, request)
                self.assertEqual(refused.exception.code, expected)
                self.assertFalse(refused.exception.uncertain)

    def test_unknown_remote_outcome_is_not_success(self):
        request = protocol.request("up", "workspace", {})
        with self.assertRaises(common.DevError) as result:
            protocol.result(protocol.response(request, {}, code="transport-lost", uncertain=True), request)
        self.assertTrue(result.exception.uncertain)


class RuntimeInstallOptions(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.verifier_digest = "sha256:" + "a" * 64
        self.inputs = {
            "schemaVersion": "latent.dev.install-inputs.v1", "version": "0.1.0-test.2",
            "releaseDirectory": str(self.root / "release"), "publisherPolicy": str(self.root / "policy.json"),
            "trustedRoot": str(self.root / "roots.jsonl"), "verifier": str(self.root / "gh"),
            "verifierSha256": self.verifier_digest, "port": 18080, "profile": "local-experimental-v1",
            "allowCandidate": False, "consent": True,
        }

    def test_explicit_upgrade_and_resume_survive_the_offline_transfer(self):
        options = {"upgrade": True, "resume": True, "approveCompilerSha256": "b" * 64}
        with (patch.object(assets, "transfer", return_value={"directory": "/workspace/bundle"}),
              patch.object(paths, "digest_file", return_value=(self.verifier_digest, 1))):
            ordinary = assets.install_inputs(object(), self.inputs)
            upgraded = assets.install_inputs(object(), {**self.inputs, **options})
        self.assertEqual(upgraded, {**ordinary, **options})

    def test_invalid_upgrade_controls_are_rejected_before_backend_transfer(self):
        for options in ({"upgrade": "true"}, {"resume": 1}, {"approveCompilerSha256": "a" * 64},
                        {"upgrade": True, "approveCompilerSha256": "invalid"}):
            with self.subTest(options=options), patch.object(assets, "transfer") as transfer:
                with self.assertRaises(common.DevError):
                    assets.install_inputs(object(), {**self.inputs, **options})
                transfer.assert_not_called()


class BundleCachePublication(unittest.TestCase):
    def test_interrupted_deep_template_retries_as_one_complete_bundle(self):
        import zipfile
        from tools.dev_workflow import bundle

        parent = Path(tempfile.gettempdir()).resolve()
        with tempfile.TemporaryDirectory(dir=paths.filesystem_path(parent)) as temporary:
            work = parent / Path(temporary).name
            cache = work / "bundles"
            paths.new_directory(cache)
            nested = "/".join(["templates", "go", "greeting", *["generated-sources" * 3] * 4, "greeting.go"])
            files = {"licenses/terms.txt": b"license", "sbom.json": b"{}", nested: b"package greeting"}
            archive = work / "go.zip"
            with zipfile.ZipFile(archive, "x") as zipped:
                for name, payload in files.items():
                    zipped.writestr(name, payload)
            raw = archive.read_bytes()
            selected = {
                "schemaVersion": "latent.dev.bundle.v1", "version": "0.1.0-alpha.5",
                "sourceCommit": "a" * 40, "target": "linux-x86_64", "hostAbi": common.HOST_ABI,
                "protocol": common.PROTOCOL, "licenses": ["licenses/terms.txt"], "sbom": "sbom.json",
                "archive": {"name": archive.name, "size": len(raw), "sha256": common.digest(raw)},
                "files": [{"path": name, "size": len(data), "sha256": common.digest(data), "executable": False}
                          for name, data in files.items()]}
            destination = cache / selected["archive"]["sha256"][7:]
            self.assertGreater(len(str(destination / nested)), 260)
            extract = bundle.extract

            def interrupt(source, manifest, staged):
                def check():
                    if paths.filesystem_path(staged / "licenses/terms.txt").is_file():
                        raise InterruptedError("copy interrupted")
                extract(source, manifest, staged, check=check)

            with patch.object(bundle, "extract", interrupt), self.assertRaises(InterruptedError):
                bundle.publish_cache(work, selected, destination)
            self.assertEqual(list(cache.iterdir()), [])
            bundle.publish_cache(work, selected, destination)
            bundle.verify_cache(destination, selected)
            self.assertEqual(paths.read(destination, nested), files[nested])
            self.assertEqual(list(cache.iterdir()), [destination])


class SourceSnapshots(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def write(self, name, raw=b"source\r\n"):
        (self.root / name).parent.mkdir(exist_ok=True, parents=True)
        (self.root / name).write_bytes(raw)

    def test_exact_bytes_unicode_spaces_exclusions_and_deletions(self):
        self.write("src/hello caf\u00e9.txt")
        self.write("src/.env", b"must-not-transfer")
        self.write("src/.git/config", b"must-not-transfer")
        self.write("src/output/file", b"generated")
        self.write("src/deleted.txt")
        first, content = snapshot.observe(self.root, ["src"], ("src/output",))
        self.assertEqual(set(content), {"src/hello caf\u00e9.txt", "src/deleted.txt"})
        self.assertEqual(content["src/hello caf\u00e9.txt"], b"source\r\n")
        (self.root / "src/deleted.txt").unlink()
        second, content = snapshot.observe(self.root, ["src"], ("src/output",))
        self.assertNotEqual(first["identity"], second["identity"])
        target = self.root / "snapshot"
        snapshot.materialize(target, second, content)
        self.assertEqual((target / "src/hello caf\u00e9.txt").read_bytes(), b"source\r\n")
        self.assertFalse((target / "src/deleted.txt").exists())

    def test_traversal_windows_devices_and_aliases(self):
        for name in ("../secret", "/abs", "C:/secret", "a\\b", "a//b", "a.", "NUL.txt", "x:y", "COM1"):
            with self.subTest(name=name), self.assertRaises(common.DevError):
                paths.relative(name)
        self.assertEqual(paths.alias("caf\u00e9"), paths.alias("cafe\u0301"))

    def test_unicode_collision_rejected(self):
        self.write("src/caf\u00e9")
        self.write("src/cafe\u0301")
        with self.assertRaisesRegex(common.DevError, "collision"):
            snapshot.observe(self.root, ["src"])

    def test_links_and_hardlinks_rejected(self):
        self.write("input")
        os.link(self.root / "input", self.root / "hardlink")
        with self.assertRaises(common.DevError):
            snapshot.observe(self.root, ["input"])

    @unittest.skipUnless(os.name == "posix", "POSIX atomic replacement retires the opened inode")
    def test_atomic_replacement_before_fstat_rejects_retired_reader_as_source_change(self):
        self.write("input", b"original")
        self.write("replacement", b"current")
        original_open = os.open
        def replace_after_open(name, *args, **kwargs):
            descriptor = original_open(name, *args, **kwargs)
            if name == "input" and "dir_fd" in kwargs:
                os.replace(self.root / "replacement", self.root / "input")
                self.assertEqual(os.fstat(descriptor).st_nlink, 0)
            return descriptor
        with patch.object(paths.os, "open", replace_after_open):
            with self.assertRaisesRegex(common.DevError, "^source-changed-during-read$"):
                paths.read(self.root, "input")
        self.assertEqual(paths.read(self.root, "input"), b"current")
        os.link(self.root / "input", self.root / "hardlink")
        with self.assertRaisesRegex(common.DevError, "^single-link-regular-file-required$"):
            paths.read(self.root, "input")

    def test_changed_transfer_is_not_coherent(self):
        self.write("input")
        original = paths.read
        count = 0
        def changing(*args, **kwargs):
            nonlocal count
            count += 1
            result = original(*args, **kwargs)
            if count == 1:
                self.write("input", b"new revision")
            return result
        with patch.object(paths, "read", changing), self.assertRaisesRegex(common.DevError, "changed"):
            snapshot.observe(self.root, ["input"])

    def test_tampered_snapshot_is_rejected_before_writes(self):
        self.write("input")
        record, content = snapshot.observe(self.root, ["input"])
        target = self.root / "snapshot"
        with self.assertRaises(common.DevError):
            snapshot.materialize(target, record, {"input": b"wrong"})
        self.assertFalse(target.exists())

    def test_private_state_and_competing_controller(self):
        paths.private_root(self.root)
        workspace = state.workspace(self.root, "first", create=True)
        with state.lock(workspace):
            with self.assertRaises((OSError, common.DevError)):
                with state.lock(workspace):
                    self.fail("competing lock acquired")
        state.atomic(workspace, "result.json", {"state": "stopped"})
        self.assertEqual(state.load(workspace, "result.json"), {"state": "stopped"})

    @unittest.skipUnless(os.name == "nt", "Windows DACL enforcement")
    def test_private_state_rejects_access_for_unrelated_users(self):
        paths.private_root(self.root)
        icacls = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
        result = process.run([str(icacls), str(self.root), "/grant", "*S-1-1-0:(OI)(CI)R"], self.root)
        self.assertEqual(result.returncode, 0)
        with self.assertRaisesRegex(common.DevError, "acl-too-broad"):
            paths.private_root(self.root)


class OwnedCommands(unittest.TestCase):
    def test_runtime_status_is_a_scoped_read_on_the_confirmed_deployment(self):
        from unittest.mock import Mock
        from tools.dev_workflow import workflow_status as status, cli
        self.assertTrue(cli.parser().parse_args(["dev", "status", "--workspace", "app", "--runtime"]).runtime)
        counters = dict.fromkeys(("sessions", "occupied_session_slots", "runtime_roots", "outstanding_ledgers"), "1")
        counters.update(session_limit="4", live_children="0", delegated_memory_bytes="0",
                        retired_sessions_with_resources="0",
                        session_memory_available="0", foreign_payload="private")
        for resource in status.RESOURCES:
            for suffix in ("", "_max_root_peak", "_limit_sum", "_full_roots"):
                counters["runtime_" + resource + suffix] = "1"
        revision = {"deploymentId": "app", "routeGeneration": "2", "componentDigest": "component",
                    "publicationId": "pub"}
        page = {"executionPermission": False, "nodeUsage": None, "revision": revision,
                "tenantUsage": {"scope": "tenant", "counters": counters, "unavailable": []}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client = Mock()
            client.config = root / "operator.json"
            client.config.write_bytes(b"{}")
            client.call.return_value = {"category": "success", "outcomeKnown": True, "data": page}
            target = {"deployment": "app", "generation": "2", "publication": "pub", "componentDigest": "component"}
            state.atomic(root, "last-deployment.json", target)
            result = status.runtime_usage(root, client)
            client.call.assert_called_once_with("capability", "list", "--deployment", "app", "--page-size", "1",
                                                timeout=5)
            self.assertNotIn(b"private", common.encode(result))
            self.assertIsNone(result["memory"])
            self.assertIsNone(result["events"]["retired"])
            self.assertEqual(result["resources"]["tasks"]["fullRoots"], "1")
            empty = dict.fromkeys(counters, "0")
            empty.update(session_limit="4", session_memory_available="1", session_native_reserved_bytes="0",
                         session_native_confirmed_bytes="0", session_runtime_peak_sum_bytes="0",
                         session_pending_growth_bytes="0")
            with patch.object(status.time, "sleep") as pause, patch.dict(counters):
                pause.side_effect = lambda _: counters.update(empty)
                done = status.runtime_usage(root, client, wait_idle=True)
                self.assertEqual((done["outcome"], done["observations"]), ("tenant-sessions-idle", 2))
                pause.side_effect = None
                counters["outstanding_ledgers"] = "1"
                with self.assertRaisesRegex(common.DevError, "still-busy"):
                    status.runtime_usage(root, client, wait_idle=True)
                del counters["outstanding_ledgers"]
                with self.assertRaisesRegex(common.DevError, "ledgers-unavailable"):
                    status.runtime_usage(root, client, wait_idle=True)
                counters.update(empty)
                counters["occupied_session_slots"] = "1"
                with self.assertRaisesRegex(common.DevError, "still-busy"):
                    status.runtime_usage(root, client, wait_idle=True)
                counters.update(empty, session_memory_available="0")
                with self.assertRaisesRegex(common.DevError, "memory-unavailable"):
                    status.runtime_usage(root, client, wait_idle=True)
                counters.update(empty, session_native_reserved_bytes="32")
                with self.assertRaisesRegex(common.DevError, "still-busy"):
                    status.runtime_usage(root, client, wait_idle=True)
            for row, key, wrong in ((page, "executionPermission", True), (page, "nodeUsage", {}),
                                    (revision, "routeGeneration", "3"), (revision, "componentDigest", "other"),
                                    (revision, "publicationId", "old"), (counters, "runtime_tasks", "-1"),
                                    (counters, "session_memory_available", "1")):
                with patch.dict(row, {key: wrong}), self.assertRaises(common.DevError):
                    status.runtime_usage(root, client)

            def changed(*args, **kwargs):
                state.atomic(root, "last-deployment.json", {**target, "generation": "3"})
                return {"category": "success", "outcomeKnown": True, "data": page}

            client.call.side_effect = changed
            with self.assertRaisesRegex(common.DevError, "workspace-changed"):
                status.runtime_usage(root, client)

    def test_runtime_idle_dispatch_passes_a_bounded_deadline_to_the_pinned_client(self):
        from tools.dev_workflow import helper, protocol, service, workflow_status
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = state.workspace(root, "sample", create=True)
            reader = object()
            with patch.object(helper, "root_directory", return_value=root), \
                    patch.object(service, "request", return_value={"state": "ready"}), \
                    patch.object(helper, "client", return_value=(reader, None)) as client, \
                    patch.object(workflow_status, "runtime_usage", return_value={"roots": "0"}) as observe:
                before = helper.time.monotonic()
                request = protocol.request("status", workspace.name, {"runtime": True, "waitIdle": True})
                self.assertEqual(helper.dispatch(request), {"roots": "0"})
                deadline = client.call_args.kwargs["deadline"]
                self.assertLessEqual(before + 12, deadline)
                self.assertLessEqual(deadline, helper.time.monotonic() + 12)
                observe.assert_called_once_with(workspace, reader, wait_idle=True)

    @unittest.skipUnless(sys.platform == "linux", "Linux supervisor socket ownership")
    def test_status_queued_during_shutdown_reads_confirmed_cleanup_after_socket_reset(self):
        from concurrent.futures import ThreadPoolExecutor
        import socket
        from tools.dev_workflow import helper, service
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = state.workspace(root, "test-shutdown", create=True)
            ready = {"state": "ready", "guestInstance": service.guest_instance()}
            stopped = {**ready, "state": "stopped", "reaped": True, "cleanShutdown": True, "dataRetained": True}
            state.atomic(workspace, "lifecycle.json", ready)
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(service.socket_path(workspace)))
                server.listen(1)
                server.settimeout(5)
                def shutdown():
                    connection, _ = server.accept()
                    with connection:
                        connection.settimeout(5)
                        # A queued request remains unread when the supervisor
                        # closes after committing a different client's down.
                        self.assertTrue(connection.recv(4096, socket.MSG_PEEK))
                        state.atomic(workspace, "lifecycle.json", stopped)
                with ThreadPoolExecutor(max_workers=1) as executor:
                    closed = executor.submit(shutdown)
                    with patch.object(helper, "root_directory", return_value=root), \
                            patch.object(service, "request", wraps=service.request) as requested:
                        result = helper.dispatch(protocol.request("status", workspace.name, {}))
                    closed.result(timeout=5)
            self.assertEqual({key: result[key] for key in stopped}, stopped)
            self.assertEqual(result["workflow"]["buildProcess"], {"state": "idle"})
            requested.assert_called_once_with(workspace, "status")

    @unittest.skipUnless(sys.platform == "linux", "Linux supervisor lifecycle ownership")
    def test_closed_supervisor_transport_never_replays_or_assumes_cleanup(self):
        from tools.dev_workflow import helper, service
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = state.workspace(root, "test-disconnect", create=True)
            ready = {"state": "ready", "guestInstance": service.guest_instance()}
            for operation in ("status", "logs", "down"):
                for failure in (ConnectionResetError, BrokenPipeError):
                    for confirmed in (False, True):
                        with self.subTest(operation=operation, failure=failure, confirmed=confirmed):
                            prior = {**ready, "state": "stopped", "reaped": True} if confirmed else ready
                            state.atomic(workspace, "lifecycle.json", prior)
                            with patch.object(helper, "root_directory", return_value=root), \
                                    patch.object(service, "request", side_effect=failure()) as requested:
                                if confirmed:
                                    result = helper.dispatch(protocol.request(operation, workspace.name, {}))
                                    self.assertEqual(result["state"], "stopped")
                                    self.assertTrue(result["reaped"])
                                else:
                                    with self.assertRaisesRegex(common.DevError, "cleanup-unknown") as failed:
                                        helper.dispatch(protocol.request(operation, workspace.name, {}))
                                    self.assertTrue(failed.exception.uncertain)
                            requested.assert_called_once_with(workspace, operation)
                            self.assertEqual(state.load(workspace, "lifecycle.json"), prior)

    @unittest.skipUnless(sys.platform == "linux", "Linux guest namespace ownership")
    def test_restart_confirms_reaping_without_claiming_clean_shutdown(self):
        from tools.dev_workflow import service
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths.new_directory(root / "runtime")
            previous = {"bootId": "previous", "pidNamespace": "old", "initStartTicks": "1"}
            state.atomic(root, "lifecycle.json", {"state": "ready", "guestInstance": previous})
            with patch.object(service, "guest_instance", return_value=previous):
                with self.assertRaisesRegex(common.DevError, "cleanup-unknown"):
                    service.disconnected(root)
            result = service.disconnected(root)
            self.assertEqual(result["state"], "stopped")
            self.assertTrue(result["reaped"])
            self.assertFalse(result["cleanShutdown"])
            self.assertEqual(service.disconnected(root), result)

    def test_stdin_and_nonzero_result_reap(self):
        result = process.run([sys.executable, "-I", "-c",
                              "import sys; print(sys.stdin.read()); sys.exit(3)"], Path.cwd(), stdin=b"private input")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stdout.strip(), b"private input")

    def test_output_flood_and_deadline_are_finite(self):
        for command, options in (("print('x'*65536)", {"maximum": 1024}),
                                 ("import time; time.sleep(30)", {"timeout": 0.2})):
            with self.assertRaises(common.DevError):
                process.run([sys.executable, "-I", "-c", command], Path.cwd(), **options)

    def test_no_ambient_credentials(self):
        with patch.dict(os.environ, {"AWS_SECRET_ACCESS_KEY": "secret", "GH_TOKEN": "secret",
                                     "SSH_AUTH_SOCK": "socket", "PYTHONPATH": "injection"}):
            self.assertTrue({"AWS_SECRET_ACCESS_KEY", "GH_TOKEN", "SSH_AUTH_SOCK", "PYTHONPATH"}
                            .isdisjoint(process.environment()))

    @unittest.skipUnless(sys.platform == "linux", "Linux supervisor pipe ownership")
    def test_live_node_output_drains_flood_redacts_before_retention_and_requires_complete_status(self):
        from tools.dev_workflow.node_output import NodeOutput
        command = "import sys; print('x'*20000); print('private-token'); print('y'*500000); print('{\\\"schemaVersion\\\":\\\"latent.standalone.status.v1\\\",\\\"event\\\":\\\"stopped\\\",\\\"clean\\\":true}'); sys.stdout.flush()"
        child = subprocess.Popen([sys.executable, "-I", "-c", command], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            output = NodeOutput(child, ["private-token"])
            self.assertEqual(child.wait(timeout=10), 0)
            output.finish()
            self.assertTrue(output.clean_stop)
            self.assertNotIn("private-token", output.logs())
            self.assertLessEqual(len(output.logs().encode()), common.MAX_LOG)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            child.stdout.close()
            child.stderr.close()


class ForegroundOwnership(unittest.TestCase):
    def test_idle_foreground_releases_command_lock_and_obeys_down(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from tools.dev_workflow import cli, foreground
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls = []
            class Connection:
                def call(self, operation, arguments, **options):
                    if operation == "up":
                        if options != {"timeout": common.MAX_START_SECONDS + 15}:
                            raise AssertionError("foreground startup must preserve the transport cleanup allowance")
                    calls.append(operation)
                    if operation == "status":
                        with state.lock(root):
                            pass
                    return {"state": "ready" if operation == "up" else "stopped", "reaped": True}
            args = SimpleNamespace(workspace="test", watch=False)
            with patch.object(foreground, "lease", return_value=nullcontext(lambda: None)), patch.object(cli, "emit"):
                result = cli.foreground_up(args, root, Connection())
            self.assertEqual(result["state"], "stopped")
            self.assertEqual(calls, ["up", "status", "down"])
            with state.lock(root, "foreground.lock"):
                pass


class WorkspaceStatePreparation(unittest.TestCase):
    def test_explicit_state_root_preparation_uses_the_named_runtime_lifecycle(self):
        from unittest.mock import Mock
        from tools.dev_workflow import cli

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            connection = Mock()
            connection.call.return_value = {"createdStoreRoot": True, "createdCheckpointRoot": True}
            arguments = cli.parser().parse_args(["--state-root", str(root), "dev", "prepare-state-roots",
                                                "--workspace", "test-stateful"])
            with patch.object(cli, "_backend", return_value=(root, connection)) as selected:
                result = cli.dispatch(arguments)
            selected.assert_called_once_with(root, "test-stateful", allow_pending=False)
            connection.call.assert_called_once_with("install", {"prepareStateRoots": True}, timeout=180)
            self.assertTrue(result["createdStoreRoot"])


class DevcontainerOwnership(unittest.TestCase):
    def fixture(self, root):
        from tools.dev_workflow import devcontainer
        cache = root / ("a" * 64)
        cache.mkdir(mode=0o700)
        entries = []
        for name in ("bin/latent-dev", "bin/latent-portable-test-host", "bin/_internal/library.so", "helper.pyz",
                     "python-inventory.json", "build-provenance.json", "licenses/terms.txt", "sbom.spdx.json"):
            path = cache / name
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = ("public test bytes: " + name).encode()
            path.write_bytes(raw)
            entries.append({"path": name, "sha256": common.digest(raw), "size": len(raw), "executable": name.startswith("bin/")})
        selected = {"schemaVersion": "latent.dev.bundle.v1", "version": "0.1.0-alpha.4", "sourceCommit": "b" * 40,
            "target": "linux-x86_64", "hostAbi": common.HOST_ABI, "protocol": common.PROTOCOL,
            "archive": {"name": "fixture.zip", "sha256": "sha256:" + cache.name, "size": 1}, "files": entries,
            "licenses": ["licenses/terms.txt"], "sbom": "sbom.spdx.json"}
        (cache / "verified-bundle.json").write_bytes(common.encode(selected))
        project = root / "project with spaces"
        project.mkdir(mode=0o700)
        return devcontainer, cache, project

    def test_container_generation_requires_consent_and_preserves_existing_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            module, cache, project = self.fixture(Path(temporary))
            with self.assertRaisesRegex(common.DevError, "consent-required"):
                module.generate(project, cache, consent=False)
            self.assertFalse((project / ".devcontainer").exists())
            (project / ".devcontainer").mkdir()
            selected = project / ".devcontainer/devcontainer.json"
            selected.write_bytes(b"existing user configuration")
            with self.assertRaisesRegex(common.DevError, "existing-devcontainer-preserved"):
                module.generate(project, cache, consent=True)
            self.assertEqual(selected.read_bytes(), b"existing user configuration")

    def test_container_generation_copies_only_verified_bytes_and_executes_no_commands(self):
        import json
        with tempfile.TemporaryDirectory() as temporary:
            module, cache, project = self.fixture(Path(temporary))
            (cache / ".env").write_bytes(b"private-unlisted-fixture")
            with patch.object(subprocess, "run", side_effect=AssertionError("generation must not execute a command")):
                result = module.generate(project, cache, consent=True)
            directory = project / ".devcontainer"
            config = json.loads((directory / "devcontainer.json").read_bytes())
            self.assertEqual(result["state"], "prepared")
            self.assertFalse(result["automaticExecution"])
            self.assertFalse((directory / "verified/.env").exists())
            self.assertEqual((directory / "verified/bin/_internal/library.so").read_bytes(),
                             (cache / "bin/_internal/library.so").read_bytes())
            self.assertNotIn("--privileged", config["runArgs"])
            self.assertIn("--cap-drop=ALL", config["runArgs"])
            self.assertFalse(any("socket" in mount or "source=/," in mount for mount in config["mounts"]))
            self.assertFalse(any(key.endswith("Command") for key in config))
            self.assertEqual(config["userEnvProbe"], "none")
            self.assertEqual(config["containerEnv"]["SSH_AUTH_SOCK"], "/dev/null")
            self.assertEqual(config["forwardPorts"], [])
            self.assertEqual((directory / ".gitignore").read_bytes(), b"/*\n!/.gitignore\n")

    def test_generated_tools_and_container_ownership_never_enter_guest_source_snapshots(self):
        with tempfile.TemporaryDirectory() as temporary:
            module, cache, project = self.fixture(Path(temporary))
            module.generate(project, cache, consent=True)
            (project / "src").mkdir()
            (project / "src/main.txt").write_bytes(b"capsule source\r\n")
            record, content = snapshot.observe(project, ["src", ".devcontainer"])
            self.assertEqual([entry["path"] for entry in record["files"]], ["src/main.txt"])
            self.assertEqual(content, {"src/main.txt": b"capsule source\r\n"})

    def test_container_generation_rejects_tampering_before_writing_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            module, cache, project = self.fixture(Path(temporary))
            (cache / "bin/latent-dev").write_bytes(b"untrusted executable")
            with self.assertRaisesRegex(common.DevError, "verified-bundle-cache-changed"):
                module.generate(project, cache, consent=True)
            self.assertFalse((project / ".devcontainer").exists())

    def test_changed_cache_during_copy_retains_incomplete_owner_without_runnable_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            module, cache, project = self.fixture(Path(temporary))
            verify = module.bundle.verify_cache
            def changed(*args, **kwargs):
                verify(*args, **kwargs)
                (cache / "bin/latent-dev").write_bytes(b"changed after first verification")
            with patch.object(module.bundle, "verify_cache", side_effect=changed):
                with self.assertRaisesRegex(common.DevError, "devcontainer-bundle-changed"):
                    module.generate(project, cache, consent=True)
            self.assertEqual(state.load(project / ".devcontainer", "ownership.json")["state"], "preparing")
            self.assertFalse((project / ".devcontainer/devcontainer.json").exists())
            self.assertFalse((project / ".devcontainer/Dockerfile").exists())


if __name__ == "__main__":
    unittest.main()


class RouteResponseObservations(unittest.TestCase):
    def test_empty_reply_keeps_original_failure_and_records_only_finite_status(self):
        from tools.dev_workflow.client import Client
        observations = []
        client = Client(Path("latent"), Path("private-config"), Path("."), observer=observations.append)
        with patch("tools.dev_workflow.client.process.run", return_value=subprocess.CompletedProcess([], 101, b"", b"private token")) as invoked:
            with self.assertRaisesRegex(common.DevError, "document-byte-limit"):
                client.call("trigger", "apply", "secret-argument")
        self.assertEqual(invoked.call_count, 1)
        self.assertEqual(observations[0]["exitStatus"], 101)
        self.assertEqual(observations[0]["stdoutBytes"], 0)
        self.assertEqual(observations[0]["stderrBytes"], 13)
        self.assertEqual(observations[0]["validationCode"], "document-byte-limit")
        self.assertNotIn("private token", str(observations))
        self.assertNotIn("secret-argument", str(observations))
        self.assertEqual(client.failed_call, observations[0])

    def test_declared_refusal_keeps_original_result_and_closed_public_code(self):
        from tools.dev_workflow.client import Client
        observations = []
        client = Client(Path("latent"), Path("private-config"), Path("."), observer=observations.append)
        value = {"schemaVersion": "latent.cli.result.v1", "category": "platform-failure",
            "command": "trigger delete", "outcomeKnown": True, "requestDispatched": True,
            "data": {}, "error": {"code": "permission-denied", "message": "private payload", "grpcCode": "permission-denied"}}
        with patch("tools.dev_workflow.client.process.run", return_value=subprocess.CompletedProcess([], 4, common.encode(value), b"")) as invoked:
            self.assertEqual(client.call("trigger", "delete", "private-id"), value)
        self.assertEqual(invoked.call_count, 1)
        self.assertEqual(observations[0]["publicCode"], "permission-denied")
        self.assertEqual(observations[0]["validationCode"], None)
        self.assertNotIn("private payload", str(observations))
        self.assertNotIn("private-id", str(observations))
        self.assertEqual(client.failed_call, observations[0])

    def test_oversized_reply_preserves_one_mib_rejection_without_recording_bytes(self):
        from tools.dev_workflow.client import Client
        observations = []
        client = Client(Path("latent"), Path("private-config"), Path("."), observer=observations.append)
        raw = b"x" * 1048577
        with patch("tools.dev_workflow.client.process.run", return_value=subprocess.CompletedProcess([], 0, raw, b"")) as invoked:
            with self.assertRaisesRegex(common.DevError, "document-byte-limit"):
                client.call("trigger", "operation", "private-id")
        self.assertEqual(invoked.call_count, 1)
        self.assertEqual(invoked.call_args.kwargs["maximum"], 1048576)
        self.assertEqual(observations[0]["stdoutBytes"], len(raw))
        self.assertLess(len(str(observations)), 1024)

    def test_observation_write_failure_never_replaces_original_response_error(self):
        from tools.dev_workflow.client import Client
        def failed_write(_value):
            raise OSError("private output")
        client = Client(Path("latent"), Path("private-config"), Path("."), observer=failed_write)
        with patch("tools.dev_workflow.client.process.run", return_value=subprocess.CompletedProcess([], 101, b"", b"")) as invoked:
            with self.assertRaisesRegex(common.DevError, "document-byte-limit"):
                client.call("trigger", "apply", "private-id")
        self.assertEqual(invoked.call_count, 1)
        self.assertTrue(client.observation_failed)
        self.assertEqual(client.failed_call["validationCode"], "document-byte-limit")
