"""Read-only, descriptor-anchored retirement checks for the managed service."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import stat

from . import files
from .common import InstallError, require

ROOT = Path("/sys/fs/cgroup")
SERVICE = b"/system.slice/lsf.service"
MAX_CONTROL = 4096


@contextmanager
def child_directory(parent: int, name: str):
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                         dir_fd=parent)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def control_file(parent: int, name: str) -> bytes:
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                         dir_fd=parent)
    try:
        metadata = os.fstat(descriptor)
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
                "service-cgroup-control-file-required")
        data = bytearray()
        while True:
            block = os.read(descriptor, MAX_CONTROL + 1 - len(data))
            if not block:
                return bytes(data)
            data.extend(block)
            require(len(data) <= MAX_CONTROL, "service-cgroup-control-byte-limit")
    finally:
        os.close(descriptor)


def require_empty(reported_path: bytes) -> None:
    require(reported_path.strip() in {b"", SERVICE}, "unexpected-service-cgroup")
    try:
        with files.directory(ROOT) as root, ExitStack() as stack:
            # Establish the unified hierarchy before accepting an absent group.
            # A missing v2 mount is not evidence that the service was retired.
            control_file(root, "cgroup.controllers")
            try:
                slice_root = stack.enter_context(child_directory(root, "system.slice"))
                service = stack.enter_context(child_directory(slice_root, "lsf.service"))
            except FileNotFoundError:
                return
            # Inspect the fixed managed path even when systemd has cleared its
            # ControlGroup property. cgroup.procs alone omits descendant groups.
            events = control_file(service, "cgroup.events")
    except OSError as error:
        raise InstallError("service-cgroup-observation-failed") from error
    properties = {}
    for line in events.splitlines():
        fields = line.split()
        require(len(fields) == 2 and fields[0] not in properties,
                "service-cgroup-events-invalid")
        properties[fields[0]] = fields[1]
    require(properties.get(b"populated") in {b"0", b"1"}, "service-cgroup-events-invalid")
    require(properties[b"populated"] == b"0", "compiler-children-not-reaped")
