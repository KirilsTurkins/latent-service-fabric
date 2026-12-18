"""Synthetic cgroup retirement regressions, not systemd/VM qualification."""

from __future__ import annotations

import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.native_runtime import cgroups
from tools.native_runtime.common import InstallError


class CgroupFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "cgroup.controllers").write_bytes(b"cpu memory pids\n")
        self.service = self.root / "system.slice" / "lsf.service"
        self.service.mkdir(parents=True)
        self.events = self.service / "cgroup.events"
        self.events.write_bytes(b"populated 0\nfrozen 0\n")
        self.procs = self.service / "cgroup.procs"
        self.procs.write_bytes(b"")
        selected = patch.object(cgroups, "ROOT", self.root)
        selected.start()
        self.addCleanup(selected.stop)


class ServiceCgroupTests(CgroupFixture):
    def test_empty_subtree_is_accepted_with_present_or_cleared_property(self):
        for reported in (cgroups.SERVICE, cgroups.SERVICE + b"\n", b"", b"\n"):
            with self.subTest(reported=reported):
                cgroups.require_empty(reported)

    def test_absent_service_or_slice_is_accepted_on_verified_v2_hierarchy(self):
        self.events.unlink()
        self.procs.unlink()
        self.service.rmdir()
        for reported in (cgroups.SERVICE, b""):
            cgroups.require_empty(reported)
        self.service.parent.rmdir()
        for reported in (cgroups.SERVICE, b""):
            cgroups.require_empty(reported)

    def test_descendant_process_is_not_hidden_by_empty_direct_process_list(self):
        child = self.service / "compiler"
        child.mkdir()
        (child / "cgroup.procs").write_bytes(b"247\n")
        self.events.write_bytes(b"populated 1\nfrozen 0\n")
        self.assertEqual(self.procs.read_bytes(), b"")
        for reported in (cgroups.SERVICE, b""):
            with self.subTest(reported=reported):
                with self.assertRaisesRegex(InstallError, "compiler-children-not-reaped"):
                    cgroups.require_empty(reported)
        self.assertEqual((child / "cgroup.procs").read_bytes(), b"247\n")

    def test_sibling_descendant_and_noncanonical_reported_paths_are_rejected(self):
        for reported in (b"/system.slice/lsf.service-other", b"/system.slice/lsf.service/child",
                         b"/system.slice/lsf.service/../other", b"//system.slice/lsf.service",
                         b"system.slice/lsf.service", b"/system.slice/lsf.service/", b"\xff"):
            with self.subTest(reported=reported):
                with self.assertRaisesRegex(InstallError, "unexpected-service-cgroup"):
                    cgroups.require_empty(reported)

    def test_missing_events_in_existing_group_is_not_empty_evidence(self):
        self.events.unlink()
        for reported in (cgroups.SERVICE, b""):
            with self.subTest(reported=reported):
                with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
                    cgroups.require_empty(reported)

    def test_malformed_missing_and_duplicate_populated_fields_fail_closed(self):
        for payload in (b"", b"frozen 0\n", b"populated\n", b"populated 0 extra\n",
                        b"populated 0\npopulated 1\n", b"populated 1\npopulated 0\n",
                        b"populated 0\npopulated 0\n", b"populated 2\n", b"populated 00\n",
                        b"populated false\n", b"populated 0\n\n"):
            with self.subTest(payload=payload):
                self.events.write_bytes(payload)
                with self.assertRaisesRegex(InstallError, "service-cgroup-events-invalid"):
                    cgroups.require_empty(cgroups.SERVICE)

    def test_additional_kernel_event_fields_do_not_change_empty_evidence(self):
        self.events.write_bytes(b"frozen 0\nfuture_counter 5\npopulated 0\n")
        cgroups.require_empty(cgroups.SERVICE)

    def test_missing_unified_hierarchy_is_not_absent_service_evidence(self):
        (self.root / "cgroup.controllers").unlink()
        self.events.unlink()
        self.procs.unlink()
        self.service.rmdir()
        with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
            cgroups.require_empty(b"")
        with patch.object(cgroups, "ROOT", self.root / "missing"):
            with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
                cgroups.require_empty(b"")

    def test_empty_controller_inventory_is_valid(self):
        (self.root / "cgroup.controllers").write_bytes(b"")
        cgroups.require_empty(b"")

    def test_control_files_are_byte_bounded(self):
        for path in (self.events, self.root / "cgroup.controllers"):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(b"x" * (cgroups.MAX_CONTROL + 1))
                with self.assertRaisesRegex(InstallError, "service-cgroup-control-byte-limit"):
                    cgroups.require_empty(cgroups.SERVICE)
                path.write_bytes(original)

    def test_event_symlink_directory_and_fifo_are_rejected_without_blocking(self):
        target = self.root / "outside-events"
        target.write_bytes(b"populated 0\n")
        self.events.unlink()
        self.events.symlink_to(target)
        with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
            cgroups.require_empty(cgroups.SERVICE)
        self.events.unlink()
        self.events.mkdir()
        with self.assertRaisesRegex(InstallError, "service-cgroup-control-file-required"):
            cgroups.require_empty(cgroups.SERVICE)
        self.events.rmdir()
        os.mkfifo(self.events)
        with self.assertRaisesRegex(InstallError, "service-cgroup-control-file-required"):
            cgroups.require_empty(cgroups.SERVICE)
        self.assertEqual(target.read_bytes(), b"populated 0\n")

    def test_hardlinked_events_are_rejected(self):
        os.link(self.events, self.root / "event-alias")
        with self.assertRaisesRegex(InstallError, "service-cgroup-control-file-required"):
            cgroups.require_empty(cgroups.SERVICE)

    def test_service_slice_and_mount_symlinks_are_rejected(self):
        for path in (self.service, self.service.parent, self.root):
            with self.subTest(path=path):
                saved = path.with_name(path.name + "-real")
                path.rename(saved)
                path.symlink_to(saved, target_is_directory=True)
                try:
                    with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
                        cgroups.require_empty(b"")
                finally:
                    path.unlink()
                    saved.rename(path)

    def test_event_read_failure_and_post_open_disappearance_fail_closed(self):
        original = cgroups.control_file
        for error in (PermissionError(errno.EACCES, "denied"), OSError(errno.EIO, "I/O failure"),
                      FileNotFoundError(errno.ENOENT, "removed after directory open")):
            def read(parent, name):
                if name == "cgroup.events":
                    raise error
                return original(parent, name)

            with self.subTest(error=type(error).__name__), patch.object(cgroups, "control_file", side_effect=read):
                with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
                    cgroups.require_empty(cgroups.SERVICE)

    def test_partial_control_reads_are_accumulated(self):
        original = os.read
        with patch.object(cgroups.os, "read", side_effect=lambda fd, size: original(fd, min(size, 3))):
            cgroups.require_empty(cgroups.SERVICE)

    def test_descriptors_are_released_after_success_and_failure(self):
        before = set(os.listdir("/proc/self/fd"))
        for _attempt in range(10):
            self.events.write_bytes(b"populated 0\n")
            cgroups.require_empty(cgroups.SERVICE)
            self.events.write_bytes(b"populated 1\n")
            with self.assertRaisesRegex(InstallError, "compiler-children-not-reaped"):
                cgroups.require_empty(cgroups.SERVICE)
            self.events.unlink()
            with self.assertRaisesRegex(InstallError, "service-cgroup-observation-failed"):
                cgroups.require_empty(cgroups.SERVICE)
        self.assertEqual(set(os.listdir("/proc/self/fd")), before)


