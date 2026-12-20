"""Release transport exercises the regular archive and offline checks without contacting GitHub."""
from __future__ import annotations

import copy
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from tools import build_dev_candidate, dev_candidate, dev_distribution, prepare_dev_release as stage
from tools.dev_workflow import bundle, candidate_inputs as inputs, candidate_release as release, candidate_review
from tools.dev_workflow.common import DevError, HOST_ABI, TRANSACTION_HOST_ABI, decode, digest, encode
from tools.native_release_gate import reviewed_toolkit
from tools.native_runtime import verify
from tools.native_runtime.common import InstallError
from tools.tests.test_dev_candidate import DEVELOPER, RUNTIME, SOURCE, VERSION, catalog
from tools.tests.test_native_runtime import fixture

TAG_COMMIT = "e" * 40
APPROVED = {"developer": DEVELOPER, "runtime": RUNTIME}
CLIENTS = {lang: digest(lang.encode()) for lang in inputs.LANGUAGES}
TERMS = {name: (stage.ROOT / name).read_bytes() for name in ("LICENSE", "NOTICE")}
ROOTS = (stage.ROOT / "packaging/dev/qualification-trusted-root.jsonl").read_bytes()


def candidate_run(verifier, directory, number, policy):
    names = (["developer-setup-candidate-", *(p.artifact + "-candidate-" for p in release.products(VERSION).values())]
             if number == "10" else ["native-runtime-candidate-development-test-"])
    return catalog(int(number), policy["workflow"], names)


def native(directory):
    directory.mkdir()
    with zipfile.ZipFile(directory / "lsf-install.pyz", "x") as installer:
        for name, raw in TERMS.items():
            installer.writestr(name, raw)
    node, archive = fixture(VERSION)
    node.update(sourceCommit=SOURCE, developmentTest=verify.DEVELOPMENT_TEST)
    node["engine"]["transactionState"] = {
        "hostAbiProfile": verify.TRANSACTION_ABI, "hostAbiDigest": digest(b"abi"), "abiFileSha256": "b" * 64,
        "store": dict(verify.TRANSACTION_STORE, engineVersion="5.0.1")}
    node["files"].extend(dict(path=name, size=1, mode=0o644, sha256="b" * 64)
                         for name in sorted(verify.TRANSACTION_SCHEMAS | {verify.TRANSACTION_ABI_PATH}))
    installer = (directory / "lsf-install.pyz").read_bytes()
    node["bootstrap"].update(size=len(installer), sha256=digest(installer)[7:])
    for row in node["files"]:
        raw = {**TERMS, "lsf-install.pyz": installer}.get(row["path"])
        if raw:
            row.update(sha256=digest(raw)[7:], size=len(raw))
    raw = encode(node)
    files = {"lsf-install.pyz": installer, "release.json": raw, node["archive"]["name"]: archive}
    for name, data in files.items():
        (directory / name).write_bytes(data)
    sums = "".join(f"{digest(blob)[7:]}  {name}\n" for name, blob in sorted(files.items()))
    (directory / "SHA256SUMS").write_bytes(sums.encode())
    (directory / release.SIGNATURE).write_bytes(b"native proof")
    return {"manifest": digest(raw), "runtime": digest(archive)}


def developer(directory, product):
    payload = directory.parent / ("payload-" + product.directory)
    dev_distribution.project_notices(stage.ROOT, payload / "licenses")
    files = {"sbom.spdx.json": b"{}"}
    executables = set()
    abi = HOST_ABI
    if product.language:
        abi = product.profile.host_abi
        files.update({"guest-tools.json": b"{}", "templates.json": b"{}"})
        for template in product.profile.templates:
            files[f"templates/{product.language}/{template}/template.json"] = b"{}"
    elif product.directory == "clients":
        abi = TRANSACTION_HOST_ABI
        executables.add("bin/lsf-client-query")
        files.update({"external-clients.json": encode({"clients": CLIENTS}),
                      "bin/lsf-client-query": b"client query",
                      "sdk/profile/transaction-client-contract.json": b"{}"})
    elif product.directory == "wsl":
        files.update({"rootfs.tar": b"image", "rootfs-inventory.json": b"{}"})
    else:
        exe = "bin/latent-dev.exe" if product.directory == "windows" else "bin/latent-dev"
        files.update({exe: b"frontend", "helper.pyz": b"helper", "bin/_internal/runtime": b"library"})
        executables.add(exe)
    for name, raw in files.items():
        (payload / name).parent.mkdir(parents=True, exist_ok=True)
        (payload / name).write_bytes(raw)
    zip_name, = (name for name in release.file_limits(VERSION)[product.directory] if name.endswith(".zip"))
    manifest = dev_distribution.assemble(payload, directory, commit=SOURCE, version=VERSION, target=product.target,
                                         epoch=1, executables=executables, archive_name=zip_name, host_abi=abi)
    (directory / "attestation.json").write_bytes(b"developer proof")
    return manifest["archive"]["sha256"]


class ToolkitRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.approved = cls.root / "policies.json"
        cls.approved.write_bytes(encode(APPROVED))
        cls.verifier = cls.root / "independent-gh"
        cls.verifier.write_bytes(b"cli")
        cls.starter = cls.root / "dev-setup-get-lsf-candidate.pyz"
        build_dev_candidate.build(cls.starter, SOURCE)
        cls.matrix = {"run": 10, "checkout": SOURCE, "languages": {}}
        selected = {"candidates": {"developer": 10, "runtime": 11}, "clientSelections": CLIENTS}
        cls.observed = {"run": 12, "schedules": {key: selected for key in ("linux", "windows", "rust",
                                                                         "go", "java", "dotnet", "typescript")}}
        originals = cls.root / "originals"
        originals.mkdir()
        setup = originals / "setup"
        setup.mkdir()
        (setup / release.STARTER).write_bytes(cls.starter.read_bytes())
        (setup / "attestation.json").write_bytes(b"starter proof")
        selected["direct"] = native(originals / "native")
        for role, product in release.products(VERSION).items():
            inventory = developer(originals / role, product)
            if product.profile == inputs.TRANSACTION:
                cls.matrix["languages"][product.language] = {"toolBundle": inventory}
        cls.output = cls.root / "review"
        cls.args = SimpleNamespace(output=cls.output, policies=cls.approved, developer_run=10, source_commit=SOURCE,
                                   qualification_run=12, reviewed_sha256=None, version=None)
        with patch.object(shutil, "which", return_value=str(cls.verifier)), \
                patch.object(stage.transaction_build_matrix, "collect", return_value=cls.matrix) as builds, \
                patch.object(stage.transaction_installed_matrix, "installed", return_value=cls.observed) as installs, \
                patch.object(dev_candidate, "successful_run", side_effect=candidate_run), \
                patch.object(dev_candidate, "download", side_effect=cls.download), \
                patch.object(bundle, "verify_inventory") as attest:
            cls.receipt = stage.prepare(cls.args)
            builds.assert_called_once_with(10, SOURCE)
            installs.assert_called_once_with(12, cls.matrix)
            cls.signatures = attest.call_args_list
        cls.index = decode((cls.output / release.SELECTION).read_bytes())

    @classmethod
    def download(cls, verifier, directory, selected):
        run, name = selected["run"], selected["name"]
        role = directory.name
        prefix = {"setup": "developer-setup", "native": "native-runtime"}
        artifact = prefix[role] if role in prefix else release.products(VERSION)[role].artifact
        suffix = "-candidate-development-test-" if role == "native" else "-candidate-"
        if run != ("11" if role == "native" else "10") or name != artifact + suffix + SOURCE:
            raise AssertionError("incorrect candidate source")
        # Write fresh files as a download does. CopyFile2 may still be applying
        # the source timestamps when the Windows reader takes its first stat.
        directory.mkdir(mode=0o700)
        for source in (cls.root / "originals" / role).iterdir():
            (directory / source.name).write_bytes(source.read_bytes())

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.inputs = self.work / "inputs"
        self.payloads = {p.name: p.read_bytes() for p in (self.output / "assets").iterdir()}
        self.payloads.update({release.SELECTION: encode(self.index), release.SIGNATURE: b"tag proof"})
        self.catalog = [{"name": name, "size": len(raw), "state": "uploaded"} for name, raw in self.payloads.items()]
        self.fetched = []
        self.proofs = []

    def gh(self, cli, cwd, *args, **kwargs):
        self.assertEqual(cli, self.verifier)
        if args == ("--version",):
            return b"gh version 2.96.0\n"
        self.assertEqual(args[0], "release")
        self.assertEqual(args[2:5], (VERSION, "--repo", bundle.REPOSITORY))
        if args[1] == "view":
            return encode({"assets": self.catalog, "isDraft": False, "tagName": VERSION})
        self.assertEqual(args[1], "download")
        self.assertEqual(args[5:7], ("--dir", str(cwd)))
        for flag, name in zip(args[7::2], args[8::2], strict=True):
            self.assertEqual(flag, "--pattern")
            self.fetched.append(name)
            (cwd / name).write_bytes(self.payloads[name])
        return b""

    def signature(self, raw, proof, policy, trust, verifier, identity, *, subject="SHA256SUMS"):
        self.assertEqual(verifier, self.verifier)
        self.assertEqual(identity, digest(b"cli"))
        self.assertEqual(trust.read_bytes(), ROOTS)
        self.proofs.append(subject)
        if subject == release.SELECTION:
            self.assertEqual(proof, b"tag proof")
            if policy["sourceCommit"] != TAG_COMMIT:
                raise DevError("unexpected-tag-publisher")
            self.assertEqual(policy, dict(RUNTIME, sourceRef="refs/tags/" + VERSION, purpose="release",
                                          workflow=verify.RELEASE_WORKFLOW, sourceCommit=TAG_COMMIT))
        else:
            self.assertEqual(subject, "SHA256SUMS")
            self.assertEqual(policy, RUNTIME if proof == b"native proof" else DEVELOPER)

    def test_release_plan_authenticates_the_selection_without_fetching_any_bundle(self):
        result = self.transfer(plan=True)
        self.assertEqual(result["transport"], "release-assets")
        self.assertEqual(result["releaseCommit"], TAG_COMMIT)
        roles = {"windows" if sys.platform == "win32" else "linux", "native", "go-transaction"}
        self.assertEqual(result["bytesByRole"], {role: sum(row["size"] for row in self.index["bundles"][role]["files"])
                                                 for role in roles})
        self.assertCountEqual(self.fetched, [release.SIGNATURE, release.SELECTION])
        self.assertEqual(self.proofs, [release.SELECTION])
        self.assertNotIn("selectionSha256", result)
        self.assertFalse(self.inputs.exists())

    def transfer(self, backend="ssh", language="go", **changes):
        args = SimpleNamespace(backend=backend, language=language, include_clients=False, output=self.inputs,
                               developer_run=None, runtime_run=None, policies=self.approved, release_commit=TAG_COMMIT)
        vars(args).update(changes)
        script = inputs.workspace_script(sys.platform, backend)
        with zipfile.ZipFile(self.starter) as archive:
            setup = archive.read(script) if script else None
        with patch.object(sys, "argv", [str(self.starter)]), \
                patch.object(shutil, "which", return_value=str(self.verifier)), \
                patch.object(dev_candidate, "gh", side_effect=self.gh), \
                patch.object(dev_candidate, "linux_verifier", return_value=b"linux gh"), \
                patch.object(bundle, "verify_inventory", side_effect=self.signature):
            return dev_candidate.prepare(args, SOURCE, stage.VERIFIERS["linux"], ROOTS, setup)

    def test_entire_review_is_original_candidate_bytes_without_publication(self):
        self.assertEqual(self.receipt, {"bundles": 18, "assets": 71, "sourceCommit": SOURCE,
                                       "selectionSha256": digest(encode(self.index)), "published": False})
        self.assertEqual(len(self.signatures), 18)
        self.assertEqual(self.signatures[0].kwargs["subject"], release.STARTER)
        self.assertEqual(self.signatures[1].args[2], RUNTIME)
        self.assertEqual(self.index["license"], release.terms(TERMS["LICENSE"], TERMS["NOTICE"]))
        self.assertEqual(self.index["license"]["spdx"], "Elastic-2.0")
        for role, value in self.index["bundles"].items():
            for record in value["files"]:
                original = self.root / "originals" / role / record["name"]
                self.assertEqual(self.payloads[record["asset"]], original.read_bytes())
        with self.assertRaisesRegex(DevError, "new-review-directory"):
            stage.prepare(self.args)

    def test_move_review_and_compare_all_originals_offline_without_credentials(self):
        folder = self.work / "moved review"
        shutil.copytree(self.output, folder)
        pin = self.receipt["selectionSha256"]
        args = SimpleNamespace(source_commit=None, version=VERSION, reviewed_sha256=pin,
                               inspect=folder, output=None, developer_run=None, qualification_run=None, policies=None)
        with patch.object(shutil, "which", side_effect=AssertionError("unexpected verifier")), \
                patch.object(stage.transaction_build_matrix, "collect", side_effect=AssertionError("unexpected download")):
            result = stage.prepare(args)
            self.assertEqual((result["version"], result["sourceCommit"], result["selectionSha256"]), (VERSION, SOURCE, pin))
            self.assertEqual((result["assets"], result["bundles"]), (71, 18))
            self.assertEqual(result["bytes"], sum(f.stat().st_size for f in (folder / "assets").iterdir()))
            self.assertEqual(result["license"], self.index["license"])
            self.assertEqual(result["verification"], "selection-and-file-digests")
            self.assertFalse(result["published"])
            with self.assertRaisesRegex(DevError, "different-review-selection"):
                stage.inspect_review(folder, VERSION, digest(b"different"))
            with self.assertRaisesRegex(InstallError, "toolkit-version"):
                stage.inspect_review(folder, "0.1.0-test.99", pin)
            with self.assertRaisesRegex(DevError, "inspection-is-read-only"):
                stage.prepare(SimpleNamespace(**{**vars(args), "output": self.work / "refused"}))
            self.assertFalse((self.work / "refused").exists())
            extra = folder / "unreviewed"
            extra.write_bytes(b"data")
            with self.assertRaisesRegex(DevError, "complete-review-directory"):
                stage.prepare(args)
            extra.unlink()
            asset = next((folder / "assets").iterdir())
            before = asset.read_bytes()
            asset.write_bytes(bytes([before[0] ^ 1]) + before[1:])
            with self.assertRaisesRegex(InstallError, "staged-toolkit-asset-mismatch"):
                stage.prepare(args)

    def test_identical_license_heading_does_not_authorize_changed_terms(self):
        for changed in (TERMS["LICENSE"] + b"additional terms", TERMS["LICENSE"][:50]):
            with self.assertRaisesRegex(DevError, "project-license-and-notice-required"):
                release.terms(changed, TERMS["NOTICE"])

    def test_read_only_job_reconstructs_every_reviewed_asset_or_stages_nothing(self):
        from tools import native_release_gate as gate

        args = SimpleNamespace(source_commit=None, version=VERSION, reviewed_sha256=self.receipt["selectionSha256"],
                               output=self.work / "checked", developer_run=None, qualification_run=None, policies=None)
        reviewed = {**TERMS, "release-selection.json": encode(self.index)}
        with patch.object(gate, "review_read", side_effect=lambda path, limit: reviewed[path.name]), \
                patch.object(shutil, "which", return_value=str(self.verifier)), \
                patch.object(stage.transaction_build_matrix, "collect", return_value=self.matrix) as builds, \
                patch.object(stage.transaction_installed_matrix, "installed", return_value=self.observed) as installs, \
                patch.object(dev_candidate, "successful_run", side_effect=candidate_run), \
                patch.object(dev_candidate, "download", side_effect=self.download), \
                patch.object(bundle, "verify_inventory") as signatures:
            for pin in ("", "a" * 64, digest(b"other selection")):
                with self.assertRaisesRegex(InstallError, "approved-toolkit-selection-digest-required"):
                    stage.prepare(SimpleNamespace(**{**vars(args), "reviewed_sha256": pin}))
            for name in ("developer_run", "qualification_run", "policies", "source_commit"):
                with self.assertRaisesRegex(DevError, "requires-only-version-and-digest"):
                    stage.prepare(SimpleNamespace(**{**vars(args), name: getattr(self.args, name)}))
            builds.assert_not_called()
            self.assertFalse(args.output.exists())
            self.assertEqual(stage.prepare(args), self.receipt)
            builds.assert_called_once_with(10, SOURCE)
            installs.assert_called_once_with(12, self.matrix)
            self.assertEqual(signatures.call_count, 18)
            copies = {p.name: p.read_bytes() for p in (args.output / "assets").iterdir()}
            self.assertEqual(copies, {k: raw for k, raw in self.payloads.items() if k.startswith("dev-")})
            self.assertEqual((args.output / release.SELECTION).read_bytes(), reviewed["release-selection.json"])

            # The operator selected a consistent file list, but an original proof has since changed.
            changed = copy.deepcopy(self.index)
            changed["bundles"]["setup"]["files"][0]["sha256"] = "0" * 64
            reviewed["release-selection.json"] = encode(changed)
            args.reviewed_sha256 = digest(reviewed["release-selection.json"])
            args.output = self.work / "changed"
            with self.assertRaisesRegex(DevError, "restaged-toolkit-differs"):
                stage.prepare(args)
            self.assertFalse(args.output.exists())

    def test_publisher_matches_current_version_and_distribution_notices_before_publication(self):
        reviewed_toolkit(self.index, VERSION, TERMS["LICENSE"], TERMS["NOTICE"])
        for name in TERMS:
            terms = dict(TERMS)
            terms[name] += b"changed"
            with self.assertRaisesRegex(InstallError, "selection-and-release-terms"):
                reviewed_toolkit(self.index, VERSION, terms["LICENSE"], terms["NOTICE"])
        with self.assertRaisesRegex(InstallError, "version-must-match"):
            reviewed_toolkit(self.index, "0.1.0-test.2", TERMS["LICENSE"], TERMS["NOTICE"])
        with self.assertRaisesRegex(InstallError, "selection-and-release-terms"):
            reviewed_toolkit(dict(self.index, bundles={}), VERSION, TERMS["LICENSE"], TERMS["NOTICE"])

    def test_published_guest_moves_and_verifies_offline_with_the_same_receipt(self):
        result = self.transfer()
        self.assertEqual(result["developerSelectionSha256"], self.receipt["selectionSha256"])
        self.assertEqual(result["releaseCommit"], TAG_COMMIT)
        self.assertEqual((result["developerRun"], result["runtimeRun"]), ("10", "11"))
        host = "windows" if sys.platform == "win32" else "linux"
        self.assertEqual(set(result["bundles"]), {host, "go-transaction"})
        self.assertEqual(self.proofs, [release.SELECTION] + ["SHA256SUMS"] * 3)
        self.assertEqual(len(self.fetched), 2 + 5 + 4 + 4)
        moved = self.inputs.rename(self.work / "moved")
        with patch.object(bundle, "verify_inventory", side_effect=self.signature), \
                patch.object(dev_candidate, "gh", side_effect=AssertionError("unexpected online access")):
            checked = candidate_review.review(moved, result["selectionSha256"], self.approved, self.verifier, SOURCE, ROOTS)
        self.assertTrue(checked["verifiedOffline"])
        self.assertEqual(checked["selectionSha256"], result["selectionSha256"])
        self.assertEqual(self.proofs[4:], ["SHA256SUMS"] * 3)
        self.assertNotIn("releaseCommit", checked)

    def test_backend_and_explicit_standard_and_client_products_stay_separate(self):
        result = self.transfer("devcontainer", "c", profile="standard", include_clients=True)
        self.assertEqual(set(result["bundles"]), {"linux", "c", "clients"} |
                         ({"windows"} if sys.platform == "win32" else set()))
        self.assertFalse(any("transaction" in name for name in self.fetched))
        if sys.platform == "linux":
            policies = self.work / "developer-only.json"
            policies.write_bytes(encode({"developer": DEVELOPER}))
            self.fetched.clear()
            result = self.transfer("client", None, output=self.work / "client", policies=policies)
            self.assertEqual(set(result["bundles"]), {"linux", "clients"})
            self.assertNotIn("runtimeRun", result)
            self.assertFalse(any(name.startswith("dev-native-") for name in self.fetched))

    def test_only_the_packaged_query_can_execute_in_a_client_distribution(self):
        manifest = decode((self.root / "originals/clients/developer-bundle.json").read_bytes())
        options = dict(target=manifest["target"], version=VERSION, commit=SOURCE)
        bundle.manifest(manifest, **options)
        for name in ("bin/lsf-client-query", "sdk/profile/transaction-client-contract.json"):
            changed = copy.deepcopy(manifest)
            entry = next(row for row in changed["files"] if row["path"] == name)
            entry["executable"] = not entry["executable"]
            with self.subTest(name=name), self.assertRaisesRegex(DevError, "explicit-linux-external-clients"):
                bundle.manifest(changed, **options)

    def test_completed_download_is_published_once_without_replacing_a_late_destination(self):
        from tools.dev_workflow import paths
        publish = paths.publish_directory

        def race(temp, target, reason):
            self.assertTrue((temp / "candidate.json").is_file())
            self.assertTrue((temp / "frontend/helper.pyz").is_file())
            self.assertFalse(target.exists())
            target.mkdir()
            publish(temp, target, reason)

        with patch.object(paths, "publish_directory", side_effect=race), \
                self.assertRaisesRegex(DevError, "new-input-directory-required"):
            self.transfer()
        self.assertEqual(list(self.inputs.iterdir()), [])
        self.assertEqual(list(self.work.iterdir()), [self.inputs])

    def test_publication_failure_never_exposes_partial_inputs(self):
        from tools.dev_workflow import paths
        with patch.object(paths, "publish_directory", side_effect=PermissionError("busy")), \
                self.assertRaises(PermissionError):
            self.transfer()
        self.assertFalse(self.inputs.exists())
        self.assertEqual(list(self.work.iterdir()), [])

    def test_release_and_actions_runs_cannot_be_mixed(self):
        for changed in ({"developer_run": "10"}, {"runtime_run": "11"}):
            with self.assertRaisesRegex(DevError, "release-selects-original-candidate-runs"):
                self.transfer(**changed)
        self.assertFalse(self.fetched)

    def test_rejects_another_publisher_and_partial_or_modified_assets(self):
        with self.assertRaisesRegex(DevError, "unexpected-tag-publisher"):
            self.transfer(release_commit="b" * 40)
        self.assertEqual(self.fetched, [release.SELECTION, release.SIGNATURE])
        asset = next(row for row in self.catalog if row["name"] == "dev-native-release.json")
        asset["state"] = "processing"
        with self.assertRaisesRegex(DevError, "incomplete-toolkit-release"):
            self.transfer()
        asset["state"] = "uploaded"
        self.payloads[asset["name"]] = b"!" * asset["size"]
        with self.assertRaisesRegex(DevError, "release-asset-mismatch"):
            self.transfer()
        self.assertFalse(self.inputs.exists())

    def test_rejects_changed_toolkit_before_selecting_downloads(self):
        for key, value in (("developerRun", True), ("license", {}), ("sourceCommit", TAG_COMMIT),
                           ("policies", dict(APPROVED, runtime=DEVELOPER)), ("linuxVerifier", {}), ("bundles", {})):
            with self.subTest(key=key), self.assertRaises(DevError):
                release.check_selection(dict(self.index, **{key: value}), APPROVED, self.index["license"],
                                        stage.VERIFIERS["linux"])
        for field, value in (("name", "../other"), ("asset", "*"), ("size", -1), ("sha256", "bad")):
            index = copy.deepcopy(self.index)
            index["bundles"]["setup"]["files"][0][field] = value
            self.payloads[release.SELECTION] = encode(index)
            with self.subTest(field=field), self.assertRaisesRegex(DevError, "invalid-toolkit-asset"):
                self.transfer()
        self.assertEqual(set(self.fetched), {release.SELECTION, release.SIGNATURE})
        self.assertFalse(self.inputs.exists())
