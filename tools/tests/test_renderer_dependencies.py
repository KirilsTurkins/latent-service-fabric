"""The maintained renderer's exact Angular peer pins must form an installable set."""
from __future__ import annotations

import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


class RendererDependencies(unittest.TestCase):
    def test_browser_boundary_uses_and_reports_the_current_exact_framework_pin(self):
        profile = json.loads((ROOT / "examples/renderer-profile/profile.json").read_bytes())
        script = (ROOT / "tools/browser-boundary/build.mjs").read_text(encoding="utf-8")
        manifest = json.loads((ROOT / "examples/renderer-profile/package.json").read_bytes())
        pin = manifest["dependencies"]["@angular/core"]
        self.assertRegex(pin, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        self.assertEqual(pin, profile["angular"])
        self.assertIn("path.join(root, 'examples/renderer-profile/package.json')", script)
        self.assertIn("const angular = profile.dependencies['@angular/core'];", script)
        self.assertIn("assert.equal(typeof angular, 'string');", script)
        self.assertIn(r"assert.match(angular, /^[0-9]+\.[0-9]+\.[0-9]+$/);", script)
        self.assertIn("assert.equal(tool('@angular/core/package.json').version, angular);", script)
        self.assertIn("JSON.stringify({angular, node: process.version,", script)
        self.assertIn("JSON.stringify({angular, built: true,", script)

    def test_locked_angular_peers_match_the_declared_framework_versions(self):
        fixture = ROOT / "examples/renderer-profile"
        manifest = json.loads((fixture / "package.json").read_bytes())
        packages = json.loads((fixture / "package-lock.json").read_bytes())["packages"]
        declared = manifest["dependencies"]
        profile = json.loads((fixture / "profile.json").read_bytes())
        self.assertEqual(packages[""]["dependencies"], declared)
        for name, version in declared.items():
            if not name.startswith("@angular/"):
                continue
            with self.subTest(package=name):
                locked = packages["node_modules/" + name]
                self.assertEqual(locked["version"], version)
                self.assertEqual(profile["angular"], version)
                for peer, required in locked.get("peerDependencies", {}).items():
                    if not peer.startswith("@angular/") or not re.fullmatch(r"\d+\.\d+\.\d+", required):
                        continue
                    installed = packages.get("node_modules/" + peer)
                    optional = locked.get("peerDependenciesMeta", {}).get(peer, {}).get("optional", False)
                    if installed is None and optional:
                        continue
                    with self.subTest(peer=peer):
                        self.assertIsNotNone(installed, "required framework peer is absent")
                        self.assertEqual(installed["version"], required)


if __name__ == "__main__":
    unittest.main()
