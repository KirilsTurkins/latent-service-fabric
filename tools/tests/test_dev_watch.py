"""Watch state transitions and real identity-scoped Linux build cancellation."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.dev_workflow import build_client, common, paths, process, project, snapshot, state, watch
from tools.tests.test_dev_contracts import descriptor, example_project


class ObserverCadence(unittest.TestCase):
    def test_slow_snapshot_observation_waits_from_completion_before_scanning_again(self):
        clock, scans = [10.0], []
        expected = ("recipe", "source")
        def selection(source):
            scans.append(clock[0])
            clock[0] += 2.0
            return expected
        class Connection:
            def call(self, *args, **kwargs):
                raise AssertionError("unchanged selection cannot cancel a build")
        observer = build_client.Observer(Path.cwd(), expected, Connection(), "a" * 32)
        with patch.object(build_client, "selection", selection), patch.object(build_client.time, "monotonic", side_effect=lambda: clock[0]):
            observer.check()
            clock[0] += 0.01
            observer.check()
            self.assertEqual(scans, [10.0])
            clock[0] = 12.5
            observer.check()
        self.assertEqual(scans, [10.0, 12.5])
        self.assertFalse(observer.superseded)
        self.assertFalse(observer.cancelled)

    def test_slow_unavailable_snapshot_keeps_owned_cancellation_retry_after_cooldown(self):
        clock, scans, calls = [10.0], [], []
        def selection(source):
            scans.append(clock[0])
            clock[0] += 2.0
            raise common.DevError("source-file-unavailable-or-unsafe")
        class Connection:
            def call(self, operation, arguments, **options):
                calls.append((operation, arguments, options))
                clock[0] += 1.0
                return {"accepted": len(calls) > 1}
        observer = build_client.Observer(Path.cwd(), ("recipe", "source"), Connection(), "b" * 32)
        with patch.object(build_client, "selection", selection), patch.object(build_client.time, "monotonic", side_effect=lambda: clock[0]):
            observer.check()
            self.assertTrue(observer.superseded)
            self.assertFalse(observer.cancelled)
            clock[0] += 0.01
            observer.check()
            self.assertEqual(scans, [10.0])
            self.assertEqual(len(calls), 1)
            clock[0] = 13.5
            observer.check()
            self.assertTrue(observer.cancelled)
            clock[0] = 17.0
            observer.check()
        self.assertEqual(scans, [10.0, 13.5, 17.0])
        self.assertEqual(calls, [("cancel-build", {"buildId": "b" * 32, "reason": "superseded"}, {"timeout": 10})] * 2)


class WatchTransitions(unittest.TestCase):
    def test_exact_watch_ids_are_checked_before_start_and_at_every_deployment(self):
        from tools.dev_workflow import cli
        with tempfile.TemporaryDirectory() as directory:
            workspace, source = Path(directory) / "test-sample", Path(directory) / "project"
            paths.new_directory(workspace)
            example_project(source)
            tests = source / "src/tests.json"
            original = tests.read_bytes()
            renamed = original.replace(b"greeting-0", b"greeting-1")
            prior = {"publication": "before"}
            state.atomic(workspace, "watch-deployment.json", prior)
            events, calls = [], []
            checks = iter(range(8))

            class Connection:
                def call(self, operation, arguments, **options):
                    calls.append((operation, arguments))
                    if operation == "status":
                        if next(checks) == 7:
                            raise AssertionError("watch failed to converge")
                        failed = events and events[-1]["event"] == "edit-failed"
                        return {"state": "stopped" if failed else "ready"}
                    if operation == "deploy":
                        return {"publication": "current"}
                    if operation == "test":
                        tests.write_bytes(renamed)
                        return {"passed": True}
                    raise AssertionError(operation)

            args = SimpleNamespace(watch=True, workspace=workspace.name, project=source,
                                   tool_root="tools", test_select=["greeting"])
            with self.assertRaisesRegex(common.DevError, "unknown-test-selection") as unknown:
                cli.foreground_up(args, workspace, Connection())
            self.assertIn("greeting-0", unknown.exception.diagnostics[0]["message"])
            self.assertEqual(calls, [])
            self.assertEqual(state.load(workspace, "watch-deployment.json"), prior)
            builds = []

            def build(*args, **options):
                builds.append(options["selected"])
                return {"built": True}

            with patch.object(watch.time, "sleep"):
                watch.run(workspace, Connection(), source, "tools", build=build,
                          emit=events.append, test_selection=["greeting-0"])
            self.assertEqual(len(builds), 1)
            self.assertEqual([item["event"] for item in events], ["deployed", "post-deploy-tests", "edit-failed"])
            self.assertEqual([call for call in calls if call[0] != "status"],
                             [("deploy", {}), ("test", {"environment": "node", "selection": ["greeting-0"]})])
            self.assertEqual(events[-1]["code"], "unknown-test-selection")
            self.assertIn("greeting-1", events[-1]["diagnostics"][0]["message"])
            self.assertEqual(events[-1]["currentDeployment"], {"publication": "current"})

            def edit_while_building(*args, **options):
                tests.write_bytes(renamed)
                return {"built": True}

            calls.clear()
            tests.write_bytes(original)
            events.clear()
            with patch.object(watch.time, "sleep"):
                watch.run(workspace, Connection(), source, "tools", build=edit_while_building,
                          emit=events.append, test_selection=["greeting-0"])
            self.assertEqual(events[-1]["code"], "unknown-test-selection")
            self.assertEqual({name for name, _ in calls}, {"status"})
            self.assertEqual(state.load(workspace, "watch-deployment.json"), {"publication": "current"})

    def test_failed_foreground_lock_does_not_stop_an_existing_build(self):
        from tools.dev_workflow import cli
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            calls = []
            class Connection:
                config = {"kind": "linux"}
                def call(self, operation, arguments):
                    calls.append(operation)
                    raise AssertionError("no start was dispatched")
            @contextmanager
            def contended(root, name="controller.lock"):
                if name == "controller.lock":
                    raise PermissionError("another build holds this workspace")
                yield
            with patch.object(state, "lock", contended), self.assertRaises(PermissionError):
                cli.foreground_up(SimpleNamespace(watch=False, workspace="test-busy"), workspace, Connection())
            self.assertEqual(calls, [])

    def test_uncertain_dispatched_start_still_requests_owned_cleanup(self):
        from tools.dev_workflow import cli
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            calls, events = [], []
            class Connection:
                config = {"kind": "linux"}
                def call(self, operation, arguments, **options):
                    calls.append(operation)
                    if operation == "up":
                        raise common.DevError("start-response-lost", uncertain=True)
                    return {"state": "stopped", "reaped": True}
            with patch.object(cli, "emit", events.append), self.assertRaises(common.DevError):
                cli.foreground_up(SimpleNamespace(watch=False, workspace="test-uncertain"), workspace, Connection())
            self.assertEqual(calls, ["up", "down"])
            self.assertTrue(events[0]["cleanup"]["reaped"])

    def test_refused_original_recovery_does_not_stop_a_running_workspace(self):
        from tools.dev_workflow import cli

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls = []

            class Connection:
                config = {"kind": "linux"}

                def call(self, operation, arguments, **options):
                    calls.append((operation, arguments))
                    raise common.DevError("workspace-start-installation-state-refused")

            args = cli.parser().parse_args(["dev", "up", "--workspace", "test-recovery", "--original-after-refused-upgrade"])
            with self.assertRaisesRegex(common.DevError, "workspace-start-installation-state-refused"):
                cli.foreground_up(args, root, Connection())
            self.assertEqual(calls, [("up", {"originalAfterRefusedUpgrade": True})])
            args.watch = True
            with self.assertRaisesRegex(common.DevError, "original-runtime-recovery-requires-startup-only"):
                cli.foreground_up(args, root, Connection())
            self.assertEqual(len(calls), 1)

    def test_untrusted_build_is_actionable_before_tools_or_backend_are_used(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace, source = root / "workspace", root / "project"
            paths.new_directory(workspace)
            paths.new_directory(source)
            selected = descriptor()
            paths.write_new(source / "latent.project.json", common.encode(selected))
            class Connection:
                def call(self, *args, **kwargs):
                    raise AssertionError("untrusted project reached the backend")
            for trusted in (None, {"project": str(source), "recipe": "sha256:" + "0" * 64}):
                with self.subTest(trusted=trusted):
                    if trusted is not None:
                        state.atomic(workspace, "trust.json", trusted)
                    with self.assertRaisesRegex(common.DevError, "workspace-recipe-trust-required"):
                        build_client.run(workspace, Connection(), source, None)

    def test_new_edit_cancels_only_the_original_build_identity_once(self):
        calls = []
        class Connection:
            def call(self, operation, arguments, **options):
                calls.append((operation, arguments))
                return {"accepted": True}
        observer = build_client.Observer(Path.cwd(), ("recipe", "old"), Connection(), "a" * 32)
        with patch.object(build_client, "selection", return_value=("recipe", "new")), patch.object(build_client.time, "monotonic", side_effect=[1, 1, 2, 2]):
            observer.check()
            observer.check()
        self.assertTrue(observer.superseded)
        self.assertEqual(calls, [("cancel-build", {"buildId": "a" * 32, "reason": "superseded"})])

    def run_watch(self, *, build_failure=None, test_passed=True, build_only=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "test-watch"
        paths.new_directory(root)
        observations, events = [], []
        selected = ("recipe", "source-a")
        class Connection:
            def call(self, operation, arguments, **options):
                observations.append((operation, arguments))
                if operation == "status":
                    return {"state": "stopped" if len([o for o, _ in observations if o == "status"]) > (1 if build_failure else 2) else "ready"}
                if operation == "deploy":
                    return {"source": selected[1], "publication": "publication-a", "operation": "original-a"}
                if operation == "test":
                    return {"passed": test_passed, "results": [{"id": "focused", "status": "passed" if test_passed else "failed"}]}
                raise AssertionError(operation)
        def build(*args, **kwargs):
            if build_failure:
                raise build_failure
            return {"source": selected[1], "artifacts": {}}
        with patch.object(build_client, "selection", return_value=selected), patch.object(watch.time, "sleep"):
            result = watch.run(root, Connection(), root, "/tools", build=build, emit=events.append,
                               test_selection=[] if build_only else ["focused"], build_only=build_only)
        self.assertEqual(result, {"state": "stopped"})
        return observations, events

    def test_build_only_watch_never_proposes_a_switch_or_runs_deployed_cases(self):
        observations, events = self.run_watch(build_only=True)
        self.assertEqual([name for name, _ in observations], ["status", "status", "status"])
        self.assertEqual([row["event"] for row in events], ["built"])
        self.assertFalse(events[0]["publicationAttempted"])
        self.assertEqual(events[0]["build"]["source"], "source-a")

    def test_focused_post_deploy_failure_is_visible_and_never_rolls_back(self):
        observations, events = self.run_watch(test_passed=False)
        self.assertEqual([name for name, _ in observations], ["status", "status", "deploy", "test", "status"])
        self.assertEqual(observations[3][1], {"environment": "node", "selection": ["focused"]})
        self.assertEqual(events[-1]["event"], "post-deploy-tests")
        self.assertFalse(events[-1]["passed"])
        self.assertFalse(events[-1]["rollbackPerformed"])
        self.assertEqual(events[-1]["currentDeployment"]["publication"], "publication-a")

    def test_superseded_build_cannot_publish_or_run_tests(self):
        observations, events = self.run_watch(build_failure=common.DevError("guest-build-superseded"))
        self.assertTrue(all(name == "status" for name, _ in observations))
        self.assertEqual(events[-1]["event"], "build-superseded")

    def test_uncertain_deployment_stops_watch_without_retry(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        calls = []
        class Connection:
            def call(self, operation, arguments, **options):
                calls.append(operation)
                if operation == "status":
                    return {"state": "ready"}
                raise common.DevError("operation-outcome-uncertain-use-recover", uncertain=True)
        with patch.object(build_client, "selection", return_value=("recipe", "source")), patch.object(watch.time, "sleep"):
            with self.assertRaises(common.DevError) as error:
                watch.run(root, Connection(), root, "/tools", build=lambda *a, **kw: {}, emit=lambda _: None)
        self.assertTrue(error.exception.uncertain)
        self.assertEqual(calls.count("deploy"), 1)

    def test_explicit_trust_change_retries_current_source_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace, source = root / "workspace", root / "source"
            paths.new_directory(workspace)
            paths.new_directory(source)
            trusted = {"project": str(source), "recipe": "recipe"}
            calls, events, attempts = [], [], []
            class Connection:
                def call(self, operation, arguments, **options):
                    calls.append(operation)
                    if operation == "status":
                        count = calls.count("status")
                        if count in {2, 4}:
                            # A later identical atomic rewrite is not another edit.
                            state.atomic(workspace, "trust.json", trusted)
                        return {"state": "stopped" if count >= 6 else "ready"}
                    if operation == "deploy":
                        return {"publication": "reviewed", "source": "source-a"}
                    raise AssertionError(operation)
            def build(*args, **kwargs):
                attempts.append(kwargs["selected"])
                common.require((workspace / "trust.json").exists()
                    and state.load(workspace, "trust.json") == trusted, "workspace-recipe-trust-required")
                return {"source": "source-a"}
            with patch.object(build_client, "selection", return_value=("recipe", "source-a")), patch.object(watch.time, "sleep"):
                watch.run(workspace, Connection(), source, "/tools", build=build, emit=events.append)
            self.assertEqual(attempts, [("recipe", "source-a"), ("recipe", "source-a")])
            self.assertEqual(calls.count("deploy"), 1)
            self.assertEqual(events[0]["code"], "workspace-recipe-trust-required")
            self.assertEqual([item["event"] for item in events],
                             ["edit-failed", "deployed", "post-deploy-tests-not-selected"])

    def test_trust_revoked_after_compile_prevents_deployment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace, source = root / "workspace", root / "source"
            paths.new_directory(workspace)
            paths.new_directory(source)
            state.atomic(workspace, "trust.json", {"project": str(source), "recipe": "recipe"})
            calls, events = [], []
            class Connection:
                def call(self, operation, arguments, **options):
                    calls.append(operation)
                    if operation == "status":
                        return {"state": "ready" if calls.count("status") <= 2 else "stopped"}
                    if operation == "deploy":
                        return {"publication": "must-not-publish"}
                    raise AssertionError(operation)
            def build(*args, **kwargs):
                common.require((workspace / "trust.json").exists(), "workspace-recipe-trust-required")
                (workspace / "trust.json").unlink()
                return {"source": "source-a"}
            with patch.object(build_client, "selection", return_value=("recipe", "source-a")), patch.object(watch.time, "sleep"):
                watch.run(workspace, Connection(), source, "/tools", build=build, emit=events.append)
            self.assertNotIn("deploy", calls)
            self.assertEqual(events[0]["event"], "build-superseded")
            self.assertEqual(events[0]["code"], "guest-build-superseded")


@unittest.skipUnless(sys.platform == "linux", "actual Linux helper ownership")
class BuildCancellation(unittest.TestCase):
    def test_exact_cancellation_and_workspace_stop_reap_real_compiler_descendants(self):
        from tools import build_process
        from tools.build_process_signals import owned_cancellation
        from tools.dev_workflow import build_control
        for reason in ("superseded", "workspace-stopped"):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "source"
                paths.new_directory(source)
                paths.new_directory(source / "src")
                program = b"""import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from tools.build_process import run_bounded_result
