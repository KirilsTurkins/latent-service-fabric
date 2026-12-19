"""Fast native packaging and installer safety tests; synthetic binaries, not VM evidence."""

from __future__ import annotations

from contextlib import contextmanager
import copy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools.native_runtime import archive, checks, cli, configuration, files, lifecycle, transition, verify
from tools.native_runtime.common import InstallError, document, encode, execute
from tools.native_runtime.layout import Layout
from tools.native_runtime_build import assemble, bootstrap, dependency_inventory, shared_license

ROOT = Path(__file__).resolve().parents[2]
LINUX = sys.platform == "linux"
UNPRIVILEGED = LINUX and os.geteuid() != 0


def fixture(version: str = "0.1.0-test.1", *, transactional=False) -> tuple[dict, bytes]:
    payloads = {name: b"synthetic-not-an-executable\n" for name in verify.REQUIRED}
    payloads["systemd/lsf.service"] = (ROOT / "packaging/linux/lsf.service").read_bytes()
    if transactional:
        for name in verify.TRANSACTION_SCHEMAS | {verify.TRANSACTION_ABI_PATH}:
            payloads[name] = (ROOT / name).read_bytes()
    inventory = [{"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                  "mode": 0o755 if name.startswith("bin/") else 0o644} for name, data in sorted(payloads.items())]
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as output:
        for entry in inventory:
            header = tarfile.TarInfo(entry["path"])
            header.size = entry["size"]
            header.mode = entry["mode"]
            output.addfile(header, io.BytesIO(payloads[entry["path"]]))
    compressed = gzip.compress(raw.getvalue(), mtime=0)
    executable = hashlib.sha256(payloads["bin/latent-aot-compiler"]).hexdigest()
    metadata = {"schemaVersion": "latent.native-release.v1", "version": version, "sourceCommit": "a" * 40,
                "target": verify.TARGET, "toolchain": {"rust": "1.97.1", "lockSha256": "b" * 64},
                "engine": {"wasmtimeVersion": "48.0.12", "hostAbiProfile": "lsf-host-abi-phase3-v5",
                           "compilerSha256": executable, "dynamicDependencies": ["libc.so.6"]},
                "platform": dict(verify.PLATFORM),
                "compatibility": {"installerFormat": 1, "nodeConfigFormat": 1, "migration": "none", "upgradeFrom": []},
                "archive": {"name": f"lsf-{version}-{verify.TARGET}.tar.gz", "size": len(compressed),
                            "sha256": hashlib.sha256(compressed).hexdigest()},
                "bootstrap": {"name": "lsf-install.pyz", "size": len(payloads["lsf-install.pyz"]),
                              "sha256": hashlib.sha256(payloads["lsf-install.pyz"]).hexdigest()}, "files": inventory}
    if transactional:
        raw = payloads[verify.TRANSACTION_ABI_PATH]
        abi = document(raw)
        metadata["engine"]["transactionState"] = {
            "hostAbiProfile": abi["id"], "hostAbiDigest": abi["digest"],
            "abiFileSha256": hashlib.sha256(raw).hexdigest(),
            "store": {**verify.TRANSACTION_STORE, "engineVersion": "5.0.0"}}
    return metadata, compressed


def policy_fixture(metadata: dict) -> dict:
    return {"schemaVersion": "latent.native-publisher-policy.v1", "repository": verify.REPOSITORY,
            "workflow": verify.RELEASE_WORKFLOW, "sourceRef": "refs/tags/" + metadata["version"],
            "sourceCommit": metadata["sourceCommit"], "version": metadata["version"], "purpose": "release"}


@contextmanager
def selected(root: Path, version: str = "0.1.0-test.1", previous: dict | None = None, *, transactional=False):
    includes_state = transactional or (previous is not None and "transactionState" in previous["engine"])
    metadata, payload = fixture(version, transactional=includes_state)
    if previous:
        metadata["compatibility"]["upgradeFrom"] = [{"version": previous["version"], "sourceCommit": previous["sourceCommit"],
                                                    "archiveSha256": previous["archive"]["sha256"]}]
    path = root / metadata["archive"]["name"]
    path.write_bytes(payload)
    with path.open("rb") as stream:
        policy = policy_fixture(metadata)
        yield verify.VerifiedRelease(metadata, stream.fileno(), verify.publisher_id(policy), b"synthetic", b"synthetic",
                                     {"method": "synthetic-for-safety-test-only", "policy": policy},
                                     "sha256:" + hashlib.sha256(json.dumps(metadata).encode()).hexdigest())


class StatefulServiceStopTests(unittest.TestCase):
    def test_orderly_stateful_stop_and_never_started_service_are_accepted(self):
        for pid, start, code in ((b"247", b"82901", b"1"), (b"0", b"0", b"0"),
                                 (b"0", b"82901", b"1")):
            with (self.subTest(pid=pid, start=start),
                  patch.object(lifecycle, "systemctl") as call,
                  patch.object(lifecycle.cgroups, "require_empty") as retired):
                call.side_effect = [
                    (0, pid), (0, b""), (0, b"0"), (0, b""),
                    (0, b"Result=success\nExecMainCode=" + code
                     + b"\nExecMainStatus=0\nExecMainStartTimestampMonotonic=" + start),
                ]
                lifecycle.stop_service(stateful=True)
                self.assertEqual(call.call_count, 5)
                retired.assert_called_once_with(b"")

    def test_forced_stop_and_lost_service_status_cannot_confirm_clean_drain(self):
        outcomes = (
            b"Result=timeout\nExecMainCode=2\nExecMainStatus=9\nExecMainStartTimestampMonotonic=82901",
            b"Result=success\nExecMainCode=2\nExecMainStatus=15\nExecMainStartTimestampMonotonic=82901",
            b"Result=exit-code\nExecMainCode=1\nExecMainStatus=1\nExecMainStartTimestampMonotonic=82901",
            b"Result=success\nExecMainCode=0\nExecMainStatus=0\nExecMainStartTimestampMonotonic=0",
        )
        for outcome in outcomes:
            with (self.subTest(outcome=outcome),
                  patch.object(lifecycle, "systemctl") as call,
                  patch.object(lifecycle.cgroups, "require_empty") as retired):
                call.side_effect = [(0, b"247"), (0, b""), (0, b"0"), (0, b""), (0, outcome)]
                with self.assertRaisesRegex(InstallError, "stateful-service-shutdown-unconfirmed"):
                    lifecycle.stop_service(stateful=True)
                retired.assert_called_once_with(b"")


class ManifestTests(unittest.TestCase):
    def test_signed_renderer_contract_is_required_only_for_an_active_cross_version_upgrade(self):
        from tools.build_native_runtime import renderer_contract
        contract = {"profile": "angular-ssr-component-v1", "profileDigest": "sha256:" + "d" * 64,
                    "maximumRendererBytes": str(32 * 1024 * 1024)}
        raw = renderer_contract({"category": "success", "data": contract})
        self.assertEqual(raw, encode(contract))
        for bad in ({"profile": "wasm-web-buffered-v1"}, {"profileDigest": "d" * 64},
                    {"maximumRendererBytes": 1}, {"extra": "operator-data"}):
            with self.assertRaisesRegex(InstallError, "angular-renderer-contract-required"):
                renderer_contract({"category": "success", "data": {**contract, **bad}})
        prior, _ = fixture()
        newer, _ = fixture("0.1.0-test.2")
        node = {"rendererProfile": contract["profile"]}
        transition.check_renderer(node, transition.describe(prior), transition.describe(prior))
        transition.check_renderer({}, transition.describe(prior), transition.describe(newer))
        newer["files"].append({"path": verify.ANGULAR_CONTRACT, "mode": 0o644,
                               "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        with self.assertRaisesRegex(InstallError, "active-renderer-contract"):
            transition.check_renderer(node, transition.describe(prior), transition.describe(newer))
        prior["files"].append(dict(newer["files"][-1]))
        transition.check_renderer(node, transition.describe(prior), transition.describe(newer))
        newer["files"][-1]["sha256"] = "a" * 64
        with self.assertRaisesRegex(InstallError, "active-renderer-contract"):
            transition.check_renderer(node, transition.describe(prior), transition.describe(newer))

    def test_counter_requires_complete_guest_inventory_and_authenticated_transaction_abi(self):
        metadata, _ = fixture()
        names = verify.TRANSACTION_SCHEMAS | {verify.TRANSACTION_ABI_PATH} | verify.COUNTER_FILES
        metadata["files"].extend({"path": name, "size": 1, "sha256": "b" * 64, "mode": 0o644}
                                 for name in sorted(names))
        with self.assertRaisesRegex(InstallError, "incomplete-transaction-counter-example"):
            verify.manifest(metadata, metadata["version"])
        metadata["engine"]["transactionState"] = {
            "hostAbiProfile": verify.TRANSACTION_ABI, "hostAbiDigest": "sha256:" + "a" * 64,
            "abiFileSha256": "b" * 64, "store": {**verify.TRANSACTION_STORE, "engineVersion": "5.0.0"}}
        self.assertEqual(verify.manifest(metadata, metadata["version"]), metadata)
        for missing in sorted(verify.COUNTER_FILES):
            partial = [row for row in metadata["files"] if row["path"] != missing]
            with self.subTest(missing=missing), self.assertRaisesRegex(InstallError, "incomplete-transaction-counter-example"):
                verify.manifest({**metadata, "files": partial}, metadata["version"])

    def test_native_upgrade_preserves_the_approved_retained_transaction_profile(self):
        from types import SimpleNamespace

        old, _ = fixture()
        new, _ = fixture("0.1.0-test.2")
        previous = {"version": old["version"], "sourceCommit": old["sourceCommit"],
                    "archiveSha256": old["archive"]["sha256"]}
        new["compatibility"]["upgradeFrom"] = [previous]
        state = {"profile": configuration.LOCAL, "releases": {
            old["version"]: {"metadata": old, "publisher": "publisher"}}, "currentVersion": old["version"]}
        release = SimpleNamespace(metadata=new, publisher="publisher")
        profile = {"hostAbiProfile": verify.TRANSACTION_ABI, "hostAbiDigest": "sha256:" + "a" * 64,
                   "abiFileSha256": "b" * 64, "store": {**verify.TRANSACTION_STORE, "engineVersion": "5.0.0"}}
        new["engine"]["transactionState"] = copy.deepcopy(profile)
        lifecycle.compatible(state, release, True, configuration.LOCAL)
        old["engine"]["transactionState"] = profile
        lifecycle.compatible(state, release, True, configuration.LOCAL)
        new["engine"]["transactionState"]["store"]["engineVersion"] = "4.5.0"
        with self.assertRaisesRegex(InstallError, "retained-transaction-format-change"):
            lifecycle.compatible(state, release, True, configuration.LOCAL)
        del new["engine"]["transactionState"]
        with self.assertRaisesRegex(InstallError, "retained-transaction-format-change"):
            lifecycle.compatible(state, release, True, configuration.LOCAL)

    def test_development_fixture_metadata_is_closed_and_never_release_authority(self):
        metadata, _payload = fixture()
        metadata["developmentTest"] = copy.deepcopy(verify.DEVELOPMENT_TEST)
        self.assertEqual(verify.manifest(metadata, metadata["version"]), metadata)
        policy = policy_fixture(metadata)
        with self.assertRaisesRegex(InstallError, "not-a-release"):
            verify.development_publisher(metadata, policy)
        verify.development_publisher(metadata, {**policy, "purpose": "candidate"})
        for value in (None, {}, {**verify.DEVELOPMENT_TEST, "formatVersion": True},
                      {**verify.DEVELOPMENT_TEST, "fixtures": ["ambient-network"]},
                      {**verify.DEVELOPMENT_TEST, "extra": True}):
            with self.subTest(value=value), self.assertRaises(InstallError):
                verify.manifest({**metadata, "developmentTest": value}, metadata["version"])

    def test_development_runtime_cannot_modify_normal_or_system_installations(self):
        from types import SimpleNamespace
        metadata, _payload = fixture()
        metadata["developmentTest"] = copy.deepcopy(verify.DEVELOPMENT_TEST)
        release = SimpleNamespace(metadata=metadata,
                                  authentication={"policy": {"purpose": "candidate"}})
        with tempfile.TemporaryDirectory() as temporary:
            for system, profile, location in (
                (True, configuration.LOCAL, "test-clock/runtime"),
                (False, "external-capsule-v1", "test-clock/runtime"),
                (False, configuration.LOCAL, "normal/runtime"),
            ):
                with self.subTest(system=system, profile=profile, location=location):
                    layout = SimpleNamespace(system=system, prefix=Path(temporary) / location)
                    with self.assertRaisesRegex(InstallError, "disposable-local-workspace"):
                        lifecycle.install(layout, release, profile=profile, acknowledge=True)
            self.assertFalse(list(Path(temporary).iterdir()))

    def test_dependency_inventory_retains_lowercase_published_license_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "license-mit").write_text("Published MIT terms", encoding="utf-8")
            (root / "license-apache-2.0").write_text("Published Apache terms", encoding="utf-8")
            (root / "README.md").write_text("Not a license", encoding="utf-8")
            package = {"id": "registry+example#windows-link@0.2.1", "name": "windows-link", "version": "0.2.1",
                "source": "registry+example", "license": "MIT OR Apache-2.0", "manifest_path": str(root / "Cargo.toml")}
            metadata = {"packages": [package], "resolve": {"nodes": [{"id": package["id"], "deps": []}]}}
            lock = {"package": [{**package, "checksum": "b" * 64}]}
            sbom, licenses = dependency_inventory(metadata, lock, "a" * 40, 0, {}, root_names=frozenset({"windows-link"}))
            self.assertEqual({path.name for path in licenses.values()}, {"license-mit", "license-apache-2.0"})
            self.assertEqual(sbom["packages"][0]["checksums"][0]["checksumValue"], "b" * 64)

    def test_elf_loader_is_the_same_glibc_prerequisite_not_an_unbounded_library_allowlist(self):
        metadata, _payload = fixture()
        metadata["engine"]["dynamicDependencies"].append("ld-linux-x86-64.so.2")
        verify.manifest(metadata, metadata["version"])
        metadata["engine"]["dynamicDependencies"].append("lib-unapproved-native-vm-test.so")
        with self.assertRaisesRegex(InstallError, "unsupported-dynamic-dependency"):
            verify.manifest(metadata, metadata["version"])

    def test_shared_license_requires_reviewed_exact_monorepo_source_and_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            donor = {"name": "example", "version": "1.0.0", "source": "registry+example", "repository": "https://example.invalid/repo",
                     "license": "MIT", "manifest_path": str(root / "Cargo.toml")}
            package = {**donor, "name": "example-child"}
            source = {"packages": {"example-child": "1.0.0"}, "repository": donor["repository"], "sourceCommit": "a" * 40,
                      "license": "MIT", "sha256": "b" * 64, "sourceUrl": "https://example.invalid/repo/exact/LICENSE",
                      "donor": {"name": "example", "version": "1.0.0", "file": "LICENSE"}}
            policy = {"schemaVersion": "latent.native-shared-license-sources.v1", "sources": [source]}
            checksums = {(entry["name"], entry["version"], entry["source"]): "c" * 64 for entry in (package, donor)}
            with patch.object(files, "read", return_value=encode({"git": {"sha1": "a" * 40}})), \
                    patch.object(files, "digest", return_value="b" * 64):
                path, evidence = shared_license(package, [donor], checksums, policy)
                self.assertEqual(path, root / "LICENSE")
                self.assertEqual(evidence["donorCrateSha256"], "c" * 64)
                shared_license({**package, "repository": None}, [donor], checksums, policy)
                for change in ({"repository": "https://example.invalid/other"}, {"sourceCommit": "d" * 40},
                               {"sha256": "d" * 64}, {"license": "Apache-2.0"}, {"packages": {"example-child": "2.0.0"}}):
                    with self.assertRaises(InstallError):
                        shared_license(package, [donor], checksums, {**policy, "sources": [{**source, **change}]})

    def test_current_wasmtime_shared_license_donor_matches_every_locked_child(self):
        import tomllib
        from tools import host_codec_wasmtime as codec_wasmtime
        policy = json.loads((ROOT / "packaging/linux/license-sources.json").read_bytes())
        current = [source for source in policy["sources"]
                   if source["donor"] == {"name": "wasmtime", "version": "48.0.12", "file": "LICENSE"}]
        self.assertEqual(len(current), 1)
        source = current[0]
        self.assertEqual(source["sourceCommit"], "41bebab129cd4beef397c702738ac0685c6b63d1")
        self.assertEqual(source["sha256"], "268872b9816f90fd8e85db5a28d33f8150ebb8dd016653fb39ef1f94f2686bc5")
        self.assertEqual(len(source["packages"]), 14)
        locks = [tomllib.loads((ROOT / name).read_text())["package"]
                 for name in ("Cargo.lock", "tools/rust_capsule.lock")]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / ".cargo_vcs_info.json").write_bytes(encode({"git": {"sha1": source["sourceCommit"]}}))
            donor = {"name": "wasmtime", "version": "48.0.12", "source": "registry+example",
                     "repository": source["repository"], "license": source["license"],
                     "manifest_path": str(directory / "Cargo.toml")}
            for lock in locks:
                selected = {entry["name"]: entry for entry in lock
                            if entry["name"] in source["packages"] or entry["name"] == "wasmtime"}
                self.assertEqual(len(selected), 15)
                checksums = {(name, entry["version"], donor["source"]): entry["checksum"]
                             for name, entry in selected.items() if "checksum" in entry}
                local = "checksum" not in selected["wasmtime"]
                actual_donor = ({**donor, "source": None,
                    "manifest_path": str(ROOT / codec_wasmtime.PROVIDER / "Cargo.toml")}
                    if local else donor)
                for name, version in source["packages"].items():
                    with self.subTest(name=name):
                        self.assertEqual(selected[name]["version"], version)
                        child = {**donor, "name": name, "version": version}
                        with patch.object(files, "read", return_value=encode({"git": {"sha1": source["sourceCommit"]}})), \
                                patch.object(files, "digest", return_value=source["sha256"]):
                            path, evidence = shared_license(child, [actual_donor], checksums, policy)
                            self.assertEqual(path, Path(actual_donor["manifest_path"]).parent / "LICENSE")
                            if local:
                                self.assertNotIn("donorCrateSha256", evidence)
                                self.assertEqual(evidence["nativeCohort"], codec_wasmtime.COHORT)
                                self.assertEqual(evidence["donorSourceRecordSha256"], codec_wasmtime.RECORD_SHA256)
                                self.assertEqual(evidence["donorUpstreamArchiveSha256"],
                                    "b3899b4efc95957811d57dd6ea9ed6d8aec57d34d62bccefa2fd2bc9c80f4d3b")
                            else:
                                self.assertEqual(evidence["donorCrateSha256"], selected["wasmtime"]["checksum"])
                            for sources in ([entry for entry in policy["sources"] if entry is not source],
                                            policy["sources"] + [source],
                                            [{**source, "sourceCommit": "0" * 40}]):
                                with self.assertRaises(InstallError):
                                    shared_license(child, [actual_donor], checksums, {**policy, "sources": sources})

    def test_local_wasmtime_license_donor_cannot_bypass_child_identity_or_source_authentication(self):
        from tools import host_codec_wasmtime as codec_wasmtime
        from tools.rust_capsule_project import read_file
        import tomllib
        # Exercise source/policy identity with real bounded file bytes on both
        # hosts; Linux descriptor ownership has its separate filesystem tests.
        def inspect(child, donors, checksums, policy):
            with patch.object(files, "read", side_effect=read_file), \
                    patch.object(files, "digest", side_effect=lambda path: hashlib.sha256(read_file(path)).hexdigest()):
                return shared_license(child, donors, checksums, policy)
        policy = json.loads((ROOT / "packaging/linux/license-sources.json").read_bytes())
        source = next(row for row in policy["sources"]
                      if row["donor"] == {"name": "wasmtime", "version": "48.0.12", "file": "LICENSE"})
        lock = tomllib.loads((ROOT / "Cargo.lock").read_text())["package"]
        child_lock = next(row for row in lock if row["name"] == "wasmtime-internal-core")
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / ".cargo_vcs_info.json").write_bytes(encode({"git": {"sha1": source["sourceCommit"]}}))
            donor = {"name": "wasmtime", "version": "48.0.12", "source": None,
                "repository": source["repository"], "license": source["license"],
                "manifest_path": str(ROOT / codec_wasmtime.PROVIDER / "Cargo.toml")}
            child = {**donor, "name": child_lock["name"], "version": child_lock["version"],
                "source": child_lock["source"], "manifest_path": str(directory / "Cargo.toml")}
            checksums = {(child["name"], child["version"], child["source"]): child_lock["checksum"]}
            inspect(child, [donor], checksums, policy)
            for altered, proof in ((child, {}), ({**child, "repository": "https://foreign.invalid/repo"}, checksums),
                                   ({**child, "license": "MIT"}, checksums)):
                with self.subTest(altered=altered), self.assertRaises(InstallError):
                    inspect(altered, [donor], proof, policy)
            (directory / ".cargo_vcs_info.json").write_bytes(encode({"git": {"sha1": "0" * 40}}))
            with self.assertRaisesRegex(InstallError, "exact-revision"):
                inspect(child, [donor], checksums, policy)
            with self.assertRaisesRegex(InstallError, "local-donor-identity"):
                # Keep enough parents on Linux to reach the identity guard;
                # /tmp/<temporary>/Cargo.toml is rejected by the path guard first.
                inspect(child, [{**donor, "manifest_path": str(directory / "foreign" / "Cargo.toml")}], checksums, policy)
            with patch.object(codec_wasmtime, "verify", side_effect=ValueError("tampered-local-donor")), \
                    self.assertRaisesRegex(ValueError, "tampered-local-donor"):
                inspect(child, [donor], checksums, policy)

    def test_predecessor_fixture_only_archives_its_own_completed_purge(self):
        from tools import native_vm_guest as guest

        plan = {"version": "0.1.0-beta.0", "sourceCommit": "a" * 40}
        marker = {"system": True, "status": "purged", "installationId": "b" * 32,
                  "currentVersion": plan["version"], "releases": {plan["version"]: {"metadata": plan}}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "system"
            prefix.mkdir()
            source = prefix / "installed.json"
            target = root / "purged-beta-installation.json"
            with patch.object(guest, "ROOT", root), patch.object(guest, "PREFIX", prefix), patch.object(guest, "CHECKS", []):
                for mutation in ({"status": "removed"}, {"system": False}, {"installationId": "c" * 32}):
                    source.write_bytes(encode(marker | mutation))
                    with self.assertRaises(guest.Failure):
                        guest.archive_purged_fixture(plan, marker["installationId"])
                    self.assertTrue(source.exists())
                    self.assertFalse(target.exists())
                source.write_bytes(encode(marker))
                guest.archive_purged_fixture(plan, marker["installationId"])
                self.assertEqual(target.read_bytes(), encode(marker))
                self.assertFalse(source.exists())

    def test_vm_cold_starts_respect_installed_service_burst_without_retry(self):
        from tools import native_vm_guest as guest

        unit = (ROOT / "packaging/linux/lsf.service").read_text().splitlines()
        self.assertIn("StartLimitBurst=3", unit)
        self.assertIn("StartLimitIntervalSec=60", unit)
        starts = []
        with patch.object(guest, "SERVICE_STARTS", starts), \
                patch.object(guest.time, "monotonic", side_effect=[1, 7, 13, 24, 62, 80, 81, 87]), \
                patch.object(guest.time, "sleep") as pause:
            for index in range(5):
                self.assertEqual(guest.cold_start(str, index), str(index))
            pause.assert_called_once_with(38)
            with self.assertRaisesRegex(guest.Failure, "start failed"):
                guest.cold_start(guest.require, False, "start failed")
            self.assertEqual(starts, [1, 7, 13, 62, 81])

    def test_vm_driver_uses_pinned_image_and_actual_reboot(self):
        profile = json.loads((ROOT / "tools/native-vm-profile.json").read_text())
        self.assertRegex(profile["imageSha256"], "^[0-9a-f]{64}$")
        self.assertIn("/20260911/", profile["imageUrl"])
        for name in ("run_native_vm.py", "native_vm_guest.py"):
            source = (ROOT / "tools" / name).read_text()
            compile(source, name, "exec")
            self.assertNotIn("StrictHostKeyChecking=no", source)
            self.assertNotIn("docker run", source)
        controller = (ROOT / "tools/run_native_vm.py").read_text()
        self.assertIn('"reboot", "--no-block"', controller)
        self.assertIn("old_boot=boot", controller)
        self.assertIn("restrict=on", controller)

    def test_exact_publisher_policy_and_no_implicit_candidate_trust(self):
        metadata, _payload = fixture()
        policy = policy_fixture(metadata)
        self.assertEqual(verify.publisher_policy(policy, metadata["version"]), policy)
        for name, replacement in (("repository", "attacker/latent-service-fabric"), ("sourceCommit", "development"),
                                   ("workflow", ".github/workflows/ci.yml"), ("sourceRef", "refs/heads/development"),
                                   ("purpose", "candidate"), ("version", "0.1.0-test.2")):
            with self.subTest(name=name), self.assertRaises(InstallError):
                verify.publisher_policy({**policy, name: replacement}, metadata["version"])
        candidate = {**policy, "purpose": "candidate", "workflow": verify.CANDIDATE_WORKFLOW,
                     "sourceRef": "refs/heads/feature/native"}
        with self.assertRaisesRegex(InstallError, "candidate-is-not-a-release"):
            verify.publisher_policy(candidate, metadata["version"])
        self.assertEqual(verify.publisher_policy(candidate, metadata["version"], True), candidate)
        self.assertNotEqual(verify.publisher_id(policy), verify.publisher_id(candidate))

    def test_offline_verification_pins_certificate_not_user_predicate_claims(self):
        metadata, _payload = fixture()
        policy = policy_fixture(metadata)
        command = verify.verification_command("/usr/bin/gh", Path("SHA256SUMS"), Path("bundle.json"),
                                               Path("separate-roots.jsonl"), policy)
        for name, expected in (("--bundle", "bundle.json"), ("--custom-trusted-root", "separate-roots.jsonl"),
                               ("--source-ref", policy["sourceRef"]), ("--source-digest", metadata["sourceCommit"]),
                               ("--signer-digest", metadata["sourceCommit"]), ("--repo", verify.REPOSITORY),
                               ("--cert-oidc-issuer", verify.ISSUER), ("--predicate-type", verify.PREDICATE)):
            self.assertEqual(command[command.index(name) + 1], expected)
        self.assertEqual(command[command.index("--cert-identity") + 1],
                         f"https://github.com/{verify.REPOSITORY}/{verify.RELEASE_WORKFLOW}@{policy['sourceRef']}")
        self.assertIn("--deny-self-hosted-runners", command)
        self.assertNotIn("--signer-workflow", command)

    def test_complete_fixture_inventory_and_exact_version(self):
        metadata, _payload = fixture()
        self.assertEqual(verify.manifest(metadata, metadata["version"]), metadata)
        with self.assertRaisesRegex(InstallError, "version-mismatch"):
            verify.manifest(metadata, "0.1.0-test.2")

    def test_duplicate_documents_and_oversized_inputs(self):
        for data in (b'{"version":1,"version":2}', b"[]", b"{", b"0" * 100):
            with self.subTest(data=data), self.assertRaises(InstallError):
                document(data, 32)

    def test_unsafe_paths_versions_and_file_modes(self):
        for name in ("../latent", "/latent", "bin//latent", "bin/../latent", "bin\\latent", "bin/.hidden", "bin/latent\n"):
            with self.subTest(name=name), self.assertRaises(InstallError):
                verify.relative(name)
        for name in ("development", "latest", "0.1/../../etc", "0.1.0\n"):
            with self.subTest(name=name), self.assertRaises(InstallError):
                verify.version(name)
        metadata, _payload = fixture()
        for mode in (0o777, 0o4755, 0o1777):
            value = copy.deepcopy(metadata)
            value["files"][0]["mode"] = mode
            with self.subTest(mode=mode), self.assertRaises(InstallError):
                verify.manifest(value, value["version"])

    def test_missing_compiler_incompatible_platform_and_approval_mismatch(self):
        metadata, _payload = fixture()
        for key in ("compiler", "platform", "digest", "migration", "unknown"):
            value = copy.deepcopy(metadata)
            if key == "compiler":
                value["files"] = [entry for entry in value["files"] if entry["path"] != "bin/latent-aot-compiler"]
            elif key == "platform":
                value["platform"]["minimumKernel"] = "1.0"
            elif key == "digest":
                value["engine"]["compilerSha256"] = "d" * 64
            elif key == "migration":
                value["compatibility"]["migration"] = "automatic"
            else:
                value["unknown"] = True
            with self.subTest(key=key), self.assertRaises(InstallError):
                verify.manifest(value, value["version"])

    def test_zip_bootstrap_contains_only_runtime_modules(self):
        import zipfile
        first = bootstrap(ROOT, 1_700_000_000)
        self.assertEqual(first, bootstrap(ROOT, 1_700_000_000))
        with zipfile.ZipFile(io.BytesIO(first)) as zipped:
            self.assertIn("__main__.py", zipped.namelist())
            self.assertIn("native_runtime/verify.py", zipped.namelist())
            for name in ("LICENSE", "NOTICE"):
                self.assertEqual(zipped.read(name), (ROOT / name).read_bytes())
            self.assertFalse(any("test" in name or "key" in name or "build" in name for name in zipped.namelist()))

    def test_systemd_retains_compiler_ownership_and_executable_mappings(self):
        unit = (ROOT / "packaging/linux/lsf.service").read_text()
        for value in ("User=lsf", "Group=lsf", "UMask=0077", "KillMode=mixed", "TimeoutStopSec=90s",
                      "NoNewPrivileges=yes", "readiness --system", "WorkingDirectory=/var/lib/lsf"):
            self.assertIn(value, unit)
        for value in ("MemoryDenyWriteExecute", "PrivateUsers", "SystemCallFilter", "docker", "podman"):
            self.assertNotIn(value, unit)


@unittest.skipUnless(LINUX, "Linux descriptor/permission boundary")
class FileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_renumbering_requires_a_retained_handle_owner_inode_and_filesystem(self):
        owners = {0, os.geteuid()}
        path = self.root / 'data'
        path.mkdir(mode=0o700)
        with patch.object(files, 'persistent_fingerprint', return_value='a' * 64):
            original = files.identity(path, owners)
            changed = dict(original, device=original['device'] + 16)
            self.assertTrue(files.same_root(path, owners, changed))
            for invalid in (dict(changed, inode=0), dict(changed, uid=-1),
                            dict(changed, filesystemHandle='b' * 64), dict(changed, foreign=True)):
                self.assertFalse(files.same_root(path, owners, invalid))
            legacy = {key: value for key, value in original.items() if key != 'filesystemHandle'}
            self.assertTrue(files.same_root(path, owners, legacy))
            self.assertFalse(files.same_root(path, owners, dict(legacy, device=changed['device'])))
        with patch.object(files, 'persistent_fingerprint', return_value=None):
            self.assertFalse(files.same_root(path, owners, original))
        current = files.identity(path, owners)
        self.assertTrue(files.same_root(path, owners, current))
        path.rename(self.root / 'before')
        path.mkdir(mode=0o700)
        self.assertFalse(files.same_root(path, owners, current))

    def test_state_enabled_preflight_uses_the_abi_authenticated_with_the_native_release(self):
        metadata, _payload = fixture()
        engine = metadata["engine"]
        abi_bytes = (ROOT / verify.TRANSACTION_ABI_PATH).read_bytes()
        abi = document(abi_bytes)
        profile = {"hostAbiProfile": abi["id"], "hostAbiDigest": abi["digest"],
                   "abiFileSha256": hashlib.sha256(abi_bytes).hexdigest(),
                   "store": {**verify.TRANSACTION_STORE, "engineVersion": "5.0.0"}}
        self.assertEqual(checks.abi_profile(ROOT, {}, engine), engine["hostAbiProfile"])
        with self.assertRaisesRegex(InstallError, "does-not-admit-transaction-state"):
            checks.abi_profile(ROOT, {"state": {}}, engine)

        engine["transactionState"] = profile
        with self.assertRaisesRegex(InstallError, "transaction-runtime-files-missing"):
            verify.manifest(metadata, metadata["version"])
        for name in sorted(verify.TRANSACTION_SCHEMAS | {verify.TRANSACTION_ABI_PATH}):
            payload = (ROOT / name).read_bytes()
            metadata["files"].append({"path": name, "size": len(payload),
                                      "sha256": hashlib.sha256(payload).hexdigest(), "mode": 0o644})
        self.assertEqual(verify.manifest(metadata, metadata["version"]), metadata)
        self.assertEqual(checks.abi_profile(ROOT, {"state": {}}, engine), verify.TRANSACTION_ABI)
        self.assertEqual(checks.abi_profile(ROOT, {}, engine), engine["hostAbiProfile"])
        profile["hostAbiDigest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(InstallError, "transaction-runtime-abi-mismatch"):
            checks.abi_profile(ROOT, {"state": {}}, engine)
        profile["store"]["filesystem"] = "nfs"
        with self.assertRaisesRegex(InstallError, "unsupported-transaction-store-profile"):
            verify.manifest(metadata, metadata["version"])

    def test_packaged_preflight_refuses_a_stateless_start_over_original_transaction_storage(self):
        with tempfile.TemporaryDirectory() as temporary:
            layout = Layout.local(Path(temporary) / "evaluation")
            layout.data.mkdir(parents=True, mode=0o700)
            checks.require_original_storage_profile(layout, {})
            state = layout.data / "state"
            state.mkdir(mode=0o700)
            original = state / "transaction-state.redb"
            original.write_bytes(b"original-transaction-data")
            with self.assertRaisesRegex(InstallError, "existing-transaction-storage-requires-state"):
                checks.require_original_storage_profile(layout, {})
            checks.require_original_storage_profile(layout, {"state": {}})
            self.assertEqual(original.read_bytes(), b"original-transaction-data")

    def test_single_link_protected_files_and_symlink_ancestors(self):
        leaf = self.root / "private"
        files.create(leaf, b"private")
        self.assertEqual(files.read(leaf, private=True, owners={0, os.geteuid()}), b"private")
        os.link(leaf, self.root / "hardlink")
        with self.assertRaises(InstallError):
            files.read(leaf)
        (self.root / "hardlink").unlink()
        (self.root / "link").symlink_to(leaf)
        with self.assertRaises(OSError):
            files.read(self.root / "link")
        (self.root / "directory-link").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            files.read(self.root / "directory-link/private")
        leaf.chmod(0o644)
        with self.assertRaises(InstallError):
            files.read(leaf, private=True, owners={0, os.geteuid()})

    def test_directory_acl_mode_and_unexpected_types(self):
        self.root.chmod(0o777)
        with self.assertRaises(InstallError):
            with files.directory(self.root, {0, os.geteuid()}):
                pass
        self.root.chmod(0o700)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with self.assertRaises(InstallError):
            files.read(fifo)

    def test_serialized_lock_is_finite_and_not_replaceable(self):
        lock = self.root / "install.lock"
        with files.lock(lock):
            with self.assertRaisesRegex(InstallError, "busy"):
                with files.lock(lock, timeout=0):
                    pass
        lock.unlink()
        lock.symlink_to(self.root / "outside")
        with self.assertRaises(OSError):
            with files.lock(lock):
                pass

    def test_bounded_subprocess_timeout_and_output_are_reaped(self):
        with self.assertRaisesRegex(InstallError, "timeout"):
            execute([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.1)
        with self.assertRaisesRegex(InstallError, "output-limit"):
            execute([sys.executable, "-c", "print('x' * 10000)"], maximum=128)
        status, output = execute([sys.executable, "-c", "print('bounded')"])
        self.assertEqual((status, output), (0, b"bounded\n"))
        status, output = execute([sys.executable, "-c", "import sys; print('diagnostic', file=sys.stderr); print('{}')"], stdout_only=True)
        self.assertEqual((status, output), (0, b"{}\n"))
        with self.assertRaisesRegex(InstallError, "output-limit"):
            execute([sys.executable, "-c", "import sys; print('x' * 10000, file=sys.stderr)"], stdout_only=True, maximum=128)

    def test_archive_exact_files_and_modes(self):
        with selected(self.root) as release:
            destination = self.root / "stage"
            destination.mkdir(mode=0o700)
            archive.extract(release.archive_fd, destination, release.metadata["files"])
            archive.check_tree(destination, release.metadata["files"])
            (destination / "untracked").write_bytes(b"extra")
            with self.assertRaisesRegex(InstallError, "untracked"):
                archive.check_tree(destination, release.metadata["files"])

    def test_purge_accepts_only_complete_in_root_hardlink_sets(self):
        owned = self.root / "owned"
        owned.mkdir(mode=0o700)
        (owned / "blob").write_bytes(b"shared-catalog-content")
        os.link(owned / "blob", owned / "reference")
        files.remove_tree(owned)
        self.assertFalse(owned.exists())
        owned.mkdir(mode=0o700)
        (owned / "first").write_bytes(b"must-survive-failed-prewalk")
        outside = self.root / "foreign"
        outside.write_bytes(b"not-selected-for-purge")
        os.link(outside, owned / "outside-link")
        with self.assertRaisesRegex(InstallError, "purge-hardlink-outside-owned-root"):
            files.remove_tree(owned)
        self.assertEqual(outside.read_bytes(), b"not-selected-for-purge")
        self.assertTrue((owned / "first").exists())

    def test_stopped_backup_preserves_only_backward_owned_storage_hardlinks(self):
        from tools.native_vm_guest import Failure, validate_backup
        for label, kind, target, name, accepted in (
            ("contained", tarfile.LNKTYPE, "var/lib/lsf/blob", "var/lib/lsf/reference", True),
            ("foreign", tarfile.LNKTYPE, "/etc/shadow", "var/lib/lsf/reference", False),
            ("forward", tarfile.LNKTYPE, "var/lib/lsf/missing", "var/lib/lsf/reference", False),
            ("credential", tarfile.LNKTYPE, "var/lib/lsf/blob", "etc/lsf/node.json", False),
            ("symlink", tarfile.SYMTYPE, "var/lib/lsf/blob", "var/lib/lsf/reference", False),
        ):
            saved = self.root / (label + ".tar")
            with tarfile.open(saved, "w", format=tarfile.USTAR_FORMAT) as output:
                header = tarfile.TarInfo("var/lib/lsf/blob")
                header.mode = 0o600
                header.size = 4
                output.addfile(header, io.BytesIO(b"test"))
                header = tarfile.TarInfo(name)
                header.type, header.linkname, header.mode = kind, target, 0o600
                output.addfile(header)
            saved.chmod(0o600)
            if accepted:
                validate_backup(saved)
            else:
                with self.assertRaises(Failure):
                    validate_backup(saved)

    def test_builder_output_round_trips_through_the_strict_installer_reader(self):
        metadata, _payload = fixture()
        identity = {key: metadata[key] for key in ("version", "sourceCommit", "target", "toolchain", "engine")}
        payloads = {name: b"synthetic-not-an-executable\n" for name in verify.REQUIRED}
        output = self.root / "synthetic-build"
        manifest = assemble(output, ROOT, identity, payloads, metadata["compatibility"],
                            {"syntheticTestOnly": True}, {"syntheticTestOnly": True}, 1700000000)
        destination = self.root / "synthetic-stage"
        destination.mkdir(mode=0o700)
        with files.regular(output / manifest["archive"]["name"]) as descriptor:
            archive.extract(descriptor, destination, manifest["files"])
        archive.check_tree(destination, manifest["files"])
        self.assertEqual((output / "lsf-install.pyz").read_bytes(), (destination / "lsf-install.pyz").read_bytes())
        self.assertEqual(len((output / "SHA256SUMS").read_text().splitlines()), 3)

    def test_archive_links_devices_traversal_duplicates_and_truncation(self):
        metadata, payload = fixture()
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE, tarfile.XHDTYPE):
            raw = io.BytesIO()
            with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as output:
                member = tarfile.TarInfo("bin/latent")
                member.type = kind
                output.addfile(member)
            path = self.root / "malicious.gz"
            path.write_bytes(gzip.compress(raw.getvalue()))
            with tempfile.TemporaryDirectory(dir=self.root) as staging, path.open("rb") as source:
                with self.subTest(kind=kind), self.assertRaises(InstallError):
                    archive.extract(source.fileno(), Path(staging), metadata["files"])
        for replacement in (payload[:-16], gzip.compress(gzip.decompress(payload) + b"untracked")):
            path = self.root / "malicious.gz"
            path.write_bytes(replacement)
            with tempfile.TemporaryDirectory(dir=self.root) as staging, path.open("rb") as source:
                with self.assertRaises((InstallError, EOFError)):
                    archive.extract(source.fileno(), Path(staging), metadata["files"])

    def test_purge_does_not_follow_links_or_remove_foreign_target(self):
        outside = self.root / "outside"
        outside.write_bytes(b"retain")
        owned = self.root / "owned"
        owned.mkdir(mode=0o700)
        (owned / "substitution").symlink_to(outside)
        with self.assertRaisesRegex(InstallError, "unexpected-file-type"):
            files.remove_tree(owned)
        self.assertEqual(outside.read_bytes(), b"retain")


@unittest.skipUnless(LINUX, "Linux protected trust files; gh is mocked, real crypto runs in the VM gate")
class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        parent = Path(self.temporary.name)
        self.root = parent / "release"
        self.root.mkdir(mode=0o700)
        self.trust = verify.PublisherTrust(parent / "policy.json", parent / "trusted_root.jsonl", parent / "mock-gh")
        files.create(self.trust.roots, b"unit-test-root-not-real-sigstore-material")
        files.create(self.trust.verifier, b"not-an-executable-verification-is-mocked", 0o755)
        self.metadata, payload = fixture()
        files.create(self.trust.policy, encode(policy_fixture(self.metadata)))
        (self.root / self.metadata["archive"]["name"]).write_bytes(payload)
        (self.root / "lsf-install.pyz").write_bytes(b"synthetic-not-an-executable\n")
        (self.root / "release.json").write_bytes(encode(self.metadata))
        sums = "".join(files.digest(self.root / name) + "  " + name + "\n"
                       for name in sorted((self.metadata["archive"]["name"], "lsf-install.pyz", "release.json")))
        (self.root / "SHA256SUMS").write_text(sums)
        (self.root / "SHA256SUMS.sigstore.json").write_bytes(b"mock-attestation")
        self.verifier = patch("tools.native_runtime.verify.execute", side_effect=self.mock_verifier).start()
        self.addCleanup(patch.stopall)

    @staticmethod
    def mock_verifier(command, **options):
        if "--version" in command:
            return 0, b"gh version 2.96.0 (2026-07-02)\n"
        return 0, b"unit-test-verification-result"

    def test_each_attested_artifact_is_checked_after_verifier_success(self):
        with verify.release(self.root, self.metadata["version"], self.trust) as release:
            self.assertEqual(release.metadata, self.metadata)
            self.assertRegex(release.publisher, "^[0-9a-f]{64}$")
            self.assertEqual(release.authentication["policy"], policy_fixture(self.metadata))
            self.assertEqual(release.manifest_sha256,
                             "sha256:" + hashlib.sha256((self.root / "release.json").read_bytes()).hexdigest())
        for name in ("release.json", "lsf-install.pyz", self.metadata["archive"]["name"]):
            path = self.root / name
            original = path.read_bytes()
            path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
            with self.subTest(name=name), self.assertRaises(InstallError):
                with verify.release(self.root, self.metadata["version"], self.trust):
                    pass
            path.write_bytes(original)

    def test_missing_attestation_wrong_version_and_writable_trust_are_rejected(self):
        with self.assertRaises(InstallError):
            with verify.release(self.root, "0.1.0-test.2", self.trust):
                pass
        self.trust.roots.chmod(0o666)
        with self.assertRaises(InstallError):
            with verify.release(self.root, self.metadata["version"], self.trust):
                pass
        self.trust.roots.chmod(0o644)
        (self.root / "SHA256SUMS.sigstore.json").unlink()
        with self.assertRaises(OSError):
            with verify.release(self.root, self.metadata["version"], self.trust):
                pass

    def test_verifier_failure_cannot_fall_back_to_checksum_only(self):
        self.verifier.side_effect = [(0, b"gh version 2.96.0\n"), (1, b"untrusted")]
        with self.assertRaisesRegex(InstallError, "publisher-attestation-rejected"):
            with verify.release(self.root, self.metadata["version"], self.trust):
                pass
        environment = self.verifier.call_args.kwargs["environment"]
        self.assertNotIn("GH_TOKEN", environment)
        self.assertNotIn("GITHUB_TOKEN", environment)
        self.assertIn("--custom-trusted-root", self.verifier.call_args.args[0])
        self.assertIn("--bundle", self.verifier.call_args.args[0])

    def test_bundle_cannot_supply_its_own_publisher_trust(self):
        trust = verify.PublisherTrust(self.root / "policy.json", self.trust.roots, self.trust.verifier)
        with self.assertRaisesRegex(InstallError, "separately-from-bundle"):
            with verify.release(self.root, self.metadata["version"], trust):
                pass
        self.verifier.assert_not_called()


@unittest.skipUnless(UNPRIVILEGED, "actual unprivileged Linux filesystem; systemd is mocked explicitly")
class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.layout = Layout.local(self.root / "evaluation")
        self.probe = patch("tools.native_runtime.lifecycle.child_check", return_value={"syntheticCheck": True}).start()
        self.addCleanup(patch.stopall)

    def install(self, release, **options):
        return lifecycle.install(self.layout, release, profile=configuration.LOCAL, acknowledge=True, **options)

    def test_verify_compares_existing_installation_and_pins_the_protected_transition(self):
        with selected(self.root, transactional=True) as first:
            install = self.install(first)
            node = document(self.layout.node.read_bytes())
            node["state"] = {"createIfMissing": False, "checkpointRoot": str(self.layout.data / "checkpoints")}
            self.layout.node.write_bytes(encode(node))
            original = self.layout.state.read_bytes()
            self.probe.reset_mock()
            with selected(self.root, "0.1.0-test.2", first.metadata) as second:
                command = ["verify", "--release-directory", str(self.root), "--version", second.metadata["version"],
                           "--publisher-policy", "policy", "--trusted-root", "roots"]
                with patch.object(cli.verify, "release") as authenticate:
                    authenticate.return_value.__enter__.return_value = second
                    self.assertNotIn("transition", cli.dispatch(cli.parser().parse_args(command)))
                    result = cli.dispatch(cli.parser().parse_args([*command, "--directory", str(self.layout.prefix)]))
                    self.assertEqual(authenticate.call_count, 2)
                review = result["transition"]
                self.assertEqual(review, lifecycle.review(self.layout, second))
                self.assertEqual(review["installed"]["archiveSha256"], first.metadata["archive"]["sha256"])
                self.assertEqual(review["target"]["transactionState"], second.metadata["engine"]["transactionState"])
                self.assertEqual(review["releaseManifestSha256"], second.manifest_sha256)
                self.assertTrue(review["upgradeRequired"] and review["stateEnabled"] and review["retainedCheckRequired"])
                self.assertFalse(review["storageChecked"] or review["selected"])
                self.assertIsNone(review["compilerApprovalSha256"])
                for key in ("licenseSha256", "noticeSha256"):
                    self.assertRegex(review["target"][key], "^[a-f0-9]{64}$")
                for private in (install["installationId"], str(self.root), node["credentials"][0]["token"]):
                    self.assertNotIn(private, json.dumps(result))
                node["state"]["checkpointRoot"] += "-changed"
                self.layout.node.write_bytes(encode(node))
                with self.assertRaisesRegex(InstallError, "reviewed-installation-transition-changed"):
                    self.install(second, upgrade=True, expected_transition=review["sha256"])
                self.assertEqual(original, self.layout.state.read_bytes())
                self.assertFalse((self.layout.prefix / "releases" / second.metadata["version"]).exists())
                self.assertFalse(self.layout.transaction.exists())
                self.probe.assert_not_called()
                current = lifecycle.review(self.layout, second)
                self.assertNotEqual(review["sha256"], current["sha256"])
                self.install(second, upgrade=True, expected_transition=current["sha256"])
                self.assertTrue(any(c.kwargs.get("retained_state") for c in self.probe.call_args_list))

    def test_interrupted_transition_requires_same_review_and_old_installer_approval_can_be_supplied(self):
        with selected(self.root) as first:
            self.install(first)
            node = document(self.layout.node.read_bytes())
            # Isolate the protected compiler decision without a real service.
            node["isolatedAot"] = {"compilerDigest": "sha256:" + "1" * 64}
            self.layout.node.write_bytes(encode(node))
            with selected(self.root, "0.1.0-test.2", first.metadata) as second:
                review = lifecycle.review(self.layout, second)
                expected = review["compilerApprovalSha256"]
                self.assertEqual(expected, second.metadata["engine"]["compilerSha256"])
                with self.assertRaisesRegex(InstallError, "compiler-change-requires-explicit"):
                    self.install(second, upgrade=True)
                self.assertFalse(self.layout.transaction.exists())
                options = {"upgrade": True, "approved_compiler": expected, "expected_transition": review["sha256"]}
                self.probe.side_effect = InstallError("synthetic-staging-interruption")
                with self.assertRaisesRegex(InstallError, "staging-interruption"):
                    self.install(second, **options)
                pending = self.layout.transaction.read_bytes()
                with self.assertRaisesRegex(InstallError, "finish-interrupted-installation"):
                    lifecycle.review(self.layout, second)
                for changed in ({"approved_compiler": None}, {"expected_transition": None},
                                {"expected_transition": "sha256:" + "a" * 64}):
                    with self.assertRaisesRegex(InstallError, "resume-requires-exact"):
                        self.install(second, resume=True, **{**options, **changed})
                    self.assertEqual(self.layout.transaction.read_bytes(), pending)
                # Reproduce an earlier journal recorded without the required compiler decision.
                previous = document(pending)
                del previous["expectedTransition"], previous["releaseManifestSha256"]
                previous["approvedCompiler"] = None
                self.layout.transaction.write_bytes(encode(previous))
                with self.assertRaisesRegex(InstallError, "compiler-approval-must-match-exact"):
                    self.install(second, resume=True, upgrade=True, approved_compiler="0" * 64)
                self.assertEqual(self.layout.transaction.read_bytes(), encode(previous))
                self.probe.side_effect = None
                self.install(second, upgrade=True, resume=True, approved_compiler=expected)
                self.assertEqual(document(self.layout.node.read_bytes())["isolatedAot"]["compilerDigest"],
                                 "sha256:" + expected)
                self.assertFalse(self.layout.transaction.exists())

    def test_review_refuses_untracked_paths_and_unsupported_or_replaced_installations(self):
        with selected(self.root) as first:
            with self.assertRaises(OSError):
                lifecycle.review(self.layout, first)
            self.assertFalse(self.layout.prefix.exists())
            self.install(first)
            original = lifecycle.review(self.layout, first)
            self.assertFalse(original["upgradeRequired"])
            with selected(self.root, "0.1.0-test.2") as unavailable:
                with self.assertRaisesRegex(InstallError, "unsupported-upgrade"):
                    lifecycle.review(self.layout, unavailable)
            node = document(self.layout.node.read_bytes())
            self.layout.node.write_bytes(encode({**node, "state": {"createIfMissing": False}}))
            with self.assertRaisesRegex(InstallError, "does-not-admit-transaction-state"):
                lifecycle.review(self.layout, first)
            self.layout.node.write_bytes(encode(node))
            lifecycle.remove(self.layout)
            retained = lifecycle.review(self.layout, first)
            self.assertEqual(retained["status"], "removed")
            self.assertNotEqual(retained["sha256"], original["sha256"])
            with self.assertRaisesRegex(InstallError, "reviewed-installation-transition-changed"):
                self.install(first, expected_transition=original["sha256"])
            self.assertFalse(self.layout.transaction.exists())
            self.install(first, expected_transition=retained["sha256"])
            lock = self.layout.prefix / "install.lock"
            lock.unlink()
            with self.assertRaises(FileNotFoundError):
                lifecycle.review(self.layout, first)
            self.assertFalse(lock.exists())

    def test_installer_protects_the_operator_unit_before_selecting_a_new_release(self):
        unit = self.root / "lsf.service"
        self.assertIsNone(transition.inspect_unit(unit, set()))
        unit.write_bytes(b"installed")
        approved = hashlib.sha256(unit.read_bytes()).hexdigest()
        self.assertEqual(transition.inspect_unit(unit, {approved}), approved)
        unit.write_bytes(b"operator changed")
        with self.assertRaisesRegex(InstallError, "operator-modified-systemd-unit"):
            transition.inspect_unit(unit, {approved})
        self.assertEqual(unit.read_bytes(), b"operator changed")
        alias = self.root / "alias"
        alias.symlink_to(unit)
        with self.assertRaises((InstallError, OSError)):
            transition.inspect_unit(alias, {hashlib.sha256(unit.read_bytes()).hexdigest()})

    def test_repeat_install_retains_credentials_config_and_deployment_data(self):
        with selected(self.root) as release:
            first = self.install(release)
            node = self.layout.node.read_bytes()
            client = self.layout.client.read_bytes()
            (self.layout.data / "retained-deployment").write_bytes(b"catalog-placeholder")
            second = self.install(release)
            self.assertEqual(first["installationId"], second["installationId"])
            self.assertEqual(first["releaseManifestSha256"], release.manifest_sha256)
            self.assertEqual(second["releaseManifestSha256"], release.manifest_sha256)
            self.assertEqual(first["archiveSha256"], "sha256:" + release.metadata["archive"]["sha256"])
            self.assertEqual(self.layout.node.read_bytes(), node)
            self.assertEqual(self.layout.client.read_bytes(), client)
            self.assertFalse(second["activationReady"])
            self.assertNotIn(json.loads(node)["credentials"][0]["token"], json.dumps(second))
            self.assertEqual(stat.S_IMODE(self.layout.client.stat().st_mode), 0o600)

    def test_profile_selection_and_untracked_existing_roots_are_not_adopted(self):
        with selected(self.root) as release:
            with self.assertRaisesRegex(InstallError, "acknowledgement"):
                lifecycle.install(self.layout, release, profile=configuration.LOCAL)
            self.layout.prefix.mkdir(mode=0o700)
            self.layout.data.mkdir(mode=0o700)
            with self.assertRaisesRegex(InstallError, "untracked"):
                self.install(release)

    def test_failure_remains_unactivated_and_requires_exact_resume(self):
        with selected(self.root) as release:
            self.probe.side_effect = InstallError("synthetic-preflight-failure")
            with self.assertRaisesRegex(InstallError, "preflight"):
                self.install(release)
            node = self.layout.node.read_bytes()
            self.assertTrue(self.layout.transaction.exists())
            self.assertFalse(self.layout.state.exists())
            self.assertFalse(os.path.lexists(self.layout.current))
            self.probe.side_effect = None
            with self.assertRaisesRegex(InstallError, "interrupted"):
                self.install(release)
            self.install(release, resume=True)
            self.assertEqual(self.layout.node.read_bytes(), node)
            self.assertFalse(self.layout.transaction.exists())

    def test_unsupported_upgrade_is_refused_before_mutation_and_allowed_pair_is_exact(self):
        with selected(self.root) as first:
            self.install(first)
            state = self.layout.state.read_bytes()
            with selected(self.root, "0.1.0-test.2") as unsupported:
                with self.assertRaisesRegex(InstallError, "unsupported-upgrade"):
                    self.install(unsupported, upgrade=True)
                self.assertEqual(self.layout.state.read_bytes(), state)
                self.assertFalse(self.layout.transaction.exists())
            with selected(self.root, "0.1.0-test.2", first.metadata) as supported:
                self.install(supported, upgrade=True)
                self.assertEqual(lifecycle.read_state(self.layout)["currentVersion"], "0.1.0-test.2")
            with self.assertRaisesRegex(InstallError, "unsupported-upgrade"):
                self.install(first, upgrade=True)

    def test_explicit_upgrade_requires_a_predecessor_before_creating_installation_content(self):
        with selected(self.root) as release:
            with self.assertRaisesRegex(InstallError, "upgrade-requires-installed-predecessor"):
                self.install(release, upgrade=True)
        self.assertFalse(self.layout.transaction.exists())
        self.assertFalse(self.layout.state.exists())
        self.assertFalse(self.layout.data.exists())
        self.probe.assert_not_called()

    def test_stateful_reinstall_rechecks_retained_data_before_recreating_the_current_link(self):
        with selected(self.root, transactional=True) as release:
            first = self.install(release)
            node = document(self.layout.node.read_bytes())
            node["state"] = {"createIfMissing": False}
            self.layout.node.write_bytes(encode(node))
            self.probe.reset_mock()
            self.install(release)
            self.assertFalse(any(call.kwargs.get("retained_state") for call in self.probe.call_args_list))
            lifecycle.remove(self.layout)
            original = self.layout.state.read_bytes()

            def stopped(*_, retained_state=False, **__):
                self.assertFalse(os.path.lexists(self.layout.current))
                if retained_state:
                    raise InstallError(lifecycle.RETAINED_PREFLIGHT_REFUSED)
                return {"syntheticCheck": True}

            self.probe.side_effect = stopped
            with self.assertRaisesRegex(InstallError, "retained-transaction-state-check-failed"):
                self.install(release)
            self.assertEqual(self.layout.state.read_bytes(), original)
            self.assertFalse(os.path.lexists(self.layout.current))
            self.assertNotIn("refusedUpgradePredecessor", document(self.layout.transaction.read_bytes()))
            self.probe.side_effect = None
            self.assertEqual(self.install(release, resume=True)["installationId"], first["installationId"])

    def test_retained_state_check_runs_before_upgraded_release_is_selected(self):
        with selected(self.root, transactional=True) as first:
            self.install(first)
            original = self.layout.state.read_bytes()
            node = document(self.layout.node.read_bytes())
            node["state"] = {"createIfMissing": False}
            self.layout.node.write_bytes(encode(node))

            def preflight(*_, retained_state=False, **__):
                self.assertEqual(os.readlink(self.layout.current), "releases/" + first.metadata["version"])
                if retained_state:
                    raise InstallError(lifecycle.RETAINED_PREFLIGHT_REFUSED)
                return {"syntheticCheck": True}

            self.probe.side_effect = preflight
            with selected(self.root, "0.1.0-test.2", first.metadata) as candidate:
                with self.assertRaisesRegex(InstallError, "retained-transaction-state-check-failed"):
                    self.install(candidate, upgrade=True)
            self.assertEqual(self.layout.state.read_bytes(), original)
            self.assertEqual(os.readlink(self.layout.current), "releases/" + first.metadata["version"])
            pending = self.layout.transaction.read_bytes()
            run = ["run-local", "--directory", str(self.layout.prefix)]
            with self.assertRaisesRegex(InstallError, "finish-interrupted-installation-before-running"):
                cli.dispatch(cli.parser().parse_args(run))
            recover = cli.parser().parse_args([*run, "--original-after-refused-upgrade"])
            original_executable = self.layout.prefix / "releases" / first.metadata["version"] / "bin" / "latentd"
            with patch.object(checks, "preflight"), patch.object(cli.os, "chdir"), \
                    patch.object(cli.os, "execve", side_effect=SystemExit(0)) as launch:
                with self.assertRaises(SystemExit) as exited:
                    cli.dispatch(recover)
                self.assertEqual(exited.exception.code, 0)
                self.assertEqual(launch.call_args.args[0], str(original_executable))
                original_bytes = original_executable.read_bytes()
                original_executable.write_bytes(b"unexpected runtime content")
                with self.assertRaises(InstallError):
                    cli.dispatch(recover)
                original_executable.write_bytes(original_bytes)
                self.assertEqual(launch.call_count, 1)
            self.assertEqual(self.layout.transaction.read_bytes(), pending)
            self.probe.side_effect = None
            with selected(self.root, "0.1.0-test.2", first.metadata) as candidate:
                # The resumed candidate passed preflight, but stopped before
                # selection while the old symlink was still in place.
                with patch.object(lifecycle, "approve_compiler",
                                  side_effect=InstallError("interrupted-activation")):
                    with self.assertRaisesRegex(InstallError, "interrupted-activation"):
                        self.install(candidate, upgrade=True, resume=True)
                self.assertEqual(os.readlink(self.layout.current), "releases/" + first.metadata["version"])
                with self.assertRaisesRegex(InstallError, "no-refused-rootless-upgrade"):
                    cli.dispatch(recover)
                self.install(candidate, upgrade=True, resume=True)
            with self.assertRaisesRegex(InstallError, "no-refused-rootless-upgrade"):
                cli.dispatch(recover)

    def test_refused_systemd_upgrade_starts_only_the_verified_original_running_service(self):
        with selected(self.root) as release:
            self.install(release)
            original = self.layout.state.read_bytes()
            installed = lifecycle.read_state(self.layout)
            layout = Layout(self.layout.prefix, self.layout.config, self.layout.data, self.layout.cache, True)
            unit = self.root / "lsf.service"
            unit_bytes = (checks.current(layout) / "systemd" / "lsf.service").read_bytes()
            unit.write_bytes(unit_bytes)
            pending = {"target": "unchanged-candidate"}
            layout.transaction.write_bytes(encode(pending))
            identity = (os.geteuid(), os.getegid())

            def preflight(_layout, _identity, command, candidate=None, *, retained_state=False):
                self.assertEqual(os.readlink(layout.current), "releases/" + release.metadata["version"])
                if candidate is not None:
                    self.assertTrue(retained_state)
                    raise InstallError(lifecycle.RETAINED_PREFLIGHT_REFUSED)
                self.assertEqual(retained_state, command == "preflight")
                return {"syntheticCheck": True}

            self.probe.side_effect = preflight
            with patch.object(lifecycle, "UNIT", unit), patch.object(lifecycle, "require_retired_service") as retired, \
                    patch.object(lifecycle, "systemctl", return_value=(0, b"")) as service:
                with self.assertRaisesRegex(InstallError, "systemd-original-restarted"):
                    lifecycle.retained_upgrade_preflight(layout, installed, identity, "0.1.0-test.2", pending, True)
                retired.assert_called_once_with()
                service.assert_called_once_with("start", "lsf.service")
                self.probe.assert_called_with(layout, identity, "readiness")
                self.assertEqual(layout.state.read_bytes(), original)
                self.assertEqual(layout.transaction.read_bytes(), encode(pending))

                service.reset_mock()
                with self.assertRaisesRegex(InstallError, "^" + lifecycle.RETAINED_PREFLIGHT_REFUSED + "$"):
                    lifecycle.retained_upgrade_preflight(layout, installed, identity, "0.1.0-test.2", pending, False)
                unit.write_bytes(b"edited")
                with self.assertRaisesRegex(InstallError, "refused-upgrade-original-unit-changed"):
                    lifecycle.retained_upgrade_preflight(layout, installed, identity, "0.1.0-test.2", pending, True)
                service.assert_not_called()

    def test_first_state_provisioning_creates_private_roots_and_preserves_existing_data(self):
        with selected(self.root) as release:
            self.install(release)
            node = document(self.layout.node.read_bytes())
            checkpoint = self.layout.data / "state-checkpoint"
            node["state"] = {"createIfMissing": True, "checkpointRoot": str(checkpoint)}
            self.layout.node.write_bytes(encode(node))
            with patch.object(lifecycle, "transaction_engine", return_value={"testProfile": True}):
                first = lifecycle.prepare_state_roots(self.layout)
                store = self.layout.data / "state"
                self.assertTrue(first["createdStoreRoot"] and first["createdCheckpointRoot"])
                for path in (store, checkpoint):
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
                    self.assertEqual(path.stat().st_uid, os.geteuid())
                marker = store / "retained-record"
                marker.write_bytes(b"original-business-state")
                repeated = lifecycle.prepare_state_roots(self.layout)
                self.assertFalse(repeated["createdStoreRoot"] or repeated["createdCheckpointRoot"])
                self.assertEqual(marker.read_bytes(), b"original-business-state")
                self.assertEqual(self.layout.node.read_bytes(), encode(node))
                self.probe.assert_called_with(self.layout, (os.geteuid(), os.getegid()), "preflight")

    def test_state_provisioning_refuses_an_inactive_service_with_lingering_owners(self):
        with selected(self.root) as release:
            self.install(release)
            installed = lifecycle.read_state(self.layout)
            installed["system"] = True
            self.layout.state.write_bytes(encode(installed))
            node = document(self.layout.node.read_bytes())
            checkpoint = self.layout.data / "state-checkpoint"
            node["state"] = {"createIfMissing": True, "checkpointRoot": str(checkpoint)}
            self.layout.node.write_bytes(encode(node))
            system = Layout(self.layout.prefix, self.layout.config, self.layout.data, self.layout.cache, True)
            replies = [(0, b"inactive"), (0, b"0"), (0, b"")]
            with (patch.object(lifecycle, "node_identity", return_value=(os.geteuid(), os.getegid())),
                  patch.object(lifecycle, "transaction_engine", return_value={"testProfile": True}),
                  patch.object(lifecycle, "systemctl", side_effect=replies) as query,
                  patch.object(lifecycle.cgroups, "require_empty",
                               side_effect=InstallError("compiler-children-not-reaped")) as cgroup):
                with self.assertRaisesRegex(InstallError, "compiler-children-not-reaped"):
                    lifecycle.prepare_state_roots(system)
                self.assertEqual(query.call_args.args,
                                 ("show", "lsf.service", "--property=ControlGroup", "--value"))
                cgroup.assert_called_once_with(b"")
            self.assertFalse(checkpoint.exists())
            self.assertFalse((self.layout.data / "state").exists())

    def test_state_provisioning_requires_explicit_managed_checkpoint_and_refuses_symlink(self):
        with selected(self.root) as release:
            self.install(release)
            node = document(self.layout.node.read_bytes())
            store = self.layout.data / "state"
            outside = self.root / "outside"
            outside.mkdir(mode=0o700)
            with patch.object(lifecycle, "transaction_engine", return_value={"testProfile": True}):
                with self.assertRaisesRegex(InstallError, "explicit-first-state-initialization"):
                    lifecycle.prepare_state_roots(self.layout)
                node["state"] = {"createIfMissing": True, "checkpointRoot": str(outside)}
                self.layout.node.write_bytes(encode(node))
                with self.assertRaisesRegex(InstallError, "checkpoint-root-is-outside-managed"):
                    lifecycle.prepare_state_roots(self.layout)
                self.assertFalse(store.exists())
                node["state"]["checkpointRoot"] = str(self.layout.data / "state-checkpoint")
                self.layout.node.write_bytes(encode(node))
                store.symlink_to(outside, target_is_directory=True)
                with self.assertRaises(OSError):
                    lifecycle.prepare_state_roots(self.layout)
                self.assertEqual(list(outside.iterdir()), [])
                self.assertFalse((self.layout.data / "state-checkpoint").exists())

    def test_removal_retention_reinstallation_and_explicit_purge(self):
        with selected(self.root) as release:
            installed = self.install(release)
            node = self.layout.node.read_bytes()
            deployment = self.layout.data / "retained-deployment"
            deployment.write_bytes(b"catalog-placeholder")
            with self.assertRaisesRegex(InstallError, "requires-removal"):
                lifecycle.remove(self.layout, purge=installed["installationId"])
            receipt = lifecycle.remove(self.layout)
            self.assertTrue(receipt["configurationAndDataRetained"])
            self.assertEqual(self.layout.node.read_bytes(), node)
            self.assertTrue(deployment.exists())
            self.install(release)
            self.assertTrue(deployment.exists())
            self.assertEqual(self.layout.node.read_bytes(), node)
            lifecycle.remove(self.layout)
            with self.assertRaises(InstallError):
                lifecycle.remove(self.layout, purge="not-this-installation")
            lifecycle.remove(self.layout, purge=installed["installationId"])
            self.assertTrue(all(not path.exists() for path in self.layout.roots().values()))
            self.assertEqual(lifecycle.read_state(self.layout)["status"], "purged")
            lifecycle.remove(self.layout, purge=installed["installationId"])
            replacement = self.install(release)
            self.assertNotEqual(replacement["installationId"], installed["installationId"])

    def test_workspace_can_finish_removal_after_losing_the_native_configuration(self):
        from tools.dev_workflow import cleanup, paths, state
        from tools.dev_workflow.common import DevError
        workspace = state.workspace(self.root, "test-restart", create=True)
        self.layout = Layout.local(workspace / "runtime")
        with selected(self.root) as release:
            installed = self.install(release)
        with self.assertRaisesRegex(InstallError, "removal-installation-changed"):
            lifecycle.remove(self.layout, expected_installation="different")
        node = json.loads(self.layout.node.read_bytes())
        node["budgetProfile"] = {"mode": "phase4"}
        node["credentials"].append({"subject": "alice", "role": "invoke", "tenant": "examples",
                                    "token": "test-invocation-credential"})
        files.replace(self.layout.node, encode(node), 0o600)
        profile = configuration.client_document(node)
        profile["profiles"][0]["token"] = node["credentials"][-1]["token"]
        caller = workspace / "transaction-caller.json"
        state.atomic(workspace, caller.name, profile)
        remove_tree = files.remove_tree

        def remove_then_disconnect(path, **options):
            remove_tree(path, **options)
            if path == self.layout.config:
                raise InterruptedError("lost helper during native purge")

        def purge():
            return cleanup.purge(workspace, workspace.name, workspace.name)

        with patch.object(files, "remove_tree", side_effect=remove_then_disconnect), self.assertRaises(InterruptedError):
            purge()
        self.assertFalse(self.layout.node.exists())
        self.assertTrue(caller.exists())
        self.assertTrue(self.layout.data.exists())
        pending = state.load(workspace, state.CACHE_PURGE)
        self.assertEqual(pending["retirement"]["installationId"], installed["installationId"])
        self.assertNotIn(profile["profiles"][0]["token"], json.dumps(pending))

        # Even a byte-identical file at the original name has a different owner.
        original = self.root / "original"
        caller.rename(original)
        paths.write_new(caller, original.read_bytes())
        with self.assertRaisesRegex(DevError, "transaction-application-client-changed"):
            purge()
        self.assertTrue(self.layout.data.exists())
        self.assertTrue(caller.exists())
        caller.unlink()
        original.rename(caller)
        self.assertEqual(purge()["state"], "purged")
        self.assertFalse(caller.exists())
        self.assertFalse(state.purge_pending(workspace))
        self.assertTrue(state.helper_purged(workspace))
        self.assertEqual(lifecycle.read_state(self.layout)["status"], "purged")

    def test_interrupted_purge_finalization_keeps_a_resumable_tombstone(self):
        with selected(self.root) as release:
            installed = self.install(release)
            lifecycle.remove(self.layout)
            unlink = os.unlink

            def interrupted(name, **options):
                if name == "purge.json":
                    raise OSError("synthetic-interruption-after-durable-purge")
                return unlink(name, **options)

            with patch("tools.native_runtime.lifecycle.os.unlink", side_effect=interrupted):
                with self.assertRaises(OSError):
                    lifecycle.remove(self.layout, purge=installed["installationId"])
            self.assertEqual(lifecycle.read_state(self.layout)["status"], "purged")
            self.assertTrue((self.layout.prefix / "purge.json").exists())
            with self.assertRaisesRegex(InstallError, "interrupted-purge"):
                self.install(release)
            lifecycle.remove(self.layout, purge=installed["installationId"])
            self.assertFalse((self.layout.prefix / "purge.json").exists())

    def test_substituted_root_and_modified_binary_are_not_removed(self):
        with selected(self.root) as release:
            self.install(release)
            original = self.layout.data
            renamed = self.root / "original-data"
            original.rename(renamed)
            original.mkdir(mode=0o700)
            with self.assertRaisesRegex(InstallError, "root-substitution"):
                lifecycle.remove(self.layout)
            original.rmdir()
            renamed.rename(original)
            executable = self.layout.prefix / "releases" / release.metadata["version"] / "bin/latentd"
            executable.write_bytes(b"operator modification")
            with self.assertRaisesRegex(InstallError, "file-changed"):
                lifecycle.remove(self.layout)
            self.assertTrue(executable.exists())


if __name__ == "__main__":
    unittest.main()
