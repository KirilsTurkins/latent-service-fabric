"""A fixed competing streaming guest, provider pool and delayed loopback peer."""
from __future__ import annotations

from contextlib import contextmanager
import os
import subprocess
import tempfile
import time

from . import machine
from .plan import file_id
from .score import require
from .windows import distribution

LIMIT = 65536
TEST = "pressure::paced_slow_streams"


def summary(data, count):
    require(len(data) <= LIMIT, "oversized provider output")
    lag, total, peer = [], [], []
    for line in data.splitlines():
        if line.startswith(b"lsf-stream "):
            index, wait, elapsed, service = map(int, line.split()[1:])
            require(index == len(total) < count and 0 <= wait <= elapsed <= 105_000_000
                    and 60_000 <= service <= elapsed + 1000, "invalid streaming observation")
            lag.append(wait * 1000)
            total.append(elapsed * 1000)
            peer.append(service * 1000)
    require(len(total) == count, "missing provider response")
    return {"responses": count, "rate": 10, "total_us": distribution(total),
            "start_lag_us": distribution(lag), "peer_us": distribution(peer),
            "late": sum(t > 100_000_000 for t in total)}


@contextmanager
def competition(binary, host, cpus, smoke):
    """Start before sender threads. Both guest and peer stay inside the node limit."""
    if binary is None:
        yield None
        return
    result = {"driver": file_id(binary)}
    arguments = [binary, "--ignored", "--exact", TEST, "--nocapture", "--test-threads=1"]
    environment = {**os.environ, "LSF_MIXED_STREAMS": "smoke" if smoke else "full"}
    with tempfile.TemporaryFile(dir=host.path) as output:
        with machine.launch(host.group, cpus):
            owner = subprocess.Popen(arguments, env=environment, stdin=subprocess.DEVNULL,
                                     stdout=output, stderr=subprocess.STDOUT)
        try:
            def read():
                return os.pread(output.fileno(), LIMIT + 1, 0)
            deadline = time.monotonic() + 10
            while b"lsf-stream-ready\n" not in read():
                require(owner.poll() is None and time.monotonic() < deadline, "streaming guest failed to start")
                time.sleep(.01)
            yield result
            require(owner.wait(timeout=25) == 0, "streaming guest failed during mixed load")
            result.update(summary(read(), 128 if smoke else 680))
            require(result["driver"] == file_id(binary), "different streaming driver")
        finally:
            if owner.poll() is None:
                owner.kill()
            owner.wait(timeout=5)