from tools.dev_workflow.process import environment
child="import os,time;from pathlib import Path;pending=Path('../live.pending');pending.write_text(str(os.getpid()));pending.replace('../live');time.sleep(60)"
run_bounded_result([sys.executable,'-c',child],cwd=Path.cwd(),env=environment(),timeout_seconds=12,max_output_bytes=1024)
"""
                paths.write_new(source / "src/slow.py", program)
                record, _ = snapshot.observe(source, ["src"])
                paths.write_new(source / "snapshot.json", common.encode(record))
                selected = descriptor()
                python = Path(sys.executable).resolve()
                selected["build"].update(argv=["python", "-I", "slow.py", str(Path.cwd())], timeoutSeconds=12,
                    tools=[{"name": "python", "path": python.name, "version": "3.13.17",
                            "sha256": paths.digest_file(python.parent, python.name, 268435456)[0]}])
                state.atomic(root, "inputs.json", selected)
                script = """import sys
from pathlib import Path
from tools.dev_workflow import build,build_control,common,project,state
root=Path(sys.argv[1]); selected=state.load(root,'inputs.json'); python=Path(sys.executable).resolve()
try:
    with state.lock(root),build_control.session(root,'a'*32) as control:
        build.execute(root,root/'source',selected,python.parent,trusted=project.trust_identity(selected),cli=python,control=control)
