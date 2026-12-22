"""The offline, passive Java check cannot select a compiler plugin or stale classes."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from tools.java_guest import analysis_classes as analysis


class AnalysisClassesTests(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root = Path(tree.name)
        self.cache = self.root / "private cache"
        self.sdk = self.root / "sdk"
        self.source = self.root / "src/main/java"
        self.source.mkdir(parents=True)
        (self.source / "Capsule.java").write_text("class Capsule {}", encoding="utf-8")
        lock = self.sdk / "feasibility/dependencies.lock.json"
        lock.parent.mkdir(parents=True)
        rows = []
        self.jars = []
        for name in ("teavm-interop", "teavm-core", "teavm-extension-spi", "teavm-gradle-plugin"):
            jar = self.cache / "org.teavm" / name / "1.0/checked" / (name + ".jar")
            jar.parent.mkdir(parents=True)
            data = name.encode()
            jar.write_bytes(data)
            self.jars.append(jar)
            rows.append({"path": f"org/teavm/{name}/1.0/{jar.name}", "size": len(data),
                         "sha256": hashlib.sha256(data).hexdigest()})
        lock.write_text(json.dumps({"artifacts": rows}), encoding="utf-8")

    def selection(self):
        return analysis.arguments(self.sdk, self.cache, self.root, self.root / "diagnostic")

    def test_only_required_pinned_apis_can_enter_the_passive_compiler(self):
        options = self.selection()
        self.assertIn("-proc:none", options)
        self.assertEqual(options[options.index("-classpath") + 1], os.pathsep.join(map(str, self.jars[:3])))
        self.assertEqual(options[-1], "src/main/java/Capsule.java")

    def test_missing_ambiguous_or_replaced_inputs_leave_the_original_path(self):
        jar = self.jars[0]
        other = jar.parent.with_name("another") / jar.name
        other.parent.mkdir()
        other.write_bytes(jar.read_bytes())
        self.assertIsNone(self.selection())
        other.unlink()
        jar.write_bytes(jar.read_bytes().upper())
        self.assertIsNone(self.selection())
        jar.unlink()
        self.assertIsNone(self.selection())

    def test_class_agreement_covers_names_contents_and_extra_outputs(self):
        left, right = self.root / "left", self.root / "right"
        for path in (left, right):
            path.mkdir()
            (path / "Main.class").write_bytes(b"first")
        expected = analysis.fingerprints(left)
        self.assertEqual(analysis.fingerprints(right), expected)
        (right / "Main.class").write_bytes(b"FIRST")
        self.assertNotEqual(analysis.fingerprints(right), expected)
        (right / "Main.class").write_bytes(b"first")
        (right / "Other.class").write_bytes(b"first")
        self.assertNotEqual(analysis.fingerprints(right), expected)
        (right / "Main.class").unlink()
        self.assertNotEqual(analysis.fingerprints(right), expected)
