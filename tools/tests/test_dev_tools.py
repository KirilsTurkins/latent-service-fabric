"""Companion integrity and typed cleanup at the language-owned adapter boundary."""
from __future__ import annotations

import copy
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.dev_workflow import build, bundle, common, paths, project, tool_inventory
from tools.dev_guest_tools import stage_registry
from tools.run_dev_guest_tools_tests import exercise
from tools.tests.test_dev_contracts import descriptor


class SourceToolBuildProfile(unittest.TestCase):
    def test_phase4_build_refuses_a_phase3_inventory_before_creating_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "results"
            inventory = {"schemaVersion": "latent.dev.guest-tools.v1", "language": "c", "ownerIssue": project.LANGUAGES["c"],
                         "hostAbi": common.HOST_ABI, "host": "linux-x86_64", "sourceCommit": "a" * 40,
                         "files": [{"path": "sdk/bin/python", "sha256": common.digest(b"fixture"), "size": 7}]}
            inventory["identity"] = common.digest(common.encode(inventory))
            paths.write_new(root / "guest-tools.json", common.encode(inventory))
            with patch.object(sys, "platform", "linux"), patch.object(os, "geteuid", return_value=2000, create=True):
                with self.assertRaisesRegex(common.DevError, "guest-tool-inventory-owner-or-target"):
                    exercise(root, root / "packager", output, "c", host_abi=common.TRANSACTION_HOST_ABI)
            self.assertFalse(output.exists())


