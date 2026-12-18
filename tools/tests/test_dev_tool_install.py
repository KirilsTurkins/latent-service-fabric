"""Authentication gates, interrupted extraction and private tool selection."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools.dev_workflow import assets, bundle, cleanup, common, paths, state, tool_install
from tools.native_runtime.common import InstallError
from tools.tests.test_dev_contracts import descriptor


@unittest.skipUnless(sys.platform == "linux", "private Linux compiler installation")
class GuestTools(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.guest, self.frontend, self.release = (self.root / name for name in ("guest", "frontend", "release"))
        for directory in (self.guest, self.frontend, self.release):
            paths.new_directory(directory)
        content = {"sdk/bin/tool": b"compiler-test-fixture", "recipe/build.py": b"recipe-test-fixture"}
        inventory = {"schemaVersion": "latent.dev.guest-tools.v1", "language": "rust", "ownerIssue": 544,
            "sourceCommit": "a" * 40, "hostAbi": common.HOST_ABI, "host": "linux-x86_64",
            "files": [{"path": name, "size": len(raw), "sha256": common.digest(raw)} for name, raw in content.items()]}
        inventory["identity"] = common.digest(common.encode(inventory))
        self.inventory = common.encode(inventory)
        content.update({"guest-tools.json": self.inventory, "licenses/license.txt": b"test-license", "sbom.spdx.json": b"{}"})
        archive = self.release / "test-tools.zip"
        with zipfile.ZipFile(archive, "w") as output:
            for name, raw in content.items():
                output.writestr(name, raw)
        self.selected = {"schemaVersion": "latent.dev.bundle.v1", "version": "test", "sourceCommit": "a" * 40,
            "target": "linux-x86_64", "hostAbi": common.HOST_ABI, "protocol": common.PROTOCOL,
            "archive": {"name": archive.name, "size": archive.stat().st_size, "sha256": common.digest(archive.read_bytes())},
            "files": [{"path": name, "size": len(raw), "sha256": common.digest(raw), "executable": name == "sdk/bin/tool"}
                      for name, raw in content.items()], "licenses": ["licenses/license.txt"], "sbom": "sbom.spdx.json"}
        (self.release / "developer-bundle.json").write_bytes(common.encode(self.selected))
        (self.release / "SHA256SUMS").write_bytes(b"checksums-test-fixture")
        (self.release / "attestation.json").write_bytes(b"attestation-test-fixture")
        self.policy = {"schemaVersion": "latent.native-publisher-policy.v1", "repository": bundle.REPOSITORY,
            "workflow": bundle.WORKFLOW, "sourceRef": "refs/heads/feat/test", "sourceCommit": "a" * 40,
            "version": "test", "purpose": "candidate"}
        (self.root / "policy.json").write_bytes(common.encode(self.policy))
        (self.root / "roots.jsonl").write_bytes(b"roots-test-fixture")
        (self.root / "gh").write_bytes(b"verifier-test-fixture")
        self.value = {"schemaVersion": "latent.dev.tool-inputs.v1", "bundleDirectory": str(self.release),
            "version": "test", "language": "rust", "publisherPolicy": str(self.root / "policy.json"),
            "trustedRoot": str(self.root / "roots.jsonl"), "verifier": str(self.root / "gh"),
            "verifierSha256": common.digest(b"verifier-test-fixture"), "allowCandidate": True, "consent": True}
        self.operations = []
        outer = self
        class Connection:
            def call(self, operation, arguments, **_options):
                outer.operations.append(operation)
                if operation == "install-tools":
                    return tool_install.install(outer.guest, arguments)
                return assets.receive(outer.guest, operation, arguments)
        self.connection = Connection()

    def install(self, **changes):
        # Authentication's process execution is substituted only in these focused
        # lifecycle tests. It is not publisher or packaged-host qualification.
        with patch.object(bundle, "authenticate", return_value=self.selected) as authenticated:
            result = tool_install.inputs(self.frontend, self.connection, {**self.value, **changes})
            authenticated.assert_called_once()
            return result

    def test_reopen_checks_the_installed_payload_and_owner_without_repair(self):
        selected = self.install()
        operations = list(self.operations)
        actual, manifest = tool_install.inspect(self.guest)
        self.assertEqual((actual, manifest), (selected, common.digest(common.encode(self.selected))))
        self.assertEqual(self.operations, operations)
        payload = Path(selected["directory"])
        compiler = payload / "sdk/bin/tool"
        original = compiler.read_bytes()
        compiler.write_bytes(b"edited")
        with self.assertRaisesRegex(common.DevError, "verified-bundle-cache-changed"):
            tool_install.inspect(self.guest)
        self.assertEqual(compiler.read_bytes(), b"edited")
        compiler.write_bytes(original)
        slot = payload.parent
        owner = state.load(slot, "owner.json")
        state.atomic(slot, "owner.json", dict(owner, state="extracting"))
        with self.assertRaisesRegex(common.DevError, "guest-tool-install-owner"):
            tool_install.inspect(self.guest)
        state.atomic(self.guest, "tool-selection.json", dict(selected, directory="/other" + str(payload)))
        with self.assertRaisesRegex(common.DevError, "installed-compiler-directory-changed"):
            tool_install.inspect(self.guest)

    def test_install_reuse_exact_pins_and_purge_preserves_source(self):
        result = self.install()
        self.assertEqual(self.install(), result)
        self.assertEqual(state.load(self.frontend, "tool-selection.json"), result)
        self.assertEqual((Path(result["directory"]) / "sdk/bin/tool").stat().st_mode & 0o777, 0o700)
        value = descriptor()
        value["build"]["inventory"] = {"path": "guest-tools.json", "sha256": common.digest(self.inventory)}
        self.assertEqual(tool_install.selected_root(self.frontend, value), result["directory"])
        value["template"]["revision"] = "b" * 40
        with self.assertRaisesRegex(common.DevError, "do-not-match-project"):
            tool_install.selected_root(self.frontend, value)
        tool_install.purge(self.guest)
        self.assertFalse((self.guest / "tools").exists())
        self.assertTrue((self.release / "test-tools.zip").exists())

    def test_rejected_authentication_never_extracts_or_selects_tools(self):
        with patch.object(bundle, "authenticate", side_effect=common.DevError("publisher-rejected")):
            with self.assertRaisesRegex(common.DevError, "publisher-rejected"):
                tool_install.inputs(self.frontend, self.connection, self.value)
        self.assertFalse((self.guest / "tools").exists())
        self.assertFalse((self.frontend / "tool-selection.json").exists())

    def test_changed_completed_payload_is_rejected_and_not_implicitly_repaired(self):
        result = self.install()
        path = Path(result["directory"]) / "sdk/bin/tool"
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(common.DevError, "cache-changed"):
            self.install(resume=True)
        self.assertEqual(path.read_bytes(), b"changed")

    def test_interrupted_extraction_requires_explicit_resume_and_reauthentication(self):
        original = bundle.extract
        def interrupted(source, selected, destination, **_options):
            paths.new_directory(destination)
            paths.write_new(destination / "partial", b"partial")
            raise KeyboardInterrupt()
        with patch.object(bundle, "extract", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            self.install()
        self.assertFalse((self.frontend / "tool-selection.json").exists())
        with self.assertRaisesRegex(common.DevError, "explicit-resume"):
            self.install()
        result = self.install(resume=True)
        self.assertFalse((Path(result["directory"]) / "partial").exists())
        self.assertEqual(bundle.extract, original)

    def test_wrong_version_or_verifier_rejected_before_transfer(self):
        for change in ({"version": "wrong"}, {"verifierSha256": "sha256:" + "0" * 64}, {"consent": False}):
            with self.assertRaises(common.DevError):
                self.install(**change)
            self.assertEqual(self.operations, [])

    def test_wrong_profile_is_rejected_before_transfer_and_after_authentication(self):
        for abi in (common.TRANSACTION_HOST_ABI, "unknown"):
            with self.assertRaises(common.DevError):
                self.install(hostAbi=abi)
            self.assertEqual(self.operations, [])
        self.selected["hostAbi"] = common.TRANSACTION_HOST_ABI
        with self.assertRaisesRegex(common.DevError, "guest-tool-authenticated-abi-mismatch"):
            self.install(hostAbi=common.HOST_ABI)
        self.assertFalse((self.guest / "tools").exists())
        self.assertFalse((self.frontend / "tool-selection.json").exists())

    def test_default_and_explicit_stateless_profile_agree(self):
        self.assertEqual(self.install(), self.install(hostAbi=common.HOST_ABI))

    def _attempt(self):
        self.guest = state.workspace(self.root, "test-restart", create=True)
        paths.new_directory(self.guest / "builds")
        slot = self.guest / "builds" / ("b" * 32)
        paths.new_directory(slot)
        pin = common.digest(b"project")
        state.atomic(slot, "attempt.json", dict(id=slot.name, key=pin, source=pin, recipe=pin, state="complete"))
        paths.new_directory(slot / "source")
        paths.write_new(slot / "source" / "object.o", b"compiler output")
        return slot

    def _purge(self):
        return cleanup.purge(self.guest, self.guest.name, self.guest.name)

    def _interrupt(self, filename):
        unlink = os.unlink

        def stop(name, **kwargs):
            unlink(name, **kwargs)
            if name == filename:
                raise InterruptedError("lost controller")

        with patch.object(os, "unlink", side_effect=stop), self.assertRaises(InterruptedError):
            self._purge()
        self.assertTrue(state.purge_pending(self.guest))
        self.assertFalse(state.helper_purged(self.guest))

    def test_interrupted_purge_preserves_build_owner_and_only_allows_confirmed_completion(self):
        from tools.dev_workflow import helper
        slot = self._attempt()
        installed = self.install()
        self._interrupt("object.o")
        self.assertTrue((slot / "attempt.json").is_file())
        self.assertTrue(Path(installed["directory"]).is_dir())
        with patch.object(helper, "root_directory", return_value=self.root):
            request = dict(workspace=self.guest.name, operation="status", arguments={})
            self.assertTrue(helper.dispatch(request)["workflow"]["purgePending"])
            for operation in ("up", "install", "build"):
                with self.subTest(operation=operation), self.assertRaisesRegex(common.DevError, "purge-pending"):
                    helper.dispatch(dict(request, operation=operation))
        with self.assertRaisesRegex(common.DevError, "confirm-exact"):
            cleanup.purge(self.guest, self.guest.name, "test-other")
        result = self._purge()
        self.assertEqual(result["state"], "purged")
        self.assertFalse(state.purge_pending(self.guest))
        self.assertFalse(slot.exists())
        self.assertFalse(Path(installed["directory"]).exists())
        self.assertEqual(self._purge()["state"], "purged")

    def test_last_receipt_interruption_can_only_retire_the_recorded_empty_directory(self):
        slot = self._attempt()
        self._interrupt("attempt.json")
        self.assertEqual(list(slot.iterdir()), [])
        displaced = self.root / "original"
        slot.rename(displaced)
        paths.new_directory(slot)
        with self.assertRaisesRegex(common.DevError, "purge-slot-replaced"):
            self._purge()
        slot.rmdir()
        displaced.rename(slot)
        paths.write_new(slot / "foreign", b"keep")
        with self.assertRaises((common.DevError, OSError)):
            self._purge()
        self.assertEqual((slot / "foreign").read_bytes(), b"keep")
        (slot / "foreign").unlink()
        self.assertEqual(self._purge()["state"], "purged")

    def test_purge_rechecks_compiler_slot_receipt_and_rejects_an_unrecorded_cache(self):
        slot = self._attempt()
        installed = self.install()
        owner = Path(installed["directory"]).parent
        original = state.load(owner, "owner.json")
        self._interrupt("object.o")
        state.atomic(owner, "owner.json", dict(original, state="extracting"))
        with self.assertRaisesRegex(common.DevError, "purge-slot-owner-changed"):
            self._purge()
        self.assertTrue((slot / "attempt.json").exists())
        state.atomic(owner, "owner.json", original)
        paths.new_directory(self.guest / "captures")
        with self.assertRaisesRegex(common.DevError, "purge-unrecorded-cache"):
            self._purge()
        (self.guest / "captures").rmdir()
        self.assertEqual(self._purge()["state"], "purged")

    def _peer(self):
        from tools.dev_workflow import aggregate_peer as peer
        self.guest = state.workspace(self.root, "test-aggregate", create=True)
        directory = self.guest / peer.DIRECTORY
        paths.new_directory(directory)
        paths.new_directory(directory / "tls")
        for name in peer.FIXED:
            paths.write_new(directory / name, b"private fixture")
        state.atomic(self.guest, peer.OWNER, {"purpose": "disposable-aggregate", "phase": "configured",
            "workspace": self.guest.name, **peer._identity(directory), "files": peer._fixed(directory)})
        return directory

    def test_interrupted_peer_removal_accepts_only_original_remaining_entries(self):
        directory = self._peer()
        self._interrupt("nats-server")
        self.assertFalse((directory / "nats-server").exists())
        self.assertNotIn(b"private fixture", (self.guest / state.CACHE_PURGE).read_bytes())
        # A known name alone must not authorize a new file.
        paths.write_new(directory / "nats-server", b"private fixture")
        with self.assertRaisesRegex(common.DevError, "aggregate-peer-changed-before-purge"):
            self._purge()
        self.assertTrue((directory / "nats-server").is_file())
        (directory / "nats-server").unlink()
        result = self._purge()
        self.assertEqual(result["fixtureDirectoriesRemoved"], [directory.name])
        self.assertFalse(directory.exists())
        self.assertTrue(state.helper_purged(self.guest))

    def test_peer_owner_survives_until_its_directory_is_gone_and_can_resume(self):
        from tools.dev_workflow import aggregate_peer as peer
        directory = self._peer()
        owner = state.load(self.guest, peer.OWNER)
        unlink = os.unlink

        def stop_before_owner(name, **options):
            if name == peer.OWNER:
                raise InterruptedError("lost confirmation")
            unlink(name, **options)

        with patch.object(os, "unlink", side_effect=stop_before_owner), self.assertRaises(InterruptedError):
            self._purge()
        self.assertFalse(directory.exists())
        self.assertTrue(state.purge_pending(self.guest))
        state.atomic(self.guest, peer.OWNER, {**owner, "workspace": "test-other"})
        with self.assertRaisesRegex(common.DevError, "aggregate-peer-owner"):
            self._purge()
        state.atomic(self.guest, peer.OWNER, owner)
        self.assertEqual(self._purge()["fixtureDirectoriesRemoved"], [directory.name])
        self.assertFalse((self.guest / peer.OWNER).exists())
        self.assertTrue(state.helper_purged(self.guest))

    def test_new_fixture_is_not_adopted_after_native_cleanup_has_started(self):
        directory = self._peer()
        self._interrupt("nats-server")
        unexpected = self.guest / "http-fixture-private"
        paths.new_directory(unexpected)
        paths.write_new(unexpected / "authorization", b"foreign")
        with self.assertRaisesRegex(common.DevError, "purge-unrecorded-fixture"):
            self._purge()
        self.assertTrue(directory.is_dir())
        self.assertEqual((unexpected / "authorization").read_bytes(), b"foreign")

    def test_interruption_after_lifecycle_write_keeps_workspace_slot_occupied(self):
        self._attempt()
        unlink = os.unlink

        def stop(name, **kwargs):
            if name == state.CACHE_PURGE:
                raise InterruptedError("lost confirmation")
            return unlink(name, **kwargs)

        with patch.object(os, "unlink", side_effect=stop), self.assertRaises(InterruptedError):
            self._purge()
        self.assertTrue(state.purge_pending(self.guest))
        self.assertFalse(state.helper_purged(self.guest))
        self.assertTrue(state._occupies_slot(self.guest))
        self.assertEqual(self._purge()["state"], "purged")
        self.assertFalse(state._occupies_slot(self.guest))

    def test_unreaped_build_blocks_purge_before_any_owner_is_retired(self):
        slot = self._attempt()
        record = state.load(slot, "attempt.json")
        for status in ("running", "uncertain"):
            state.atomic(slot, "attempt.json", dict(record, state=status))
            with self.assertRaisesRegex(common.DevError, "cleanup-unconfirmed"):
                self._purge()
            self.assertFalse(state.purge_pending(self.guest))
            self.assertTrue((slot / "source" / "object.o").is_file())

    def test_no_cache_intent_on_preflight_failure_and_no_adoption_of_empty_slots(self):
        slot = self._attempt()
        outside = self.root / "outside"
        paths.write_new(outside, b"private")
        linked = slot / "source" / "link"
        os.link(outside, linked)
        with self.assertRaisesRegex(InstallError, "purge-hardlink-outside-owned-root"):
            self._purge()
        self.assertFalse(state.purge_pending(self.guest))
        linked.unlink()
        (slot / "source" / "object.o").unlink()
        (slot / "source").rmdir()
        (slot / "attempt.json").unlink()
        with self.assertRaises((common.DevError, OSError)):
            self._purge()
        self.assertTrue(slot.exists())
        self.assertEqual(outside.read_bytes(), b"private")

    def test_unsafe_partial_payload_cannot_be_followed_or_purged(self):
        result = self.install()
        slot = Path(result["directory"]).parent
        owner = state.load(slot, "owner.json")
        state.atomic(slot, "owner.json", {**owner, "state": "extracting"})
        outside = self.root / "unrelated"
        paths.new_directory(outside)
        paths.write_new(outside / "keep", b"unrelated")
        (slot / "payload/escape").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(InstallError, "purge-unexpected-file-type"):
            self.install(resume=True)
        with self.assertRaisesRegex(InstallError, "purge-unexpected-file-type"):
            tool_install.purge(self.guest)
        self.assertEqual((outside / "keep").read_bytes(), b"unrelated")


if __name__ == "__main__":
    unittest.main()
