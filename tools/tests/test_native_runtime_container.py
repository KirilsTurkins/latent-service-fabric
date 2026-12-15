"""Stateful local container qualification and stopped backup boundaries."""
import json
from pathlib import Path
import unittest

from tools.container_runtime import qualification_counter as qualification


class CounterQualification(unittest.TestCase):
    def test_refusal_must_be_the_owner_lock_and_not_an_unrelated_start_failure(self):
        expected = {"schemaVersion": "latent.container-failure.v1", "ready": False, "stage": "preflight",
                    "reason": "container-state-is-owned-stop-the-existing-node"}
        qualification.verify_exclusion(json.dumps(expected))
        for changed in ({"reason": "native-engine-identity-mismatch"}, {"ready": True}, {"stage": "start"}):
            with self.assertRaises(RuntimeError):
                qualification.verify_exclusion(json.dumps(dict(expected, **changed)))

    def test_exactly_one_clean_owner_report_is_required_in_addition_to_the_exit_status(self):
        stopped = {"schemaVersion": "latent.standalone.status.v1", "event": "stopped", "clean": True,
                   "report": {"clean": True}}
        line = json.dumps(stopped).encode()
        qualification.verify_stop(b"0", line)
        for status, logs in [(b"137", line), (b"0", b""), (b"0", line + b"\n" + line),
                             (b"0", json.dumps(dict(stopped, report={"clean": False})).encode())]:
            with self.assertRaises(RuntimeError):
                qualification.verify_stop(status, logs)

    def test_subpath_must_not_reseed_the_controller_owned_volume_from_the_image(self):
        flags = qualification.mount("copy", "/etc/lsf", "restored/config", readonly=True)
        self.assertIn("volume-nocopy,volume-subpath=restored/config,readonly", flags[1])

    def test_controller_cannot_select_an_arbitrary_base_or_dockerfile_instruction(self):
        for name in ("ubuntu", "lsf-test-image\nUSER 0:0", "lsf-../../other"):
            with self.assertRaisesRegex(ValueError, "runtime-name"):
                qualification.controller_context(Path("unused"), name, None)


class StorageProfile(unittest.TestCase):
    def setUp(self):
        from tools.container_runtime import storage
        self.storage = storage
        self.node = {"dataDirectory": "/var/lib/lsf", "state": {"checkpointRoot": "/var/lib/lsf/state-checkpoint"}}
        self.roots = {"data/state": {"kind": "directory", "mode": 0o700},
                      "data/state-checkpoint": {"kind": "directory", "mode": 0o700},
                      "data/state/transaction-state.redb": {"kind": "file", "size": 1}}

    def test_stateless_installation_can_only_omit_state_if_the_relevant_roots_are_absent(self):
        node = {"dataDirectory": "/var/lib/lsf"}
        self.storage.validate_storage_profile(node, {})
        for key in ("data/state", "data/state-checkpoint"):
            with self.assertRaisesRegex(self.storage.InstallError, "existing-transaction-storage"):
                self.storage.validate_storage_profile(node, {key: self.roots[key]})

    def test_missing_empty_or_unmanaged_storage_is_not_a_complete_backup(self):
        self.storage.validate_storage_profile(self.node, self.roots)
        for key in self.roots:
            for replacement in (None, {"kind": "directory", "mode": 0o755}, {"kind": "file", "size": 0}):
                rows = self.roots.copy()
                if replacement:
                    rows[key] = replacement
                else:
                    del rows[key]
                with self.assertRaises(self.storage.InstallError):
                    self.storage.validate_storage_profile(self.node, rows)
        for node in [dict(self.node, state={"checkpointRoot": "/var/cache/lsf/other"}),
                     dict(self.node, state={}), dict(self.node, dataDirectory="/other")]:
            with self.assertRaises(self.storage.InstallError):
                self.storage.validate_storage_profile(node, self.roots)
