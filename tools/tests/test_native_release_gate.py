"""Release identity and real-receipt gates; no publication or network calls."""

import copy
import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.native_release_gate import (authenticate_developer_selection, receipts, release_notes, require_remote_tag,
                                       reviewed_ci, select_predecessor)
from tools.native_runtime.common import InstallError, encode
from tools.native_runtime.verify import RELEASE_WORKFLOW, REPOSITORY
from tools.select_native_vm_artifact import candidate_source
from tools.tests.test_native_runtime import fixture, policy_fixture


class ReleaseGateTests(unittest.TestCase):
    def test_release_notes_use_exact_tagged_distribution_terms(self):
        root = Path(__file__).resolve().parents[2]
        metadata = {"version": "0.1.0-test.1", "sourceCommit": "a" * 40,
                    "files": [{"path": name, "sha256": hashlib.sha256((root / name).read_bytes()).hexdigest()}
                              for name in ("LICENSE", "NOTICE")]}
        ci = "https://github.com/" + REPOSITORY + "/actions/runs/123"
        notes = release_notes(metadata, ci).decode()
        self.assertIn("Elastic License 2.0 (ELv2)", notes)
        self.assertIn("Elastic-2.0", notes)
        self.assertIn(ci, notes)
        toolkit = {"sourceCommit": "d" * 40, "selectionSha256": "sha256:" + "2" * 64, "assets": 71}
        full = release_notes(metadata, ci, toolkit).decode()
        for value in (toolkit["sourceCommit"], toolkit["selectionSha256"], "71 original files",
                      "disposable test node", "verify-candidate.md#download-a-release-with-a-signed-toolkit"):
            self.assertIn(value, full)
        from tools.native_release_gate import release_title
        beta = "0.1.0-beta.0"
        self.assertEqual(release_title(beta), f"LSF {beta} - Transactional state and durable effects")
        named = release_notes(dict(metadata, version=beta, archive={"name": "native.tar.gz"}), ci,
                              dict(toolkit, qualificationRun=456)).decode()
        for value in (f"# LSF {beta}", "0.1.0-alpha.5..." + beta, "native.tar.gz", "actions/runs/456",
                      "/learn/create-a-stateful-capsule/", "Elastic License 2.0", "JetStream", "local ext4",
                      "/how-to/add-application-libraries/", "/operations/cross-origin-static-assets/",
                      "/operations/publication-deletion/", "#check-a-native-counter-after-installation"):
            self.assertIn(value, named)
        project = "0.1.0-beta.1"
        self.assertEqual(release_title(project), f"LSF {project} - Simple setup and small capsule projects")
        named = release_notes(dict(metadata, version=project, archive={"name": "native.tar.gz"}), ci,
                              dict(toolkit, assets=72, qualificationRun=789)).decode()
        for value in (f"# LSF {project}", f"{beta}...{project}", "native.tar.gz", "actions/runs/789",
                      "lsf-requirements.txt", "lsf new hello --lang c", "lsf.lock", "72 original files",
                      "application-workspaces/", "/how-to/install-lsf/", "Wasmtime 48.0.12", "redb 5.0.1"):
            self.assertIn(value, named)
        self.assertNotIn("alpha.5", named)
        performance = "0.1.0-beta.2"
        self.assertEqual(release_title(performance),
                         f"LSF {performance} - Faster requests, durable commands and local builds")
        named = release_notes(dict(metadata, version=performance, archive={"name": "native.tar.gz"}), ci,
                              dict(toolkit, assets=76, qualificationRun=790)).decode()
        for value in (f"# LSF {performance}", f"{project}...{performance}", "native.tar.gz", "actions/runs/790",
                      "lsf-requirements.txt", "lsf new hello --lang c", "lsf.lock", "76 original files",
                      "benchmarks/performance/README.md", "wit-bindgen 0.64.1", "Wasmtime 48.0.12", "redb 5.0.1"):
            self.assertIn(value, named)
        self.assertNotIn(beta, named)
        for i, row in enumerate(metadata["files"]):
            self.assertIn(f"https://github.com/{REPOSITORY}/blob/{metadata['sourceCommit']}/{row['path']}", notes)
            for missing in (True, False):
                changed = copy.deepcopy(metadata)
                if missing:
                    changed["files"].pop(i)
                else:
                    changed["files"][i]["sha256"] = "0" * 64
                with self.assertRaisesRegex(InstallError, "license-or-notice-mismatch"):
                    release_notes(changed, ci)

    def test_publisher_requires_exact_local_and_remote_toolkit_files(self):
        from tools import native_release_gate as gate
        from tools.dev_workflow import candidate_release

        version = "0.1.0-test.1"
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve()
            groups = {}
            for role, files in candidate_release.file_limits(version).items():
                entries = []
                for name in files:
                    asset = f"dev-{role}-{name}"
                    raw = asset.encode()
                    (folder / asset).write_bytes(raw)
                    entries.append({"asset": asset, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
                groups[role] = {"files": entries}
            selected = {"bundles": groups, "sourceCommit": "d" * 40, "developerRun": 3,
                        "nativeRun": 4, "qualificationRun": 5, "license": {"spdx": "Elastic-2.0"}}
            summary = gate.toolkit_summary(selected, "sha256:" + "1" * 64)
            self.assertEqual(summary["assets"], 71)
            self.assertEqual(summary["bytes"], sum(path.stat().st_size for path in folder.iterdir()))
            staged = gate.toolkit_files(folder, selected)
            self.assertEqual(set(staged), set(folder.iterdir()))

            extra = folder / "extra"
            extra.write_bytes(b"unexpected")
            with self.assertRaisesRegex(InstallError, "complete-reviewed-toolkit"):
                gate.toolkit_files(folder, selected)
            extra.unlink()
            victim = folder / groups["setup"]["files"][0]["asset"]
            victim.unlink()
            with self.assertRaisesRegex(InstallError, "complete-reviewed-toolkit"):
                gate.toolkit_files(folder, selected)
            for raw in (b"x", b"!" * staged[victim]["size"]):
                victim.write_bytes(raw)
                with self.assertRaisesRegex(InstallError, "staged-toolkit-asset-mismatch"):
                    gate.toolkit_files(folder, selected)

            expected = {p.name: data for p, data in staged.items()}
            rows = [{"name": p.name, "state": "uploaded", "size": data["size"], "digest": "sha256:" + data["sha256"]}
                    for p, data in staged.items()]
            remote = {"tag_name": version, "prerelease": True, "draft": False, "assets": list(reversed(rows))}
            gate.published_assets(remote, version, expected)
            for records in (rows[:-1], [rows[1], *rows[1:]], rows + rows[:1]):
                with self.assertRaisesRegex(InstallError, "published-release-inspection"):
                    gate.published_assets(dict(remote, assets=records), version, expected)
            for field, value in (("state", "starting"), ("size", 0), ("digest", "sha256:" + "0" * 64)):
                records = [{**rows[0], field: value}, *rows[1:]]
                with self.assertRaisesRegex(InstallError, "asset-digest-inspection"):
                    gate.published_assets(dict(remote, assets=records), version, expected)

    def test_developer_selection_requires_reviewed_bytes_version_and_release_attestation(self):
        arguments = SimpleNamespace(release_directory=Path("synthetic-release"), version="0.1.0-alpha.4")
        publisher = SimpleNamespace(verifier=Path("independent-gh"), roots=Path("independent-roots"))
        policy = {"workflow": RELEASE_WORKFLOW, "sourceRef": "refs/tags/0.1.0-alpha.4", "sourceCommit": "a" * 40}
        selected = {"schemaVersion": "latent.developer-release-selection.v1", "version": arguments.version,
                    "purpose": "controlled-development-toolkit"}
        with patch("tools.native_release_gate.files.read", return_value=encode(selected)), \
                patch("tools.native_release_gate.execute", return_value=(0, b"{}")) as verification:
            authenticate_developer_selection(arguments, publisher, policy)
            self.assertIn("refs/tags/0.1.0-alpha.4", verification.call_args.args[0])
            self.assertIn("a" * 40, verification.call_args.args[0])
            verification.return_value = (1, b"rejected")
            with self.assertRaisesRegex(InstallError, "attestation-identity-mismatch"):
                authenticate_developer_selection(arguments, publisher, policy)
        with patch("tools.native_release_gate.files.read", side_effect=[encode(selected), b"changed"]), \
                self.assertRaisesRegex(InstallError, "reviewed-developer-selection-changed"):
            authenticate_developer_selection(arguments, publisher, policy)
        for change in ({"version": "0.1.0-alpha.3"}, {"purpose": "server-runtime"}):
            with self.subTest(change=change), \
                    patch("tools.native_release_gate.files.read", return_value=encode({**selected, **change})), \
                    self.assertRaisesRegex(InstallError, "version-and-purpose"):
                authenticate_developer_selection(arguments, publisher, policy)

    def test_receipt_gate_rejects_partial_wrong_artifact_or_diagnostic_only_runs(self):
        manifest, _archive = fixture()
        previous = {"version": "0.1.0-test.0", "sourceCommit": "b" * 40, "archiveSha256": "c" * 64}
        manifest["compatibility"]["upgradeFrom"] = [previous]
        reports = {}
        for profile in ("local-experimental-v1", "external-capsule-v1"):
            phases = ["initial", "retained", "upgrade"] + (["rootless"] if profile == "local-experimental-v1" else [])
            results = [{"schemaVersion": "latent.native-vm-guest.v1", "phase": phase, "passed": True,
                        "profile": profile, "sourceCommit": manifest["sourceCommit"], "kernel": "6.8.0-test",
                        "archiveSha256": manifest["archive"]["sha256"], "uid": 1000 if phase == "rootless" else 0,
                        "bootId": "00000000-0000-0000-0000-00000000000" + ("1" if phase == "initial" else "2"),
                        "checks": ["installer-repeats-offline-publisher-verification"]} for phase in phases]
            results[2]["details"] = {"upgrade": {"fromVersion": previous["version"], "fromCommit": previous["sourceCommit"],
                                                "toVersion": manifest["version"], "toCommit": manifest["sourceCommit"],
                                                "unsupportedDowngradeRejected": True}}
            reports[profile] = {"schemaVersion": "latent.native-vm-result.v1", "profile": profile, "purpose": "release",
                                "passed": True, "acceptanceComplete": True, "gaps": [], "sourceCommit": manifest["sourceCommit"],
                                "harnessSourceCommit": manifest["sourceCommit"], "version": manifest["version"],
                                "archiveSha256": manifest["archive"]["sha256"], "initialBootId": "00000000-0000-0000-0000-000000000001",
                                "rebootedBootId": "00000000-0000-0000-0000-000000000002", "guestResults": results,
                                "predecessor": previous, "authentication": {"policy": policy_fixture(manifest),
                                                                            "verifierSha256": "1" * 64,
                                                                            "trustedRootSha256": "2" * 64},
                                "image": {"imageSha256": "d" * 64},
                                "guestPrerequisites": {"noGuestPackageInstallation": True, "ghTrustedBeforeBundle": True,
                                                       "sshHostKeyPinnedBeforeBoot": True, "ghSha256": "1" * 64,
                                                       "trustedRootSha256": "2" * 64,
                                                       "network": "qemu-user-restrict-hostforward-ssh-only"}}
        selected = "local-experimental-v1"
        with patch("tools.native_release_gate.files.read", side_effect=lambda path, maximum: encode(reports[path.stem])), \
                patch("tools.native_release_gate.files.digest", return_value="e" * 64):
            self.assertEqual(set(receipts(Path("synthetic-structural-receipts"), manifest)), set(reports))
            original = copy.deepcopy(reports[selected])
            for change in ({"passed": False}, {"acceptanceComplete": False}, {"gaps": ["no-compatible-version-pair"]},
                           {"purpose": "candidate"}, {"harnessSourceCommit": "f" * 40}, {"archiveSha256": "f" * 64},
                           {"rebootedBootId": original["initialBootId"]}, {"guestResults": original["guestResults"][:-1]},
                           {"predecessor": {**previous, "archiveSha256": "f" * 64}}, {"guestPrerequisites": {}}):
                reports[selected] = {**original, **change}
                with self.subTest(change=list(change)), self.assertRaises(InstallError):
                    receipts(Path("synthetic-structural-receipts"), manifest)
            for index, change in ((3, {"uid": 0}), (2, {"uid": True}), (2, {"archiveSha256": "3" * 64}),
                                  (3, {"archiveSha256": None}), (0, {"checks": []}), (0, {"phase": "retained"}),
                                  (1, {"profile": "external-capsule-v1"}), (1, {"bootId": original["initialBootId"]})):
                reports[selected] = copy.deepcopy(original)
                reports[selected]["guestResults"][index].update(change)
                with self.subTest(index=index, change=change), self.assertRaisesRegex(InstallError, "phase-identity"):
                    receipts(Path("synthetic-structural-receipts"), manifest)
            for field in ("ghSha256", "trustedRootSha256", "network"):
                reports[selected] = copy.deepcopy(original)
                reports[selected]["guestPrerequisites"][field] = "0" * 64
                with self.subTest(field=field), self.assertRaisesRegex(InstallError, "prerequisites"):
                    receipts(Path("synthetic-structural-receipts"), manifest)
            reports[selected] = original

    def test_verifier_and_roots_are_measured_before_sending_candidate_bytes(self):
        from tools.run_native_vm import provision_trust
        from unittest.mock import Mock

        guest = Mock(profile={"network": "qemu-user-restrict-hostforward-ssh-only"})
        args = SimpleNamespace(verifier=Path("host-gh"), trusted_root=Path("independent-root"))
        pins = {"verifierSha256": "1" * 64, "trustedRootSha256": "2" * 64}
        observed = "".join(str(i) * 64 + "  /opt/lsf-verification/" + name + "\n"
                           for i, name in enumerate(("gh", "trusted_root.jsonl", "policy.json"), 1)).encode()
        with patch("tools.run_native_vm.files.digest", return_value="3" * 64):
            guest.ssh.return_value = observed
            result = provision_trust(guest, args, Path("policy"), pins)
            self.assertEqual([call.args[0] for call in guest.copy.call_args_list],
                             [args.verifier, args.trusted_root, Path("policy")])
            self.assertEqual(result["ghSha256"], pins["verifierSha256"])
            self.assertEqual(result["trustedRootSha256"], pins["trustedRootSha256"])
            for index in (b"1", b"2", b"3"):
                guest.ssh.return_value = observed.replace(index * 64, b"a" * 64)
                with self.assertRaisesRegex(InstallError, "verification-inputs-changed"):
                    provision_trust(guest, args, Path("policy"), pins)

    def test_candidate_package_comparison_rejects_mixed_proof_image_and_reused_boot(self):
        from tools.check_native_upgrade import compare

        previous, current = fixture()[0], fixture()[0]
        previous["sourceCommit"] = "b" * 40
        previous["archive"]["sha256"] = "c" * 64
        old = {"version": previous["version"], "sourceCommit": previous["sourceCommit"],
               "archiveSha256": previous["archive"]["sha256"]}
        current["compatibility"]["upgradeFrom"] = [old]
        current["version"] += ".vm-pair." + current["sourceCommit"][:16] + "." + "c" * 16
        for manifest in (previous, current):
            manifest["files"].append({"path": "examples/counter/component.wasm", "sha256": "d" * 64})

        def proof(source):
            return {"policy": {"purpose": "candidate", "sourceRef": "refs/heads/development", "sourceCommit": source},
                    "checksumsSha256": "a" * 64, "attestationSha256": "b" * 64, "verifierSha256": "c" * 64,
                    "trustedRootSha256": "d" * 64}

        prior, target = (previous, proof(previous["sourceCommit"])), (current, proof(current["sourceCommit"]))
        image = {"architecture": "x86_64", "distribution": "ubuntu", "imageUrl": "test", "imageSha256": "e" * 64}
        report = {"predecessorCounterSha256": "d" * 64, "image": image, "predecessorAuthentication": prior[1],
                  "authentication": target[1], "containerCounter": {"runtimeImage": "test"}}
        root = Path("selected-integration-inputs")

        def run(external, reuse=False):
            def load(path, *_):
                if path.name == "native-vm-profile.json":
                    return encode(image)
                return encode(external if path.stem == "external-capsule-v1" else report)

            def result(_report, _manifest, profile, _purpose):
                prefix = "same" if reuse else profile
                return {"predecessor": old, "initialBootId": prefix + "1", "rebootedBootId": prefix + "2"}

            with patch("tools.check_native_upgrade.files.read", side_effect=load), \
                    patch("tools.check_native_upgrade.check_completed_vm", side_effect=result), \
                    patch("tools.check_native_upgrade.check_container"):
                return compare(prior, target, root)

        self.assertEqual(len(run(report)["profiles"]), 2)
        for change in ({"predecessorAuthentication": target[1]}, {"authentication": prior[1]},
                       {"image": dict(image, imageSha256="a" * 64)}, {"predecessorCounterSha256": "0" * 64}):
            with self.subTest(field=list(change)), self.assertRaises(InstallError):
                run({**report, **change})
        with self.assertRaisesRegex(InstallError, "distinct-profile-boots"):
            run(report, reuse=True)

    def test_counter_gate_requires_both_transitions_and_actual_command_recovery(self):
        from tools.native_release_gate import counter_upgrades

        digest = "d" * 64
        manifest, _ = fixture()
        manifest["files"].append({"path": "examples/counter/component.wasm", "sha256": digest})
        previous = {"version": "0.1.0-test.0", "sourceCommit": "b" * 40}
        previous_guest = "e" * 64
        original = {"selected": {"componentDigest": "sha256:" + previous_guest},
                    "commit": "a" * 64, "reject": "b" * 64, "minimum": "view"}
        pair = {"fromVersion": previous["version"], "fromCommit": previous["sourceCommit"],
                "toVersion": manifest["version"], "toCommit": manifest["sourceCommit"],
                "unsupportedDowngradeRejected": True, "counter": original, "stateBeforeUpgrade": True}

        def phase(name, *checks, **details):
            return {"phase": name, "details": details, "checks": [
                "retained-counter-commit-rejection-and-minimum-view-" + check for check in checks]}

        external = [phase("initial", "original", "same-version"),
                    phase("retained", "reboot", "stopped-backup", "remove-and-reinstall"),
                    phase("upgrade", "retained-upgrade", "stateless-downgrade-refusal", "stateful-downgrade-refusal",
                          upgrade=dict(pair, stateBeforeUpgrade=False), retainedUpgrade=pair)]
        local = [phase("rootless", "rootless-reinstall", "rootless-remove-and-reinstall",
                       "rootless-retained-upgrade", "rootless-downgrade-refusal", retainedUpgrade=pair)]
        for profile, phases in (("local-experimental-v1", local), ("external-capsule-v1", external)):
            report = {"profile": profile, "counterComponentSha256": digest, "predecessorCounterSha256": previous_guest,
                      "guestResults": phases, "predecessor": previous}
            with self.assertRaisesRegex(InstallError, "missing-checkpoint-control"):
                counter_upgrades(report, manifest)
            phases[0]["checks"].insert(0, "refused-missing-checkpoint-without-initialization")
            counter_upgrades(report, manifest)
            for change in ({"stateBeforeUpgrade": False}, {"unsupportedDowngradeRejected": False},
                           {"fromCommit": "f" * 40}, {"counter": dict(original, reject=original["commit"])},
                           {"counter": dict(original, minimum="")}):
                broken = copy.deepcopy(report)
                broken["guestResults"][-1]["details"]["retainedUpgrade"].update(change)
                with self.subTest(profile=profile, change=list(change)), self.assertRaises(InstallError):
                    counter_upgrades(broken, manifest)
            broken = copy.deepcopy(report)
            broken["guestResults"][-1]["checks"].pop()
            with self.assertRaisesRegex(InstallError, "result-and-view"):
                counter_upgrades(broken, manifest)
            with self.assertRaisesRegex(InstallError, "guest-identity"):
                counter_upgrades(dict(report, counterComponentSha256="0" * 64), manifest)
            with self.assertRaisesRegex(InstallError, "actual-counter-upgrade-pair"):
                counter_upgrades(dict(report, predecessorCounterSha256=digest), manifest)

    def test_performance_upgrade_uses_the_published_predecessor_and_unchanged_engine(self):
        import json
        from tools.native_runtime import transition
        from tools.native_upgrade_candidate import PERFORMANCE_REHEARSAL, predecessor_ref

        root = Path(__file__).resolve().parents[2]
        approved = json.loads((root / "packaging/linux/compatibility.json").read_bytes())
        identity, = approved["upgradeFrom"]
        self.assertEqual(identity, PERFORMANCE_REHEARSAL | {
            "archiveSha256": "81c318ab781730149bf316692395153287dd7d0d9b0f1701a3992f5147af0692"})
        self.assertNotEqual(identity, PERFORMANCE_REHEARSAL)
        self.assertEqual(predecessor_ref(PERFORMANCE_REHEARSAL), "refs/heads/release")
        self.assertEqual(predecessor_ref(identity), "refs/heads/development")
        old, _ = fixture(identity["version"], transactional=True)
        old["sourceCommit"] = identity["sourceCommit"]
        old["archive"]["sha256"] = identity["archiveSha256"]
        old["engine"].update(hostAbiProfile="lsf-host-abi-phase3-v5", wasmtimeVersion="48.0.12")
        target = copy.deepcopy(old)
        target.update(version="0.1.0-beta.2", sourceCommit="c" * 40)
        transition.check_engine(old, target)
        for key in ("hostAbiProfile", "wasmtimeVersion", "dynamicDependencies", "transactionState"):
            changed = copy.deepcopy(target)
            changed["engine"][key] = None
            with self.subTest(key=key), self.assertRaises(InstallError):
                transition.check_engine(old, changed)

    def test_patch_upgrade_keeps_the_exact_published_store_and_uses_a_separate_vm_archive(self):
        from tools.native_runtime import transition
        from tools.native_upgrade_candidate import Upgrade
        from tools.select_native_vm_artifact import predecessor_policy

        root = Path(__file__).resolve().parents[2]
        identity = transition.PROJECT_PREDECESSOR
        old, _ = fixture(identity["version"], transactional=True)
        old["sourceCommit"] = identity["sourceCommit"]
        old["archive"]["sha256"] = identity["archiveSha256"]
        old["engine"].update(hostAbiProfile="lsf-host-abi-phase3-v5", wasmtimeVersion="48.0.11")
        profile = old["engine"]["transactionState"]
        profile["store"]["engineVersion"] = "5.0.1"
        profile.update(hostAbiDigest="sha256:3b85f790f85ab23d36e492d7bd4a04a1b8aab87fc6f67dd7d7498bcf28129d35",
                       abiFileSha256="b28ba6f60195b591bd2d40d2180d051fdcba54e580c5a5df9c79a50ecbedda93")
        target = copy.deepcopy(old)
        target.update(version=transition.PROJECT_VERSION, sourceCommit="c" * 40)
        target["engine"]["wasmtimeVersion"] = "48.0.12"
        current = target["engine"]["transactionState"]
        current["abiFileSha256"] = hashlib.sha256((root / "wit/host-abi-phase4-v1.json").read_bytes()).hexdigest()
        transition.check_engine(old, target)
        for key, value in (("sourceCommit", "d" * 40), ("version", "0.1.0-beta.2"),
                           ("developmentTest", {}), ("archive", {"sha256": "e" * 64})):
            with self.subTest(old=key), self.assertRaises(InstallError):
                transition.check_engine(old | {key: value}, target)
        for key, value in (("version", "0.1.0-beta.2"), ("developmentTest", {})):
            with self.subTest(target=key), self.assertRaises(InstallError):
                transition.check_engine(old, target | {key: value})
        for change in ({"dynamicDependencies": ["libm.so.6"]}, {"wasmtimeVersion": "48.0.13"},
                       {"hostAbiProfile": "lsf-host-abi-phase3-v6"},
                       {"transactionState": current | {"store": current["store"] | {"engineVersion": "5.0.2"}}},
                       {"transactionState": current | {"abiFileSha256": "f" * 64}},
                       {"transactionState": current | {"hostAbiDigest": "sha256:" + "f" * 64}}):
            with self.subTest(change=change), self.assertRaises(InstallError):
                transition.check_engine(old, target | {"engine": target["engine"] | change})
        with self.assertRaises(InstallError):
            transition.check_engine(target, old)

        rehearsal = transition.PROJECT_REHEARSAL
        candidate = old | {"archive": {"sha256": rehearsal["archiveSha256"]}}
        pair = Upgrade("12", rehearsal["sourceCommit"], rehearsal["version"], rehearsal["archiveSha256"])
        plan = target | {"version": pair.package_version(target["version"], target["sourceCommit"])}
        transition.check_engine(candidate, plan)
        with self.assertRaises(InstallError):
            transition.check_engine(candidate, target)
        with self.assertRaises(InstallError):
            transition.check_engine(old, plan)
        run = {"head_sha": pair.commit, "head_branch": "release", "id": 12,
               "head_repository": {"full_name": REPOSITORY}, "path": ".github/workflows/native-runtime.yml",
               "event": "push", "status": "completed", "conclusion": "success"}
        with patch("tools.select_native_vm_artifact.github", return_value=run):
            self.assertEqual(predecessor_policy(pair)["purpose"], "candidate")
            with self.assertRaises(InstallError):
                predecessor_policy(Upgrade("12", pair.commit, pair.version, identity["archiveSha256"]))
        with patch("tools.select_native_vm_artifact.github", return_value=run | {"head_branch": "development"}), \
                self.assertRaises(InstallError):
            predecessor_policy(pair)

    def test_first_state_edge_is_only_for_the_reviewed_stateless_build(self):
        from tools.native_runtime import transition
        from tools.native_upgrade_candidate import Upgrade, REHEARSAL
        from tools.select_native_vm_artifact import predecessor_policy

        identity = {"version": transition.STATELESS_VERSION, "sourceCommit": transition.STATELESS_COMMIT,
                    "archiveSha256": transition.STATELESS_ARCHIVE}
        old, _ = fixture(identity["version"])
        old["sourceCommit"] = identity["sourceCommit"]
        old["archive"]["sha256"] = identity["archiveSha256"]
        old["engine"].update(hostAbiProfile="lsf-host-abi-phase3-v4", wasmtimeVersion="47.0.4")
        new, _ = fixture(transition.FIRST_STATE_VERSION, transactional=True)
        new["engine"]["wasmtimeVersion"] = "48.0.11"  # Published beta.0, independent of the current selection.
        new["engine"]["transactionState"]["store"]["engineVersion"] = "5.0.1"
        transition.check_engine(old, new)
        for key in ("sourceCommit", "version", "archiveSha256"):
            changed = copy.deepcopy(old)
            if key == "archiveSha256":
                changed["archive"]["sha256"] = "2" * 64
            else:
                changed[key] = "2" * 40
            with self.subTest(key=key), self.assertRaises(InstallError):
                transition.check_engine(changed, new)
        for change in ({"dynamicDependencies": ["libm.so.6"]}, {"wasmtimeVersion": "49.0.0"},
                       {"hostAbiProfile": "lsf-host-abi-phase3-v6"}):
            with self.subTest(change=change), self.assertRaises(InstallError):
                transition.check_engine(old, dict(new, engine=new["engine"] | change))
        with self.assertRaises(InstallError):
            transition.check_engine(dict(old, engine=old["engine"] | {
                "transactionState": new["engine"]["transactionState"]}), new)
        with self.assertRaises(InstallError):
            transition.check_engine(old, dict(new, version="0.1.0-beta.1"))
        with self.assertRaises(InstallError):
            transition.check_engine(old, fixture(transition.FIRST_STATE_VERSION)[0])

        pair = Upgrade("12", identity["sourceCommit"], identity["version"], "9" * 64)
        candidate = dict(new, version=pair.package_version(new["version"], new["sourceCommit"]))
        self.assertTrue(transition.first_state(pair.identity(), candidate))
        self.assertFalse(transition.first_state(pair.identity(), new))
        self.assertFalse(transition.first_state(identity, candidate))
        run = {"head_sha": pair.commit, "head_branch": REHEARSAL.removeprefix("refs/heads/"), "id": 12,
               "head_repository": {"full_name": REPOSITORY}, "path": ".github/workflows/native-runtime.yml",
               "event": "workflow_dispatch", "status": "completed", "conclusion": "success"}
        with patch("tools.select_native_vm_artifact.github", return_value=run):
            self.assertEqual(predecessor_policy(pair)["purpose"], "candidate")
        for change in ({"event": "push"}, {"head_sha": new["sourceCommit"]}, {"head_branch": "other"},
                       {"path": RELEASE_WORKFLOW}, {"conclusion": "failure"}):
            with self.subTest(change=change), patch("tools.select_native_vm_artifact.github", return_value=run | change), \
                    self.assertRaises(InstallError):
                predecessor_policy(pair)

    def test_first_state_vm_requires_previous_echo_and_target_counter_in_both_profiles(self):
        from tools.native_release_gate import counter_upgrades
        from tools.native_runtime import transition

        previous = {"version": transition.STATELESS_VERSION, "sourceCommit": transition.STATELESS_COMMIT,
                    "archiveSha256": transition.STATELESS_ARCHIVE}
        manifest, _ = fixture(transition.FIRST_STATE_VERSION, transactional=True)
        manifest["compatibility"]["upgradeFrom"] = [previous]
        manifest["files"].append({"path": "examples/counter/component.wasm", "sha256": "e" * 64})
        echo = {"componentDigest": "sha256:" + "d" * 64, "publicationId": "old"}
        auth = {"trustedRootSha256": "0" * 64, "verifierSha256": "1" * 64, "checksumsSha256": "2" * 64,
                "attestationSha256": "3" * 64, "policy": policy_fixture(previous)}
        counter = {"selected": {"componentDigest": "sha256:" + "e" * 64},
                   "commit": "f" * 64, "reject": "7" * 64, "minimum": "view"}
        pair = {"fromVersion": previous["version"], "fromCommit": previous["sourceCommit"],
                "toVersion": manifest["version"], "toCommit": manifest["sourceCommit"],
                "unsupportedDowngradeRejected": True, "counter": counter, "stateBeforeUpgrade": False,
                "onlyApprovedCompilerDigestChanged": True, "retained": echo}
        check = "retained-counter-commit-rejection-and-minimum-view-"
        missing = "refused-missing-checkpoint-without-initialization"
        refused = "downgrade-refused-release-engine-identity"
        system = {"phase": "upgrade", "details": {"upgrade": pair}, "checks": [
            "reviewed-upgrade-installed", "packaged-echo-invocation-after-compatible-upgrade", refused,
            "packaged-echo-invocation-after-unsupported-downgrade-rejection", "compiler-refused-before-journal",
            check + "stateless-downgrade-refusal"]}
        external = [{"phase": "initial", "checks": [missing, check + "original", check + "same-version"]},
                    {"phase": "retained", "checks": [check + stage for stage in
                     ("reboot", "stopped-backup", "remove-and-reinstall")]}, system]
        local = [dict(system, details={"upgrade": dict(pair, counter=None)}),
                 {"phase": "rootless", "details": {"previousEcho": echo, "firstStateUpgrade": pair},
                  "checks": [missing, refused, "packaged-echo-invocation-rootless-stateless-upgrade",
                             check + "rootless-reinstall", check + "rootless-remove-and-reinstall",
                             check + "rootless-first-state", check + "rootless-downgrade-refusal"]}]
        for profile, phases in (("local-experimental-v1", local), ("external-capsule-v1", external)):
            report = {"profile": profile, "purpose": "release", "predecessor": previous,
                      "authentication": dict(auth, policy=policy_fixture(manifest)), "predecessorAuthentication": auth,
                      "counterComponentSha256": "e" * 64, "predecessorEchoSha256": "d" * 64, "guestResults": phases}
            counter_upgrades(report, manifest)
            for change in ({"predecessorCounterSha256": "e" * 64}, {"predecessorEchoSha256": "1" * 64},
                           {"predecessorAuthentication": dict(auth, trustedRootSha256="7" * 64)},
                           {"predecessorAuthentication": dict(auth, policy=policy_fixture(manifest))}):
                with self.subTest(profile=profile, change=list(change)), self.assertRaises(InstallError):
                    counter_upgrades(report | change, manifest)
            for field in ("stateBeforeUpgrade", "counter", "unsupportedDowngradeRejected"):
                broken = copy.deepcopy(report)
                key = "firstStateUpgrade" if profile == "local-experimental-v1" else "upgrade"
                del broken["guestResults"][-1]["details"][key][field]
                with self.subTest(profile=profile, field=field), self.assertRaises(InstallError):
                    counter_upgrades(broken, manifest)
            for index in range(len(phases[-1]["checks"])):
                broken = copy.deepcopy(report)
                removed = broken["guestResults"][-1]["checks"].pop(index)
                with self.subTest(profile=profile, missing=removed), self.assertRaises(InstallError):
                    counter_upgrades(broken, manifest)
        with self.assertRaisesRegex(InstallError, "packaged-counter"):
            counter_upgrades(report, dict(manifest, files=[]))

    def test_candidate_upgrades_pin_both_packages_and_never_grant_release_authority(self):
        from tools.native_upgrade_candidate import Upgrade
        from tools.native_runtime import verify
        from tools.select_native_vm_artifact import predecessor_policy

        manifest, _ = fixture()
        target, previous, archive = "a" * 40, "b" * 40, "c" * 64
        version = manifest["version"]
        selection = f"71:{previous}:{version}:{archive}"
        pair = Upgrade.parse(selection, target)
        self.assertEqual(pair.identity(), {"sourceCommit": previous, "version": version, "archiveSha256": archive})
        candidate = pair.package_version(version, target)
        self.assertNotEqual(candidate, version)
        self.assertNotEqual(candidate, pair.package_version(version, "d" * 40))
        alternative = Upgrade.parse(selection.replace(archive, "d" * 64), target)
        self.assertNotEqual(candidate, alternative.package_version(version, target))
        run = {"id": 71, "head_sha": previous, "head_branch": "development", "event": "push",
               "path": verify.CANDIDATE_WORKFLOW, "head_repository": {"full_name": verify.REPOSITORY},
               "status": "completed", "conclusion": "success"}
        with patch("tools.select_native_vm_artifact.github", return_value=run) as get:
            policy = predecessor_policy(pair)
            get.assert_called_once_with("actions/runs/71")
        self.assertEqual(policy["purpose"], "candidate")
        self.assertEqual(policy["sourceCommit"], previous)
        self.assertEqual(policy["version"], version)
        for change in ({"head_sha": target}, {"status": "in_progress"}, {"conclusion": "failure"}, {"id": 72},
                       {"head_branch": "other"}, {"event": "workflow_dispatch"}, {"path": verify.RELEASE_WORKFLOW}):
            with self.subTest(change=change), patch("tools.select_native_vm_artifact.github", return_value=run | change), \
                    self.assertRaises(InstallError):
                predecessor_policy(pair)
        for value in ("", "71:abc", selection.replace(previous, target), selection.replace(archive, "0" * 63),
                      selection.replace("71", "0"), selection.replace(version, candidate), selection + "\n"):
            with self.subTest(value=value), self.assertRaises(InstallError):
                Upgrade.parse(value, target)
        manifest["version"] = candidate
        release_policy = policy_fixture(manifest)
        with self.assertRaisesRegex(InstallError, "upgrade-test-artifact-is-not-a-release"):
            verify.publisher_policy(release_policy, candidate, allow_candidate=True)
        with self.assertRaisesRegex(InstallError, "upgrade-test-artifact-is-not-a-release"):
            receipts(Path("synthetic-structural-receipts"), manifest)

    def test_vm_only_diagnostics_select_only_exact_own_candidate_workflows(self):
        run = {"head_sha": "a" * 40, "head_branch": "feat/native", "event": "push",
               "path": ".github/workflows/native-runtime.yml", "head_repository": {"full_name": REPOSITORY}}
        self.assertEqual(candidate_source(run), ("a" * 40, "refs/heads/feat/native"))
        for change in ({"event": "pull_request_target"}, {"path": RELEASE_WORKFLOW}, {"head_sha": "main"},
                       {"head_repository": {"full_name": "attacker/fork"}}, {"head_branch": "feat/../../main"}):
            with self.assertRaises(InstallError):
                candidate_source({**run, **change})

    def test_remote_tag_must_resolve_boundedly_to_exact_commit(self):
        commit = "a" * 40
        tag = "b" * 40
        with patch("tools.native_release_gate.github", side_effect=[{"object": {"type": "tag", "sha": tag}},
                                                                  {"object": {"type": "commit", "sha": commit}}]):
            require_remote_tag("0.1.0-native-test.1", commit)
        for reference in ({"object": {"type": "commit", "sha": tag}}, {"object": {"type": "blob", "sha": commit}},
                          {"object": {"type": "tag", "sha": tag}}):
            with patch("tools.native_release_gate.github", return_value=reference), self.assertRaises(InstallError):
                require_remote_tag("0.1.0-native-test.1", commit)

    def test_only_successful_maintained_exact_head_ci_is_accepted(self):
        commit = "a" * 40
        run = {"head_sha": commit, "status": "completed", "conclusion": "success", "event": "push",
               "path": ".github/workflows/ci.yml", "head_repository": {"full_name": REPOSITORY}}
        reviewed_ci(run, commit)
        for field, value in (("head_sha", "b" * 40), ("status", "in_progress"), ("conclusion", "skipped"),
                             ("path", ".github/workflows/untrusted.yml"), ("event", "pull_request_target"),
                             ("head_repository", {"full_name": "attacker/fork"})):
            with self.subTest(field=field), self.assertRaises(InstallError):
                reviewed_ci({**run, field: value}, commit)

    def test_native_predecessor_must_be_committed_and_release_workflow_bound(self):
        previous = {"version": "0.1.0-native-test.1", "sourceCommit": "a" * 40, "archiveSha256": "b" * 64}
        compatibility = {"upgradeFrom": [previous]}
        run = {"path": RELEASE_WORKFLOW, "event": "workflow_dispatch", "head_sha": previous["sourceCommit"],
               "head_repository": {"full_name": REPOSITORY}}
        self.assertEqual(select_predecessor(run, compatibility), previous)
        for invalid in ({"upgradeFrom": []}, {"upgradeFrom": [previous, copy.deepcopy(previous)]}):
            with self.assertRaises(InstallError):
                select_predecessor(run, invalid)
        with self.assertRaises(InstallError):
            select_predecessor({**run, "path": ".github/workflows/native-runtime.yml"}, compatibility)


if __name__ == "__main__":
    unittest.main()
