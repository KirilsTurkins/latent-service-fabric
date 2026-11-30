"""Version-bound browser build receipts, without executing compiler or browser fixtures."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock

from tools import phase3_security as security
from tools import phase3_security_artifacts as artifacts
from tools import phase3_security_manual as manual


def completed(stdout=b"", stderr=b""):
    return subprocess.CompletedProcess([], 0, stdout, stderr)


class BrowserBuildReceiptTests(unittest.TestCase):
    def test_browser_build_receipt_matches_current_profile_and_closed_flags(self):
        profile = json.loads((security.ROOT / "examples/renderer-profile/profile.json").read_bytes())
        manifest = json.loads((security.ROOT / "examples/renderer-profile/package.json").read_bytes())
        self.assertEqual(profile["angular"], manifest["dependencies"]["@angular/core"])
        report = {"angular": profile["angular"], "built": True,
                  "transferredSecrets": False, "sourceSeparated": True}
        manual.validate_browser_build(report, security.ROOT)
        for field, value in (("angular", "0.0.0"), ("angular", profile["angular"] + "-other"),
                             ("angular", None), ("built", False), ("built", 1),
                             ("transferredSecrets", True), ("transferredSecrets", 0),
                             ("sourceSeparated", False), ("sourceSeparated", 1), ("extra", True)):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(
                    artifacts.SecurityError, "browser-build-receipt"):
                manual.validate_browser_build({**report, field: value}, security.ROOT)
        for field in report:
            with self.subTest(missing=field), self.assertRaisesRegex(
                    artifacts.SecurityError, "browser-build-receipt"):
                manual.validate_browser_build({k: v for k, v in report.items() if k != field}, security.ROOT)

    def test_browser_build_inputs_accept_only_the_current_qualified_receipt(self):
        angular = json.loads((security.ROOT / "examples/renderer-profile/package.json").read_bytes())[
            "dependencies"]["@angular/core"]
        report = {"angular": angular, "built": True, "transferredSecrets": False, "sourceSeparated": True}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "examples/renderer-profile/package.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"dependencies": {"@angular/core": angular}}))
            binary = root / "target/debug/latent-aot-compiler"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"not-executed-binary-fixture")
            for name in ("guest/BUILD-COMPLETE.json", "angular/observation.json",
                         "toolchain/package-lock.json", "toolchain/node_modules/playwright-core/package.json"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"{}")
            (root / "angular/package").mkdir()
            args = argparse.Namespace(container_owner="fixture", guest_capsules=root / "guest",
                angular_build=root / "angular", browser_toolchain=root / "toolchain",
                **{name: binary for name in ("cli", "node", "compiler", "web_component",
                                             "browser_node", "browser_chrome", "angular_compiler")})
            observations = [
                ("valid", json.dumps(report).encode(), None),
                ("wrong-version", json.dumps({**report, "angular": "0.0.0"}).encode(),
                 "browser-build-receipt"),
            ]
            # A duplicate followed by the expected value would be accepted by
            # json.loads without the strict object hook.
            for field in report:
                duplicate = "{" + json.dumps(field) + ": null," + json.dumps(report)[1:]
                observations.append((field, duplicate.encode(), "duplicate-inventory-key"))
            for case, stdout, refusal in observations:
                with self.subTest(case=case):
                    runner = argparse.Namespace(repo=root, deadline=time.monotonic() + 10,
                        command=Mock(side_effect=[completed(b"v24.19.0\n"), completed(b"Chromium fixture\n"),
                                                   completed(stdout)]))
                    if refusal is None:
                        environment, identities = manual.inputs(args, runner, root / "outputs")
                        self.assertEqual(environment["LSF_BROWSER_TOOLCHAIN"], str(root / "toolchain"))
                        self.assertIn("cargoCompiler", identities)
                        self.assertEqual(runner.command.call_args.args[0][1], "tools/browser-boundary/build.mjs")
                    else:
                        with self.assertRaisesRegex(artifacts.ArtifactError, refusal):
                            manual.inputs(args, runner, root / "outputs")


if __name__ == "__main__":
    unittest.main()
