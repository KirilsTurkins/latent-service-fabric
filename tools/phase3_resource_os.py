"""Finite /proc inventory rooted exclusively in an unreaped owned process group."""
from __future__ import annotations

import os
from pathlib import Path
import re
import time

from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_profile import LIMITS


def proc_stat(data):
    fields = data.rpartition(") ")[2].split()
    require(len(fields) >= 22 and fields[2].isdigit() and fields[19].isdigit(), "resource-proc-stat")
    return {"parent": int(fields[1]), "group": int(fields[2]), "session": int(fields[3]),
            "startTimeTicks": fields[19], "userTicks": fields[11], "systemTicks": fields[12]}


ROLLUP_FIELDS = {
    "Rss": "rssBytes", "Pss": "pssBytes", "Private_Clean": "privateCleanBytes",
    "Private_Dirty": "privateDirtyBytes", "Shared_Clean": "sharedCleanBytes",
    "Shared_Dirty": "sharedDirtyBytes",
}


def resident_rollup(data):
    values = {}
    for line in data.splitlines():
        name, _, raw = line.partition(":")
        if name in ROLLUP_FIELDS:
            parts = raw.split()
            key = ROLLUP_FIELDS[name]
            require(key not in values and len(parts) == 2 and parts[1] == "kB"
                    and re.fullmatch(r"[0-9]{1,16}", parts[0]) is not None, "resource-rollup-field")
            values[key] = int(parts[0]) * 1024
    require(len(values) == len(ROLLUP_FIELDS), "resource-rollup-incomplete")
    return values


def network_counts(tables, sockets):
    listening, connected, datagrams = set(), set(), set()
    for kind, lines in tables.items():
        require(len(lines) <= LIMITS["maximumNetworkRows"] + 1, "resource-network-bound")
        for line in lines[1:]:
            fields = line.split()
            require(len(fields) >= 10, "resource-network-shape")
            if fields[9] in sockets:
                if kind.startswith("udp"):
                    datagrams.add(fields[9])
                elif fields[3] == "0A":
                    listening.add(fields[9])
                else:
                    connected.add(fields[9])
    return {"listeners": len(listening), "tcpConnections": len(connected), "udpSockets": len(datagrams)}


