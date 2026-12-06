"""Exercise the pinned package installer without network or package installation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "packaging/dev/install-ubuntu-packages.sh"
PAYLOAD = b"exact locked package\n"
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
PACKAGE = "pool/main/e/example/example_1_all.deb"
SNAPSHOT = "20261129T120000Z"
ORIGINS = [
    "https://azure.archive.ubuntu.com/ubuntu/" + PACKAGE,
    "https://archive.ubuntu.com/ubuntu/" + PACKAGE,
    "https://security.ubuntu.com/ubuntu/" + PACKAGE,
    "https://snapshot.ubuntu.com/ubuntu/" + SNAPSHOT + "/" + PACKAGE,
    "https://launchpad.net/ubuntu/+archive/primary/+files/example_1_all.deb",
]

HELPER = '''import json, os, pathlib, sys, time
url, destination, digest = sys.argv[-3:]
path = pathlib.Path(destination)
with open(os.environ["DOWNLOAD_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"url": url, "digest": digest,
        "preexisting": path.exists(), "options": sys.argv[1:-3]}) + "\\n")
mode = os.environ["DOWNLOAD_MODE"]
if url == os.environ["SUCCESS_URL"]:
    path.write_bytes(b"corrupt" if mode == "corrupt" else b"exact locked package\\n")
    sys.exit(0)
# A downloader can leave bytes even when reporting failure.
path.write_bytes(b"partial response")
if mode == "stall" and url.startswith("https://azure.archive.ubuntu.com/"):
    time.sleep(20)
sys.exit(1)
'''

APT = '''import json, os, pathlib, sys
packages = [pathlib.Path(arg) for arg in sys.argv[1:] if arg.endswith(".deb")]
pathlib.Path(os.environ["INSTALL_LOG"]).write_text(json.dumps({
    "args": sys.argv[1:], "packages": [p.read_text() for p in packages]}), encoding="utf-8")
'''


class PinnedUbuntuPackageTests(unittest.TestCase):
    def setUp(self):
        # The Ubuntu image's shell contracts run in the Linux discovery lane.
        # Missing prerequisites are failures, never silently skipped coverage.
        self.assertEqual(os.name, "posix", "Ubuntu installer tests require a POSIX host")
        for command in ("sh", "sha256sum", "timeout"):
            self.assertIsNotNone(shutil.which(command), f"required test command unavailable: {command}")

    def run_installer(self, success_url: str, *, corrupt: bool = False,
                      second_package: bool = False, stall_first: bool = False) -> tuple[subprocess.CompletedProcess, list[dict], dict | None]:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            scratch = root / "scratch"
            scratch.mkdir()
            helper = bin_dir / "apt-helper"
            apt = bin_dir / "apt-get"
            for path, body in ((helper, HELPER), (apt, APT)):
                path.write_text(f"#!{sys.executable}\n" + body, encoding="utf-8")
                path.chmod(0o755)
            source = INSTALLER.read_text(encoding="utf-8")
            self.assertEqual(source.count("/usr/lib/apt/apt-helper"), 1)
            self.assertIn("timeout -k 2s 25s /usr/lib/apt/apt-helper", source)
            if stall_first:
                source = source.replace("timeout -k 2s 25s", "timeout -k 1s 0.25s", 1)
            script = root / "install.sh"
            # Substitute only the downloader executable; all shell control flow
            # and the independent SHA-256 verification run unchanged.
            script.write_text(source.replace("/usr/lib/apt/apt-helper", f'"{helper}"'), encoding="utf-8")
            lock = root / "packages.lock"
            entries = f"{DIGEST}  {PACKAGE}\n"
            if second_package:
                entries += f"{DIGEST}  pool/main/m/missing/missing_1_all.deb\n"
            lock.write_text(entries, encoding="utf-8")
            downloads = root / "downloads.jsonl"
            install = root / "install.json"
            env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                       TMPDIR=str(scratch), DOWNLOAD_LOG=str(downloads), INSTALL_LOG=str(install),
                       SUCCESS_URL=success_url,
                       DOWNLOAD_MODE="stall" if stall_first else "corrupt" if corrupt else "normal")
            result = subprocess.run(["sh", str(script), SNAPSHOT, str(lock)], env=env,
                                    capture_output=True, text=True, timeout=10, check=False)
            calls = [json.loads(line) for line in downloads.read_text(encoding="utf-8").splitlines()]
            installed = json.loads(install.read_text(encoding="utf-8")) if install.exists() else None
            self.assertEqual(list(scratch.iterdir()), [], "owned download directory was not removed")
            for call in calls:
                self.assertEqual(call["digest"], "SHA256:" + DIGEST)
                self.assertFalse(call["preexisting"], "partial bytes crossed origin boundaries")
                self.assertIn("Acquire::Retries=1", call["options"])
                self.assertIn("Acquire::https::Timeout=10", call["options"])
            return result, calls, installed

    def test_first_available_origin_installs_only_the_locked_bytes(self):
        for index, url in enumerate(ORIGINS):
            with self.subTest(origin=url):
                result, calls, installed = self.run_installer(url)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([call["url"] for call in calls], ORIGINS[:index + 1])
                self.assertIsNotNone(installed)
                self.assertEqual(installed["packages"], [PAYLOAD.decode()])
                self.assertIn("Dir::Etc::sourcelist=/dev/null", installed["args"])
                self.assertIn("Dir::Etc::sourceparts=-", installed["args"])

    def test_a_stalled_origin_cannot_block_a_verified_fallback(self):
        result, calls, installed = self.run_installer(ORIGINS[1], stall_first=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call["url"] for call in calls], ORIGINS[:2])
        self.assertEqual(installed["packages"], [PAYLOAD.decode()])

    def test_exhausted_origins_do_not_install_partial_downloads(self):
        result, calls, installed = self.run_installer("")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unavailable from all origins", result.stderr)
        self.assertEqual([call["url"] for call in calls], ORIGINS)
        self.assertIsNone(installed)

    def test_downloader_success_cannot_bypass_the_locked_checksum(self):
        for url in ORIGINS:
            with self.subTest(origin=url):
                result, calls, installed = self.run_installer(url, corrupt=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("checksum failed", result.stderr)
                self.assertEqual(calls[-1]["url"], url)
                self.assertIsNone(installed)

    def test_one_missing_package_prevents_installing_the_partial_set(self):
        result, calls, installed = self.run_installer(ORIGINS[1], second_package=True)
        self.assertNotEqual(result.returncode, 0)
        urls = [call["url"] for call in calls]
        self.assertEqual(urls[:2], ORIGINS[:2])
        self.assertEqual([url.split("/")[2] for url in urls[2:]],
                         [url.split("/")[2] for url in (ORIGINS[1], ORIGINS[0], *ORIGINS[2:])])
        self.assertIsNone(installed)


if __name__ == "__main__":
    unittest.main()
