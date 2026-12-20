"""Controller, signed download and workspace boundaries exercised without provisioning a host."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import build_dev_candidate, dev_candidate
from tools.dev_workflow import backend, bundle, candidate_inputs, candidate_runs, candidate_setup, cli, paths
from tools.dev_workflow.common import DevError, HOST_ABI, TRANSACTION_HOST_ABI, digest, encode
from tools.native_runtime import verify
from tools.native_runtime.common import InstallError

SOURCE = "c" * 40
VERSION = "0.1.0-alpha.5"
PIN = "sha256:" + "a" * 64
DEVELOPER = dict(schemaVersion="latent.native-publisher-policy.v1", repository=bundle.REPOSITORY,
                 workflow=bundle.WORKFLOW, version=VERSION, purpose="candidate",
                 sourceRef="refs/heads/development", sourceCommit=SOURCE)
RUNTIME = dict(DEVELOPER, workflow=verify.CANDIDATE_WORKFLOW)


def catalog_response(number, workflow, prefixes):
    repository = {"id": 41, "full_name": bundle.REPOSITORY}
    run = dict(id=number, status="completed", conclusion="success", path=workflow, event="workflow_dispatch",
               repository=repository, head_repository=repository, head_branch="development", head_sha=SOURCE)
    origin = dict(id=number, head_sha=SOURCE, head_branch="development", repository_id=41, head_repository_id=41)
    rows = [dict(id=number * 100 + i, name=prefix + SOURCE, expired=False, expires_at="2027-01-01T00:00:00Z",
                 size_in_bytes=100 + i, digest=PIN, workflow_run=origin) for i, prefix in enumerate(prefixes)]
    return run, {"total_count": len(rows), "artifacts": rows}


def catalog(number, workflow, prefixes):
    responses = iter(catalog_response(number, workflow, prefixes))
    return candidate_runs.catalog(lambda _: next(responses), str(number), dict(DEVELOPER, workflow=workflow))


@unittest.skipUnless(sys.platform == "linux", "owned WSL accounts run inside Linux")
class GuestHome(unittest.TestCase):
    def test_device_renumbering_requires_the_original_filesystem_and_home_generation(self):
        from tools.dev_workflow import guest_users
        from tools.native_runtime import files
        home = Path("/home/lsfd-123456abcdef")
        before = dict(device=2112, inode=407, uid=1001, filesystemHandle="e" * 64)
        receipt = dict(uid=1001, homeIdentity=before)
        remounted = dict(before, device=2096)
        with patch.object(files, "identity", return_value=remounted) as inspect:
            guest_users.check_home(home, receipt)
            inspect.assert_called_once_with(home, {0, 1001})
        for change in (dict(filesystemHandle="a" * 64), dict(uid=1002), dict(inode=408)):
            with self.subTest(change=change), patch.object(files, "identity", return_value=dict(before, **change)):
                with self.assertRaisesRegex(DevError, "owned-linux-home-replaced"):
                    guest_users.check_home(home, receipt)
        with patch.object(files, "identity", return_value=dict(device=2112, inode=407, uid=1001)):
            with self.assertRaisesRegex(DevError, "owned-linux-home-replaced"):
                guest_users.check_home(home, receipt)

    def test_legacy_and_handleless_records_still_require_the_exact_device(self):
        from tools.dev_workflow import guest_users
        from tools.native_runtime import files
        home = Path("/home/lsfd-123456abcdef")
        before = dict(device=2112, inode=407, uid=1001)
        for saved in (dict(homeInode=[2112, 407]), dict(homeIdentity=before)):
            receipt = dict(uid=1001, **saved)
            with patch.object(files, "identity", return_value=dict(before, filesystemHandle="e" * 64)):
                guest_users.check_home(home, receipt)
            with patch.object(files, "identity", return_value=dict(before, device=2096)):
                with self.assertRaisesRegex(DevError, "owned-linux-home-replaced"):
                    guest_users.check_home(home, receipt)


class CandidateSetup(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).absolute()
        self.policies = self.root / "approved.json"
        self.policies.write_bytes(encode({"developer": DEVELOPER, "runtime": RUNTIME}))
        self.inputs = self.root / "inputs"
        paths.new_directory(self.inputs)
        self.config = self.root / "ssh config.json"
        self.ssh = dict(kind="ssh", helperSha256=PIN, host="example.test", port=22, user="dev",
                        identityFile=str(self.root / "selected key"), knownHosts=str(self.root / "known hosts"),
                        ssh=str(self.root / "ssh"))
        self.config.write_bytes(encode(self.ssh))
        self.state = self.root / "private state"
        self.record = dict(schemaVersion="latent.dev.candidate.v1", sourceCommit=SOURCE, version=VERSION,
                           developerRun="10", runtimeRun="11", helperSha256=PIN, backend="ssh", language="c",
                           trustedRootSha256=digest(b"roots"), linuxVerifierSha256=digest(b"gh"),
                           bundles={"c-transaction": PIN}, releaseManifestSha256=PIN)
        for name, data in [("trusted_root.jsonl", b"roots"), ("gh-linux", b"gh"),
                           ("developer-policy.json", encode(DEVELOPER)), ("native-policy.json", encode(RUNTIME))]:
            (self.inputs / name).write_bytes(data)

    def invoke(self, *args):
        return cli.dispatch(cli.parser().parse_args(["--state-root", str(self.state), "dev", *map(str, args)]))

    def setup_args(self):
        raw = encode(self.record)
        (self.inputs / "candidate.json").write_bytes(raw)
        command = ["setup-transaction", "--language", "c", "--workspace", "test-counter", "--port", "18083",
                   "--inputs", self.inputs, "--selection-sha256", digest(raw), "--ssh-backend", self.config]
        if os.name == "nt":
            command.extend(["--windows-verifier", self.root / "gh.exe", "--windows-verifier-sha256", PIN])
        return command

    def test_isolated_starter_has_no_checkout_dependency_and_binds_its_build(self):
        starter = self.root / "get-lsf-candidate.pyz"
        build_dev_candidate.build(starter, SOURCE)
        with zipfile.ZipFile(starter) as archive:
            self.assertIn("tools/dev_workflow/candidate_inputs.py", archive.namelist())
            self.assertNotIn("tools/dev_workflow/helper.py", archive.namelist())
            self.assertIn(SOURCE.encode(), archive.read("__main__.py"))
            for name, pin in candidate_inputs.WORKSPACE_SCRIPTS.items():
                self.assertEqual(digest(archive.read(name)), pin)
            for name in ("LICENSE", "NOTICE"):
                self.assertEqual(archive.read(name), (build_dev_candidate.ROOT / name).read_bytes())
        with self.assertRaises(FileExistsError):
            build_dev_candidate.build(starter, SOURCE)
        result = subprocess.run([sys.executable, "-I", "-B", str(starter), "--help"],
                                cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"--developer-run", result.stdout)
        self.assertIn(b"--plan", result.stdout)
        ambiguous = subprocess.run([sys.executable, "-I", "-B", str(starter), "--plan", "--output", self.state,
                                    "--policies", self.policies, "--developer-run", "10", "--backend", "ssh"],
                                   cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(ambiguous.returncode, 2)
        self.assertFalse(self.state.exists())
        offline = subprocess.run([sys.executable, "-I", "-B", str(starter), "verify", "--help"],
                                 cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(offline.returncode, 0, offline.stderr)
        self.assertIn(b"--selection-sha256", offline.stdout)
        self.assertNotIn(b"--developer-run", offline.stdout)
        self.setup_args()
        verifier = self.root / "independent verifier"
        verifier.write_bytes(b"must not run")
        rejected = subprocess.run([sys.executable, "-I", "-B", str(starter), "verify", "--inputs", self.inputs,
                                  "--selection-sha256", PIN, "--policies", self.policies, "--verifier", verifier],
                                  cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn(b"candidate-selection-changed", rejected.stderr)
        self.assertFalse(self.state.exists())
        self.assertIn(b"--profile {standard,transaction,site}", result.stdout)

    def test_setup_scripts_must_match_the_reviewed_site_downloads(self):
        doc = (build_dev_candidate.ROOT / "docs/start/development-workspace.md").read_text(encoding="utf-8")
        scripts = build_dev_candidate.workspace_scripts(doc)
        for name, content in scripts.items():
            source = content.decode("utf-8")
            self.assertIn(source, doc)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "review-workspace-script"):
                build_dev_candidate.workspace_scripts(doc.replace(source, "# changed\n" + source))
        with self.assertRaisesRegex(ValueError, "unique-workspace-script"):
            build_dev_candidate.workspace_scripts(doc + doc)
        with self.assertRaisesRegex(ValueError, "unique-workspace-script"):
            build_dev_candidate.workspace_scripts(doc.replace("setup-lsf-workspace.sh", "other.sh"))

    def test_workspace_script_selection_never_executes_or_replaces_the_script(self):
        scripts = candidate_inputs.WORKSPACE_SCRIPTS
        for platform, mode, ext in (("win32", "wsl2", "ps1"), ("linux", "linux", "sh"),
                                   ("win32", "ssh", "ps1"), ("linux", "ssh", "sh")):
            name = candidate_inputs.workspace_script(platform, mode)
            self.assertEqual(name, "setup-lsf-workspace." + ext)
        for mode in ("client", "devcontainer"):
            self.assertEqual(dev_candidate.stage_workspace(self.inputs, mode, None), {})
            with self.assertRaisesRegex(DevError, "unexpected-workspace-script"):
                dev_candidate.stage_workspace(self.inputs, mode, b"other")
        name = candidate_inputs.workspace_script(sys.platform, "ssh")
        with self.assertRaisesRegex(DevError, "workspace-script-changed"):
            dev_candidate.stage_workspace(self.inputs, "ssh", b"unreviewed")
        self.assertFalse((self.inputs / name).exists())
        starter = self.root / "get-lsf-candidate.pyz"
        build_dev_candidate.build(starter, SOURCE)
        with zipfile.ZipFile(starter) as archive:
            script = archive.read(name)
        with patch.object(subprocess, "Popen") as process:
            selected = dev_candidate.stage_workspace(self.inputs, "ssh", script)
            process.assert_not_called()
        self.assertEqual(selected, {"workspaceScriptSha256": scripts[name]})
        self.assertEqual((self.inputs / name).read_bytes(), script)
        with self.assertRaises((OSError, DevError)):
            dev_candidate.stage_workspace(self.inputs, "ssh", script)
        self.record.update(selected)
        args = self.setup_args()
        (self.inputs / name).write_bytes(script + b"# changed\n")
        with patch.object(candidate_setup, "install") as install, self.assertRaisesRegex(DevError, "workspace-script-changed"):
            self.invoke(*args, "--consent-install")
        install.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_platform_selection_downloads_one_compiler_and_never_implicitly_imports_wsl(self):
        def selected(platform, kind, language, clients=False):
            return [item.directory for item in candidate_inputs.selection(platform, kind, language, clients)]
        self.assertEqual(selected("linux", "client", None), ["linux", "clients"])
        for language in candidate_inputs.LANGUAGES:
            tool = language + "-transaction"
            self.assertEqual(selected("win32", "wsl2", language), ["windows", "wsl", tool])
            self.assertEqual(selected("win32", "ssh", language), ["windows", tool])
            self.assertEqual(selected("linux", "linux", language, True), ["linux", tool, "clients"])
            self.assertEqual(selected("win32", "devcontainer", language), ["windows", "linux", tool])
        for options in [("win32", "linux", "c"), ("win32", "client", None), ("linux", "wsl2", "c"),
                        ("darwin", "ssh", "c"), ("linux", "client", "go"), ("linux", "ssh", None)]:
            with self.subTest(options=options), self.assertRaises(DevError):
                selected(*options)

    def test_policy_pair_cannot_be_learned_from_a_run_or_swapped_between_roles(self):
        self.assertEqual(candidate_inputs.policies(self.policies, SOURCE, runtime=True)["runtime"], RUNTIME)
        for changed in [dict(sourceCommit="d" * 40), dict(sourceRef="refs/heads/another"), dict(purpose="release"),
                        dict(workflow=bundle.WORKFLOW), dict(version="2.0.0")]:
            self.policies.write_bytes(encode({"developer": DEVELOPER, "runtime": dict(RUNTIME, **changed)}))
            with self.subTest(changed=changed), self.assertRaises((DevError, InstallError)):
                candidate_inputs.policies(self.policies, SOURCE, runtime=True)
        self.policies.write_bytes(encode({"developer": DEVELOPER}))
        self.assertEqual(candidate_inputs.policies(self.policies, SOURCE, runtime=False)["developer"], DEVELOPER)
        with self.assertRaises(DevError):
            candidate_inputs.policies(self.policies, SOURCE, runtime=True)
        with self.assertRaisesRegex(DevError, "starter-and-developer"):
            candidate_inputs.policies(self.policies, "d" * 40, runtime=False)

    def test_wrong_workflow_repository_head_and_unfinished_runs_stop_before_artifacts(self):
        run, _ = catalog_response(19, bundle.WORKFLOW, [])
        for changed in [dict(id=20), dict(status="in_progress"), dict(conclusion="failure"), dict(event="pull_request"),
                        dict(head_branch="other"), dict(head_sha="d" * 40), dict(path=RUNTIME["workflow"]),
                        dict(head_repository={"id": 41, "full_name": "other/repository"}),
                        dict(repository={"id": 42, "full_name": bundle.REPOSITORY}), dict(head_repository=None)]:
            with self.subTest(changed=changed), patch.object(dev_candidate, "gh",
                    return_value=encode(dict(run, **changed))) as call:
                with self.assertRaisesRegex(DevError, "successful-approved-run"):
                    dev_candidate.successful_run(Path("gh"), self.root, "19", DEVELOPER)
                self.assertEqual(call.call_count, 1)
        with patch.object(dev_candidate, "gh", side_effect=[encode(run), encode({"total_count": 101, "artifacts": []})]):
            with self.assertRaisesRegex(DevError, "inventory-limit"):
                dev_candidate.successful_run(Path("gh"), self.root, "19", DEVELOPER)

    def test_duplicate_expired_wrong_and_oversized_downloads_leave_no_files(self):
        row = dict(name="exact" + SOURCE, expired=False, size_in_bytes=100)
        for rows in [[], [row, row], [dict(row, expired=True)], [dict(row, name="other")],
                     [dict(row, size_in_bytes=candidate_runs.MAX_DOWNLOAD + 1)]]:
            with self.subTest(rows=rows), patch.object(dev_candidate, "gh") as call:
                with self.assertRaisesRegex(DevError, "unexpired-candidate"):
                    run = candidate_runs.Run("19", SOURCE, "development", 41, rows)
                    dev_candidate.download(Path("gh"), self.state, run.select("linux", "exact"))
                call.assert_not_called()
                self.assertFalse(self.state.exists())

    def test_artifacts_are_bound_to_the_run_and_original_source(self):
        for changed in [dict(id=21), dict(head_branch="other"), dict(head_sha="d" * 40),
                        dict(repository_id=42), dict(head_repository_id=42)]:
            run = catalog(19, bundle.WORKFLOW, ["developer-linux-candidate-"])
            run.artifacts[0]["workflow_run"].update(changed)
            with self.subTest(changed=changed), self.assertRaisesRegex(DevError, "artifact-run-mismatch-linux"):
                run.select("linux", "developer-linux-candidate-")
        for changed in [dict(id=False), dict(size_in_bytes=True), dict(digest="unverified")]:
            run = catalog(19, bundle.WORKFLOW, ["developer-linux-candidate-"])
            run.artifacts[0].update(changed)
            with self.subTest(changed=changed), self.assertRaises(DevError):
                run.select("linux", "developer-linux-candidate-")

    def test_plan_and_real_download_preflight_the_last_bundle_before_fetching_any(self):
        frontend = "windows" if sys.platform == "win32" else "linux"
        prefixes = [f"developer-{frontend}-candidate-", "developer-go-transaction-tools-candidate-"]
        def prepare(*, planning, expired=False):
            developer = catalog_response(10, bundle.WORKFLOW, prefixes)
            developer[1]["artifacts"][-1]["expired"] = expired
            runtime = catalog_response(11, RUNTIME["workflow"], ["native-runtime-candidate-development-test-"])
            responses = [b"gh version 2.96.0\n", *map(encode, (*developer, *runtime))]
            args = argparse.Namespace(backend="ssh", language="go", include_clients=False, plan=planning, output=self.state,
                                      policies=self.policies, developer_run="10", runtime_run="11", aggregate_peer=True)
            with patch.object(shutil, "which", return_value=sys.executable), \
                    patch.object(dev_candidate, "gh", side_effect=responses) as gh, \
                    patch.object(dev_candidate, "stage_peer", side_effect=AssertionError("unexpected peer")), \
                    patch.object(dev_candidate, "download", side_effect=AssertionError("unexpected transfer")):
                try:
                    return dev_candidate.prepare(args, SOURCE, ("gh-linux.tgz", PIN), b"roots")
                finally:
                    self.assertEqual(gh.call_count, 5)
                    self.assertFalse(self.state.exists())
        for planning in (True, False):
            with self.assertRaisesRegex(DevError, "unexpired-candidate-required-go-transaction"):
                prepare(planning=planning, expired=True)
        result = prepare(planning=True)
        self.assertEqual(result["profile"], "transaction")
        self.assertEqual(result["bytesByRole"], {frontend: 100, "go-transaction": 101, "native": 100})
        self.assertEqual(result["bundleBytes"], 301)
        self.assertEqual(result["extraDownloads"]["aggregatePeer"], candidate_inputs.PEER_NAME)
        self.assertFalse(result["payloadsVerified"])
        self.assertNotIn("selectionSha256", result)

    def test_standard_selection_binds_one_language_abi_and_all_three_templates(self):
        for language in candidate_inputs.LANGUAGES:
            for platform, mode, hosts in [
                    ("win32", "wsl2", ["windows", "wsl"]), ("win32", "ssh", ["windows"]),
                    ("linux", "linux", ["linux"]), ("linux", "ssh", ["linux"]),
                    ("win32", "devcontainer", ["windows", "linux"])]:
                with self.subTest(language=language, platform=platform, backend=mode):
                    products = candidate_inputs.selection(platform, mode, language, False, profile="standard")
                    self.assertEqual([item.directory for item in products], [*hosts, language])
                    self.assertEqual(products[-1].artifact, f"developer-{language}-tools")
                    self.assertEqual(products[-1].target, candidate_inputs.LINUX)
            entries = [{"path": "templates.json"}, {"path": "guest-tools.json"}]
            entries.extend({"path": f"templates/{language}/{name}/template.json"}
                           for name in ("greeting", "shipping", "word-count"))
            role = products[-1]
            candidate_inputs.verify_role(role, dict(hostAbi=HOST_ABI, files=entries))
            wrong_language = [{"path": entry["path"].replace(f"/{language}/", "/other/")} for entry in entries]
            for invalid in [dict(hostAbi=TRANSACTION_HOST_ABI, files=entries), dict(hostAbi=HOST_ABI, files=wrong_language),
                            *(dict(hostAbi=HOST_ABI, files=entries[:i] + entries[i + 1:]) for i in range(len(entries)))]:
                with self.assertRaisesRegex(DevError, "compiler-profile"):
                    candidate_inputs.verify_role(role, invalid)

    def test_standard_profile_cannot_silently_select_a_transaction_workspace_or_peer(self):
        with self.assertRaisesRegex(DevError, "client-only"):
            candidate_inputs.selection("linux", "client", None, False, profile="standard")
        with self.assertRaisesRegex(DevError, "unsupported-guest-profile"):
            candidate_inputs.selection("linux", "linux", "go", False, profile="other")
        args = argparse.Namespace(backend="ssh", language="go", profile="standard",
                                  include_clients=False, aggregate_peer=True)
        with patch.object(dev_candidate, "gh") as run, self.assertRaisesRegex(DevError, "aggregate-peer-requires"):
            dev_candidate.prepare(args, SOURCE, None, b"roots")
        run.assert_not_called()
        transaction = self.record
        standard = dict(transaction, profile="standard", bundles={"c": PIN})
        for command, receipt in [
                ("setup-transaction", standard), ("setup-standard", transaction),
                ("setup-standard", dict(standard, language="rust")),
                ("setup-standard", dict(standard, profile="other")),
                ("setup-standard", dict(standard, aggregatePeerSha256=PIN)),
                ("setup-standard", dict(standard, bundles={"c-transaction": PIN})),
                ("setup-standard", dict(standard, bundles={"c": PIN, "c-transaction": PIN}))]:
            self.record = receipt
            with self.subTest(command=command, receipt=receipt), patch.object(backend.process, "run") as process:
                with self.assertRaisesRegex(DevError, "selection-required|unknown-or-missing-field|compiler-bundle"):
                    self.invoke(command, *self.setup_args()[1:], "--consent-install")
                process.assert_not_called()
                self.assertFalse(self.state.exists())

    def test_standard_install_uses_reviewed_bundle_and_exact_tutorial_identities(self):
        self.record.update(profile="standard", bundles={"c": PIN})
        cached = self.root / PIN[7:]
        paths.new_directory(cached)
        templates, files = {}, []
        for name in ("greeting", "word-count", "shipping"):
            path = "templates/c/" + name
            identity = digest(name.encode())
            templates[name] = dict(path=path, identity=identity)
            files.append(dict(path=path + "/template.json", sha256=identity))
        raw = encode(dict(templates=templates))
        files.append(dict(path="templates.json", sha256=digest(raw)))
        (cached / "templates.json").write_bytes(raw)
        selected = dict(hostAbi=HOST_ABI, files=files, archive=dict(sha256=PIN))
        args = ["setup-standard", *self.setup_args()[1:], "--consent-install"]
        installed = dict(bundle=cached.name, hostAbi=HOST_ABI, directory="/owned/standard")
        hello = dict(candidate_setup.protocol.hello(), os="linux", architecture="x86_64", python="3.13.17")
        with patch.object(candidate_inputs.Authority, "runtime", return_value=PIN), \
                patch.object(candidate_inputs.Authority, "authenticate", return_value=selected) as authenticate, \
                patch.object(backend.Backend, "call", side_effect=[hello,
                             dict(workspace="test-counter", reserved=True, resumeNative=False),
                             dict(releaseManifestSha256=PIN)]), \
                patch.object(bundle, "cache", return_value=cached) as cache, \
                patch.object(candidate_setup.assets, "install_inputs", return_value={}), \
                patch.object(candidate_setup.tool_install, "inputs", return_value=installed) as install:
            result = self.invoke(*args)
        self.assertEqual(authenticate.call_args.args[1].artifact, "developer-c-tools")
        self.assertEqual(cache.call_args.args[1], self.inputs / "c")
        self.assertEqual(install.call_args.args[2]["hostAbi"], HOST_ABI)
        self.assertEqual(result["standardTools"], installed["directory"])
        self.assertNotIn("transactionTools", result)
        for key, name in (("greeting", "greeting"), ("wordCount", "word-count"), ("shipping", "shipping")):
            self.assertEqual(result[key + "Template"], templates[name]["identity"])

    def test_authenticated_package_must_supply_the_selected_role_and_both_source_templates(self):
        products = candidate_inputs.selection("linux", "linux", "go", True)
        files = [{"path": path} for path in ("templates.json", "guest-tools.json",
                 "templates/go/transactional-aggregate/template.json", "templates/go/order-draft/template.json")]
        selected = dict(hostAbi=TRANSACTION_HOST_ABI, files=files)
        candidate_inputs.verify_role(products[1], selected)
        for product, bad in [(products[0], selected), (products[2], selected),
                             (products[1], dict(selected, hostAbi=HOST_ABI)),
                             (products[1], dict(selected, files=files[:-1]))]:
            with self.subTest(product=product), self.assertRaises(DevError):
                candidate_inputs.verify_role(product, bad)

    def test_native_signed_inventory_is_closed_and_cannot_repeat_an_entry(self):
        raw = "".join("0" * 64 + "  " + name + "\n" for name in
                      ("lsf-install.pyz", "release.json", f"lsf-{VERSION}-{verify.TARGET}.tar.gz")).encode()
        self.assertEqual(len(verify.signed_checksums(raw, VERSION)), 3)
        for bad in (raw + raw, raw.replace(b"release.json", b"other.json"), raw.rstrip(), b"", b"\xff"):
            with self.assertRaises(InstallError):
                verify.signed_checksums(bad, VERSION)

    def test_digest_consent_ssh_config_and_provisioning_checked_before_controller_writes(self):
        args = self.setup_args()
        with patch.object(backend.process, "run") as process:
            with self.assertRaisesRegex(DevError, "explicit-disposable"):
                self.invoke(*args)
            args.append("--consent-install")
            with self.assertRaisesRegex(DevError, "provision-only"):
                self.invoke(*args, "--consent-provision")
            with self.assertRaisesRegex(DevError, "explicit-selected-ssh"):
                self.invoke(*[value for value in args if value not in ("--ssh-backend", self.config)])
            (self.inputs / "candidate.json").write_bytes(b"{}")
            with self.assertRaisesRegex(DevError, "selection-changed"):
                self.invoke(*args)
            self.setup_args()
            for wrong in [dict(self.ssh, helperSha256="sha256:" + "f" * 64),
                          dict(kind="linux", python=str(self.root / "python"), helper=str(self.root / "helper"),
                               helperSha256=PIN)]:
                self.config.write_bytes(encode(wrong))
                with self.assertRaisesRegex(DevError, "selected-ssh-helper"):
                    self.invoke(*args)
            with self.assertRaisesRegex(DevError, "unexpected-selected-backend"):
                self.invoke("connect", "--workspace", "test-counter", "--backend-config", self.config,
                            "--require-backend", "ssh")
            self.assertFalse(self.state.exists())
            process.assert_not_called()

    def test_tampered_authority_inputs_cannot_reach_unverified_binary(self):
        args = self.setup_args() + ["--consent-install"]
        for name, replacement, reason in [
                ("trusted_root.jsonl", b"unreviewed", "trust-root-changed"),
                ("gh-linux", b"unreviewed", "linux-verifier-changed"),
                ("native-policy.json", encode(dict(RUNTIME, sourceCommit="d" * 40)), "policy-changed"),
                ("developer-policy.json", encode(dict(DEVELOPER, sourceCommit="d" * 40)), "policy-changed")]:
            path = self.inputs / name
            original = path.read_bytes()
            path.write_bytes(replacement)
            with self.subTest(name=name), patch.object(backend.process, "run") as process:
                with self.assertRaisesRegex(DevError, reason):
                    self.invoke(*args)
                self.assertFalse(self.state.exists())
                process.assert_not_called()
            path.write_bytes(original)

    def test_ssh_uses_one_literal_identity_and_no_agent_or_ambient_default(self):
        command = backend.command(self.ssh)
        self.assertIn("IdentityAgent=none", command)
        self.assertIn("PreferredAuthentications=publickey", command)
        self.assertNotIn("-i", command)
        self.assertIn('IdentityFile="' + Path(self.ssh["identityFile"]).as_posix() + '"', command)
        self.assertIn('UserKnownHostsFile="' + Path(self.ssh["knownHosts"]).as_posix() + '"', command)
        for token in ("bad\nline", "key%h", "id${HOME}", 'bad"arg'):
            with self.subTest(token=token), self.assertRaises(DevError):
                backend.command(dict(self.ssh, identityFile=str(self.root / token)))
        with patch.object(backend.process, "run") as run:
            selected = backend.Backend(self.ssh, "test-remote", self.root)
            with self.assertRaisesRegex(DevError, "ssh-identity-or-host-file-unavailable") as error:
                selected.call("hello", {})
            self.assertFalse(error.exception.uncertain)
            run.assert_not_called()

    def test_windows_ssh_has_private_program_data_and_no_ambient_credentials(self):
        for key in ("identityFile", "knownHosts"):
            Path(self.ssh[key]).write_bytes(b"fixture")
        client = backend.Backend(self.ssh, "test-remote", self.root)
        ambient = {"ProgramData": "untrusted", "SSH_AUTH_SOCK": "agent", "GH_TOKEN": "secret"}
        for platform in ("win32", "linux"):
            with self.subTest(platform=platform), patch.dict(os.environ, ambient), patch.object(
                    sys, "platform", platform), patch.object(backend.process, "run", side_effect=DevError("probe")) as run:
                with self.assertRaisesRegex(DevError, "probe"):
                    client.call("hello", {})
                env = run.call_args.kwargs["env"]
                self.assertNotIn("SSH_AUTH_SOCK", env)
                self.assertNotIn("GH_TOKEN", env)
                self.assertEqual(env.get("ProgramData"), str(self.root) if platform == "win32" else None)

    def test_cache_template_digest_binds_each_name_and_language(self):
        entries = []
        index = {"templates": {}}
        for name in ("order-draft", "transactional-aggregate"):
            path = "templates/c/" + name
            identity = digest(name.encode())
            entries.append({"path": path + "/template.json", "sha256": identity})
            index["templates"][name] = {"identity": identity, "path": path}
        entries.append({"path": "templates.json", "sha256": digest(encode(index))})
        file = self.root / "templates.json"
        file.write_bytes(encode(index))
        self.assertEqual(candidate_setup.templates(self.root, "c", {"files": entries})["order-draft"],
                         digest(b"order-draft"))
        index["templates"]["order-draft"] = index["templates"]["transactional-aggregate"]
        file.write_bytes(encode(index))
        with self.assertRaisesRegex(DevError, "template-index-changed"):
            candidate_setup.templates(self.root, "c", {"files": entries})
        entries[-1]["sha256"] = digest(encode(index))
        with self.assertRaisesRegex(DevError, "template-identity"):
            candidate_setup.templates(self.root, "c", {"files": entries})

    def test_two_fresh_frontends_can_only_reserve_one_backend(self):
        from tools.dev_workflow import helper, state
        remote = self.root / "build host"
        paths.new_directory(remote)
        name = "test-new"

        def request(operation, **arguments):
            return helper.dispatch(dict(workspace=name, operation=operation, arguments=arguments))

        def reserve(claim=PIN, *, resume=False, confirmed=False):
            return request("install", reserveWorkspace=claim, resume=resume, confirmed=confirmed)

        with patch.object(helper, "root_directory", return_value=remote):
            # Both read-only probes see an unused name before either creates it.
            for _ in range(2):
                request("hello", requireNewWorkspace=True)
            self.assertFalse(list(remote.iterdir()))
            with self.assertRaisesRegex(DevError, "confirmed-candidate-workspace-missing"):
                reserve(resume=True, confirmed=True)
            self.assertFalse((remote / name).exists())
            first = reserve()
            workspace = remote / name
            owner = state.load(workspace, "owner.json")
            with self.assertRaisesRegex(DevError, "new-backend-workspace"):
                request("hello", requireNewWorkspace=True)
            for resume in (True, False):
                with self.assertRaisesRegex(DevError, "new-backend-workspace"):
                    reserve(digest(b"second"), resume=resume)
            self.assertEqual(reserve(resume=True, confirmed=True), first)
            self.assertFalse(first["resumeNative"])
            paths.new_directory(workspace / "runtime")
            paths.write_new(workspace / "runtime/transaction.json", b"interrupted")
            self.assertTrue(reserve(resume=True, confirmed=True)["resumeNative"])
            state.atomic(workspace, "operations.json", {"pending": {"id": "keep"}})
            with self.assertRaisesRegex(DevError, "candidate-workspace-already-used"):
                reserve(resume=True, confirmed=True)
            self.assertEqual(state.load(workspace, "owner.json"), owner)
            self.assertEqual(state.load(workspace, "operations.json")["pending"]["id"], "keep")

    def test_lost_reservation_keeps_its_slot_and_only_a_definite_conflict_releases_it(self):
        from tools.dev_workflow import candidate_workspace, state
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        paths.new_directory(self.state)
        local = state.workspace(self.state, args.workspace, create=True)
        for uncertain in (True, False):
            with patch.object(backend.Backend, "call", side_effect=DevError(
                    state.CANDIDATE_CONFLICT, uncertain=uncertain)), self.assertRaises(DevError):
                connection = backend.Backend(self.ssh, args.workspace, local)
                candidate_workspace.bind(local, connection, self.ssh, args)
            self.assertEqual(state._occupies_slot(local), uncertain)
            self.assertFalse((local / "backend.json").exists())
            status = self.invoke("status", "--workspace", args.workspace)
            self.assertEqual(status["state"], "setup-pending" if uncertain else "setup-conflict")
            args.resume = True
        with self.assertRaisesRegex(DevError, "new-backend-workspace"):
            state.workspace(self.state, args.workspace, create=True)
        with self.assertRaisesRegex(DevError, "new-backend-workspace"):
            self.invoke("purge", "--workspace", args.workspace, "--confirm-workspace", args.workspace)
        with patch.object(state, "MAX_WORKSPACES", 1):
            state.workspace(self.state, "test-replacement", create=True)
        paths.write_new(local / "unexpected", b"unrelated")
        self.assertTrue(state._occupies_slot(local))

    def test_capacity_is_checked_before_reserving_and_rechecked_under_lock(self):
        from tools.dev_workflow import candidate_workspace, helper, state
        remote = self.root / "build host"
        paths.new_directory(remote)
        paths.new_directory(self.state)
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        with patch.object(helper, "root_directory", return_value=remote), patch.object(state, "MAX_WORKSPACES", 1):
            candidate_workspace.check_available(args.workspace)
            other = state.new_workspace(remote, "test-live")
            before = state.load(other, "owner.json")
            with self.assertRaisesRegex(DevError, state.WORKSPACE_LIMIT):
                candidate_workspace.check_available(args.workspace)
            self.assertFalse((remote / args.workspace).exists())
            local = state.new_workspace(self.state, args.workspace)
            connection = backend.Backend(self.ssh, args.workspace, local)

            def reserve(operation, arguments):
                self.assertEqual(operation, "install")
                return candidate_workspace.reserve(args.workspace, arguments)

            with patch.object(connection, "call", side_effect=DevError(state.WORKSPACE_LIMIT, uncertain=True)):
                with self.assertRaisesRegex(DevError, state.WORKSPACE_LIMIT):
                    candidate_workspace.bind(local, connection, self.ssh, args)
            self.assertTrue(state.setup_pending(local))
            self.assertTrue(state._occupies_slot(local))
            args.resume = True
            with patch.object(connection, "call", side_effect=reserve):
                with self.assertRaisesRegex(DevError, state.WORKSPACE_LIMIT):
                    candidate_workspace.bind(local, connection, self.ssh, args)
            self.assertTrue(state.unallocated(local))
            self.assertFalse(state._occupies_slot(local))
            self.assertFalse((remote / args.workspace).exists())
            self.assertEqual(state.load(other, "owner.json"), before)
            state.new_workspace(self.state, "test-replacement")

    def test_wsl_limit_before_account_creation_releases_only_the_refused_slot(self):
        from tools.dev_workflow import state, wsl
        self.record["backend"] = "wsl2"
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        args.ssh_backend = None
        plan = candidate_setup.Plan(self.inputs, self.record, None, {}, None)
        paths.new_directory(self.state)
        distribution = "LSF-Dev-" + "7" * 16
        directory = str(self.state / distribution)
        record = dict(schemaVersion="latent.dev.wsl.v1", distribution=distribution, directory=directory,
                      helperSha256=PIN, registration="existing", state="provisioned", workspaces={})
        state.atomic(self.state, "wsl.json", record)
        registrations = {distribution: dict(registration="existing", path=directory, version=2)}
        with patch.object(wsl, "registrations", return_value=registrations), patch.object(wsl, "_user_call") as user, \
                patch.object(bundle, "cache", return_value=self.root / ("a" * 64)), \
                patch.object(candidate_setup, "templates", return_value={}), patch.object(wsl, "MAX_WORKSPACES", 0):
            with self.assertRaisesRegex(DevError, state.WSL_LIMIT):
                candidate_setup.install(self.state, args, plan)
            user.assert_not_called()
        self.assertTrue(state.unallocated(self.state / args.workspace))
        self.assertEqual(state.load(self.state, "wsl.json"), record)

    def test_wsl_can_recover_a_created_user_before_installing_into_its_original_reservation(self):
        from tools.dev_workflow import state, wsl
        self.record["backend"] = "wsl2"
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        args.ssh_backend = None
        plan = candidate_setup.Plan(self.inputs, self.record, None, {}, None)
        paths.new_directory(self.state)
        distribution = "LSF-Dev-" + "7" * 16
        directory = str(self.state / distribution)
        state.atomic(self.state, "wsl.json", dict(schemaVersion="latent.dev.wsl.v1", distribution=distribution,
                     directory=directory, helperSha256=PIN, registration="existing", state="provisioned", workspaces={}))
        registrations = {distribution: dict(registration="existing", path=directory, version=2)}
        local = self.state / args.workspace
        cached = self.root / ("a" * 64)
        with patch.object(wsl, "registrations", return_value=registrations), \
                patch.object(wsl, "_user_call", side_effect=[DevError("lost-user", uncertain=True),
                                                            {"state": "ready"}]) as user, \
                patch.object(bundle, "cache", return_value=cached), \
                patch.object(candidate_setup, "templates", return_value={}), \
                patch.object(backend.Backend, "call", side_effect=DevError("lost-reserve", uncertain=True)) as rpc:
            with self.assertRaisesRegex(DevError, "lost-user"):
                candidate_setup.install(self.state, args, plan)
            original = state.load(local, state.CANDIDATE_SETUP)
            self.assertTrue(state.setup_pending(local))
            self.assertEqual(wsl.status(self.state)["workspaces"][args.workspace], "creating")
            with self.assertRaisesRegex(DevError, "new-workspace-required"):
                state.new_workspace(self.state, args.workspace)
            args.resume = True
            with self.assertRaisesRegex(DevError, "wsl-workspace-creation-uncertain"):
                candidate_setup.install(self.state, args, plan)
            self.assertEqual(wsl.recover(self.state, distribution)["workspaces"][args.workspace], "ready")
            args.port += 1
            with self.assertRaisesRegex(DevError, "resume-requires-original"):
                candidate_setup.install(self.state, args, plan)
            rpc.assert_not_called()
            args.port -= 1
            with self.assertRaisesRegex(DevError, "lost-reserve"):
                candidate_setup.install(self.state, args, plan)
            rpc.assert_called_once_with("install", {"reserveWorkspace": original["claim"], "resume": True,
                                                     "confirmed": False})
            self.assertEqual([entry.args[2] for entry in user.call_args_list], ["create-user", "user-status"])
            self.assertEqual(user.call_args_list[0].args[3], user.call_args_list[1].args[3])
            self.assertEqual(state.load(local, state.CANDIDATE_SETUP), original)

    def test_setup_resumes_only_the_same_controller_selection_and_backend(self):
        from tools.dev_workflow import candidate_workspace, helper, state
        remote = self.root / "build host"
        paths.new_directory(remote)
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        plan = candidate_setup.Plan(self.inputs, self.record, self.ssh, {}, None)
        paths.new_directory(self.state)
        cached = self.root / ("a" * 64)
        tools = dict(bundle=cached.name, hostAbi=TRANSACTION_HOST_ABI, directory="/tools")
        templates = {"transactional-aggregate": PIN, "order-draft": PIN}
        failures = ["reserve", "node"]
        calls = []

        def execute(operation, arguments, **options):
            calls.append(operation)
            if operation == "hello":
                self.assertEqual(arguments, {"requireNewWorkspace": True})
                helper.dispatch(dict(workspace=args.workspace, operation=operation, arguments=arguments))
                return dict(candidate_setup.protocol.hello(), os="linux", architecture="x86_64", python="3.13.17")
            self.assertEqual(operation, "install")
            if "reserveWorkspace" in arguments:
                result = helper.dispatch(dict(workspace=args.workspace, operation=operation, arguments=arguments))
                phase = "reserve"
            else:
                result = {"releaseManifestSha256": PIN}
                phase = "node"
            if failures and failures[0] == phase:
                failures.pop(0)
                raise DevError("lost-" + phase, uncertain=True)
            return result

        def install():
            return candidate_setup.install(self.state, args, plan)

        local, guest = self.state / args.workspace, remote / args.workspace
        with patch.object(helper, "root_directory", return_value=remote), \
                patch.object(bundle, "cache", return_value=cached), \
                patch.object(candidate_setup, "templates", return_value=templates), \
                patch.object(candidate_setup.assets, "install_inputs", return_value={}), \
                patch.object(candidate_setup.tool_install, "inputs", return_value=tools) as compiler, \
                patch.object(backend.Backend, "call", side_effect=execute):
            with self.assertRaisesRegex(DevError, "lost-reserve"):
                install()
            original = state.load(guest, "owner.json")
            self.assertFalse((local / "backend.json").exists())
            status = self.invoke("status", "--workspace", args.workspace)
            self.assertEqual(status["state"], "setup-pending")
            self.assertFalse(status["workflow"]["backendConfirmed"])
            with self.assertRaisesRegex(DevError, "candidate-setup-pending"):
                self.invoke("up", "--workspace", args.workspace)
            args.resume = True
            for key, changed in (("port", 19090), ("selection_sha256", digest(b"another selection"))):
                before = getattr(args, key)
                setattr(args, key, changed)
                with self.assertRaisesRegex(DevError, "resume-requires-original"):
                    install()
                setattr(args, key, before)
            plan.config["user"] = "another"
            with self.assertRaisesRegex(DevError, "resume-requires-original"):
                install()
            plan.config["user"] = "dev"
            self.assertEqual(calls, ["hello", "install"])
            with self.assertRaisesRegex(DevError, "lost-node"):
                install()
            self.assertTrue(self.invoke("status", "--workspace", args.workspace)["workflow"]["backendConfirmed"])
            # Knowing which backend accepted the reservation does not make
            # an interrupted installation ready to initialize application state.
            before = list(calls)
            with self.assertRaisesRegex(DevError, "candidate-setup-pending"):
                self.invoke("prepare-state-roots", "--workspace", args.workspace)
            self.assertEqual(calls, before)
            compiler.assert_not_called()
            self.assertEqual(install()["transactionTools"], "/tools")
            self.assertTrue(compiler.call_args.args[2]["resume"])
            self.assertFalse(state.setup_pending(local))
            self.assertEqual(state.load(guest, "owner.json"), original)
            with self.assertRaisesRegex(DevError, "resume-requires-original"):
                install()

    def test_completed_setup_observation_respects_the_owner_pending_commands_and_retirement(self):
        from tools.dev_workflow import helper, installed_runtime, state, tool_install

        remote = self.root / "private backend"
        paths.new_directory(remote)
        name = "test-counter"
        request = dict(workspace=name, operation="status", arguments={"candidateSetup": PIN})
        layout = argparse.Namespace(data=remote / name / "runtime/data")
        node = dict(bind="127.0.0.1:18083", securityProfile="local-experimental-v1",
                    dataDirectory=str(layout.data), privateConfiguration="must-stay-on-host")
        active = installed_runtime.Installation("private-installation", {}, PIN, node)
        with patch.object(helper, "root_directory", return_value=remote) as roots, \
                patch.object(helper, "installation", return_value=(layout, remote)) as load, \
                patch.object(tool_install, "inspect", return_value=({"bundle": PIN[7:]}, PIN)), \
                patch.object(installed_runtime, "inspect", return_value=active):
            with self.assertRaises((DevError, OSError)):
                helper.dispatch(request)
            roots.assert_called_once_with(create=False)
            self.assertFalse((remote / name).exists())
            helper.dispatch(dict(workspace=name, operation="install",
                                 arguments=dict(reserveWorkspace=PIN, resume=False, confirmed=False)))
            guest = remote / name
            pending = {"pending": {"id": "unanswered"}}
            state.atomic(guest, "operations.json", pending)
            with self.assertRaisesRegex(DevError, "original-candidate-workspace"):
                helper.dispatch(dict(request, arguments={"candidateSetup": digest(b"another controller")}))
            load.assert_not_called()
            self.assertEqual(helper.dispatch(request), dict(releaseManifestSha256=PIN, bind=node["bind"],
                             tools={"bundle": PIN[7:]}, compilerManifestSha256=PIN))
            self.assertEqual(state.load(guest, "operations.json"), pending)
            state.atomic(guest, state.CACHE_PURGE, {"pending": True})
            with self.assertRaisesRegex(DevError, "workspace-retiring"):
                helper.dispatch(request)
            load.assert_called_once_with(guest)

    def test_reopen_does_not_authorize_an_install_provision_or_resume(self):
        for extra in ("--consent-install", "--consent-provision", "--resume"):
            with self.subTest(extra=extra), self.assertRaisesRegex(DevError, "reopen-without-install"):
                self.invoke(*self.setup_args(), "--reopen", extra)
        self.assertFalse(self.state.exists())

    def test_reopen_checks_the_exact_completed_selection_and_never_reserves_or_installs(self):
        from tools.dev_workflow import candidate_workspace, project, state

        command = [*self.setup_args(), "--reopen"]
        args = cli.parser().parse_args(["dev", *map(str, command)])
        paths.new_directory(self.state)
        local = state.new_workspace(self.state, args.workspace)
        setup = candidate_workspace.intent(local, self.ssh, args)
        state.atomic(local, "backend.json", self.ssh)
        with state.lock(local):
            state.atomic(local, state.CANDIDATE_SETUP, setup)
        compiler = dict(schemaVersion="latent.dev.tools-selection.v1", bundle=PIN[7:],
                        directory="/host/test-counter/tools/" + PIN[7:] + "/payload",
                        language="c", ownerIssue=project.LANGUAGES["c"], publisherAuthenticated=True,
                        sourceCommit=SOURCE, version=VERSION, hostAbi=TRANSACTION_HOST_ABI,
                        host="linux-x86_64", inventorySha256=PIN, publisherPolicySha256=digest(encode(DEVELOPER)))
        state.atomic(local, "tool-selection.json", compiler)
        selected = dict(archive={"sha256": PIN}, files=[dict(path="guest-tools.json", sha256=PIN)],
                        hostAbi=TRANSACTION_HOST_ABI, sourceCommit=SOURCE, version=VERSION)
        installed = dict(tools=compiler, releaseManifestSha256=PIN, compilerManifestSha256=digest(encode(selected)),
                         bind="127.0.0.1:18083")
        templates = {"transactional-aggregate": digest(b"counter"), "order-draft": digest(b"order")}
        with patch.object(candidate_inputs.Authority, "runtime", return_value=PIN), \
                patch.object(candidate_inputs.Authority, "authenticate", return_value=selected), \
                patch.object(backend.Backend, "call", return_value=installed) as rpc, \
                patch.object(bundle, "cache", side_effect=AssertionError), \
                patch.object(bundle, "verify_cache") as verify_cache, \
                patch.object(candidate_setup, "templates", return_value=templates):
            with self.assertRaisesRegex(DevError, "completed-candidate-setup-required"):
                self.invoke(*command)
            state.atomic(local, state.CANDIDATE_SETUP, {**setup, "stage": "complete"})
            changed = list(command)
            changed[changed.index("18083")] = "18084"
            with self.assertRaisesRegex(DevError, "reopen-requires-original"):
                self.invoke(*changed)
            self.config.write_bytes(encode({**self.ssh, "host": "different.test"}))
            with self.assertRaisesRegex(DevError, "candidate-backend-changed"):
                self.invoke(*command)
            self.config.write_bytes(encode(self.ssh))
            rpc.assert_not_called()
            verify_cache.assert_not_called()
            before = {item: item.read_bytes() for item in local.iterdir()}
            reply = self.invoke(*command)
            self.assertEqual(reply["transactionTemplate"], templates["transactional-aggregate"])
            self.assertEqual(reply["orderDraftTemplate"], templates["order-draft"])
            self.assertEqual(reply["transactionTools"], compiler["directory"])
            self.assertEqual(reply["bundle"], PIN[7:])
            self.assertNotIn("claim", reply)
            verify_cache.assert_called_once_with(self.state / "bundles" / PIN[7:], selected)
            rpc.assert_called_once_with("status", {"candidateSetup": setup["claim"]}, timeout=180)
            for change in ({"bind": "127.0.0.1:18084"}, {"releaseManifestSha256": digest(b"upgrade")},
                           {"compilerManifestSha256": PIN}, {"tools": {**compiler, "hostAbi": HOST_ABI}}):
                rpc.return_value = {**installed, **change}
                with self.subTest(change=change), self.assertRaisesRegex(DevError, "installed-.*-changed"):
                    self.invoke(*command)
            self.assertEqual({item: item.read_bytes() for item in local.iterdir()}, before)
            state.atomic(local, "purged.json", dict(workspace=args.workspace, state="purged"))
            with self.assertRaisesRegex(DevError, "completed-candidate-setup-required"):
                self.invoke(*command)

    def test_missing_ssh_identity_cannot_consume_a_workspace_slot(self):
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        plan = candidate_setup.Plan(self.inputs, self.record, self.ssh, {}, None)
        with patch.object(bundle, "cache") as cache, self.assertRaisesRegex(DevError, "ssh-identity"):
            candidate_setup.install(self.root, args, plan)
        self.assertFalse((self.root / args.workspace).exists())
        cache.assert_not_called()

    def test_existing_workspace_is_not_reconnected_or_overwritten(self):
        args = cli.parser().parse_args(["dev", *map(str, self.setup_args()), "--consent-install"])
        plan = candidate_setup.Plan(self.inputs, self.record, self.ssh, {}, None)
        observer = self.root / args.workspace
        observer.mkdir()
        (observer / "backend.json").write_bytes(b"keep")
        with patch.object(bundle, "cache") as cache, self.assertRaisesRegex(DevError, "new-workspace-required"):
            candidate_setup.install(self.root, args, plan)
        self.assertEqual((observer / "backend.json").read_bytes(), b"keep")
        cache.assert_not_called()

    def test_offline_starter_checksum_failure_leaves_no_output(self):
        arguments = argparse.Namespace(
            backend="ssh", language="c", include_clients=False, developer_run="19", runtime_run="20",
            policies=self.policies, output=self.state)
        fake = self.root / "host-verifier"
        fake.write_bytes(b"test")
        with patch.object(shutil, "which", return_value=str(fake)), \
                patch.object(dev_candidate, "gh", return_value=b"gh version 2.96.0"), \
                patch.object(dev_candidate, "successful_run", side_effect=[
                    catalog(19, bundle.WORKFLOW, ["developer-linux-candidate-", "developer-windows-candidate-",
                                                 "developer-c-transaction-tools-candidate-"]),
                    catalog(20, RUNTIME["workflow"], ["native-runtime-candidate-development-test-"])]), \
                patch.object(dev_candidate, "download"), \
                patch.object(candidate_inputs.Authority, "runtime", side_effect=DevError("bad-runtime-signature")):
            with self.assertRaisesRegex(DevError, "bad-runtime-signature"):
                dev_candidate.prepare(arguments, SOURCE, ("unused", "unused"), b"roots")
        self.assertFalse(self.state.exists())
        self.assertFalse(list(self.root.glob(".lsf-candidate-*")))


class OfflineCandidateReview(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.policies = root / "approved.json"
        self.policies.write_bytes(encode({"developer": DEVELOPER, "runtime": RUNTIME}))
        self.verifier = root / "independent gh"
        self.verifier.write_bytes(b"independent")
        self.directory = root / "moved inputs"
        paths.new_directory(self.directory)
        self.frontend = self.directory / "frontend"
        self.record = dict(schemaVersion="latent.dev.candidate.v1", sourceCommit=SOURCE, version=VERSION,
                           developerRun="10", runtimeRun="11", helperSha256=digest(b"helper"), backend="ssh",
                           language="c", trustedRootSha256=digest(b"roots"), linuxVerifierSha256=digest(b"gh"),
                           bundles={}, releaseManifestSha256=PIN)
        for name, raw in (("trusted_root.jsonl", b"roots"), ("gh-linux", b"gh"),
                          ("developer-policy.json", encode(DEVELOPER)), ("native-policy.json", encode(RUNTIME))):
            paths.write_new(self.directory / name, raw)
        if os.name != "nt":
            (self.directory / "gh-linux").chmod(0o700)
        name = candidate_inputs.workspace_script(sys.platform, "ssh")
        doc = build_dev_candidate.ROOT / "docs/start/development-workspace.md"
        script = build_dev_candidate.workspace_scripts(doc.read_text(encoding="utf-8"))[name]
        self.record.update(dev_candidate.stage_workspace(self.directory, "ssh", script))
        for product in candidate_inputs.selection(sys.platform, "ssh", "c", False):
            self.add_product(product)
        self.pin = digest(encode(self.record))
        paths.write_new(self.directory / "candidate.json", encode(self.record))

    def add_product(self, product):
        root = self.directory / product.directory
        paths.new_directory(root)
        files = {"licenses/LSF.txt": b"terms", "sbom.spdx.json": b"inventory"}
        if product.language:
            files.update({"guest-tools.json": b"tools", "templates.json": b"templates"})
            files.update({f"templates/c/{name}/template.json": name.encode() for name in product.profile.templates})
        else:
            exe = "bin/latent-dev.exe" if os.name == "nt" else "bin/latent-dev"
            files.update({exe: b"frontend", "helper.pyz": b"helper", "bin/_internal/runtime": b"library"})
        archive = product.directory + ".zip"
        with zipfile.ZipFile(root / archive, "x") as output:
            for name, raw in files.items():
                output.writestr(name, raw)
        entry, size = paths.digest_file(root, archive)
        manifest = dict(schemaVersion="latent.dev.bundle.v1", version=VERSION, sourceCommit=SOURCE,
                        target=product.target, hostAbi=TRANSACTION_HOST_ABI if product.language else HOST_ABI,
                        archive=dict(name=archive, sha256=entry, size=size), protocol="latent.dev.protocol.v1",
                        licenses=["licenses/LSF.txt"], sbom="sbom.spdx.json",
                        files=[dict(path=name, sha256=digest(raw), size=len(raw), executable=name.startswith("bin/"))
                               for name, raw in files.items()])
        paths.write_new(root / "developer-bundle.json", encode(manifest))
        entries = {"developer-bundle.json": digest(encode(manifest)), archive: entry}
        checksums = "".join(f"{sha[7:]}  {name}\n" for name, sha in sorted(entries.items()))
        paths.write_new(root / "SHA256SUMS", checksums.encode())
        paths.write_new(root / "attestation.json", b"offline signature fixture")
        self.record["bundles"][product.directory] = entry
        if not product.language:
            bundle.extract(root, manifest, self.frontend)

    def verify(self, *, selection=None, verifier=None, policies=None, runtime=PIN):
        from tools.dev_workflow import candidate_review
        def signature(checksums, proof, policy, trust, independent, identity):
            self.assertEqual(independent, self.verifier)
            self.assertEqual(identity, digest(b"independent"))
            self.assertFalse(trust.is_relative_to(self.directory))
            self.assertEqual(trust.read_bytes(), b"roots")
            self.assertEqual(policy, DEVELOPER)
            self.assertEqual(proof, b"offline signature fixture")
        with patch.object(dev_candidate, "gh", side_effect=AssertionError("unexpected online access")), \
                patch.object(bundle, "verify_inventory", side_effect=signature) as signed, \
                patch.object(candidate_inputs.Authority, "runtime", return_value=runtime) as node:
            result = candidate_review.review(self.directory, selection or self.pin, policies or self.policies,
                                             verifier or self.verifier, SOURCE, b"roots")
            self.assertEqual(signed.call_count, 2)
            node.assert_called_once_with(self.directory / "native", RUNTIME)
            self.assertEqual(result, {**self.record, "selectionSha256": self.pin, "verifiedOffline": True})

    def test_move_rechecks_signed_inventories_without_executing_a_transferred_file(self):
        def snapshot():
            return {p.relative_to(self.directory): p.read_bytes() for p in self.directory.rglob("*") if p.is_file()}
        original = snapshot()
        self.verify()
        self.assertEqual(snapshot(), original)
        for name, expected in (("candidate.json", "candidate-selection-changed"),
                ("developer-policy.json", "different-candidate-policy"), ("gh-linux", "linux-verifier-changed"),
                ("trusted_root.jsonl", "trust-root-changed"), ("frontend/helper.pyz", "cache-changed"),
                ("c-transaction/c-transaction.zip", "archive-digest"),
                (candidate_inputs.workspace_script(sys.platform, "ssh"), "workspace-script-changed")):
            with self.subTest(name=name):
                path = self.directory / name
                path.write_bytes(b"{}")
                try:
                    with self.assertRaisesRegex(DevError, expected):
                        self.verify()
                finally:
                    path.write_bytes(original[Path(name)])
        with self.assertRaisesRegex(DevError, "selected-runtime-changed"):
            self.verify(runtime=digest(b"another release"))
        with self.assertRaisesRegex(DevError, "independent-policy-and-verifier-required"):
            self.verify(verifier=self.directory / "gh-linux")
        with self.assertRaisesRegex(DevError, "independent-policy-and-verifier-required"):
            self.verify(policies=self.directory / "developer-policy.json")

    def test_extra_frontend_files_folders_and_links_are_not_executable_inputs(self):
        inside = self.frontend / "bin/_internal"
        for folder in (False, True):
            with tempfile.TemporaryDirectory(dir=inside) as temporary:
                if not folder:
                    (Path(temporary) / "another").write_bytes(b"extra")
                with self.assertRaisesRegex(DevError, "unexpected-frontend-entry"):
                    self.verify()
        linked = self.directory / "second-link"
        linked.hardlink_to(inside / "runtime")
        with self.assertRaisesRegex(DevError, "single-link-regular-file-required"):
            self.verify()
        linked.unlink()
        if os.name != "nt":
            (inside / "runtime").chmod(0o600)
            with self.assertRaisesRegex(DevError, "frontend-permissions-changed"):
                self.verify()

    def test_transferred_guide_cannot_substitute_a_compiler_client_or_image(self):
        from tools.dev_workflow import candidate_review
        for platform, target, guest, clients, profile in [
                ("win32", "wsl2", "typescript", False, None), ("win32", "devcontainer", "go", True, None),
                ("linux", "client", None, False, None), ("linux", "linux", "dotnet", False, "standard"),
                ("linux", "linux", "typescript", False, "site"), ("win32", "wsl2", "typescript", False, "site")]:
            with self.subTest(target=target):
                roles = candidate_inputs.selection(platform, target, guest, clients, profile=profile)
                value = dict(self.record, backend=target, language=guest, bundles={p.directory: PIN for p in roles})
                if profile:
                    value["profile"] = profile
                if not candidate_inputs.workspace_script(platform, target):
                    value.pop("workspaceScriptSha256")
                if not guest:
                    value.pop("runtimeRun")
                    value.pop("releaseManifestSha256")
                self.assertEqual(candidate_review.products(value, platform), roles)
                if profile == "site":
                    changed = dict(value, profile="standard")
                    with self.assertRaisesRegex(DevError, "different-candidate-bundle-set"):
                        candidate_review.products(changed, platform)
                    with self.assertRaises(DevError):
                        candidate_review.products(dict(value, aggregatePeerSha256=PIN), platform)
                del value["bundles"][roles[0].directory]
                with self.assertRaisesRegex(DevError, "different-candidate-bundle-set"):
                    candidate_review.products(value, platform)