except common.DevError as error:
    print(error.code)
"""
                owner = build_process._new_owner()
                with owned_cancellation() as cancellation:
                    try:
                        owner.spawn([str(python), "-c", script, str(root)], Path.cwd(), process.environment(), time.monotonic() + 15)
                        deadline = time.monotonic() + 8
                        while time.monotonic() < deadline:
                            try:
                                active = build_control.status(root)
                            except common.DevError as error:
                                # The helper atomically publishes its live state.
                                # A guarded read may overlap that replacement;
                                # keep polling within the original finite bound.
                                if error.code != "source-changed-during-read":
                                    raise
                                time.sleep(0.02)
                                continue
                            live = root / "builds" / (active.get("attempt") or "absent") / "source/live"
                            # Existence witnesses only the atomically published, complete PID.
                            if live.is_file():
                                break
                            time.sleep(0.02)
                        self.assertTrue(live.is_file(), "the actual compiler did not start")
                        descendant = int(live.read_text())
                        self.assertFalse(build_control.cancel(root, "b" * 32)["accepted"])
                        self.assertEqual(build_control.status(root)["state"], "running")
                        if reason == "workspace-stopped":
                            build_control.stop(root)
                        else:
                            self.assertTrue(build_control.cancel(root, "a" * 32, reason)["accepted"])
                        output, _ = build_process._capture(owner, time.monotonic() + 10, 4096, cancellation)
                        self.assertIn(("guest-build-" + reason).encode(), output)
                        self.assertEqual(build_control.wait_stopped(root)["state"], "reaped")
                        stat = Path(f"/proc/{descendant}/stat")
                        self.assertTrue(not stat.exists() or stat.read_text().rsplit(")", 1)[1].split()[0] in {"Z", "X"})
                    finally:
                        owner.finish(time.monotonic() + 5)
                        owner.close()


if __name__ == "__main__":
    unittest.main()
