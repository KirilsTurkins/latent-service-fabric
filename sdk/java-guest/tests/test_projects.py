"""Compiler-free source-capture regressions, not runtime qualification."""
import json
import hashlib
from pathlib import Path
import tempfile
import sys
import unittest

from tools.java_capsule_project import TEMPLATES, create, validate
from tools.rust_capsule_project import snapshot
from tools.java_guest.compiler import source_module


class Projects(unittest.TestCase):
    def test_captured_helpers_do_not_reuse_other_projects_or_mutate_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            before = list(sys.path)
            first, second = root / "one.py", root / "two.py"
            first.write_text("import sys\nsys.path.insert(0, 'captured-only')\nVALUE = 1\n", encoding="utf-8")
            second.write_text("VALUE = 2\n", encoding="utf-8")
            self.assertEqual(source_module(first).VALUE, 1)
            self.assertEqual(source_module(second).VALUE, 2)
            self.assertEqual(sys.path, before)
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["one.py", "two.py"])

    def test_printed_guide_has_six_closed_steps_and_only_declared_runtime_grants(self):
        from tools.java_capsule_project import ROOT
        text = (ROOT / "docs/component-development/java-authoring.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("```bash\n"), 6)
        self.assertIn('"engine": {"javaGuest": True}', text)
        self.assertIn('"${CARGO_TARGET_DIR:-$PWD/target}/debug"', text)
        self.assertIn("for name in clockMonotonic clockWall; do", text)
        self.assertNotIn('"random":', text)

    def test_five_projects_are_editable_outside_checkout_with_locked_sdk(self):
        with tempfile.TemporaryDirectory() as temporary:
            for template in TEMPLATES:
                with self.subTest(template=template):
                    project = create(Path(temporary) / template, template)
                    files = snapshot(project)
                    metadata, lock, pins = validate(files)
                    self.assertEqual(metadata["world"], f"examples:{template}/service@1.0.0")
                    self.assertEqual(lock["language"], "java")
                    self.assertEqual(pins["sdk"]["java"], "25.0.5.1+2")
                    self.assertEqual(metadata["limits"]["wallTimeLimitMillis"], 120000)
                    self.assertIn(b"latent:clock/monotonic@0.1.0", files["wit/world.wit"])
                    files["src/dev/latent/app/Capsule.java"] += b"\n// authored outside the checkout\n"
                    validate(files)

    def test_sdk_drift_binary_overrides_and_nonfinite_budgets_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            files = snapshot(create(Path(temporary) / "app", "greeting"))
            drift = dict(files)
            drift["vendor/lsf/sdk/java-guest/compiler.gradle"] += b"\n// changed\n"
            with self.assertRaisesRegex(ValueError, "vendored SDK changed"): validate(drift)
            for path in ("build.gradle", "lib/dependency.jar", "src/secret.txt"):
                with self.subTest(path=path), self.assertRaises(ValueError): validate({**files, path: b"override"})
            project = json.loads(files["capsule-project.json"])
            for bad in (None, -1, True, 2**64):
                project["limits"]["cpuFuel"] = bad
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    validate({**files, "capsule-project.json": json.dumps(project).encode()})

    def test_project_profiles_drive_installed_builds_and_keep_legacy_build_selection(self):
        from tools.java_capsule_project import ACTIVATION_PROFILE, FIBER_IO_PROFILE, selected_runtime_profile

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            numeric = snapshot(create(directory / "numeric", "greeting", socket_addresses="numeric-ipv4"))
            project, lock, _ = validate(numeric)
            self.assertEqual(selected_runtime_profile(project), FIBER_IO_PROFILE)
            self.assertEqual(lock["template"]["witDigest"], "sha256:" + hashlib.sha256(numeric["wit/world.wit"]).hexdigest())
            self.assertIn(b"greet: async func(", numeric["wit/world.wit"])
            self.assertIn(b"import latent:runtime/activation@0.1.0", numeric["wit/world.wit"])
            self.assertIn(b"import latent:network/streams@0.1.0", numeric["wit/world.wit"])
            self.assertNotIn("wit/deps/network-named-ipv4/package.wit", numeric)
            self.assertEqual(project["limits"]["outboundRequests"], 1)

            named = snapshot(create(directory / "named", "greeting", socket_addresses="publication-scoped-named-ipv4"))
            selection, _, _ = validate(named)
            self.assertEqual(selection["limits"]["outboundRequests"], 2)
            for package in ("network-nonblocking", "network-named-ipv4"):
                self.assertEqual(named["wit/deps/" + package + "/package.wit"],
                                 named["vendor/lsf/wit/platform/" + package + "/package.wit"])
            self.assertEqual(selected_runtime_profile(selection, FIBER_IO_PROFILE), FIBER_IO_PROFILE)
            with self.assertRaisesRegex(ValueError, "conflicts"):
                selected_runtime_profile(selection, ACTIVATION_PROFILE)
            with self.assertRaisesRegex(ValueError, "unsupported Java runtime profile"):
                selected_runtime_profile({"runtimeProfile": None})
            with self.assertRaisesRegex(ValueError, "require the fiber I/O"):
                create(directory / "bad", "greeting", runtime_profile=ACTIVATION_PROFILE, socket_addresses="numeric-ipv4")

        self.assertIsNone(selected_runtime_profile({}))
        self.assertEqual(selected_runtime_profile({}, ACTIVATION_PROFILE), ACTIVATION_PROFILE)

    def test_existing_target_and_source_escape_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "app"
            create(target, "greeting")
            with self.assertRaises(ValueError): create(target, "greeting")
            for name in ("../escape", "BadName", "a" * 65):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    create(Path(temporary) / "unused", "greeting", name)


if __name__ == "__main__": unittest.main()
