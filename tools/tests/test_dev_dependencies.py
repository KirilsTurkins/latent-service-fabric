"""Real captured dependency bytes stay bound to approval, watch and build reuse."""
from __future__ import annotations

import base64
import copy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools.application_dependencies import MANIFEST, LOCK, capture
from tools.application_dependency_store import Store
from tools.build_dev_frontend import helper as helper_archive
from tools.build_snapshot import canonical
from tools.dev_workflow import build, common, dependencies, paths, project, snapshot, state
from tools.tests.test_dev_contracts import descriptor


class DependencyWorkflow(unittest.TestCase):
    def test_warm_sample_requires_another_invocation_of_same_signed_component(self):
        from tools.dev_node_application_probe import runtime_costs
        build = {'source': 'source', 'component': 'component'}
        first = {'selection': ['hello'], 'passed': True, 'environment': 'node',
                 'cleanup': 'invocation-results-received-node-retained', 'pendingOperation': None,
                 'identity': {'source': 'source', 'artifacts': {'component': 'component'}, 'testSigning': {'id': 1}},
                 'results': [{'id': 'hello', 'status': 'passed', 'activationId': 'one', 'targetMatches': True,
                              'outcomeKnown': True, 'category': 'success', 'inputSha256': 'i', 'payloadSha256': 'o',
                              'resolvedRevision': {'id': 1}}], 'invocationClientMicros': {'hello': 42}}
        first['results'][0]['consumption'] = {'cpuFuel': '23', 'peakMemoryBytes': '1234',
            'wallTimeMicros': '17', 'childCalls': '0', 'outboundRequests': '0'}
        repeated = copy.deepcopy(first)
        usage = {'rssBytes': 1024, 'peakRssBytes': 2048, 'threads': 7}
        def measure():
            return runtime_costs(build, {'deployMicros': 10}, first, repeated, usage, usage)
        with self.assertRaisesRegex(common.DevError, 'warm-invocation-mismatch'):
            measure()
        repeated['results'][0]['activationId'] = 'two'
        self.assertEqual(measure()['warmRssBytes'], 1024)
        used = repeated['results'][0]['consumption']
        used['cpuFuel'] = '31'
        self.assertEqual(measure()['firstConsumption']['cpuFuel'], 23)
        self.assertEqual(measure()['warmConsumption']['cpuFuel'], 31)
        with patch.dict(used, childCalls='1'), \
                self.assertRaisesRegex(common.DevError, 'unexpected-dependency-invocation'):
            measure()
        with patch.dict(used, cpuFuel='-1'), \
                self.assertRaisesRegex(common.DevError, 'invocation-consumption-unavailable'):
            measure()
        repeated['identity']['artifacts']['component'] = 'unreviewed'
        with self.assertRaisesRegex(common.DevError, 'runtime-target-mismatch'):
            measure()
        from tools.dev_node_application_probe import failed_invocation
        fault = {'status': 'failed', 'platformCode': 'guest-trap', 'guestTrapCode': 'guest-trap',
                 'guestTrapKind': 'unreachable-code', 'message': 'private',
                 'consumption': {'cpuFuel': '32', 'private': '10', 'childCalls': '4294967296'}}
        self.assertEqual(failed_invocation({'results': [first['results'][0], fault]}),
                         {'code': 'guest-trap', 'guestTrapCode': 'guest-trap', 'guestTrapKind': 'unreachable-code',
                          'consumption': {'cpuFuel': '32'}})

    def test_usage_observes_only_a_live_owned_process(self):
        from tools.dev_workflow.service import node_usage, resident_pages
        from unittest.mock import Mock, mock_open
        owner = Mock()
        owner.process.pid = os.getpid()
        owner.exited.return_value = False
        data = b'Name:\tprivate\nVmRSS:\t100 kB\nVmHWM:\t144 kB\nThreads:\t6\n'
        with patch.object(Path, 'open', mock_open(read_data=data)):
            self.assertEqual(node_usage(owner), {'rssBytes': 102400, 'peakRssBytes': 147456, 'threads': 6})
            owner.exited.side_effect = [False, True]
            self.assertEqual(node_usage(owner), {})
        owner.exited.side_effect = None
        rollup = (b'01234-56789 ---p 0 00:00 0 [rollup]\nRss: 100 kB\nPss: 80 kB\n'
                  b'Anonymous: 48 kB\nPrivate_Clean: 12 kB\nPrivate_Dirty: 48 kB\n'
                  b'Shared_Clean: 35 kB\nShared_Dirty: 5 kB\nSwap: 0 kB\n')
        expected = dict(residentBytes=102400, proportionalBytes=81920, anonymousBytes=49152,
                        privateBytes=61440, sharedBytes=40960, swapBytes=0)
        with patch.object(Path, 'open', side_effect=[mock_open(read_data=item)() for item in (data, rollup)]):
            self.assertEqual(node_usage(owner)['residentPages'], expected)
        for invalid in (rollup[:-12], rollup + b'Swap: 0 kB\n', rollup.replace(b'48 kB', b'47 kB'),
                        rollup.replace(b' kB', b' MB'), rollup + b'x' * 16384):
            self.assertEqual(resident_pages(invalid), {})
        owner.exited.side_effect = [False, False, True]
        with patch.object(Path, 'open', side_effect=[mock_open(read_data=item)() for item in (data, rollup)]):
            self.assertEqual(node_usage(owner), {})
        owner.exited.side_effect = None
        for invalid in (b'', data.replace(b'kB', b'MB'), data + b'x' * 16384):
            with patch.object(Path, 'open', mock_open(read_data=invalid)):
                self.assertEqual(node_usage(owner), {})

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "application"
        self.source.mkdir()
        (self.source / "src").mkdir()
        (self.source / "src/main.c").write_bytes(b"int main(void) { return 0; }\n")
        self.library = self.root / "private-unlisted-library"
        self.library.mkdir()
        (self.library / "outside.c").write_bytes(b"int external_value(void) { return 7; }\n")
        (self.source / "native.lock").write_bytes(b"unlisted/library@2.3\n")
        self.descriptor = descriptor()
        self.descriptor["language"] = "c"
        self.descriptor["template"]["ownerIssue"] = project.LANGUAGES["c"]
        self.manifest = {"formatVersion": 1, "language": "c", "selection": {
            "compiler": "zig-0.15.2", "target": "wasm32", "runtimeProfile": "closed-c-v1", "features": ["pure"]},
            "nativeLocks": ["native.lock"], "artifacts": [{"id": "unlisted/library@2.3", "role": "application",
                "format": "directory", "mount": "dependencies/unlisted", "source": {"path": "../private-unlisted-library"},
                "dependencies": [], "metadata": {"license": "MIT", "repository": "private-alias"}}],
            "transformations": []}
        self.save_descriptor()
        self.lock = self.capture()

    def save_descriptor(self):
        (self.source / "latent.project.json").write_bytes(common.encode(self.descriptor))

    def capture(self):
        (self.source / MANIFEST).write_bytes(canonical(self.manifest))
        lock = capture(self.source)
        (self.source / LOCK).write_bytes(canonical(lock))
        return lock

    def selected(self):
        return project.load(self.source)[0]

    def test_controller_copies_only_selected_bytes_without_source_or_state(self):
        from tools.dev_workflow import cli
        self.library.rename(self.root / "unavailable")
        (self.source / "src/.env").write_bytes(b"excluded")
        (self.source / "scratch").write_bytes(b"unselected")
        state_root = self.root / "absent-state"
        def run(root, *extra):
            return cli.dispatch(cli.parser().parse_args(["--state-root", str(state_root), "dev", "dependencies",
                                                         "--project", str(root), *extra]))
        destination = self.root / "offline"
        observed = run(self.source)
        transferred = run(self.source, "--copy-to", str(destination), "--expect-lock", observed["capture"]["lockDigest"],
                          "--expect-snapshot", observed["snapshot"])
        self.assertEqual(transferred, {**observed, "copied": True, "trustRequired": True})
        self.assertEqual(run(destination), observed)
        self.assertEqual((observed["artifactCount"], observed["nativeLockCount"]), (1, 1))
        self.assertNotIn("private", str(observed))
        self.assertFalse(state_root.exists())
        self.assertFalse((destination / "src/.env").exists())
        self.assertFalse((destination / "scratch").exists())
        self.assertFalse((destination / "snapshot.json").exists())
        dependencies.verify(destination, project.load(destination)[0])

    def test_reviewed_snapshot_rejects_source_changes_with_unchanged_lock_before_copy_or_build(self):
        from tools.dev_workflow import cli, dependency_transfer
        from unittest.mock import Mock

        observed = dependency_transfer.transfer(self.source)
        reviewed = observed["snapshot"]
        workspace = self.root / "controller"
        workspace.mkdir(mode=0o700)
        backend = Mock()
        backend.call.side_effect = [{}, {"diagnostics": []}]
        def run(command, *extra):
            args = cli.parser().parse_args(["dev", command, "--project", str(self.source), "--workspace", "example",
                                            "--expect-snapshot", reviewed, *extra])
            with patch.object(cli, "_root", return_value=self.root), \
                    patch.object(cli, "_backend", return_value=(workspace, backend)):
                return cli.dispatch(args)

        self.assertEqual(run("trust")["trustedRecipe"], observed["recipeIdentity"])
        run("build", "--tool-root", "/tools")
        self.assertEqual([call.args[0] for call in backend.call.call_args_list], ["snapshot", "build"])
        backend.reset_mock()
        (self.source / "src/main.c").write_bytes(b"int main(void) { return 1; }")
        destination = self.root / "absent"
        self.assertEqual(dependency_transfer.transfer(self.source)["capture"], observed["capture"])
        with self.assertRaisesRegex(common.DevError, "project-snapshot-identity-mismatch"):
            dependency_transfer.transfer(self.source, expected=observed["capture"]["lockDigest"],
                                         expected_snapshot=reviewed, destination=destination)
        self.assertFalse(destination.exists())
        with self.assertRaisesRegex(common.DevError, "project-snapshot-identity-mismatch"):
            run("build", "--tool-root", "/tools")
        (workspace / "trust.json").unlink()
        with self.assertRaisesRegex(common.DevError, "project-snapshot-identity-mismatch"):
            run("trust")
        self.assertFalse((workspace / "trust.json").exists())
        backend.call.assert_not_called()

    def test_review_uses_the_same_dependency_binding_as_the_selected_snapshot(self):
        bound, identity = project.load(self.source)
        record, _ = snapshot.observe_project(self.source, bound, identity, None)
        for field in ("applicationLock", "applicationManifest"):
            changed = copy.deepcopy(bound)
            changed["dependencyInputs"][field] = "sha256:" + "f" * 64
            with self.subTest(field=field), self.assertRaisesRegex(common.DevError, "snapshot-identity"):
                snapshot.observe_project(self.source, changed, identity, record["identity"])

    def test_offline_copy_rejects_drift_and_existing_or_nested_destinations(self):
        from tools.dev_workflow.dependency_transfer import transfer
        destination = self.root / "absent"
        for invalid in (self.library, self.source, self.source / "child"):
            with self.assertRaisesRegex(common.DevError, "new-outside-directory"):
                transfer(self.source, destination=invalid)
        with self.assertRaisesRegex(common.DevError, "dependency-lock-identity-mismatch"):
            transfer(self.source, expected="sha256:" + "a" * 64, destination=destination)
        (self.source / "native.lock").write_bytes(b"changed")
        with self.assertRaises(common.DevError):
            transfer(self.source, destination=destination)
        self.assertFalse(destination.exists())

    def test_watch_uses_the_matching_installed_frontend_and_its_private_libraries(self):
        from tools.dev_node_application_probe import packaged_frontend

        frontend = self.root / "frontend"
        binary = frontend / "dist/latent-dev/latent-dev"
        library = binary.parent / "_internal/libpython.so"
        library.parent.mkdir(parents=True)
        binary.write_bytes(b"packaged")
        binary.chmod(0o700)
        library.write_bytes(b"library")
        helper = common.digest(b"helper")
        node = {"sourceCommit": "a" * 40, "sourceDirty": False, "helperSha256": helper}
        (self.root / "source-node.json").write_bytes(common.encode(node))
        files = {path.relative_to(frontend).as_posix(): {
            "sha256": common.digest(path.read_bytes()), "size": path.stat().st_size} for path in (binary, library)}
        manifest = {**node, "schemaVersion": "latent.dev.frontend-build.v1", "target": "linux-x86_64",
                    "hostAbi": common.HOST_ABI, "frontendSha256": common.digest(binary.read_bytes()), "files": files}
        (frontend / "build.json").write_bytes(common.encode(manifest))
        selected, receipt = packaged_frontend(self.root, helper)
        self.assertEqual(selected, binary)
        self.assertEqual(receipt["files"], 2)
        self.assertEqual(receipt["bytes"], 15)
        with self.assertRaisesRegex(common.DevError, "watch-frontend-source-mismatch"):
            packaged_frontend(self.root, common.digest(b"other"))
        library.write_bytes(b"changed")
        with self.assertRaisesRegex(common.DevError, "watch-frontend-file-mismatch"):
            packaged_frontend(self.root, helper)
        library.rename(library.with_name("unlisted"))
        with self.assertRaisesRegex(common.DevError, "watch-frontend-unlisted-file"):
            packaged_frontend(self.root, helper)

    def test_watch_build_uses_only_the_relocated_reviewed_project(self):
        from tools.dev_node_application_probe import transfer_for_watch
        from tools.dev_workflow import cli

        self.library.rename(self.root / "unavailable")
        (self.source / "unselected").write_bytes(b"not a build input")
        controller = self.root / "absent-state"
        def command(label, argv, *, expected=0):
            args = cli.parser().parse_args([str(arg) for arg in argv[1:]])
            try:
                result = cli.dispatch(args)
            except common.DevError as error:
                self.assertEqual(expected, 2)
                return subprocess.CompletedProcess(argv, 2, stdout=common.encode(
                    {"code": error.code, "uncertain": error.uncertain}))
            self.assertEqual(expected, 0)
            return subprocess.CompletedProcess(argv, 0, stdout=common.encode({"result": result}))
        before = project.trust_identity(self.selected())
        receipt = transfer_for_watch(command, "latent-dev", controller, self.source)
        self.assertEqual(receipt["recipe"], before)
        self.assertEqual(project.trust_identity(self.selected()), before)
        self.assertEqual(receipt["artifacts"], 1)
        self.assertEqual(receipt["refusals"], ["dependency-lock-identity-mismatch", "dependency-artifact-integrity"])
        self.assertGreater(receipt["bytes"], 0)
        self.assertFalse((self.source / "unselected").exists())
        self.assertTrue((self.root / "retained-application/unselected").is_file())
        self.assertFalse(controller.exists())
        with self.assertRaisesRegex(common.DevError, "watch-transfer-needs-new-paths"):
            transfer_for_watch(command, "latent-dev", controller, self.source)

    def test_controller_transfer_uses_each_language_binding(self):
        from tools.dev_workflow.dependency_transfer import transfer
        for language, owner in project.LANGUAGES.items():
            with self.subTest(language=language):
                self.descriptor["language"] = self.manifest["language"] = language
                self.descriptor["template"]["ownerIssue"] = owner
                self.save_descriptor()
                self.capture()
                copied = self.root / ("copy-" + language)
                result = transfer(self.source, destination=copied)
                self.assertEqual(result["language"], language)
                self.assertEqual(result["snapshot"], transfer(copied)["snapshot"])

    def test_failed_validation_never_publishes_the_staged_copy(self):
        from tools.dev_workflow.dependency_transfer import transfer
        destination = self.root / "invalid"
        materialize = snapshot.materialize
        def changed(staged, *args):
            materialize(staged, *args)
            (staged / "src/main.c").write_bytes(b"modified")
        with patch.object(snapshot, "materialize", changed), self.assertRaisesRegex(common.DevError, "identity-mismatch"):
            transfer(self.source, destination=destination)
        self.assertFalse(destination.exists())

    def test_selection_and_closed_inputs_are_derived_without_descriptor_rewrite(self):
        before = (self.source / "latent.project.json").read_bytes()
        selected = self.selected()
        self.assertEqual(selected["dependencyInputs"]["applicationLock"], common.digest((self.source / LOCK).read_bytes()))
        self.assertEqual(selected["dependencyInputs"]["selection"], self.manifest["selection"])
        self.assertEqual(selected["inputRoots"], ["src", "latent.project.json", MANIFEST, LOCK, "native.lock", dependencies.OBJECTS])
        self.assertEqual((self.source / "latent.project.json").read_bytes(), before)
        dependencies.verify(self.source, selected)

    def test_signed_watch_refuses_changed_sources_before_compiling_but_direct_build_remains_available(self):
        from tools.dev_workflow import build_client

        calls = []
        class Backend:
            def call(self, operation, payload, **options):
                calls.append(operation)
                if operation == "snapshot":
                    return {"signedTestSource": signed}
                return {"diagnostics": []}

        workspace = self.root / "controller"
        workspace.mkdir(mode=0o700)
        recipe, signed = build_client.selection(self.source)
        state.atomic(workspace, "trust.json", {"project": str(self.source), "recipe": recipe})
        build_client.run(workspace, Backend(), self.source, "/tools", selected=(recipe, signed))
        self.assertEqual(calls, ["snapshot", "build"])
        calls.clear()
        (self.source / "src/main.c").write_bytes(b"int main(void) { return 1; }")
        with self.assertRaisesRegex(common.DevError, "signed-test-build-changed-use-new-workspace"):
            build_client.run(workspace, Backend(), self.source, "/tools", selected=build_client.selection(self.source))
        self.assertEqual(calls, ["snapshot"])
        calls.clear()
        build_client.run(workspace, Backend(), self.source, "/tools")
        self.assertEqual(calls, ["snapshot", "build"])

    def test_source_edit_reuses_trust_but_changes_watch_snapshot(self):
        selected = self.selected()
        before, _ = snapshot.observe(self.source, selected["inputRoots"])
        (self.source / "src/main.c").write_bytes(b"int main(void) { return 1; }\n")
        after = self.selected()
        current, _ = snapshot.observe(self.source, after["inputRoots"])
        self.assertEqual(project.trust_identity(selected), project.trust_identity(after))
        self.assertNotEqual(before["identity"], current["identity"])

    def test_native_lock_or_profile_change_requires_new_trust(self):
        before = project.trust_identity(self.selected())
        (self.source / "native.lock").write_bytes(b"unlisted/library@3.0\n")
        self.capture()
        current = project.trust_identity(self.selected())
        self.assertNotEqual(before, current)
        self.manifest["selection"]["runtimeProfile"] = "changed-profile-v2"
        self.capture()
        self.assertNotEqual(current, project.trust_identity(self.selected()))

    def test_automatic_patch_identity_requires_new_trust(self):
        before = project.trust_identity(self.selected())
        self.manifest["selection"]["patchSet"] = "runtime-port-v2"
        self.capture()
        self.assertNotEqual(before, project.trust_identity(self.selected()))

    def test_stale_declared_binding_cannot_be_overwritten_implicitly(self):
        self.descriptor = self.selected()
        self.save_descriptor()
        (self.source / "native.lock").write_bytes(b"different selected graph\n")
        self.capture()
        with self.assertRaisesRegex(common.DevError, "dependency-trust-binding-drift"):
            self.selected()

    def test_orphan_lock_is_rejected(self):
        (self.source / MANIFEST).unlink()
        with self.assertRaisesRegex(common.DevError, "dependency-manifest-missing"):
            self.selected()

    def test_other_language_capture_is_rejected(self):
        self.manifest["language"] = "go"
        self.capture()
        with self.assertRaisesRegex(common.DevError, "version-or-language"):
            self.selected()

    def test_excluded_native_lock_cannot_disappear_from_snapshot(self):
        self.descriptor["exclude"] = ["native.lock"]
        self.save_descriptor()
        with self.assertRaisesRegex(common.DevError, "dependency-input-excluded"):
            self.selected()

    def test_controller_input_count_remains_an_explicit_limit(self):
        self.descriptor["inputRoots"] = [f"input-{number}" for number in range(64)]
        self.save_descriptor()
        with self.assertRaisesRegex(common.DevError, "project-path-count"):
            self.selected()

    def test_selection_credentials_and_invalid_executables_are_rejected(self):
        binding = self.selected()["dependencyInputs"]
        for key, value, code in (("selection", {"authorization": "private"}, "credentials-denied"),
                                 ("executableInputs", ["valid", "valid"], "duplicate"),
                                 ("applicationLock", "not-a-digest", "invalid-sha256")):
            changed = copy.deepcopy(binding)
            changed[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(common.DevError, code):
                dependencies.validate(changed)

    def test_dependency_bytes_are_in_immutable_snapshot_without_originals_or_network(self):
        selected = self.selected()
        record, content = snapshot.observe(self.source, selected["inputRoots"])
        destination = self.root / "offline-snapshot"
        snapshot.materialize(destination, record, content)
        (self.library / "outside.c").unlink()
        with patch("tools.application_dependencies.fetch", side_effect=AssertionError("network called")):
            dependencies.verify(destination, selected)
            build.unchanged(destination, selected, record)
        self.assertEqual(snapshot.observe(destination, selected["inputRoots"])[0], record)

    def test_omitted_dependency_trust_binding_cannot_reuse_build(self):
        selected = self.selected()
        record, _ = snapshot.observe(self.source, selected["inputRoots"])
        selected.pop("dependencyInputs")
        with self.assertRaisesRegex(common.DevError, "dependency-trust-binding-drift"):
            build.unchanged(self.source, selected, record)

    def test_tampered_object_or_native_lock_rejected_before_build_reuse(self):
        selected = self.selected()
        record, _ = snapshot.observe(self.source, selected["inputRoots"])
        (self.source / "native.lock").write_bytes(b"tampered\n")
        with self.assertRaisesRegex(common.DevError, "dependency-native-lock-drift"):
            build.unchanged(self.source, selected, record)
        (self.source / "native.lock").write_bytes(b"unlisted/library@2.3\n")
        row = self.lock["artifacts"][0]["files"][0]
        Store(self.source / dependencies.OBJECTS).path(row["digest"]).write_bytes(b"tampered\n")
        with self.assertRaisesRegex(common.DevError, "dependency-artifact-integrity"):
            build.unchanged(self.source, selected, record)

    @unittest.skipUnless(sys.platform == "linux", "Linux helper imports pwd and owns backend state")
    def test_invalid_snapshot_does_not_advance_last_good_project(self):
        from tools.dev_workflow import helper
        selected = self.selected()
        selected.pop("dependencyInputs")
        record, content = snapshot.observe(self.source, selected["inputRoots"])
        backend = self.root / "backend"
        paths.new_directory(backend)
        prior = {"descriptor": {"name": "last-good"}, "snapshot": "prior"}
        state.atomic(backend, "project.json", prior)
        with self.assertRaisesRegex(common.DevError, "dependency-trust-binding-drift"):
            helper.sync(backend, {"project": selected, "trustedRecipe": project.trust_identity(selected),
                "snapshot": record, "content": {name: base64.b64encode(raw).decode() for name, raw in content.items()}})
        self.assertEqual(state.load(backend, "project.json"), prior)

    @unittest.skipUnless(sys.platform == "linux", "Linux helper owns backend state")
    def test_valid_offline_snapshot_is_accepted_with_bound_selection(self):
        from tools.dev_workflow import helper
        selected = self.selected()
        record, content = snapshot.observe(self.source, selected["inputRoots"])
        backend = self.root / "backend"
        paths.new_directory(backend)
        (self.library / "outside.c").unlink()
        signed = common.digest(b"previous")
        state.atomic(backend, "test-signing-receipt.json", {"source": signed})
        with patch("tools.application_dependencies.fetch", side_effect=AssertionError("network called")):
            result = helper.sync(backend, {"project": selected, "trustedRecipe": project.trust_identity(selected),
                "snapshot": record, "content": {name: base64.b64encode(raw).decode() for name, raw in content.items()}})
        self.assertEqual(result["snapshot"], record["identity"])
        self.assertEqual(result["signedTestSource"], signed)
        self.assertEqual(state.load(backend, "project.json")["descriptor"]["dependencyInputs"], selected["dependencyInputs"])

    @unittest.skipUnless(sys.platform == "linux", "symlink creation requires platform privilege")
    def test_cas_link_is_rejected(self):
        selected = self.selected()
        row = self.lock["artifacts"][0]["files"][0]
        target = Store(self.source / dependencies.OBJECTS).path(row["digest"])
        target.unlink()
        target.symlink_to(self.library / "outside.c")
        with self.assertRaisesRegex(common.DevError, "dependency-link-denied"):
            dependencies.verify(self.source, selected)

    def test_source_only_project_keeps_existing_trust(self):
        other = self.root / "source-only"
        other.mkdir()
        (other / "latent.project.json").write_bytes(common.encode(self.descriptor))
        selected, _ = project.load(other)
        self.assertEqual(selected, self.descriptor)
        self.assertEqual(project.trust_identity(selected), project.trust_identity(self.descriptor))

    def test_packaged_helper_imports_dependency_verification_outside_checkout(self):
        archive = self.root / "helper.pyz"
        identity = helper_archive(archive)
        self.assertEqual(identity, common.digest(archive.read_bytes()))
        with zipfile.ZipFile(archive) as packaged:
            self.assertIn("tools/dev_workflow/dependencies.py", packaged.namelist())
            self.assertIn("tools/application_dependencies.py", packaged.namelist())
        script = ("import sys; sys.path.insert(0,sys.argv[1]); "
                  "from tools.dev_workflow import project, dependencies; "
                  "from tools.application_dependencies import verify_inputs; "
                  "assert dependencies.OBJECTS == 'dependency-inputs/objects'")
        result = subprocess.run([sys.executable, "-I", "-c", script, str(archive)],
                                cwd=self.root, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