class AttemptInventoryRetention(unittest.TestCase):
    def prepared(self, parent, *, inventory=True):
        from tools.dev_workflow import snapshot
        root, source, tool_root = (parent / name for name in ('controller', 'source', 'tools'))
        for selected in (root, source, tool_root):
            paths.new_directory(selected)
        paths.new_directory(source / 'src')
        paths.write_new(source / 'src/main.txt', b'public fixture source')
        paths.new_directory(tool_root / 'bin')
        compiler = b'non-executable compiler identity fixture'
        paths.write_new(tool_root / 'bin/compiler', compiler)
        cli = parent / 'cli'
        paths.write_new(cli, b'non-executable packager identity fixture')
        value = descriptor()
        value.update(language='dotnet')
        value['template']['ownerIssue'] = 549
        value['build'].update(argv=['compiler'], hostTargets=['windows-x86_64', 'linux-x86_64'],
            tools=[{'name': 'compiler', 'path': 'bin/compiler', 'version': '1',
                    'sha256': common.digest(compiler)}])
        host = ('windows' if os.name == 'nt' else 'linux') + '-' + (
            'x86_64' if build.platform.machine().lower() == 'amd64' else build.platform.machine())
        document = {'schemaVersion': 'latent.dev.guest-tools.v1', 'language': 'dotnet',
            'ownerIssue': 549, 'sourceCommit': value['template']['revision'],
            'hostAbi': value['hostAbi'], 'host': host,
            'files': [{'path': 'bin/compiler', 'sha256': common.digest(compiler), 'size': len(compiler)}]}
        document['identity'] = common.digest(common.encode(document))
        raw = common.encode(document)
        if inventory:
            paths.write_new(tool_root / 'guest-tools.json', raw)
            value['build']['inventory'] = {'path': 'guest-tools.json', 'sha256': common.digest(raw)}
        record, _ = snapshot.observe(source, value['inputRoots'])
        paths.write_new(source / 'snapshot.json', common.encode(record))
        return root, source, tool_root, value, cli, raw

    def test_authenticated_dotnet_inventory_precedes_compiler_and_preserves_uncertainty(self):
        from tools.dev_workflow import build_cache, state
        from tools.dev_workflow.executable_approval import maintained
        with tempfile.TemporaryDirectory() as temporary:
            root, source, tools, value, cli, raw = self.prepared(Path(temporary))
            self.assertFalse(maintained(value))
            original = common.DevError('language-adapter-result-invalid', uncertain=True)
            accepted = {'sourceDirectory': 'earlier', 'receipt': {'source': 'earlier'}}
            state.atomic(root, 'last-build.json', accepted)
            def boundary(controller, working, *args, **kwargs):
                self.assertEqual(controller, root)
                self.assertEqual(paths.read(working.parent, 'tool-inventory.json'), raw)
                self.assertEqual(build_cache.owner(working.parent)['state'], 'running')
                raise original
            with patch.object(build, 'compile_recipe', side_effect=boundary) as compile_recipe:
                with self.assertRaises(common.DevError) as observed:
                    build.execute(root, source, value, tools, trusted=project.trust_identity(value), cli=cli)
            self.assertIs(observed.exception, original)
            compile_recipe.assert_called_once()
            attempt, = (root / 'builds').iterdir()
            self.assertEqual(build_cache.owner(attempt)['state'], 'uncertain')
            self.assertEqual(state.load(root, 'last-build.json'), accepted)

    def test_custom_recipe_without_inventory_does_not_invent_a_snapshot(self):
        from tools.dev_workflow import build_cache
        with tempfile.TemporaryDirectory() as temporary:
            root, source, tools, value, cli, _ = self.prepared(Path(temporary), inventory=False)
            original = common.DevError('fixture-compiler-failed')
            def boundary(controller, working, *args, **kwargs):
                self.assertFalse((working.parent / 'tool-inventory.json').exists())
                raise original
            with patch.object(build, 'compile_recipe', side_effect=boundary) as compile_recipe:
                with self.assertRaises(common.DevError) as observed:
                    build.execute(root, source, value, tools, trusted=project.trust_identity(value), cli=cli)
            self.assertIs(observed.exception, original)
            compile_recipe.assert_called_once()
            attempt, = (root / 'builds').iterdir()
            self.assertEqual(build_cache.owner(attempt)['state'], 'failed')

    def test_changed_inventory_companion_refuses_before_attempt_or_compiler(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, source, tools, value, cli, _ = self.prepared(Path(temporary))
            (tools / 'bin/compiler').write_bytes(b'changed compiler')
            with patch.object(build, 'compile_recipe') as compile_recipe:
                with self.assertRaisesRegex(common.DevError, 'guest-tool-companion-modified'):
                    build.execute(root, source, value, tools, trusted=project.trust_identity(value), cli=cli)
            compile_recipe.assert_not_called()
            self.assertFalse((root / 'builds').exists())

    def test_inventory_retention_does_not_authorize_dotnet_executable_approval(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, source, tools, value, cli, _ = self.prepared(Path(temporary))
            with patch.object(build, 'compile_recipe') as compile_recipe:
                with self.assertRaisesRegex(common.DevError, 'executable-approval-requires-maintained-compiler-adapter'):
                    build.execute(root, source, value, tools, trusted=project.trust_identity(value), cli=cli,
                                  executable_approval='sha256:' + 'a' * 64)
            compile_recipe.assert_not_called()
            self.assertFalse((root / 'builds').exists())


class ProjectNotices(unittest.TestCase):
    def test_release_license_matches_package_declarations_and_preserves_upstream_text(self):
        import json
        import tomllib
        source = Path(__file__).resolve().parents[2]
        # elastic/elasticsearch@87231ea6fefa1f43bbbc754dcad54c92c58f1a05, licenses/ELASTIC-LICENSE-2.0.txt
        self.assertEqual(common.digest((source / "LICENSE").read_bytes()),
                         "sha256:48255018b41fc0e965b1115af7e6779bc218bb8a6747d561da800d5022622aa2")
        self.assertEqual(common.digest((source / "LICENSES/Apache-2.0.txt").read_bytes()),
                         "sha256:a6cba85bc92e0cff7a450b1d873c0eaa2e9fc96bf472df0247a26bec77bf3ff9")
        project = tomllib.loads((source / "Cargo.toml").read_text())["workspace"]["package"]
        self.assertEqual(project["license"], "Elastic-2.0")
        for sdk in ("typescript-client", "typescript-guest"):
            root = source / "sdk" / sdk
            manifest = json.loads((root / "package.json").read_bytes())
            self.assertEqual(manifest["license"], project["license"])
            if sdk == "typescript-client":
                lock = json.loads((root / "package-lock.json").read_bytes())
                self.assertEqual(lock["packages"][""]["license"], manifest["license"])

    def test_bundle_notice_bytes_are_in_the_archive_and_hashed_inventory(self):
        import zipfile
        from tools.dev_distribution import assemble, project_notices
        source = Path(__file__).resolve().parents[2]
        for target in ("windows-x86_64", "linux-x86_64"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                payload = root / "payload"
                project_notices(source, payload / "licenses")
                (payload / "sbom.spdx.json").write_bytes(b"{}\n")
                result = assemble(payload, root / "candidate", commit="a" * 40,
                    version="notice-test", target=target, epoch=0, executables=set())
                self.assertEqual(set(result["licenses"]), {"licenses/LSF.txt", "licenses/LSF-NOTICE.txt"})
                entries = {entry["path"]: entry for entry in result["files"]}
                with zipfile.ZipFile(root / "candidate" / result["archive"]["name"]) as archive:
                    for original, name in (("LICENSE", "LSF.txt"), ("NOTICE", "LSF-NOTICE.txt")):
                        expected = (source / original).read_bytes()
                        name = "licenses/" + name
                        self.assertEqual(archive.read(name), expected)
                        self.assertEqual(entries[name]["sha256"], common.digest(expected))
                        self.assertEqual(entries[name]["size"], len(expected))

    def test_missing_or_empty_notice_cannot_prepare_a_license_only_payload(self):
        from tools.dev_distribution import project_notices
        for notice in (None, b""):
            with self.subTest(notice=notice), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "LICENSE").write_bytes(b"project license")
                if notice is not None:
                    (root / "NOTICE").write_bytes(notice)
                with self.assertRaises(common.DevError):
                    project_notices(root, root / "licenses")
                self.assertFalse((root / "licenses").exists())

    def test_assembly_rejects_mixed_project_terms_before_creating_a_candidate(self):
        from tools.dev_distribution import assemble, project_notices
        source = Path(__file__).resolve().parents[2]
        for name in ("LSF.txt", "LSF-NOTICE.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                payload = root / "payload"
                project_notices(source, payload / "licenses")
                path = payload / "licenses" / name
                path.write_bytes(path.read_bytes() + b"changed")
                (payload / "sbom.spdx.json").write_bytes(b"{}")
                with self.assertRaisesRegex(common.DevError, "developer-distribution-notices-changed"):
                    assemble(payload, root / "candidate", commit="a" * 40, version="notice-test",
                             target="linux-x86_64", epoch=0, executables=set())
                self.assertFalse((root / "candidate").exists())

    def test_program_inventories_bind_executable_hashes_without_relicensing_the_image(self):
        from tools.build_dev_rootfs import image_packages
        from tools.dev_distribution import program_package
        identity = {"sourceCommit": "a" * 40, "recipeSha256": common.digest(b"recipe")}
        project = {"version": "0.1.0-test", "license": "Elastic-2.0"}
        checksum = common.digest(b"helper")
        record = {**identity, "helperSha256": checksum,
                  "packages": [{"name": "ubuntu-input", "version": "1", "licenseFile": "licenses/ubuntu.txt"}]}
        helper, ubuntu, python = image_packages(record, identity, checksum, project)
        self.assertEqual((ubuntu["licenseDeclared"], python["licenseDeclared"]), ("NOASSERTION", "Python-2.0"))
        self.assertEqual(helper["packageFileName"], "opt/latent-dev/helper.pyz")
        frontend = program_package("latent-dev", "bin/latent-dev.exe", common.digest(b"cli"),
                                   project, identity["sourceCommit"])
        for entry, raw in ((helper, b"helper"), (frontend, b"cli")):
            self.assertEqual(entry["licenseDeclared"], "Elastic-2.0")
            self.assertEqual(entry["checksums"], [{"algorithm": "SHA256", "checksumValue": common.digest(raw)[7:]}])
            self.assertTrue(entry["sourceInfo"].endswith("/" + identity["sourceCommit"]))
        for key in ("helperSha256", "sourceCommit", "recipeSha256"):
            with self.subTest(key=key), self.assertRaisesRegex(common.DevError, "rootfs-helper-or-source-changed"):
                image_packages({**record, key: "changed"}, identity, checksum, project)

    def test_rootfs_inventory_retains_the_project_notice_without_a_container(self):
        import json
        from tools import dev_rootfs_inventory as inventory
        source = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            files = {"opt/latent-dev/LSF-LICENSE": (source / "LICENSE").read_bytes(),
                "opt/latent-dev/LSF-NOTICE": (source / "NOTICE").read_bytes(),
                "opt/latent-dev/helper.pyz": b"fixture helper", "opt/latent-dev/source.json": b"{}",
                "usr/local/lib/python3.13/LICENSE.txt": b"fixture Python license",
                "etc/os-release": b"fixture OS", "etc/wsl.conf": b"fixture WSL configuration"}
            for name, raw in files.items():
                selected = root / name
                selected.parent.mkdir(parents=True, exist_ok=True)
                selected.write_bytes(raw)
            (root / "usr/share/common-licenses").mkdir(parents=True)
            def fixture_path(value):
                return root / str(value).lstrip("/")
            with patch.object(inventory, "Path", side_effect=fixture_path), \
                    patch.object(inventory.subprocess, "check_output", return_value=""):
                inventory.main()
            output = root / "opt/latent-dev/distribution"
            self.assertEqual((output / "licenses/LSF-NOTICE.txt").read_bytes(), (source / "NOTICE").read_bytes())
            result = json.loads((output / "rootfs-inventory.json").read_bytes())
            self.assertEqual(result["qualification"], "image-assembly-only")
            self.assertFalse(result["publisherAuthenticated"])


class FrontendDistribution(unittest.TestCase):

    @unittest.skipUnless(sys.platform == "linux", "The packaged node helper runs on Linux")
    def test_packaged_helper_reads_compatibility_context_without_checkout_imports(self):
        import subprocess
        import textwrap
        import zipfile
        from tools.build_dev_frontend import helper

        script = """
            import copy
            from pathlib import Path
            import sys
            sys.path.insert(0, sys.argv[1])
            from tools import guest_compatibility as compatibility
            from tools import guest_compatibility_context as context
            from tools import guest_compatibility_outcomes as outcomes
            from tools.dev_workflow import paths
            from tools.dev_workflow.common import digest, encode

            assert outcomes.__file__.startswith(sys.argv[1] + '/')
            root = Path(sys.argv[2])
            original_source = b'compiler-owned source inventory'
            receipt = {'source': digest(b'frontend source'),
                       'artifacts': {'component': digest(b'component')}}
            descriptor = {'artifacts': {'component': 'out/component.wasm'}}
            for language in ('rust', 'c', 'java', 'dotnet', 'go', 'typescript'):
                source = root / language
                paths.new_directory(source)
                output = source / 'out'
                paths.new_directory(output)
                report = compatibility.report(language, digest(original_source),
                    receipt['artifacts']['component'], 'lsf-host-abi-phase3-v4', [], [])
                selected = context.create(report, [], {'state': 'absent'})
                for name, raw in (('source-inputs.json', original_source),
                                  ('compatibility-report.json', encode(report)),
                                  ('compatibility-context.json', encode(selected))):
                    paths.write_new(output / name, raw)
                # This is the original post-deployment reader, not a mocked
                # import or a checkout module satisfying the archive by accident.
                collector = outcomes.from_build(source, descriptor, receipt)
                assert collector.context_state == 'observed'
                original = {'category': 'platform-failure', 'outcomeKnown': False,
                            'error': {'code': 'unavailable'}, 'data': {}}
                unchanged = copy.deepcopy(original)
                collector.observe('original', original, True)
                observed = collector.snapshot()
                assert original == unchanged
                assert observed['cases'][0]['outcomeKnown'] is False
                assert (observed['authority'], observed['workerDrain'], observed['retrySafety']) == (
                    'none', 'unproven', 'unknown')
                (output / 'compatibility-context.json').write_bytes(b'{}')
                assert outcomes.from_build(source, descriptor, receipt).context_state == 'invalid-present'
                (output / 'compatibility-context.json').unlink()
                assert outcomes.from_build(source, descriptor, receipt).context_state == 'absent'

            # Exercise the lazy TypeScript closure too. Do not bundle an entire
            # compiler distribution merely to read its closed module receipt.
            from tools import guest_compatibility_context_build as materials
            from tools.typescript_guest import buffer_profile
            assert materials.__file__.startswith(sys.argv[1] + '/')
            assert buffer_profile.__file__.startswith(sys.argv[1] + '/')
            backend = {'digest': digest(b'backend'), 'size': 7}
            declaration = {'digest': digest(b'declaration'), 'size': 11}
            recipe = encode({buffer_profile.BACKEND: backend,
                             buffer_profile.DECLARATION: declaration})
            captured = encode({'vendor/lsf/' + buffer_profile.DECLARATION: declaration})
            selection = buffer_profile.check_selection({'standardBufferModules': ['node:buffer'],
                'standardBufferProfile': buffer_profile.PROFILE,
                'standardBufferBackendDigest': backend['digest']}, backend['digest'])
            result = materials.typescript_buffer_materials(encode(selection), recipe, captured)
            assert len(result) == 3 and all(row['profile'] == buffer_profile.PROFILE for row in result)
            selection['authority'] = 'invented'
            try:
                materials.typescript_buffer_materials(encode(selection), recipe, captured)
            except ValueError:
                pass
            else:
                raise AssertionError('changed owner receipt was accepted')
            assert materials.java_compiler_materials({}, 'fixture', digest(recipe)) == []
            print('packaged-compatibility-ok')
        """
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'helper.pyz'
            helper(archive)
            with zipfile.ZipFile(archive) as packed:
                self.assertNotIn('tools/typescript_guest/node_buffer.mjs', packed.namelist())
                self.assertNotIn('tools/typescript_capsule.py', packed.namelist())
            selected = root / 'inputs'
            selected.mkdir(mode=0o700)
            # -I ignores PYTHONPATH, user site packages and the checkout working
            # directory; -S also excludes site packages. Only the zip + stdlib
            # may satisfy these imports in the real child interpreter.
            completed = subprocess.run([sys.executable, '-I', '-S', '-c', textwrap.dedent(script),
                str(archive), str(selected)], cwd=root, capture_output=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr.decode(errors='replace'))
            self.assertEqual(completed.stdout, b'packaged-compatibility-ok\n')
            self.assertEqual(completed.stderr, b'')

    @unittest.skipUnless(sys.platform == "linux", "Candidate assembly runs on Linux")
    def test_candidate_rejects_changed_added_or_removed_frontend_libraries_before_assembly(self):
        import json
        from tools import build_dev_bundle as builder
        from tools.dev_distribution import frontend_files
        for mutation in ("change", "add", "remove"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                frontend = root / "frontend"
                for name in ("dist/latent-dev/latent-dev", "dist/latent-dev/_internal/library.so",
                             "licenses/terms.txt", "helper.pyz", "python-inventory.json"):
                    path = frontend / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(name.encode())
                record = {"sourceCommit": "a" * 40, "sourceDirty": False, "hostAbi": common.HOST_ABI,
                          "protocol": common.PROTOCOL, "target": "linux-x86_64", "files": frontend_files(frontend)}
                (frontend / "build.json").write_text(json.dumps(record))
                library = frontend / "dist/latent-dev/_internal/library.so"
                if mutation == "change":
                    library.write_bytes(b"substituted native library")
                elif mutation == "add":
                    library.with_name("extra.so").write_bytes(b"unrecorded native library")
                else:
                    library.unlink()
                with patch.object(sys, "argv", ["builder", "--target", "linux-x86_64", "--frontend", str(frontend),
                        "--portable", str(root / "missing-host"), "--output", str(root / "output")]), \
                        patch.object(builder.subprocess, "check_output", side_effect=["a" * 40, b"", b"1600000000"]):
                    with self.assertRaisesRegex(common.DevError, "frontend-distribution-bytes-changed"):
                        builder.main()
                self.assertFalse((root / "output").exists())


class CompanionInputs(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        files = []
        for name, raw in (("sdk/bin/tool", b"compiler"), ("sdk/lib/library", b"library"), ("recipe/build.py", b"recipe")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            files.append({"path": name, "size": len(raw), "sha256": common.digest(raw)})
        value = {"schemaVersion": "latent.dev.guest-tools.v1", "language": "rust", "ownerIssue": 544,
            "sourceCommit": "a" * 40, "hostAbi": common.HOST_ABI, "host": "linux-x86_64", "files": files}
        value["identity"] = common.digest(common.encode(value))
        self.value = value
        raw = common.encode(value)
        (self.root / "guest-tools.json").write_bytes(raw)
        self.descriptor = descriptor()
        self.descriptor["build"].update(argv=["cargo"], inventory={"path": "guest-tools.json", "sha256": common.digest(raw)},
            tools=[{"name": "cargo", "path": files[0]["path"], "sha256": files[0]["sha256"], "version": "1.97.1"}])

    def test_companion_modification_is_not_a_cache_hit(self):
        self.assertEqual(tool_inventory.check(self.root, self.descriptor, "linux-x86_64"), self.value["identity"])
        (self.root / "sdk/lib/library").write_bytes(b"different")
        with self.assertRaisesRegex(common.DevError, "companion-modified"):
            tool_inventory.check(self.root, self.descriptor, "linux-x86_64")

    def test_unrecorded_importable_file_is_rejected(self):
        (self.root / "recipe/injected.py").write_bytes(b"pass\n")
        with self.assertRaisesRegex(common.DevError, "unrecorded-file"):
            tool_inventory.check(self.root, self.descriptor, "linux-x86_64")

    def test_wrong_owner_host_and_template_revision_fail_before_execution(self):
        for change in (lambda v: v.update(language="c"), lambda v: v["template"].update(revision="b" * 40)):
            value = copy.deepcopy(self.descriptor)
            change(value)
            with self.assertRaises(common.DevError):
                tool_inventory.check(self.root, value, "linux-x86_64")
        with self.assertRaisesRegex(common.DevError, "owner-or-target"):
            tool_inventory.check(self.root, self.descriptor, "windows-x86_64")

    def test_verification_observes_cancellation(self):
        def cancelled():
            raise common.DevError("build-superseded")
        with self.assertRaisesRegex(common.DevError, "build-superseded"):
            tool_inventory.check(self.root, self.descriptor, "linux-x86_64", observe=cancelled)

    def test_adapter_requires_closed_inventory_and_tool_arguments(self):
        value = copy.deepcopy(self.descriptor)
        value["build"].update(adapter={"language": "rust", "ownerIssue": 544, "version": "1"}, argv=["cargo", "@tool:cargo"])
        project.validate(value)
        value["build"]["argv"][-1] = "@tool:missing"
        with self.assertRaisesRegex(common.DevError, "unknown-recipe-tool"):
            project.validate(value)
        value["build"]["argv"] = ["cargo"]
        del value["build"]["inventory"]
        with self.assertRaisesRegex(common.DevError, "adapter-owner-or-inventory"):
            project.validate(value)


class AdapterResults(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "private Linux Cargo cache modes")
    def test_readonly_distribution_seeds_a_writable_private_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir(mode=0o700)
            (source / "index").mkdir(mode=0o700)
            (source / "index/record").write_bytes(b"pinned-index")
            (source / "index").chmod(0o500)
            try:
                destination = root / "private-cache"
                stage_registry(source, destination, lambda: None)
                self.assertEqual((destination / "index").stat().st_mode & 0o777, 0o700)
                (destination / "index/owned-lock").write_bytes(b"lock")
                self.assertFalse((source / "index/owned-lock").exists())
                self.assertEqual((source / "index/record").read_bytes(), b"pinned-index")
            finally:
                (source / "index").chmod(0o700)

    def test_missing_nested_cleanup_receipt_remains_uncertain(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            (source / "src").mkdir()
            (source / "src/probe.py").write_text("print('{}')\n", encoding="utf-8")
            value = descriptor()
            value["build"].update(argv=["python", "-I", "probe.py"], adapter={"language": "rust", "ownerIssue": 544, "version": "1"})
            with self.assertRaisesRegex(common.DevError, "adapter-result-invalid") as error:
                build.compile_recipe(root, source, value, {"identity": "selected", "files": [{"path": "src/probe.py"}]},
                    {"python": Path(sys.executable).resolve()}, time.monotonic() + 10, lambda: None)
            self.assertTrue(error.exception.uncertain)


class LargeInventory(unittest.TestCase):
    def test_cached_tool_manifest_uses_the_signed_inventory_bound(self):
        files = [{"path": f"sdk/library-{index:04}.bin", "sha256": "sha256:" + "a" * 64, "size": 1, "executable": False}
                 for index in range(2000)]
        files.extend({"path": name, "sha256": "sha256:" + "b" * 64, "size": 1, "executable": False}
                     for name in ("licenses/license.txt", "sbom.spdx.json"))
        value = {"schemaVersion": "latent.dev.bundle.v1", "version": "test", "sourceCommit": "a" * 40,
            "target": "linux-x86_64", "hostAbi": common.HOST_ABI, "protocol": common.PROTOCOL,
            "archive": {"name": "tools.zip", "size": 1, "sha256": "sha256:" + "c" * 64}, "files": files,
            "licenses": ["licenses/license.txt"], "sbom": "sbom.spdx.json"}
        raw = common.encode(value)
        self.assertGreater(len(raw), common.MAX_DOCUMENT)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths.write_new(root / "verified-bundle.json", raw)
            self.assertEqual(bundle.cached(root), value)


class RustCompilerDiagnostics(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="rust diagnostic ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "output"
        self.logs = self.output / "logs"
        self.logs.mkdir(parents=True)
        self.app = self.root / "app"
        self.app.mkdir()

    def message(self, row, *, explanation=0, level="error", name="src/lib.rs", label=None, text="mismatched types"):
        span = dict(file_name=name, is_primary=True, line_start=row, column_start=12,
                    label=label, text=[{"text": "source excerpt"}])
        code = dict(code="E0308", explanation="details" + "x" * explanation)
        return common.encode({"reason": "compiler-message", "message": dict(
            level=level, code=code, message=text, spans=[dict(span, is_primary=False, label="secondary"), span],
            rendered="rendered source", children=[{"message": "verbose child"}])})

    def project(self, data):
        import io
        from types import SimpleNamespace
        from tools import dev_guest_recipe
        from tools.dev_workflow import diagnostics
        (self.logs / "01-compile.stdout.txt").write_bytes(data)
        sink = io.BytesIO()
        with patch.object(sys, "stderr", SimpleNamespace(buffer=sink)):
            dev_guest_recipe.diagnostics(self.output, "rust")
        raw = sink.getvalue()
        self.assertLessEqual(len(raw), 128 * 1024)
        self.assertTrue(all(len(line) <= 16384 for line in raw.splitlines(keepends=True)))
        for fragment in (b"source excerpt", b"rendered source", b"secondary", b"details", b"verbose child"):
            self.assertNotIn(fragment, raw)
        return diagnostics.collect(b"", raw, self.root, self.app, {"app/src/lib.rs"})

    def test_primary_types_survive_large_explanations_and_warning_flood(self):
        from tools.dev_workflow import diagnostics
        warnings = b"".join(self.message(i, level="warning", explanation=3000) for i in range(1, 81))
        label = "expected \x1b[31m`u32`\x1b[0m,\nfound `bool`"
        first = self.message(84, label=label)
        large = self.message(88, label=label, explanation=17000, name=str(self.app / "src/lib.rs"))
        self.assertGreater(len(large), 16384)
        rows = self.project(warnings + first + first + large)
        self.assertEqual(len(rows), diagnostics.MAX_DIAGNOSTICS)
        for record, number in zip(rows[:2], (84, 88), strict=True):
            self.assertEqual(record, dict(path="app/src/lib.rs", line=number, column=12, severity="error",
                             code="E0308", message="mismatched types (expected `u32`, found `bool`)"))
        self.assertEqual({row["severity"] for row in rows[2:]}, {"warning"})
        self.assertEqual(diagnostics.collect(first, b"", self.root, self.app, {"app/src/lib.rs"}), rows[:1])

    def test_malformed_oversize_and_foreign_paths_cannot_hide_a_later_location(self):
        data = (b'not-json\n{}\n{"reason":"compiler-message","message":[]}\n\xff\n' +
                self.message(1, explanation=270000) + self.message(2, name="../src/lib.rs") +
                self.message(3, name="src/absent.rs") + self.message(4, name=str(self.root / "private.rs")) +
                self.message(5, name="src/\x00.rs") + self.message(True) + self.message(10000001) +
                self.message(7, level=["error"]) + self.message(8, text=None))
        rows = self.project(data + self.message(9, label="expected i32, found bool"))
        self.assertEqual([row["line"] for row in rows], [9])
        self.assertIn("expected i32, found bool", rows[0]["message"])

    def test_long_multibyte_labels_obey_total_encoded_budget(self):
        rows = self.project(b"".join(self.message(i, text="\U0001f331" * 1000, label="\u2713" * 1000)
                                     for i in range(1, 40)))
        self.assertGreater(len(rows), 0)
        self.assertLess(len(rows), 32)
        self.assertTrue(all(len(item["message"]) <= 1024 for item in rows))


class ManagedCompilerInputs(unittest.TestCase):
    def test_zig_relative_line_directive_and_absolute_locations_are_limited_to_captured_inputs(self):
        import io
        from types import SimpleNamespace
        from tools import dev_guest_recipe
        from tools.dev_workflow import common, diagnostics

        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            project, captured, output = folder / 'app', folder / 'private', folder / 'output'
            logs = output / 'logs'
            logs.mkdir(parents=True)
            (output / 'diagnostic-source.json').write_bytes(common.encode({
                'capturedSource': str(captured), 'requestedSource': str(project)}))
            (output / 'source-inputs.json').write_bytes(common.encode({'src/main.c': {}, 'include/msg.h': {}}))
            (logs / '06-zig.stderr.txt').write_text(
                "src/main.c:10:1: error: unknown type name 'this'\n"
                "   10 | PRIVATE-SOURCE\n"
                f"{captured / 'include/msg.h'}:2:5: warning: missing terminator\n"
                "src/other.c:1:1: error: PRIVATE-FILE\n"
                "../escape.c:1:1: error: PRIVATE-ESCAPE\n", encoding='utf-8')
            sink = io.BytesIO()
            with patch.object(sys, 'stderr', SimpleNamespace(buffer=sink)):
                dev_guest_recipe.diagnostics(output, 'c')
            data = sink.getvalue()
            self.assertNotIn(b'PRIVATE-', data)
            self.assertNotIn(str(captured).encode(), data)
            values = diagnostics.collect(b'', data, folder, project, {'app/src/main.c', 'app/include/msg.h'})
            self.assertEqual([(v['path'], v['line'], v['column']) for v in values],
                             [('app/src/main.c', 10, 1), ('app/include/msg.h', 2, 5)])
            (output / 'source-inputs.json').write_bytes(b'{')
            sink = io.BytesIO()
            with patch.object(sys, 'stderr', SimpleNamespace(buffer=sink)):
                dev_guest_recipe.diagnostics(output, 'c')
            self.assertEqual(sink.getvalue(), b'')

    def test_original_bundle_failure_forwards_only_captured_locations_through_the_installed_recipe(self):
        import io
        import json
        from tools import dev_guest_recipe, dev_tool_distribution
        from tools.dev_workflow import diagnostics
        repository = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project, output = root / 'project', root / 'output'
            (project / 'src').mkdir(parents=True)
            (project / 'src/main.ts').write_text('\n' * 14 + 'this is not valid source;\n')
            (output / 'logs').mkdir(parents=True)
            captured = root / 'unavailable-private-capture/src'
            (output / 'diagnostic-source.json').write_bytes(common.encode({
                'capturedSource': str(captured), 'requestedSource': str(project / 'src')}))
            source = (project / 'src/main.ts').read_bytes()
            (output / 'source-inputs.json').write_bytes(common.encode({'src/main.ts': {
                'digest': common.digest(source), 'size': len(source)}}))
            actual = (repository / 'tools/tests/fixtures/typescript-bundle-error.stderr').read_bytes()
            (output / 'logs/09-bundle.stderr.txt').write_bytes(actual +
                b'    src/main.ts:15:5:\n/private/compiler.js:2:3: error: PRIVATE-STACK\n'
                b'../secret.ts:1:1: error: PRIVATE-ESCAPE\nsrc/unselected.ts:1:1: error: PRIVATE-FILE\n')
            stdout, stderr = io.BytesIO(), io.BytesIO()
            out_text, err_text = io.TextIOWrapper(stdout, encoding='utf-8'), io.TextIOWrapper(stderr, encoding='utf-8')
            with patch.object(sys, 'argv', ['recipe', '--project', str(project), '--output', str(output), '--language', 'typescript']), \
                    patch.object(sys, 'stdout', out_text), patch.object(sys, 'stderr', err_text), \
                    patch.object(dev_guest_recipe, 'compile_managed', side_effect=ValueError('bundle failed')):
                code = dev_guest_recipe.main()
            out_text.flush(); err_text.flush()
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stdout.getvalue())['code'], 'compiler-input-or-build-failed')
            forwarded = stderr.getvalue()
            self.assertNotIn(b'PRIVATE-', forwarded)
            self.assertNotIn(str(captured).encode(), forwarded)
            rows = diagnostics.collect(b'', forwarded, project, project, {'src/main.ts'})
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['path'], rows[0]['line'], rows[0]['column']), ('src/main.ts', 15, 5))
            self.assertIn('Expected ";" but found "is"', rows[0]['message'])
            # Unknown capture metadata yields no invented source diagnostic.
            (output / 'source-inputs.json').write_bytes(common.encode({'src/other.ts': {}}))
            absent = io.BytesIO(); absent_text = io.TextIOWrapper(absent, encoding='utf-8')
            with patch.object(sys, 'stderr', absent_text):
                dev_guest_recipe.diagnostics(output, 'typescript')
            absent_text.flush(); self.assertEqual(absent.getvalue(), b'')
            payload = root / 'payload'
            dev_tool_distribution.recipe(payload, 'typescript')
            self.assertEqual((payload / 'recipe/tools/dev_workflow/diagnostics.py').read_bytes(),
                             (repository / 'tools/dev_workflow/diagnostics.py').read_bytes())

    def fixture(self, root):
        from tools.dev_managed_distribution import pack
        inputs, sdk = root / "input", root / "sdk"
        (inputs / "lib").mkdir(parents=True)
        sdk.mkdir()
        (inputs / "lib/compiler.bin").write_bytes(b"captured compiler")
        (inputs / "cache-entry").write_bytes(b"immutable dependency")
        value = pack({"compiler": inputs}, sdk)
        return inputs, sdk, value

    def test_expansion_is_private_and_source_is_immutable(self):
        from tools.dev_managed_tools import unpack
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs, sdk, _value = self.fixture(root)
            target = unpack(sdk, root / "attempt", lambda: None)
            self.assertEqual((target / "compiler/lib/compiler.bin").read_bytes(), b"captured compiler")
            (target / "compiler/cache-entry").write_bytes(b"private lock")
            self.assertEqual((inputs / "cache-entry").read_bytes(), b"immutable dependency")
            with self.assertRaisesRegex(common.DevError, "staging-must-be-fresh"):
                unpack(sdk, root / "attempt", lambda: None)

    def test_changed_member_and_path_escape_are_rejected(self):
        from tools.dev_managed_tools import manifest, unpack
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _inputs, sdk, value = self.fixture(root)
            for path in ("../outside", "/outside", "compiler/../outside"):
                changed = copy.deepcopy(value)
                changed["files"][0]["path"] = path
                with self.assertRaises(common.DevError):
                    manifest(changed)
            value["files"][0]["sha256"] = "sha256:" + "a" * 64
            value["identity"] = common.digest(common.encode({k: v for k, v in value.items() if k != "identity"}))
            (sdk / "managed-inputs.json").write_bytes(common.encode(value))
            with self.assertRaisesRegex(common.DevError, "file-digest"):
                unpack(sdk, root / "attempt", lambda: None)

    def test_expansion_observes_cancellation_and_finite_byte_budget(self):
        from tools.dev_managed_tools import manifest, unpack
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _inputs, sdk, value = self.fixture(root)
            def cancelled():
                raise common.DevError("build-superseded")
            with self.assertRaisesRegex(common.DevError, "build-superseded"):
                unpack(sdk, root / "attempt", cancelled)
            with patch("tools.dev_managed_tools.MAX_BYTES", 1):
                with self.assertRaisesRegex(common.DevError, "expanded-limit"):
                    manifest(value)

    @unittest.skipUnless(os.name == "posix", "Linux compiler distribution symlinks")
    def test_distribution_materializes_internal_links_and_rejects_external_links(self):
        from tools.dev_managed_distribution import pack
        from tools.dev_managed_tools import unpack
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = root / "inputs"
            inputs.mkdir()
            (inputs / "tool").write_bytes(b"actual compiler")
            (inputs / "alias").symlink_to("tool")
            sdk = root / "sdk"
            sdk.mkdir()
            pack({"compiler": inputs}, sdk)
            target = unpack(sdk, root / "attempt", lambda: None)
            self.assertFalse((target / "compiler/alias").is_symlink())
            self.assertEqual((target / "compiler/alias").read_bytes(), b"actual compiler")
            (root / "outside").write_bytes(b"not an input")
            (inputs / "escaped").symlink_to(root / "outside")
            other = root / "other"
            other.mkdir()
            with self.assertRaisesRegex(common.DevError, "link-escape"):
                pack({"compiler": inputs}, other)


class DotnetRuntimeDistribution(unittest.TestCase):
    def installed(self, root):
        from tools.dotnet_guest.runtime import ADAPTERS

        source = root / "installed"
        source.mkdir()
        for name in ("packages", "package-hash", "package-hash-source", "component-composer", "http-errors", "http-errors-source"):
            (source / name).mkdir()
            (source / name / "input").write_bytes(name.encode())
        for name in ("runtime-inputs.json", "wasi-sdk.json", *(binary for _example, binary in ADAPTERS.values())):
            (source / name).write_bytes(name.encode())
        return source

    def test_runtime_adapters_survive_actual_distribution_pack_and_private_unpack(self):
        from tools.dev_managed_distribution import pack, retain_dotnet_support
        from tools.dev_managed_tools import unpack
        from tools.dotnet_guest.runtime import ADAPTERS

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self.installed(root)
            retained, sdk = root / "retained", root / "sdk"
            retain_dotnet_support(source, retained)
            sdk.mkdir()
            record = pack({"tools": retained}, sdk)
            target = unpack(sdk, root / "attempt", lambda: None)
            for _example, filename in ADAPTERS.values():
                path = "tools/" + filename
                self.assertIn(path, {row["path"] for row in record["files"]})
                self.assertEqual((target / path).read_bytes(), filename.encode())
                self.assertEqual((source / filename).read_bytes(), filename.encode())
            self.assertIn("tools/component-composer/input", {row["path"] for row in record["files"]})
            self.assertEqual((target / "tools/component-composer/input").read_bytes(), b"component-composer")
            self.assertEqual(ADAPTERS, {
                "socket": ("dotnet-socket-runtime", "socket-runtime.wasm"),
                "socket-managed": ("dotnet-managed-socket-runtime", "managed-socket-runtime.wasm"),
                "closed": ("dotnet-closed-runtime", "runtime.wasm"),
                "runtime": ("dotnet-activation-runtime", "activation-runtime.wasm"),
                "http": ("dotnet-http-runtime", "http-runtime.wasm"),
                "entropy": ("dotnet-noncrypto-entropy", "noncrypto-entropy.wasm"),
                "wall": ("dotnet-wall-clock-runtime", "wall-clock-runtime.wasm"),
                "closed-logging": ("dotnet-closed-logging-runtime", "closed-logging-runtime.wasm"),
                "runtime-logging": ("dotnet-activation-logging-runtime", "activation-logging-runtime.wasm"),
                "http-logging": ("dotnet-http-logging-runtime", "http-logging-runtime.wasm"),
                "runtime-managed": ("dotnet-managed-activation-runtime", "managed-activation-runtime.wasm"),
                "http-managed": ("dotnet-managed-http-runtime", "managed-http-runtime.wasm"),
                "runtime-managed-logging": ("dotnet-managed-activation-logging-runtime", "managed-activation-logging-runtime.wasm"),
                "http-managed-logging": ("dotnet-managed-http-logging-runtime", "managed-http-logging-runtime.wasm"),
            })

    def test_missing_selected_composer_fails_before_a_distribution_can_be_published(self):
        from tools.dev_managed_distribution import retain_dotnet_support
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self.installed(root)
            (source / "component-composer/input").unlink()
            (source / "component-composer").rmdir()
            with self.assertRaises(FileNotFoundError):
                retain_dotnet_support(source, root / "retained")
            self.assertFalse((root / "managed.zip").exists())

    def test_bcl_patch_tool_and_source_survive_actual_pack_and_private_unpack(self):
        from tools.dev_managed_distribution import pack, retain_dotnet_support
        from tools.dev_managed_tools import unpack

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = self.installed(root)
            retained, sdk = root / "retained", root / "sdk"
            retain_dotnet_support(source, retained)
            sdk.mkdir()
            record = pack({"tools": retained}, sdk)
            target = unpack(sdk, root / "attempt", lambda: None)
            for name in ("http-errors", "http-errors-source"):
                path = "tools/" + name + "/input"
                self.assertIn(path, {row["path"] for row in record["files"]})
                self.assertEqual((target / path).read_bytes(), name.encode())
                self.assertEqual((source / name / "input").read_bytes(), name.encode())

    def test_missing_bcl_patch_tool_or_source_fails_before_publication(self):
        from tools.dev_managed_distribution import retain_dotnet_support

        for name in ("http-errors", "http-errors-source"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = self.installed(root)
                (source / name / "input").unlink()
                (source / name).rmdir()
                with self.assertRaises(FileNotFoundError):
                    retain_dotnet_support(source, root / "retained")
                self.assertFalse((root / "sdk/managed-inputs.json").exists())

    def test_missing_pending_or_http_adapter_fails_before_a_distribution_can_be_published(self):
        from tools.dev_managed_distribution import retain_dotnet_support

        for filename in ("activation-runtime.wasm", "http-runtime.wasm"):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = self.installed(root)
                (source / filename).unlink()
                with self.assertRaises(FileNotFoundError):
                    retain_dotnet_support(source, root / "retained")
                self.assertFalse((root / "managed.zip").exists())


class NativeDifferential(unittest.TestCase):
    def report(self, operating_system):
        applications = {}
        for name in ("greeting", "word-count", "shipping"):
            applications[name] = {"passed": True, "environment": "portable", "cleanup": "owned-native-host-reaped",
                "identity": {"artifacts": {"component": "sha256:" + "a" * 64}, "hostAbi": common.HOST_ABI,
                    "runtime": {"runs": [{"os": operating_system.lower(), "productionNode": False,
                                          "runtimeProfile": "standard-v1"}]}},
                "results": [{"id": name, "status": "passed", "outcomeKnown": True, "category": "success",
                             "inputSha256": "sha256:" + "b" * 64, "payloadSha256": "sha256:" + "c" * 64,
                             "platformCode": None}]}
        return {"schemaVersion": "latent.dev.portable-applications.v1", "os": operating_system, "passed": True,
            "execution": "actual-component-production-wasmtime", "compilerInExecutionPath": False,
            "outsideCheckout": True, "cleanup": "owned-processes-reaped", "language": "rust", "ownerIssue": 544,
            "applications": applications}

    def test_actual_bytes_component_and_native_host_must_all_match(self):
        from tools.compare_portable_guest_tests import compare
        windows, linux = self.report("Windows"), self.report("Linux")
        self.assertTrue(compare(common.encode(windows), common.encode(linux))["passed"])
        for mutate in (
            lambda r: r["applications"]["greeting"]["results"][0].update(payloadSha256="sha256:" + "d" * 64),
            lambda r: r["applications"]["greeting"]["identity"]["artifacts"].update(component="sha256:" + "d" * 64),
            lambda r: r["applications"]["greeting"]["results"][0].update(status="unsupported"),
            lambda r: r["applications"]["greeting"]["identity"]["runtime"]["runs"][0].update(os="windows"),
        ):
            changed = copy.deepcopy(linux)
            mutate(changed)
            with self.assertRaises(common.DevError):
                compare(common.encode(windows), common.encode(changed))


class CompilerDownloadBounds(unittest.TestCase):
    def setUp(self):
        import hashlib
        from tools import build_dev_guest_tools
        self.builder = build_dev_guest_tools
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "archive"
        self.data = b"verified compiler bytes"
        self.source = {"url": "https://example.invalid/compiler", "maximum": len(self.data),
                       "sha256": "sha256:" + hashlib.sha256(self.data).hexdigest()}

    def transfer(self, *, data=None, elapsed=0):
        import io
        from unittest.mock import Mock
        stream = io.BytesIO(self.data if data is None else data)
        self.clock = 0
        def read(size):
            self.clock = elapsed
            return stream.read(size)
        incoming = Mock()
        incoming.__enter__ = Mock(return_value=incoming)
        incoming.__exit__ = Mock(return_value=False)
        incoming.read1.side_effect = read
        with patch.object(self.builder.urllib.request, "urlopen", return_value=incoming) as opened, \
                patch.object(self.builder.time, "monotonic", side_effect=lambda: self.clock):
            self.builder.download(self.path, self.source)
        opened.assert_called_once_with(self.source["url"], timeout=min(60, self.source.get("timeoutSeconds", self.builder.DOWNLOAD_TIMEOUT_SECONDS)))
        self.assertTrue(all(0 < call.args[0] <= len(self.data) + 1 for call in incoming.read1.call_args_list))

    def test_small_default_transfer_accepts_only_pinned_bytes(self):
        self.transfer(elapsed=89)
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_pinned_zig_transfer_can_exceed_small_archive_deadline(self):
        pin = self.builder.SOURCES["zig"]
        self.assertEqual((pin["maximum"], pin["sha256"]),
                         (self.builder.ZIG_BYTES, "sha256:" + self.builder.ZIG_SHA256))
        self.assertEqual(pin["timeoutSeconds"], self.builder.DOWNLOAD_TIMEOUT_SECONDS)
        self.source["timeoutSeconds"] = pin["timeoutSeconds"]
        self.transfer(elapsed=120)
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertTrue(all("timeoutSeconds" not in source for name, source in self.builder.SOURCES.items() if name != "zig"))

    def test_default_deadline_is_not_extended(self):
        with self.assertRaisesRegex(common.DevError, "compiler-download-deadline"):
            self.transfer(elapsed=self.builder.DOWNLOAD_TIMEOUT_SECONDS)
        self.assertFalse(self.path.exists())

    def test_large_archive_deadline_still_rejects_at_boundary(self):
        self.source["timeoutSeconds"] = 300
        with self.assertRaisesRegex(common.DevError, "compiler-download-deadline"):
            self.transfer(elapsed=300)
        self.assertFalse(self.path.exists())

    def test_eof_cannot_hide_an_expired_deadline(self):
        with self.assertRaisesRegex(common.DevError, "compiler-download-deadline"):
            self.transfer(data=b"", elapsed=self.builder.DOWNLOAD_TIMEOUT_SECONDS)

    def test_one_extra_byte_is_rejected_before_writing_or_digesting(self):
        with patch.object(self.builder, "file_digest") as digest:
            with self.assertRaisesRegex(common.DevError, "compiler-download-byte-limit"):
                self.transfer(data=self.data + b"!")
            digest.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_truncated_changed_and_empty_archives_still_fail_digest(self):
        for data in (self.data[:-1], b"x" * len(self.data), b""):
            with self.subTest(data=data):
                self.path.unlink(missing_ok=True)
                with self.assertRaises(common.DevError):
                    self.transfer(data=data)

    def test_invalid_limits_fail_before_network_or_output(self):
        for field, values in (("timeoutSeconds", (0, -1, 601, True, 90.0, "90")),
                              ("maximum", (0, -1, False, "100"))):
            for value in values:
                source = dict(self.source, **{field: value})
                with self.subTest(field=field, value=value), \
                        patch.object(self.builder.urllib.request, "urlopen") as opened:
                    with self.assertRaises(common.DevError):
                        self.builder.download(self.path, source)
                    opened.assert_not_called()
                    self.assertFalse(self.path.exists())

    def test_existing_file_and_symlink_are_not_replaced(self):
        target = self.path.with_name("target")
        target.write_bytes(b"unrelated")
        for linked in (False, True):
            with self.subTest(linked=linked):
                self.path.unlink(missing_ok=True)
                if linked:
                    self.path.symlink_to(target)
                else:
                    self.path.write_bytes(b"prior")
                with patch.object(self.builder.urllib.request, "urlopen") as opened:
                    with self.assertRaises(FileExistsError):
                        self.builder.download(self.path, self.source)
                    opened.assert_not_called()
                self.assertEqual(target.read_bytes(), b"unrelated")
                self.assertEqual(self.path.read_bytes(), b"unrelated" if linked else b"prior")

    def test_network_failure_is_not_retried(self):
        failure = TimeoutError("synthetic socket timeout")
        with patch.object(self.builder.urllib.request, "urlopen", side_effect=failure) as opened:
            with self.assertRaises(TimeoutError) as caught:
                self.builder.download(self.path, self.source)
            self.assertIs(caught.exception, failure)
            self.assertEqual(opened.call_count, 1)

    def test_selected_archives_retry_opening_timeouts_only_on_the_same_url(self):
        import io
        from tools import dev_managed_distribution
        selected = {name: self.builder.SOURCES[name] for name in ("zig", "wasm-tools")}
        selected.update(dev_managed_distribution.SOURCES)
        for name, archive in selected.items():
            with self.subTest(name=name):
                self.source.update(url=archive["url"], connectionAttempts=archive["connectionAttempts"])
                failures = [TimeoutError("first response"),
                            self.builder.urllib.error.URLError(TimeoutError("second response"))]
                with patch.object(self.builder.urllib.request, "urlopen",
                                  side_effect=[*failures, io.BytesIO(self.data)]) as opened, \
                        patch.object(self.builder.time, "monotonic", return_value=0):
                    self.builder.download(self.path, self.source)
                self.assertEqual(self.path.read_bytes(), self.data)
                self.assertEqual(opened.call_count, 3)
                for call in opened.call_args_list:
                    self.assertEqual(call.args, (self.source["url"],))
                    self.assertEqual(call.kwargs, {"timeout": 60})
                self.path.unlink()

    def test_zig_connection_exhaustion_keeps_the_failure_and_discards_output(self):
        self.source["connectionAttempts"] = 3
        failure = TimeoutError("unavailable peer")
        with patch.object(self.builder.urllib.request, "urlopen", side_effect=failure) as opened, \
                patch.object(self.builder.time, "monotonic", return_value=0):
            with self.assertRaises(TimeoutError) as caught:
                self.builder.download(self.path, self.source)
        self.assertIs(caught.exception, failure)
        self.assertEqual(opened.call_count, 3)
        self.assertFalse(self.path.exists())

    def test_connection_retries_share_the_original_deadline(self):
        self.source.update(connectionAttempts=3, timeoutSeconds=70)
        self.clock = 0
        def unavailable(*args, **kwargs):
            self.clock += min(40, kwargs["timeout"])
            raise TimeoutError("busy peer")
        with patch.object(self.builder.urllib.request, "urlopen", side_effect=unavailable) as opened, \
                patch.object(self.builder.time, "monotonic", side_effect=lambda: self.clock):
            with self.assertRaisesRegex(common.DevError, "compiler-download-deadline"):
                self.builder.download(self.path, self.source)
        self.assertEqual([call.kwargs["timeout"] for call in opened.call_args_list], [60, 30])
        self.assertEqual(self.clock, 70)
        self.assertFalse(self.path.exists())

    def test_enabled_connection_retries_do_not_retry_http_or_other_transport_errors(self):
        import io
        self.source["connectionAttempts"] = 3
        errors = [self.builder.urllib.error.HTTPError(self.source["url"], 403, "denied", {}, None),
                  self.builder.urllib.error.URLError(ConnectionResetError("reset"))]
        for failure in errors:
            with self.subTest(failure=failure), \
                    patch.object(self.builder.urllib.request, "urlopen", side_effect=failure) as opened:
                with self.assertRaises(self.builder.urllib.error.URLError) as caught:
                    self.builder.download(self.path, self.source)
                self.assertIs(caught.exception, failure)
                self.assertEqual(opened.call_count, 1)
                self.assertFalse(self.path.exists())

        url = "https://github.com/example/compiler/releases/download/v1/archive.tar.gz"
        self.source["url"] = url
        expired = self.builder.urllib.error.HTTPError(url, 618, "jwt:expired", {}, None)
        with patch.object(self.builder.urllib.request, "urlopen", side_effect=[expired, io.BytesIO(self.data)]) as opened:
            self.builder.download(self.path, self.source)
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(opened.call_count, 2)
        refreshed = opened.call_args.args[0]
        self.assertEqual(refreshed.full_url.split("?", 1)[0], url)
        self.assertEqual(refreshed.get_header("Cache-control"), "no-cache")

    def test_partial_body_timeout_is_not_retried_or_cached(self):
        from unittest.mock import Mock
        self.source["connectionAttempts"] = 3
        failure = TimeoutError("partial archive")
        incoming = Mock()
        incoming.__enter__ = Mock(return_value=incoming)
        incoming.__exit__ = Mock(return_value=False)
        incoming.read1.side_effect = [self.data[:3], failure]
        cache = self.path.with_name("cache")
        with patch.object(self.builder.urllib.request, "urlopen", return_value=incoming) as opened:
            with self.assertRaises(TimeoutError) as caught:
                self.builder.download(self.path, self.source, cache=cache)
        self.assertIs(caught.exception, failure)
        self.assertEqual(opened.call_count, 1)
        incoming.__exit__.assert_called_once()
        self.assertFalse(self.path.exists())
        self.assertEqual(list(cache.iterdir()), [])

    def test_invalid_connection_attempts_fail_before_network_or_output(self):
        for attempts in (0, -1, 4, True, 3.0, "3"):
            with self.subTest(attempts=attempts), \
                    patch.object(self.builder.urllib.request, "urlopen") as opened:
                with self.assertRaisesRegex(common.DevError, "compiler-download-attempts-invalid"):
                    self.builder.download(self.path, dict(self.source, connectionAttempts=attempts))
                opened.assert_not_called()
                self.assertFalse(self.path.exists())


class SelectedRecipeImports(unittest.TestCase):
    def test_dotnet_lazy_managed_entropy_import_is_owned_by_the_actual_staged_recipe(self):
        import subprocess
        staged = self.stage('dotnet')
        script = '''import importlib,pathlib,sys
root=pathlib.Path(sys.argv[1]).resolve();sys.path.insert(0,str(root))
module=importlib.import_module('tools.dotnet_guest.managed_entropy')
assert callable(module.prepare)
for name,loaded in tuple(sys.modules.items()):
    if name.startswith('tools.') and getattr(loaded,'__file__',None):
        assert pathlib.Path(loaded.__file__).resolve().is_relative_to(root),name
print('owned-managed-entropy-import')
'''
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(staged)],
            cwd=staged.parent, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace')[:4096])
        self.assertEqual(result.stdout.decode('ascii').splitlines(), ['owned-managed-entropy-import'])
        self.assertEqual(result.stderr, b'')
        self.assertEqual((staged/'tools/dotnet_guest/managed_entropy.py').read_bytes(),
            (Path(__file__).resolve().parents[2]/'tools/dotnet_guest/managed_entropy.py').read_bytes())
    def test_missing_staged_dotnet_entropy_helper_never_falls_back_to_checkout(self):
        import subprocess
        staged = self.stage('dotnet')
        (staged/'tools/dotnet_guest/managed_entropy.py').unlink(missing_ok=True)
        script = '''import importlib,pathlib,sys
sys.path.insert(0,str(pathlib.Path(sys.argv[1]).resolve()))
importlib.import_module('tools.dotnet_guest.managed_entropy')
'''
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(staged)],
            cwd=staged.parent, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"ModuleNotFoundError: No module named 'tools.dotnet_guest.managed_entropy'", result.stderr)
        self.assertEqual(result.stdout, b'')

    def stage(self, language):
        from tools.dev_tool_distribution import recipe
        owned = tempfile.TemporaryDirectory()
        self.addCleanup(owned.cleanup)
        payload = Path(owned.name) / "payload"
        payload.mkdir()
        recipe(payload, language)
        return payload / "recipe"

    def load(self, staged, module):
        import subprocess
        script = """import importlib, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
adapter = importlib.import_module('tools.dev_guest_recipe')
owner = importlib.import_module(sys.argv[2])
profile = importlib.import_module('tools.dev_workflow.transaction_profile')
assert callable(profile.policies)
assert callable(importlib.import_module('tools.dev_workflow.order_draft').names)
shared = importlib.import_module('tools.rust_capsule_build')
assert owner.package_inputs is shared.package_inputs
assert callable(adapter.compile_managed) and callable(owner.build)
for name, loaded in tuple(sys.modules.items()):
    if name.startswith('tools.') and getattr(loaded, '__file__', None):
        assert pathlib.Path(loaded.__file__).resolve().is_relative_to(root), name
print('selected-recipe-imports-owned')
"""
        return subprocess.run([sys.executable, "-I", "-B", "-c", script, str(staged), module],
                              cwd=staged.parent, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=30, check=False)

    def test_all_six_actual_selected_recipes_import_without_checkout_fallback(self):
        modules = {"rust": "tools.rust_capsule_build", "c": "tools.c_capsule_build",
                   "java": "tools.java_capsule_build", "dotnet": "tools.dotnet_guest.build",
                   "go": "tools.go_capsule_build", "typescript": "tools.typescript_guest.build"}
        for language, module in modules.items():
            with self.subTest(language=language):
                staged = self.stage(language)
                self.assertEqual((staged / 'tools/rust_standard_logging_inputs.py').is_file(), language == 'rust')
                from tools.rust_capsule_project import host_projection_inputs
                if language == 'rust':
                    self.assertTrue((staged / 'tools/dev_workflow/diagnostics.py').is_file())
                    self.assertTrue(all((staged / name).is_file() for name in host_projection_inputs()))
                else:
                    self.assertFalse((staged / 'tools/result_owner_bytes.py').exists())
                    self.assertFalse((staged / 'crates/vendor/bytes').exists())
                result = self.load(staged, module)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace")[:4096])
                self.assertEqual(result.stdout.decode("ascii").splitlines(), ["selected-recipe-imports-owned"])
                self.assertEqual(result.stderr, b"")

    def test_missing_captured_shared_helper_cannot_import_from_checkout(self):
        staged = self.stage("go")
        (staged / "tools/guest_compatibility_build.py").unlink()
        result = self.load(staged, "tools.go_capsule_build")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"guest_compatibility_build", result.stderr)
        self.assertNotIn(b"selected-recipe-imports-owned", result.stdout)


class HelperRuntimeImports(unittest.TestCase):
    def archive(self):
        from tools import build_dev_frontend as builder
        owned = tempfile.TemporaryDirectory(); self.addCleanup(owned.cleanup)
        root = Path(owned.name); helper = root / 'helper.pyz'
        builder.helper(helper)
        return root, helper

    def probe(self, root, helper, *, dispatch=False):
        import subprocess
        script = '''import importlib,pathlib,sys
archive=pathlib.Path(sys.argv[1]).resolve();sys.path.insert(0,str(archive))
module=importlib.import_module('tools.dev_workflow.node_scenarios')
from tools.dev_workflow.common import DevError
if sys.argv[2]=='dispatch':
 try:
  module.run(pathlib.Path.cwd(),{'environment':'invalid','selection':[]})
 except DevError as error:
  assert error.code=='linux-test-cannot-fallback-to-portable',error.code
 else:raise AssertionError('original scenario admission fence missing')
for name in ('tools.guest_compatibility_outcomes','tools.guest_compatibility','tools.guest_compatibility_context','tools.guest_runtime_receipts'):
 importlib.import_module(name)
from tools import guest_compatibility as compatibility,guest_compatibility_context as context,guest_compatibility_outcomes as outcomes
from tools.dev_workflow.common import digest,encode,HOST_ABI
if sys.platform=='win32':
 # This is a Linux helper: its Windows anchor owner is intentionally absent.
 # Only fixture file reads use the host path here; Linux exercises the real owner.
 from tools.dev_workflow import paths
 def fixture_read(root,name,maximum=262144):
  raw=(root/name).read_bytes();assert 0<len(raw)<=maximum;return raw
 paths.read=fixture_read
for language in compatibility.LANGUAGES:
 source=pathlib.Path.cwd()/language;output=source/'build';output.mkdir(parents=True)
 inputs=encode({});(output/'source-inputs.json').write_bytes(inputs)
 report=compatibility.report(language,digest(inputs),digest(b'component'),HOST_ABI,[],[])
 selected=context.create(report,[],{'state':'absent'})
 (output/'compatibility-report.json').write_bytes(encode(report))
 (output/'compatibility-context.json').write_bytes(encode(selected))
 captured=outcomes.from_build(source,{'artifacts':{'component':'build/component.wasm'}},
  {'source':digest(b'frontend'),'artifacts':{'component':report['componentDigest']}})
 assert captured.context_state=='observed',language
 assert captured.context==selected,language
for name in ('tools.guest_compatibility_context_build','tools.guest_emitted_code',
             'tools.guest_api_analysis','tools.guest_compiler_capture','tools.guest_compiler_edges',
             'tools.typescript_guest.buffer_profile',
             'tools.typescript_guest.net_profile','tools.typescript_guest.runtime_profile'):
 importlib.import_module(name)
# Exercise the actual selected Net lazy reader, not just unselected imports.
from tools.guest_compatibility_context_build import typescript_net_materials
from tools.typescript_guest import net_profile
recipe={};captured={};identities={}
for part,path in zip(context.NET_PARTS,(net_profile.BACKEND,net_profile.TRANSPORT,net_profile.BINDINGS,
                                      net_profile.RESOLVER,net_profile.DECLARATION,net_profile.WIT)):
 row={'digest':digest(part.encode()),'size':1};recipe[path]=row;identities[part]=row['digest']
 if part in {'declaration','interface'}:captured['vendor/lsf/'+path]=row
recipe['tools/typescript_guest/net_profile.py']={'digest':digest(b'selector'),'size':1}
selection=net_profile.selected({'standardNetModules':['node:net'],'standardNetProfile':context.NET_PROFILE,
                               'standardNetIdentities':identities},identities)
materials=typescript_net_materials(encode(selection),encode(recipe),encode(captured))
assert [row['name'] for row in materials]==list(context.NET_MATERIALS)
assert all(row['profile']==context.NET_PROFILE for row in materials)
selection['maximumSocketStates']=3
try:typescript_net_materials(encode(selection),encode(recipe),encode(captured))
except DevError as error:assert error.code=='compatibility-context-net-selection-drift'
else:raise AssertionError('rehashed Net selection borrowed another implementation')
for name,loaded in tuple(sys.modules.items()):
 if name.startswith('tools.') and getattr(loaded,'__file__',None):
  assert str(pathlib.Path(loaded.__file__)).startswith(str(archive)),name
print('real-helper-runtime-imports-owned')
'''
        return subprocess.run([sys.executable, '-I', '-B', '-c', script, str(helper), 'dispatch' if dispatch else 'imports'],
            cwd=root, capture_output=True, timeout=30, check=False)

    def test_actual_built_helper_imports_runtime_closure_without_checkout_or_node_fallback(self):
        root, helper = self.archive(); result = self.probe(root, helper)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace')[:4096])
        self.assertEqual(result.stdout.splitlines(), [b'real-helper-runtime-imports-owned'])
        self.assertEqual(result.stderr, b'')

    @unittest.skipUnless(os.name == 'posix', 'Linux helper dispatch requires the real pwd module')
    def test_linux_helper_dispatch_reaches_original_scenario_fence_without_node_work(self):
        root, helper = self.archive(); result = self.probe(root, helper, dispatch=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace')[:4096])
        self.assertEqual(result.stdout.splitlines(), [b'real-helper-runtime-imports-owned'])
        self.assertEqual(result.stderr, b'')

    def test_missing_captured_outcome_module_cannot_be_imported_from_checkout(self):
        import zipfile
        for missing in ('guest_compatibility_outcomes', 'guest_compatibility_context_build',
                        'guest_emitted_code', 'typescript_guest/buffer_profile',
                        'typescript_guest/net_profile', 'typescript_guest/runtime_profile'):
            with self.subTest(missing=missing):
                root, helper = self.archive(); incomplete = root / 'incomplete.pyz'
                with zipfile.ZipFile(helper) as source, zipfile.ZipFile(incomplete, 'x') as target:
                    for row in source.infolist():
                        if row.filename != 'tools/' + missing + '.py':
                            target.writestr(row, source.read(row.filename))
                result = self.probe(root, incomplete)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(missing.split('/')[-1].encode(), result.stderr)


if __name__ == "__main__":
    unittest.main()
