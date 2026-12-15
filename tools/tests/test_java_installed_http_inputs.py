"""The installed fixture uses one immutable selection per supported signing group."""
from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.java_transaction_qualification import installed_capture as capture, installed_inputs as installed
from tools.java_transaction_qualification.current_inputs import CurrentSelection, NAMES


class InstalledCapture(unittest.TestCase):
    def test_only_selected_inputs_copy_and_every_original_digest_is_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, out = root / "run", root / "portable"
            (source / "compiled").mkdir(parents=True)
            (source / "project").mkdir()
            (source / "project/capsule-project.json").write_bytes(b"{}")
            (source / "compiler-cache").write_bytes(b"unselected")
            pins = {}
            for key, name in capture.MATERIAL.items():
                target = source / "compiled" / name if key == "component" else source / name
                raw = key.encode()
                pins[key] = {"bytes": len(raw), "sha256": capture.digest(raw)}
                target.write_bytes(raw)

            def verify(directory, row):
                self.assertEqual((directory / "project/capsule-project.json").read_bytes(), b"{}")
                self.assertFalse((directory / "compiler-cache").exists())
                return SimpleNamespace(name=row.variant, component_digest=row.component_digest,
                                       compiler_source=row.source_commit)

            row = capture.capture(source, out, "aggregate", pins, verify)
            self.assertEqual(row["componentDigest"], capture.digest(b"component"))
            self.assertEqual((out / "component.wasm").read_bytes(), b"component")
            for key in capture.MATERIAL:
                bad = dict(pins)
                bad[key] = dict(pins[key], sha256=capture.digest(b"replacement"))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "material-mismatch"):
                    capture.capture(source, root / ("bad-" + key), "aggregate", bad, verify)

    def test_reject_output_overlapping_the_original_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, "separate-installed-java-output"):
                capture.prepare(schema=root, diagnostic=root, acceptance=root,
                                early_http=root, poststage=root, output=root / "prepared")
            self.assertEqual(list(root.iterdir()), [])


class InstalledJavaInputs(unittest.TestCase):
    def setUp(self):
        self.pins = installed.materials()
        self.rows = tuple(CurrentSelection(
            installed.SOURCE, name, self.pins[name]["report"]["sha256"],
            self.pins[name]["component"]["sha256"], self.pins[name]["compilerInputs"]["sha256"])
            for name in NAMES)

    def test_denial_input_has_the_same_protection_as_signed_variants(self):
        installed.check_selections(self.rows)
        negative = next(row for row in self.rows if row.variant == "forbidden-http")
        for field in ("report_digest", "component_digest", "compiler_inputs_digest", "source_commit"):
            changed = replace(negative, **{field: "different"})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "exact-six"):
                installed.check_selections(tuple(changed if row == negative else row for row in self.rows))
        with self.assertRaisesRegex(ValueError, "exact-six"):
            installed.check_selections(self.rows[:-1])

    def test_installed_modes_reject_missing_duplicate_or_substituted_material(self):
        def read(path, size):
            self.assertEqual((path.name, size), ("report.json", 262144))
            return self.pins[path.parent.name]["report"]["sha256"]

        for group, names in installed.SETS.items():
            items = [SimpleNamespace(name=name, directory=Path(name), compiler_source=installed.SOURCE,
                                     component_digest=self.pins[name]["component"]["sha256"]) for name in names]
            with self.subTest(group=group), patch.object(installed, "materials", return_value=self.pins), \
                 patch.object(installed, "read_file", side_effect=read), patch.object(installed, "digest", side_effect=lambda d: d):
                mode = "fixture-check-installed-java-child" if group == "child" else "fixture-sign-installed-java-" + group
                self.assertEqual(installed.signing_mode(group, items), mode)
                for bad in (items[:-1], items + [items[0]]):
                    with self.assertRaisesRegex(ValueError, "exact-signing"):
                        installed.signing_mode(group, bad)
                items[0].component_digest = "different"
                with self.assertRaisesRegex(ValueError, "exact-signing"):
                    installed.signing_mode(group, items)