class Probe:
    def __init__(self, process, executable_identity):
        self.process = process
        self.pid = process.owner.process.pid
        actual_executable = Path(f"/proc/{self.pid}/exe").resolve(strict=True)
        require(file_identity(actual_executable) == executable_identity, "resource-process-executable")
        current = proc_stat(self.read_initial("stat"))
        require(current["group"] == current["session"] == self.pid, "resource-unowned-process-group")
        self.identity = {"processId": self.pid, "startTimeTicks": current["startTimeTicks"],
                         "executableSha256": executable_identity["sha256"]}

    def read_initial(self, name):
        with Path(f"/proc/{self.pid}/{name}").open("rb") as source:
            data = source.read(65537)
        require(len(data) <= 65536, "resource-proc-read-bound")
        return data.decode("ascii")

    def sample(self, *, root_residency=False):
        require(not self.process.closed and not self.process.owner.finished and not self.process.owner.exited(),
                "resource-process-not-owned")
        began = time.monotonic_ns()
        deadline = time.monotonic() + LIMITS["sampleSeconds"]
        remaining = LIMITS["maximumProcBytes"]

        def read(path, maximum=65536):
            nonlocal remaining
            self.process.cancellation.check()
            require(time.monotonic() < deadline, "resource-proc-deadline")
            with path.open("rb") as source:
                data = source.read(min(maximum, remaining) + 1)
            require(len(data) <= min(maximum, remaining), "resource-proc-read-bound")
            remaining -= len(data)
            return data.decode("ascii")

        root = Path(f"/proc/{self.pid}")
        before = proc_stat(read(root / "stat"))
        require(before["startTimeTicks"] == self.identity["startTimeTicks"]
                and before["group"] == before["session"] == self.pid, "resource-process-replaced")
        pending, rows, known, disappeared_processes = [self.pid], [], set(), []
        tree_complete = True

        def inspect(process_id):
            nonlocal tree_complete
            unavailable = {}
            directory = Path(f"/proc/{process_id}")
            current = proc_stat(read(directory / "stat"))
            require(current["group"] == current["session"] == self.pid, "resource-descendant-group")
            status = dict(line.split(":", 1) for line in read(directory / "status").splitlines())
            sockets, descriptors, disappeared, tasks = set(), 0, 0, 0
            try:
                with os.scandir(directory / "fd") as entries:
                    for entry in entries:
                        descriptors += 1
                        require(descriptors <= LIMITS["maximumDescriptors"], "resource-descriptor-bound")
                        try:
                            target = os.readlink(entry.path)
                        except FileNotFoundError:
                            disappeared += 1
                            continue
                        require(len(target) <= 4096, "resource-link-bound")
                        matched = re.fullmatch(r"socket:\[([0-9]{1,20})\]", target)
                        if matched:
                            sockets.add(matched[1])
            except PermissionError:
                require(process_id != self.pid, "resource-root-descriptors-unavailable")
                sockets, descriptors, disappeared = None, None, None
                unavailable["descriptors"] = "permission-denied-protected-descendant-not-zero"
            children = set()
            try:
                with os.scandir(directory / "task") as entries:
                    for entry in entries:
                        tasks += 1
                        require(tasks <= LIMITS["maximumTasks"], "resource-task-bound")
                        children.update(int(value) for value in read(Path(entry.path) / "children").split())
            except (PermissionError, FileNotFoundError):
                tasks = None
                tree_complete = False
                unavailable["tasksAndDescendants"] = "unreadable-or-exited-during-non-atomic-scan"
            network = {key: None for key in ("listeners", "tcpConnections", "udpSockets")}
            if sockets is not None:
                try:
                    tables = {kind: read(directory / "net" / kind, 1048576).splitlines()
                              for kind in ("tcp", "tcp6", "udp", "udp6")}
                    network = network_counts(tables, sockets)
                except PermissionError:
                    require(process_id != self.pid, "resource-root-network-unavailable")
                    unavailable["network"] = "permission-denied-protected-descendant-not-zero"
            memory = {key: int(status[field].split()[0]) * 1024 if field in status else None
                      for key, field in (("rssBytes", "VmRSS"), ("highWaterRssBytes", "VmHWM"))}
            if any(value is None for value in memory.values()):
                require(process_id != self.pid, "resource-root-memory-unavailable")
                unavailable["memory"] = "descendant-unmapped-or-exiting-not-zero"
            row = {"processId": process_id, "startTimeTicks": current["startTimeTicks"],
                   "threads": int(status["Threads"]), "tasks": tasks,
                   "handles": descriptors, "sockets": len(sockets) if sockets is not None else None,
                   "disappearedDescriptors": disappeared, "unavailable": unavailable, **network, **memory}
            if root_residency and process_id == self.pid:
                try:
                    row["residency"] = {"bytes": resident_rollup(read(directory / "smaps_rollup"))}
                except PermissionError:
                    row["residency"] = {"unavailable": "permission-denied"}
                except FileNotFoundError:
                    row["residency"] = {"unavailable": "smaps-rollup-unavailable"}
            return row, children

        while pending:
            process_id = pending.pop()
            require(process_id not in known and len(known) < LIMITS["maximumProcesses"],
                    "resource-process-tree-bound")
            known.add(process_id)
            try:
                row, children = inspect(process_id)
                pending.extend(sorted(children))
                rows.append(row)
            except (FileNotFoundError, ProcessLookupError):
                require(process_id != self.pid, "resource-root-exited-during-scan")
                tree_complete = False
                disappeared_processes.append(process_id)
        after = proc_stat(read(root / "stat"))
        require(after["startTimeTicks"] == before["startTimeTicks"], "resource-process-replaced")
        metrics = {key: sum(row[key] for row in rows) if tree_complete
                   and all(row[key] is not None for row in rows) else None for key in
                   ("threads", "tasks", "handles", "sockets", "listeners", "tcpConnections",
                    "udpSockets", "rssBytes", "highWaterRssBytes", "disappearedDescriptors")}
        metrics["processes"] = len(rows) if tree_complete else None
        return {"identity": self.identity, "beganMonotonicNanos": str(began),
                "finishedMonotonicNanos": str(time.monotonic_ns()), "metrics": metrics, "processTree": rows,
                "treeComplete": tree_complete, "observedProcesses": len(rows),
                "disappearedProcesses": disappeared_processes,
                "procBytesRead": LIMITS["maximumProcBytes"] - remaining,
                "consistency": "non-atomic-finite-scan", "unavailable": {
                    "rendererHeapBytes": "guest-JS-allocator-not-exported",
                    "allocatorRetainedBytes": "RSS-is-not-an-allocator-retention-counter"}}