class LifecycleCgroupIntegrationTests(CgroupFixture):
    def test_clean_main_exit_cannot_hide_a_populated_service_subtree(self):
        from tools.native_runtime import lifecycle

        self.events.write_bytes(b"populated 1\n")
        for stateful in (False, True):
            for reported in (cgroups.SERVICE, b""):
                with self.subTest(stateful=stateful, reported=reported):
                    replies = [(0, b"247")] if stateful else []
                    replies += [(0, b""), (0, b"0"), (0, reported)]
                    with patch.object(lifecycle, "systemctl", side_effect=replies) as call:
                        with self.assertRaisesRegex(InstallError, "compiler-children-not-reaped"):
                            lifecycle.stop_service(stateful=stateful)
                        self.assertEqual(call.call_args.args,
                                         ("show", "lsf.service", "--property=ControlGroup", "--value"))

    def test_empty_subtree_preserves_orderly_and_never_started_exit_checks(self):
        from tools.native_runtime import lifecycle

        for pid, start, code in ((b"247", b"82901", b"1"), (b"0", b"0", b"0"),
                                 (b"0", b"82901", b"1")):
            with self.subTest(pid=pid, start=start):
                replies = [(0, pid), (0, b""), (0, b"0"), (0, cgroups.SERVICE),
                           (0, b"Result=success\nExecMainCode=" + code
                            + b"\nExecMainStatus=0\nExecMainStartTimestampMonotonic=" + start)]
                with patch.object(lifecycle, "systemctl", side_effect=replies):
                    lifecycle.stop_service(stateful=True)

    def test_empty_subtree_does_not_hide_failed_signalled_or_lost_exit_status(self):
        from tools.native_runtime import lifecycle

        for outcome in (
            b"Result=timeout\nExecMainCode=2\nExecMainStatus=9\nExecMainStartTimestampMonotonic=82901",
            b"Result=success\nExecMainCode=2\nExecMainStatus=15\nExecMainStartTimestampMonotonic=82901",
            b"Result=exit-code\nExecMainCode=1\nExecMainStatus=1\nExecMainStartTimestampMonotonic=82901",
            b"Result=success\nExecMainCode=0\nExecMainStatus=0\nExecMainStartTimestampMonotonic=0",
        ):
            with self.subTest(outcome=outcome):
                replies = [(0, b"247"), (0, b""), (0, b"0"), (0, cgroups.SERVICE), (0, outcome)]
                with patch.object(lifecycle, "systemctl", side_effect=replies):
                    with self.assertRaisesRegex(InstallError, "stateful-service-shutdown-unconfirmed"):
                        lifecycle.stop_service(stateful=True)


if __name__ == "__main__":
    unittest.main()
