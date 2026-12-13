"""Owned attempts, real subprocess failures and installed-operator package assembly."""
from __future__ import annotations

import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_workflow import build, build_cache, common, paths, project, snapshot, state
from tools.tests.test_dev_contracts import descriptor


class BuildCacheUsageLimits(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "attempt"
        paths.new_directory(self.root)

    def observe_repeated_entries(self, count):
        # Exercise the real traversal/bounds without creating 65,536 files in CI.
        # Keep a real DirEntry so POSIX and Windows metadata paths are covered.
        sample = self.root / "sample"
        sample.write_bytes(b"x")
        with os.scandir(self.root) as entries:
            entry = next(entries)
            entry.stat(follow_symlinks=False)
        with patch.object(build_cache.os, "scandir") as scan:
            scan.return_value.__enter__.return_value = iter([entry] * count)
            return build_cache.usage(self.root)

    def test_managed_build_tree_exceeding_previous_limit_is_accepted(self):
        self.assertEqual(self.observe_repeated_entries(32769), (32769, 32769))

    def test_exact_default_entry_limit_is_accepted(self):
        self.assertEqual(self.observe_repeated_entries(build_cache.MAX_ENTRIES),
                         (build_cache.MAX_ENTRIES, build_cache.MAX_ENTRIES))

    def test_default_entry_overflow_is_rejected(self):
        with self.assertRaisesRegex(common.DevError, "build-cache-file-limit"):
            self.observe_repeated_entries(build_cache.MAX_ENTRIES + 1)

    def test_real_tree_counts_directories_and_files(self):
        child = self.root / "nested"
        paths.new_directory(child)
        (child / "source.rs").write_bytes(b"x")
        with patch.object(build_cache, "MAX_ENTRIES", 2):
            self.assertEqual(build_cache.usage(self.root), (2, 1))
            (child / "extra.rs").write_bytes(b"x")
            with self.assertRaisesRegex(common.DevError, "build-cache-file-limit"):
                build_cache.usage(self.root)

    def test_byte_limit_is_independent_of_entry_capacity(self):
        payload = self.root / "payload"
        payload.write_bytes(b"x")
        with patch.object(build_cache, "MAX_BYTES", 1):
            self.assertEqual(build_cache.usage(self.root), (1, 1))
            payload.write_bytes(b"xx")
            with self.assertRaisesRegex(common.DevError, "build-cache-byte-limit"):
                build_cache.usage(self.root)

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlink creation")
    def test_compiler_created_symlink_is_still_rejected(self):
        (self.root / "link").symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaisesRegex(common.DevError, "build-cache-link-or-mount-rejected"):
            build_cache.usage(self.root)
        with self.assertRaisesRegex(common.DevError, "build-cache-link-or-mount-rejected"):
            build_cache.usage(self.root, compiling=True)
        link = self.root / "link"
        def replace_link(_delay):
            link.unlink()
            link.write_bytes(b"replacement")
        with patch.object(build_cache.time, "sleep", side_effect=replace_link), \
                self.assertRaisesRegex(common.DevError, "build-cache-link-or-mount-rejected"):
            build_cache.usage(self.root, compiling=True)
        link.unlink()
        link.symlink_to(self.root.parent, target_is_directory=True)
        with patch.object(build_cache.time, "sleep", side_effect=lambda _delay: link.unlink()) as delay:
            self.assertEqual(build_cache.usage(self.root, compiling=True), (1, 0))
            delay.assert_called_once_with(0.02)

    @unittest.skipUnless(os.name == "posix", "requires POSIX FIFO creation")
    def test_compiler_created_special_file_is_still_rejected(self):
        os.mkfifo(self.root / "pipe", 0o600)
        with self.assertRaisesRegex(common.DevError, "build-cache-special-file-rejected"):
            build_cache.usage(self.root)

    def test_depth_limit_is_still_enforced(self):
        current = self.root
        for _ in range(65):
            current = current / "d"
            paths.new_directory(current)
        with self.assertRaisesRegex(common.DevError, "build-cache-depth-limit"):
            build_cache.usage(self.root)


class BuildAttempts(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.root, self.source = self.directory / "controller", self.directory / "source"
        paths.new_directory(self.root)
        paths.new_directory(self.source)
        paths.new_directory(self.source / "src")
        self.python = Path(sys.executable).resolve()
        self.descriptor = descriptor()
        self.descriptor["build"].update(argv=["python", "-I", "stage.py"],
            hostTargets=["windows-x86_64", "linux-x86_64"], timeoutSeconds=10,
            tools=[{"name": "python", "path": self.python.name, "version": "3.13.17",
                    "sha256": paths.digest_file(self.python.parent, self.python.name, 268435456)[0]}])

    def inputs(self, program: bytes):
        paths.write_new(self.source / "src/stage.py", program)
        record, _ = snapshot.observe(self.source, ["src"])
        paths.write_new(self.source / "snapshot.json", common.encode(record))
        return record

    def execute(self, cli: Path | None = None, *, measure=False):
        return build.execute(self.root, self.source, self.descriptor, self.python.parent,
            trusted=project.trust_identity(self.descriptor), cli=cli or self.python, measure=measure)

    def test_build_costs_follow_the_verified_attempt_without_changing_signing_receipts(self):
        from types import SimpleNamespace
        from tools.dev_node_application_probe import observe_build, observe_reuse

        record = self.inputs(b"pass\n")
        def compile_fixture(_root, working, descriptor, *_args):
            (working / "output").mkdir()
            for name, relative in descriptor["artifacts"].items():
                if name != "packageRoot":
                    paths.write_new(working / relative, name.encode())
            return []

        with patch.object(build, "compile_recipe", side_effect=compile_fixture) as compiler, \
                patch.object(build.build_artifacts, "package", return_value={}), \
                patch("tools.dev_workflow.build_provenance.complete"):
            first = self.execute(measure=True)
            reused = self.execute(measure=True)
        compiler.assert_called_once()
        report = {}
        observe_build(report, "initial", SimpleNamespace(stdout=common.encode({"result": first})))
        observe_reuse(report, "initial", reused)
        costs = report["buildCosts"]["initial"]
        self.assertEqual(costs["fresh"]["componentBytes"], len(b"component"))
        self.assertEqual(costs["reused"]["snapshotBytes"], record["bytes"])
        self.assertEqual(costs["reused"]["compileMicros"], 0)
        with self.assertRaisesRegex(common.DevError, "watch-warm-build-mismatch"):
            observe_reuse(report, "initial", {**reused, "buildKey": common.digest(b"another")})
        first.pop("buildObservation")
        reused.pop("buildObservation")
        self.assertEqual(first, reused)
        self.assertEqual(state.load(self.root, "last-build.json")["receipt"], first)

    def test_failed_attempts_are_fresh_and_preserve_accepted_build(self):
        record = self.inputs(b"from pathlib import Path\nimport sys\nPath('../output').mkdir()\nsys.exit(1)\n")
        accepted = {"sourceDirectory": "earlier", "receipt": {"source": "earlier"}}
        state.atomic(self.root, "last-build.json", accepted)
        for _ in range(6 if os.name == "posix" else 2):
            with self.assertRaisesRegex(common.DevError, "guest-build-failed"):
                self.execute()
            self.assertEqual(state.load(self.root, "last-build.json"), accepted)
            self.assertFalse((self.source / "output").exists())
            self.assertEqual(snapshot.observe(self.source, ["src"])[0], record)
            attempts = list((self.root / "builds").iterdir())
            self.assertLessEqual(len(attempts), build_cache.MAX_ATTEMPTS)
            self.assertTrue(all(build_cache.owner(item)["state"] == "failed" for item in attempts))

    def test_build_key_separates_source_recipe_tools_abi_host_target_and_packager(self):
        record = self.inputs(b"pass\n")
        def key(record=record, value=self.descriptor, host="linux-x86_64", packager="sha256:" + "a" * 64):
            return build_cache.identity(record, value, project.trust_identity(value), host, packager)
        initial = key()
        self.assertNotEqual(initial, key(record={**record, "identity": "sha256:" + "d" * 64}))
        self.assertNotEqual(initial, key(host="windows-x86_64"))
        self.assertNotEqual(initial, key(packager="sha256:" + "b" * 64))
        for modify in (lambda v: v["build"]["argv"].append("--changed"),
                       lambda v: v["build"]["tools"][0].update(sha256="sha256:" + "c" * 64),
                       lambda v: v["template"].update(revision="d" * 40)):
            changed = copy.deepcopy(self.descriptor)
            modify(changed)
            self.assertNotEqual(initial, key(value=changed))
        with patch.object(build_cache, "HOST_ABI", "next-reviewed-abi"):
            self.assertNotEqual(initial, key())

    def test_changed_tool_is_rejected_before_allocating_or_running(self):
        self.inputs(b"raise AssertionError('must not execute')\n")
        self.descriptor["build"]["tools"][0]["sha256"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(common.DevError, "guest-tool-digest-mismatch"):
            self.execute()
        self.assertFalse((self.root / "builds").exists())

    def test_observed_cache_overflow_reaps_compiler_and_retains_no_success(self):
        self.inputs(b"from pathlib import Path\nimport time\nPath('../oversized').write_bytes(b'x'*8192)\ntime.sleep(60)\n")
        with patch.object(build_cache, "MAX_BYTES", 4096), self.assertRaisesRegex(common.DevError, "build-cache-byte-limit"):
            self.execute()
        attempt, = (self.root / "builds").iterdir()
        self.assertEqual(build_cache.owner(attempt)["state"], "failed")
        self.assertFalse((self.root / "last-build.json").exists())

    def test_usage_counts_directories_and_files_at_the_exact_entry_limit(self):
        child = self.root / "compiler-inputs"
        paths.new_directory(child)
        (child / "source.rs").write_bytes(b"fn main() {}")
        with patch.object(build_cache, "MAX_ENTRIES", 2):
            self.assertEqual(build_cache.usage(self.root), (2, 12))
            (child / "extra.rs").write_bytes(b"x")
            with self.assertRaisesRegex(common.DevError, "build-cache-file-limit"):
                build_cache.usage(self.root)
        self.assertEqual(build_cache.MAX_ENTRIES, 65536)
        self.assertEqual(build_cache.MAX_BYTES, 4 * 1024 * 1024 * 1024)
        self.assertEqual(build_cache.MAX_ATTEMPTS, 4)

    def test_observed_entry_overflow_reaps_compiler_and_preserves_previous_build(self):
        self.inputs(b"from pathlib import Path\nimport time\n"
                    b"for i in range(64): Path('../entry-' + str(i)).touch()\n"
                    b"time.sleep(60)\n")
        previous = {"sourceDirectory": "earlier", "receipt": {"source": "earlier"}}
        state.atomic(self.root, "last-build.json", previous)
        with patch.object(build_cache, "MAX_ENTRIES", 32), \
                self.assertRaisesRegex(common.DevError, "build-cache-file-limit") as error:
            self.execute()
        self.assertFalse(error.exception.uncertain)
        attempt, = (self.root / "builds").iterdir()
        self.assertEqual(build_cache.owner(attempt)["state"], "failed")
        self.assertTrue(list((attempt / "source").glob("entry-*")), "the compiler must actually have run")
        self.assertEqual(state.load(self.root, "last-build.json"), previous)

    @unittest.skipUnless(os.name == "posix", "anchored Linux cache removal")
    def test_failed_attempt_cleanup_uses_the_same_entry_ceiling(self):
        self.inputs(b"import sys\nsys.exit(1)\n")
        for _ in range(build_cache.MAX_ATTEMPTS):
            with self.assertRaisesRegex(common.DevError, "guest-build-failed"):
                self.execute()
        from tools.native_runtime import files
        with patch.object(files, "remove_tree", wraps=files.remove_tree) as remove:
            with self.assertRaisesRegex(common.DevError, "guest-build-failed"):
                self.execute()
            self.assertEqual(remove.call_count, 1)
            self.assertEqual(remove.call_args.kwargs["maximum"], build_cache.MAX_ENTRIES + 8)

    def test_slow_usage_scan_leaves_time_for_build_progress(self):
        clock = [10.0]
        scans = []
        def slow_usage(directory, *, compiling):
            self.assertFalse(compiling)
            self.assertEqual(directory, self.root)
            scans.append(clock[0])
            clock[0] += 0.8  # A measured scan can exceed the polling interval.
            return 31509, 519254887
        with patch.object(build_cache.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(build_cache, "usage", side_effect=slow_usage):
            check = build_cache.monitor(self.root)
            check()
            for _ in range(100):
                check()  # Hash/validation progress between resource observations.
            self.assertEqual(scans, [10.0])
            clock[0] += 0.49
            check()
            self.assertEqual(scans, [10.0])
            clock[0] += 0.02
            check()
            self.assertEqual(len(scans), 2)

    def test_usage_scan_failure_is_not_hidden_by_polling(self):
        with patch.object(build_cache.time, "monotonic", return_value=10.0), \
                patch.object(build_cache, "usage", side_effect=common.DevError("build-cache-byte-limit")):
            with self.assertRaisesRegex(common.DevError, "build-cache-byte-limit"):
                build_cache.monitor(self.root)()

    def test_reaped_deadline_can_be_cleaned_without_claiming_remote_outcome(self):
        self.inputs(b"import time\ntime.sleep(60)\n")
        self.descriptor["build"]["timeoutSeconds"] = 1
        with self.assertRaisesRegex(common.DevError, "(?:owned-process-command-deadline|build-deadline-exceeded)") as error:
            self.execute()
        self.assertFalse(error.exception.uncertain)
        attempt, = (self.root / "builds").iterdir()
        self.assertEqual(build_cache.owner(attempt)["state"], "failed")

    @unittest.skipUnless(os.name == "posix", "anchored Linux cache removal")
    def test_uncertain_attempts_are_retained_at_capacity(self):
        record = self.inputs(b"pass\n")
        for _ in range(build_cache.MAX_ATTEMPTS):
            attempt, _, _ = build_cache.allocate(self.root, self.source, record, self.descriptor,
                project.trust_identity(self.descriptor), "linux-x86_64", "sha256:" + "a" * 64)
            build_cache.transition(attempt, "uncertain")
        with self.assertRaisesRegex(common.DevError, "build-cache-full-retained-or-uncertain"):
            self.execute()
        self.assertEqual(len(list((self.root / "builds").iterdir())), build_cache.MAX_ATTEMPTS)

    @unittest.skipUnless(os.environ.get("LSF_DEV_PACKAGER") and os.environ.get("LSF_DEV_BUILD_INPUTS"),
                         "requires actual installed operator and maintained compiled component inputs")
    def test_actual_packager_cache_hit_tampering_and_separate_source_tree(self):
        inputs = Path(os.environ["LSF_DEV_BUILD_INPUTS"])
        payload = self.source / "src/payload"
        paths.new_directory(payload)
        manifest = common.decode(paths.read(inputs, "package-source.json"))
        names = {"package-source.json", "deployment.json", *(item["source"] for item in manifest["layers"])}
        for name in sorted(names):
            paths.relative(name)
            destination = payload / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            paths.write_new(destination, paths.read(inputs, name))
        # This probe stages an already compiled maintained guest. It does not
        # qualify a language compiler; package assembly itself is the real CLI.
        self.inputs(b"import shutil\nshutil.copytree('payload','../output')\n")
        self.descriptor["artifacts"].update(component="output/component.wasm")
        cli = Path(os.environ["LSF_DEV_PACKAGER"])
        first = self.execute(cli)
        self.assertFalse((self.source / "output").exists())
        self.assertEqual(self.execute(cli), first)
        self.assertEqual(len(list((self.root / "builds").iterdir())), 1)
        saved = {"snapshot": first["source"], "trust": first["recipe"], "descriptor": self.descriptor}
        working, receipt = build.accepted(self.root, saved)
        self.assertEqual(receipt, first)
        (working / "output/contracts.json").write_bytes(b"{}")
        with self.assertRaisesRegex(common.DevError, "built-artifact-modified-before-use"):
            build.accepted(self.root, saved)
        with self.assertRaisesRegex(common.DevError, "built-artifact-modified-before-use"):
            self.execute(cli)
        self.assertEqual(state.load(self.root, "last-build.json")["receipt"], first)


if __name__ == "__main__":
    unittest.main()
