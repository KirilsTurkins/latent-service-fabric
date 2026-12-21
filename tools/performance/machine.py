"""Linux resource controls. Never change host limits or join another job's group."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import time

from .plan import PLAN, fingerprint


def scheduling(process):
    """Live Linux thread snapshots exclude tasks that already exited."""
    context_switches = 0
    run_delay = 0
    threads = 0
    for task in (process / "task").iterdir():
        try:
            status = (task / "status").read_text()
            delay = (task / "schedstat").read_text().split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        run_delay += int(delay[1])
        context_switches += sum(int(line.split()[1]) for line in status.splitlines()
                                if line.startswith(("voluntary_ctxt_switches:", "nonvoluntary_ctxt_switches:")))
        threads += 1
    return {"live_context_switches": context_switches, "live_run_queue_ns": run_delay,
            "live_threads": threads}


def counters(pid):
    process = Path("/proc") / str(pid)
    stat = (process / "stat").read_text().rsplit(")", 1)[1].split()
    usage = (int(stat[11]) + int(stat[12])) * 1_000_000_000 // os.sysconf("SC_CLK_TCK")
    status = {line.split(":")[0]: line.split()[1] for line in
              (process / "status").read_text().splitlines() if ":" in line and len(line.split()) >= 2}
    io = {key.rstrip(":"): int(value) for key, value in
          (row.split() for row in (process / "io").read_text().splitlines())}
    return {**scheduling(process), "cpu_ns": usage, "minor_faults": int(stat[7]), "major_faults": int(stat[9]),
            "read_bytes": io["read_bytes"], "write_bytes": io["write_bytes"],
            "peak_rss_bytes": 1024 * int(status["VmHWM"])}


def environment(path):
    clock = time.get_clock_info("monotonic")
    cpus = sorted(os.sched_getaffinity(0))
    model = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                  if s.startswith("model name")), None)
    topology = [(Path("/sys/devices/system/cpu") / f"cpu{cpu}/topology/thread_siblings_list")
                .read_text().strip() for cpu in cpus]
    identity = {"kernel": platform.release(), "architecture": platform.machine(),
                "filesystem": subprocess.check_output(["stat", "-f", "-c", "%T", path],
                                                      text=True, timeout=5).strip(),
                "boot": fingerprint(Path("/proc/sys/kernel/random/boot_id").read_text()),
                "cpu": model, "logical": cpus, "siblings": topology,
                "monotonic_resolution_ns": max(1, round(1e9 * clock.resolution)),
                "tick_hz": os.sysconf("SC_CLK_TCK")}
    return identity


def split(host):
    cores = {}
    for cpu, group in zip(host["logical"], host["siblings"]):
        cores.setdefault(group, cpu)
    n = PLAN["node"]["logical_cpus"]
    available = tuple(cores.values())
    if len(available) < n * 2:
        return None, None
    return available[:n], available[n:n * 2]


@contextlib.contextmanager
def affinity(cpus):
    original = os.sched_getaffinity(0)
    if cpus:
        os.sched_setaffinity(0, cpus)
    try:
        yield
    finally:
        if cpus:
            os.sched_setaffinity(0, original)


@contextlib.contextmanager
def node_group(enforce):
    """Use only a fresh child of the caller's delegated cgroup v2 parent."""
    if not enforce:
        yield None
        return
    root = Path("/sys/fs/cgroup")
    prefix, relative = Path("/proc/self/cgroup").read_text().strip().split("::")
    current = (root / relative.lstrip("/")).resolve(strict=True)
    if prefix != "0" or root not in current.parents or current.parent == root:
        raise ValueError("use a delegated client cgroup under a private parent")
    path = Path(tempfile.mkdtemp(dir=current.parent, prefix="node-"))
    try:
        if not (path / "memory.peak").exists():
            raise ValueError("requires cgroup v2 memory.peak")
        (path / "memory.max").write_text(str(PLAN["node"]["memory_limit_bytes"]))
        (path / "memory.swap.max").write_text("0")
        (path / "pids.max").write_text("160")
        yield path
    finally:
        path.rmdir()


@contextlib.contextmanager
def launch(group, cpus):
    with affinity(cpus):
        if group is None:
            yield
        else:
            local = Path("/sys/fs/cgroup") / Path("/proc/self/cgroup").read_text().strip().split("::")[1][1:]
            (group / "cgroup.procs").write_text(str(os.getpid()))
            try:
                yield
            finally:
                (local / "cgroup.procs").write_text(str(os.getpid()))


def sample(server, group):
    server.poll()
    result = counters(server.child.pid)
    if group:
        usage = dict(row.split() for row in (group / "cpu.stat").read_text().splitlines())
        result["cpu_ns"] = int(usage["usage_usec"]) * 1000
        result["peak_charged_bytes"] = int((group / "memory.peak").read_text())
        result["current_bytes"] = int((group / "memory.current").read_text())
    return result


def delta(before, after):
    return {key: value if key.startswith("peak_") or key in ("current_bytes", "live_threads") else value - before[key]
            for key, value in after.items()}
