"""Measure foreground latency and idle CPU on a private Order Draft installation."""
from __future__ import annotations

import os
import socket
import struct
import time
from pathlib import Path

from tools.dev_workflow.common import decode, encode, require

# Four paused updates plus these and the original winner fit below the
# qualification peer's fixed 32 records and 64 HTTP operation ceiling.
ACTIVE = 14
SESSIONS = 8


def supervised(root):
    """Resolve just this private helper's node without retaining a PID in results."""
    from tools.dev_workflow import paths, service
    paths.private_root(root)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        connection.connect(str(service.socket_path(root)))
        peer = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        supervisor, uid, _ = struct.unpack("3i", peer)
        require(uid == os.geteuid(), "wrong supervisor owner")
        connection.sendall(encode({"operation": "status"}))
        connection.shutdown(socket.SHUT_WR)
        with connection.makefile("rb") as stream:
            require(decode(stream.read(65537), 65536)["state"] == "ready", "node not ready")
    directory = Path("/proc") / str(supervisor)
    children = (directory / "task" / str(supervisor) / "children").read_text().split()
    procs = [directory.parent / child for child in children]
    node, = [proc for proc in procs if (proc / "exe").readlink().name == "latentd"]
    return node


def ticks(proc):
    stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    return int(stat[19]), int(stat[11]) + int(stat[12])


def idle(root):
    node = supervised(root)
    identity, before = ticks(node)
    start = time.monotonic_ns()
    time.sleep(2)
    same, after = ticks(node)
    elapsed = time.monotonic_ns() - start
    require(same == identity and after >= before and supervised(root) == node, "node replaced while idle")
    return {"wallNs": elapsed, "nodeTicks": after - before, "ticksPerSecond": os.sysconf("SC_CLK_TCK")}


def summarize(trials):
    require(len(trials) == SESSIONS, "incomplete foreground sample")
    result = {"observations": SESSIONS * ACTIVE, "trials": trials}
    for key in ("editNs", "queryNs"):
        series = []
        for trial in trials:
            queue = trial["backlog"]
            values = queue[key][4:]  # Exclude the four edits and reads with dispatch paused.
            require(len(values) == ACTIVE and all(type(v) is int and v > 0 for v in values),
                    "incomplete foreground window")
            require(queue["acknowledged"] == 2 * (4 + ACTIVE) and queue["remaining"] == 0,
                    "incomplete background drain")
            series.extend(values)
        series.sort()
        result[key] = {f"p{p}": series[(p * len(series) + 99) // 100 - 1] for p in (50, 95, 99)}
    return result
