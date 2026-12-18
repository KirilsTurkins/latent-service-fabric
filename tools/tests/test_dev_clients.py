"""Cross-product and tamper controls for the external SDK developer path."""
from __future__ import annotations

import copy
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest

from tools import build_dev_clients as builder, dev_distribution
from tools.dev_workflow import bundle, cli, external_client as client, installed_runtime
from tools.dev_workflow.common import DevError, HOST_ABI, TRANSACTION_HOST_ABI, decode, digest, encode
from tools.native_runtime import verify
from tools.tests.test_native_runtime import fixture


class ClientSelection(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        source = self.root / "source"
        self.runtime, _ = fixture()
        self.contract = (builder.ROOT / client.CONTRACT).read_bytes()
        builder.put(source, client.CONTRACT, self.contract)
        dev_distribution.project_notices(builder.ROOT, source / "licenses")
        builder.put(source, "sbom.spdx.json", b"{}")
        for name in client.LANGUAGES:
            builder.put(source, f"clients/{name}/sdk.txt", name.encode())
        builder.put(source, "bin/lsf-client-query", b"fixture")
        entries = builder.inventory(source)
        index = {"schemaVersion": "latent.dev.external-clients.v1", "sourceCommit": "2" * 40, "version": "0.1.0-test.2",
                 "profile": client.contract(self.contract), "clients": {lang: digest(encode(client.inventory(entries, lang)))
                         for lang in client.LANGUAGES}}
        builder.put(source, client.INDEX, encode(index))
        self.pin = digest(encode(index))
        self.release = self.root / "release.json"
        self.runtime["engine"]["transactionState"] = {
            "hostAbiProfile": verify.TRANSACTION_ABI, "hostAbiDigest": index["profile"]["hostAbiDigest"],
            "abiFileSha256": "b" * 64, "store": {**verify.TRANSACTION_STORE, "engineVersion": "5.0.1"}}
        self.runtime["files"].extend({"path": name, "size": 1, "sha256": "b" * 64, "mode": 0o644}
            for name in sorted(verify.TRANSACTION_SCHEMAS | {verify.TRANSACTION_ABI_PATH}))
        self.runtime["files"].append({"path": client.CONTRACT, "size": len(self.contract),
                                      "sha256": digest(self.contract)[7:], "mode": 0o644})
        self.release.write_bytes(encode(self.runtime))
        candidate = self.root / "candidate"
        self.manifest = dev_distribution.assemble(source, candidate, commit=index["sourceCommit"],
            target="linux-x86_64", epoch=1, version=index["version"], executables={"bin/lsf-client-query"},
            host_abi=TRANSACTION_HOST_ABI)
        self.state = self.root / "state"
        self.bundle = self.manifest["archive"]["sha256"][7:]
        self.cache = self.state / "bundles" / self.bundle
        self.cache.parent.mkdir(mode=0o700, parents=True)
        self.state.chmod(0o700)
        bundle.extract(candidate, self.manifest, self.cache)

    def install(self, name="go", pin=None, expected=None):
        args = cli.parser().parse_args(["--state-root", str(self.state), "dev", "client", str(self.root / name),
            "--language", name, "--bundle", self.bundle, "--index-sha256", pin or self.pin, "--runtime-manifest",
            str(self.release), "--runtime-sha256", expected or digest(self.release.read_bytes())])
        return cli.dispatch(args)

    def download(self):
        from tools.tests.test_dev_candidate import DEVELOPER
        inputs = self.root / "download"
        inputs.mkdir(mode=0o700)
        (self.root / "candidate").rename(inputs / "clients")
        (inputs / "clients/attestation.json").write_bytes(b"fixture")
        (inputs / "trusted_root.jsonl").write_bytes(b"roots")
        (inputs / "gh-linux").write_bytes(b"cli")
        (inputs / "gh-linux").chmod(0o700)
        policy = dict(DEVELOPER, sourceCommit=self.manifest["sourceCommit"], version=self.manifest["version"])
        (inputs / "developer-policy.json").write_bytes(encode(policy))
        receipt = dict(schemaVersion="latent.dev.candidate.v1", sourceCommit=policy["sourceCommit"],
                       version=policy["version"], backend="client", language=None, developerRun="10",
                       trustedRootSha256=digest(b"roots"), linuxVerifierSha256=digest(b"cli"),
                       helperSha256=digest(b"helper"), bundles={"linux": digest(b"frontend"),
                       "clients": self.manifest["archive"]["sha256"]})
        (inputs / "candidate.json").write_bytes(encode(receipt))
        return inputs, digest(encode(receipt))

    def download_args(self, inputs, pin, language="rust", *, workspace=False):
        runtime = ["--workspace", "selected"] if workspace else ["--runtime-manifest", str(self.release)]
        state = self.state if workspace else self.root / "absent"
        return cli.parser().parse_args(["--state-root", str(state), "dev", "client", str(self.root / language),
            "--language", language, "--inputs", str(inputs), "--selection-sha256", pin, *runtime,
            "--runtime-sha256", digest(self.release.read_bytes())])

    def test_client_download_checks_each_sdk_without_guest_tools_or_persistent_state(self):
        from unittest.mock import patch
        inputs, pin = self.download()

        def snapshot():
            return {p.relative_to(inputs): p.read_bytes() for p in inputs.rglob("*") if p.is_file()}

        before = snapshot()
        with patch.object(bundle, "verify_inventory") as verify_signature:
            for language in client.LANGUAGES:
                args = self.download_args(inputs, pin, language)
                target = self.root / language
                if sys.platform == "linux":
                    receipt = cli.dispatch(args)
                    self.assertEqual(receipt["language"], language)
                    self.assertEqual(receipt["indexSha256"], self.pin)
                    self.assertEqual(receipt["bundle"], "sha256:" + self.bundle)
                    self.assertEqual(receipt, decode((target / "client-selection.json").read_bytes()))
                    self.assertEqual([p.name for p in (target / "clients").iterdir()], [language])
                else:
                    with self.assertRaisesRegex(DevError, "client-download-needs-linux-frontend"):
                        cli.dispatch(args)
                    self.assertFalse(target.exists())
            self.assertEqual(verify_signature.call_count, len(client.LANGUAGES) if sys.platform == "linux" else 0)
        self.assertEqual(snapshot(), before)
        self.assertFalse((self.root / "absent").exists())

    def test_verify_download_before_opening_workspace_and_check_installed_profile(self):
        from unittest.mock import patch
        inputs, pin = self.download()
        args = self.download_args(inputs, pin, workspace=True)
        if sys.platform == "linux":
            self.check_workspace_download(args, inputs, pin)
        else:
            with patch.object(cli, "_backend") as backend, patch.object(bundle, "verify_inventory") as signatures:
                with self.assertRaisesRegex(DevError, "client-download-needs-linux-frontend"):
                    cli.dispatch(args)
                backend.assert_not_called()
                signatures.assert_not_called()
                self.assertFalse(args.destination.exists())
                self.assertFalse((self.root / "absent").exists())

    def check_workspace_download(self, args, inputs, pin):
        from unittest.mock import Mock, patch
        connection = Mock()
        profile = client.contract(self.contract)
        runtime = client.runtime_profile(self.release, args.runtime_sha256, profile)
        connection.call.return_value = {"profile": profile, "runtime": runtime}
        with patch.object(cli, "_backend", return_value=(self.state, connection)) as backend, \
                patch.object(bundle, "verify_inventory") as signatures:
            args.selection_sha256 = digest(b"wrong")
            with self.assertRaisesRegex(DevError, "candidate-selection-changed"):
                cli.dispatch(args)
            args.selection_sha256 = pin
            args.index_sha256 = self.pin
            with self.assertRaisesRegex(DevError, "selection-instead-of-index"):
                cli.dispatch(args)
            args.index_sha256 = None
            for name, why in [("trusted_root.jsonl", "trust-root-changed"), ("gh-linux", "linux-verifier-changed"),
                              ("developer-policy.json", "candidate-policy-changed")]:
                path = inputs / name
                original = path.read_bytes()
                changed = encode(dict(decode(original), sourceCommit="0" * 40)) if name.endswith(".json") else b"other"
                path.write_bytes(changed)
                with self.assertRaisesRegex(DevError, why):
                    cli.dispatch(args)
                path.write_bytes(original)
            signatures.assert_not_called()
            args.destination = inputs / "new"
            with self.assertRaisesRegex(DevError, "outside-inputs"):
                cli.dispatch(args)
            args.destination = self.root / "rust"
            signatures.side_effect = DevError("signature-rejected")
            with self.assertRaisesRegex(DevError, "signature-rejected"):
                cli.dispatch(args)
            self.assertFalse(args.destination.exists())
            backend.assert_not_called()
            signatures.side_effect = None
            args.runtime_sha256 = self.pin
            with self.assertRaisesRegex(DevError, "manifest-changed"):
                cli.dispatch(args)
            self.assertFalse(args.destination.exists())
            args.runtime_sha256 = runtime["manifestSha256"]
            result = cli.dispatch(args)
            self.assertEqual(result["runtime"], runtime)
            connection.call.assert_called_with("doctor", {"transactionClient": True}, timeout=90)
            self.assertEqual(connection.call.call_count, 2)

    def test_clean_host_schedule_uses_the_installed_manifest_and_exact_client_run(self):
        from types import SimpleNamespace
        from tools.dev_packaged_process import ProbeFailure
        from tools.dev_packaged_transaction import external_clients

        version = self.manifest["version"]
        source = self.manifest["sourceCommit"]
        runtime, _ = fixture(version)
        runtime.update(sourceCommit=source, engine=self.runtime["engine"], files=self.runtime["files"])
        self.release.write_bytes(encode(runtime))
        config = {"sourceCommit": source, "version": version,
                  "artifacts": {"native": self.root, "clients": self.root / "candidate"}}
        installed = {"schemaVersion": "latent.native-install-result.v1", "sourceCommit": source, "version": version,
                     "archiveSha256": "sha256:" + runtime["archive"]["sha256"],
                     "releaseManifestSha256": digest(self.release.read_bytes())}

        def call(*arguments, rejection=None):
            args = cli.parser().parse_args(["--state-root", str(self.state), "dev", *map(str, arguments)])
            if rejection is None:
                return cli.dispatch(args)
            with self.assertRaises(DevError) as failure:
                cli.dispatch(args)
            self.assertIn(failure.exception.code, rejection)

        def acquire(api, cfg, directory, target):
            self.assertEqual(directory, config["artifacts"]["clients"])
            return {"sourceCommit": source, "target": target, "purpose": "candidate",
                    "bundle": self.bundle, "clientIndexSha256": self.pin}

        api = SimpleNamespace(state=self.state, root=self.root, call=call)
        with self.assertRaisesRegex(ProbeFailure, "client-native-installation"):
            external_clients(api, config, dict(installed, releaseManifestSha256=self.pin), acquire)
        self.assertFalse(any(self.root.glob("external-*")))
        observed = external_clients(api, config, installed, acquire)
        self.assertFalse(observed["execution"])
        self.assertEqual(set(observed["clients"]), set(client.LANGUAGES))

    def test_client_inventory_scopes_the_license_to_first_party_packages(self):
        payload = self.root / "inventory"
        builder.include(payload, builder.ROOT / "sdk/c", "dependencies.lock.json", "clients/c/dependencies.lock.json")
        vendor = "crates/vendor/bytes/Cargo.toml"
        builder.include(payload, builder.ROOT, vendor, "clients/rust/" + vendor)
        project = tomllib.loads((builder.ROOT / "Cargo.toml").read_text())["workspace"]["package"]
        report = builder.sbom(payload, "a" * 40, project, 0, {"go": "go1.27.5", "protobuf": "fixture"})
        terms = {item["name"]: item["licenseDeclared"] for item in report["packages"]}
        self.assertEqual({name for name, value in terms.items() if value == "Elastic-2.0"},
                         {"client-" + language for language in client.LANGUAGES})
        self.assertEqual(terms["query-protobuf"], "BSD-3-Clause")
        self.assertEqual(terms["query-go"], "BSD-3-Clause")
        self.assertEqual(terms["bytes"], "MIT")
        self.assertEqual(terms["nghttp2"], "NOASSERTION")
        self.assertEqual(terms["nanopb"], "NOASSERTION")
        self.assertEqual(report["dataLicense"], "CC0-1.0")

    def test_select_each_language_and_keep_runtime_identity_separate(self):
        for name in client.LANGUAGES:
            result = self.install(name)
            folder = self.root / name
            self.assertEqual(result, decode((folder / "client-selection.json").read_bytes()))
            self.assertNotEqual(result["sourceCommit"], result["runtime"]["sourceCommit"])
            self.assertEqual(list((folder / "clients").iterdir()), [folder / "clients" / name])
            self.assertEqual((folder / "clients" / name / "sdk.txt").read_text(), name)
            with self.assertRaisesRegex(DevError, "fresh-client-destination"):
                self.install(name)

    def test_workspace_selection_matches_independent_native_digest_before_materialization(self):
        from unittest.mock import Mock, patch
        manifest = digest(self.release.read_bytes())
        entries = {item["name"]: item["sha256"] for item in (self.runtime["archive"], self.runtime["bootstrap"])}
        entries["release.json"] = manifest[7:]
        inventory = "".join(f"{entries[name]}  {name}\n" for name in sorted(entries)).encode("ascii")
        proof = {"checksumsSha256": digest(inventory)[7:], "method": "github-artifact-attestation",
                 "githubHostedRunnerRequired": True}
        self.assertEqual(installed_runtime.installed_manifest_digest(self.runtime, proof), manifest)
        for changed in (dict(self.runtime, sourceCommit="0" * 40), dict(self.runtime, version="1.0.0")):
            with self.assertRaisesRegex(DevError, "inventory-mismatch"):
                installed_runtime.installed_manifest_digest(changed, proof)
        for change in ({"checksumsSha256": "0" * 64}, {"method": "unverified"}, {"githubHostedRunnerRequired": False}):
            with self.assertRaisesRegex(DevError, "inventory-mismatch"):
                installed_runtime.installed_manifest_digest(self.runtime, {**proof, **change})
        target = self.root / "client"
        base = ["--state-root", str(self.state), "dev", "client", str(target), "--language", "go",
                "--bundle", self.bundle, "--index-sha256", self.pin]
        profile = client.contract(self.contract)
        runtime = client.runtime_profile(self.release, manifest, profile)
        connection = Mock()
        connection.call.return_value = {"profile": profile, "runtime": runtime}
        with patch.object(cli, "_backend", return_value=(self.state, connection)):
            with self.assertRaisesRegex(DevError, "digest-required"):
                cli.dispatch(cli.parser().parse_args([*base, "--runtime-manifest", str(self.release)]))
            connection.call.assert_not_called()
            self.release.unlink()
            args = cli.parser().parse_args([*base, "--workspace", "selected", "--runtime-sha256", self.pin])
            with self.assertRaisesRegex(DevError, "manifest-changed"):
                cli.dispatch(args)
            connection.call.assert_called_once_with("doctor", {"transactionClient": True}, timeout=90)
            self.assertFalse(target.exists())
            args.runtime_sha256 = None
            for changed in ({"runtime": dict(runtime, sourceCommit="bad")},
                            {"profile": dict(profile, contractSha256=digest(b"foreign"))},
                            {"runtime": dict(runtime, token="unexpected")},
                            {"runtime": dict(runtime, manifestSha256="invalid")}):
                connection.call.return_value = {"profile": profile, "runtime": runtime, **changed}
                with self.assertRaises(DevError):
                    cli.dispatch(args)
                self.assertFalse(target.exists())
            connection.call.return_value = {"profile": profile, "runtime": runtime}
            result = cli.dispatch(args)
            self.assertEqual(result["runtime"], runtime)
            self.assertEqual(result, decode((target / "client-selection.json").read_bytes()))

    def test_wrong_abi_old_node_changed_profile_and_wrong_target_refuse_before_output(self):
        for case in ("abi", "missing", "contract", "wire", "target"):
            doc = copy.deepcopy(self.runtime)
            if case == "abi":
                doc["engine"]["transactionState"]["hostAbiDigest"] = "sha256:" + "a" * 64
            elif case == "missing":
                del doc["engine"]["transactionState"]
            elif case == "contract":
                doc["files"].pop()
            elif case == "wire":
                doc["files"][-1]["sha256"] = "a" * 64
            else:
                doc["target"] = "windows-x86_64"
            self.release.write_bytes(encode(doc))
            with self.subTest(case=case), self.assertRaises(DevError):
                self.install()
            self.assertFalse((self.root / "go").exists())

    def test_wrong_pins_and_substituted_library_cannot_publish(self):
        with self.assertRaisesRegex(DevError, "client-index-pin-mismatch"):
            self.install(pin="sha256:" + "f" * 64)
        with self.assertRaisesRegex(DevError, "runtime-manifest-changed"):
            self.install(expected="sha256:" + "f" * 64)
        file = self.cache / "clients/go/sdk.txt"
        file.write_bytes(b"xx")
        with self.assertRaisesRegex(DevError, "external-client-cache-changed"):
            self.install()
        for row in self.manifest["files"]:
            if row["path"] == "clients/go/sdk.txt":
                row["sha256"] = digest(b"xx")
        (self.cache / "verified-bundle.json").write_bytes(encode(self.manifest))
        with self.assertRaisesRegex(DevError, "client-inventory-changed"):
            self.install()
        self.assertFalse((self.root / "go").exists())
        self.assertFalse(list(self.root.glob(".client-*")))

    def test_guest_tooling_and_stateless_manifests_cannot_claim_client_bundle(self):
        for case in ("guest", "abi", "executable"):
            doc = copy.deepcopy(self.manifest)
            if case == "guest":
                doc["files"].append(dict(doc["files"][0], path="guest-tools.json"))
            elif case == "executable":
                next(f for f in doc["files"] if f["path"].startswith("clients/"))["executable"] = True
            else:
                doc["hostAbi"] = HOST_ABI
            with self.subTest(case=case), self.assertRaises(DevError):
                bundle.manifest(doc, target=doc["target"], commit=doc["sourceCommit"], version=doc["version"])

    def test_no_silent_stateless_or_partial_operation_fallback(self):
        for field in [*client.PROFILE, "operations"]:
            model = decode(self.contract)
            model[field] = model[field][:-1]
            with self.subTest(field=field), self.assertRaises(DevError):
                client.contract(encode(model))
