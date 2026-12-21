"""Separate diagnostic runs using an operator-selected Heaptrack or Linux perf."""
from __future__ import annotations

from pathlib import Path
import signal
import subprocess
import tempfile

from . import machine
from .campaign import verify_quiet
from .plan import file_id
from .run import rpc, server


def allocation_totals(path):
    """Heaptrack raw format 3, allocation size in hex. Do not retain addresses."""
    size = path.stat().st_size
    if not 0 < size <= 256 * 1024**2:
        raise ValueError("heap profile size")
    count, total = 0, 0
    with path.open("rb") as stream:
        if stream.readline(64).split() not in ([b"v", b"10500", b"3"], [b"v", b"10400", b"3"]):
            raise ValueError("unsupported heaptrack capture")
        for i, line in enumerate(stream):
            if len(line) > 65536 or i >= 4_000_000 or not line.endswith(b"\n"):
                raise ValueError("invalid or oversized capture")
            if line.startswith(b"+ "):
                _, amount, trace, address = line.split()
                if not all(0 <= int(v, 16) < 2**64 for v in (amount, trace, address)):
                    raise ValueError("bad allocation")
                total += int(amount, 16)
                count += 1
    if not count or total >= 2**64:
        raise ValueError("invalid allocation total")
    return {"scope": "server process from launch to clean exit", "allocations": count, "allocated_bytes": total}


def diagnostic(args, tool, case):
    root, driver = args.candidate, args.driver
    cpus, client = machine.split(machine.environment(args.output.parent))
    result = {"tool": tool, "case": case, "binary": file_id(root / "target/release/latentd")}
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix="perf-") as directory:
        path = Path(directory)
        raw = path / "profile"
        env = {}
        if tool == "heaptrack":
            library = args.heaptrack.resolve(strict=True)
            if library.name != "libheaptrack_preload.so":
                raise ValueError("provide the local Heaptrack preload library")
            env = {"LD_PRELOAD": str(library), "DUMP_HEAPTRACK_OUTPUT": str(raw)}
            result["instrument"] = file_id(library)
        with server(root, args.reference / "target/capsules", path, cpus=cpus, env=env,
                    enforce=args.enforce) as host, machine.affinity(client):
            if tool == "heaptrack":
                result["observation"] = rpc(host, driver, case, 0, 32, warmup=4)
            else:
                binary = args.perf.resolve(strict=True)
                result["instrument"] = file_id(binary)
                rpc(host, driver, case, 0, 32, warmup=4)
                command = [binary, "record", "-e", "cpu-clock:u", "-F", "199", "--call-graph", "dwarf,4096",
                           "-p", str(host.owner.child.pid), "-o", raw, "--max-size=64M"]
                with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as profiler:
                    try:
                        result["observation"] = rpc(host, driver, case, 1800, 6000, warmup=120)
                    finally:
                        if profiler.poll() is None:
                            profiler.send_signal(signal.SIGINT)
                        try:
                            profiler.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            profiler.kill()
                            profiler.wait(timeout=5)
                            raise
                if profiler.returncode not in (0, -signal.SIGINT) or not raw.exists() or raw.stat().st_size > 65 * 1024**2:
                    raise RuntimeError("CPU sampling unavailable")
                command = [binary, "report", "--stdio", "--no-children", "--no-inline", "-g", "none", "--sort", "symbol",
                           "-i", raw, "--percent-limit", "0.5"]
                report = subprocess.check_output(command, timeout=60, text=True, errors="replace")
                if "# Samples:" not in report or "# Total Lost Samples: 0" not in report:
                    raise RuntimeError("CPU sample incomplete")
                # Only expose bounded symbol names, never command lines or unknown IPs.
                result["cpu"] = [s.strip()[:224].rstrip() for s in report.splitlines()
                                 if "%" in s and "[.]" in s and "0x" not in s][:30]
            verify_quiet(host)
        if tool == "heaptrack":
            result.update(allocation_totals(raw))
        return result
