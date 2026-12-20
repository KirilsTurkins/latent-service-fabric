"""Drain an owned node continuously, with bounded redacted diagnostic records."""
import errno
import os
import selectors
import socket
import threading
import time

from tools import node_startup_observation as startup_observation

from .common import DevError, MAX_LOG, decode, require

PROVIDER_COUNTERS = ("controlOwners", "connections", "pendingRequests", "runningRequests", "workers",
                    "cleanupJobs", "failedCleanup", "sessions", "handles", "calls", "results", "ioCalls",
                    "ioRetainedBytes", "blobStages", "blobHandles", "blobWork")


def check_port(endpoint):
    """Diagnose a collision without ever opening a connection to its owner."""
    host, _, port = endpoint.partition(":")
    require(host == "127.0.0.1" and port.isascii() and port.isdecimal()
            and len(port) <= 5 and 1024 <= int(port) <= 65535, "invalid-node-loopback-endpoint")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # Match the Linux node's restart behavior for connections in TIME_WAIT.
        # This is only a diagnostic. The child's own status proves it bound.
        if os.name == "posix":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, int(port)))
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                raise DevError("loopback-port-in-use") from None
            raise DevError("loopback-port-unavailable") from None


def provider_shutdown(record):
    """Export only the bounded public resource counters, never arbitrary node data."""
    report = record.get("report")
    value = report.get("providers") if isinstance(report, dict) else None
    extra = ("secretGenerations", "secretReferences") if isinstance(value, dict) and any(
        key in value for key in ("secretGenerations", "secretReferences")) else ()
    if (isinstance(value, dict) and type(value.get("clean")) is bool
            and all(type(value.get(key)) is int and 0 <= value[key] <= 18446744073709551615
                    for key in (*PROVIDER_COUNTERS, *extra))):
        return {key: value[key] for key in ("clean", *PROVIDER_COUNTERS, *extra)}
    return None


def pipe_chunks(child):
    """Drain both pipes without waiting for one stream to finish first."""
    with selectors.DefaultSelector() as selector:
        for stream in (child.stdout, child.stderr):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ)
        while selector.get_map():
            for key, _events in selector.select(timeout=0.2):
                stream = key.fileobj
                raw = os.read(stream.fileno(), 8192)
                if not raw:
                    selector.unregister(stream)
                yield stream, raw


class NodeOutput:
    def __init__(self, child, tokens):
        self.child, self.tokens = child, tokens
        self.retained = bytearray()
        self.clean_stop, self.failure = False, None
        self.provider_shutdown = None
        self.metrics = None
        self.started = None
        self._stderr_bytes = 0
        self._startup_failure = None
        self._omit_failure = tokens is None
        self.startup = threading.Event()
        self.lock = threading.Lock()
        self.worker = threading.Thread(target=self._drain, name="latent-dev-node-output", daemon=True)
        self.worker.start()

    def _line(self, raw, stdout):
        if stdout:
            try:
                record = decode(raw, 16384)
                if (self.tokens is not None and record.get("schemaVersion") == "latent.standalone.status.v1"
                        and record.get("event") == "stopped" and record.get("clean") is True):
                    self.clean_stop = True
                    self.provider_shutdown = provider_shutdown(record)
                    metrics = record.get("report", {}).get("metrics")
                    if metrics is not None:
                        from .metric_fixture import observation
                        self.metrics = observation(metrics)
                if (record.get("schemaVersion") == "latent.standalone.status.v1"
                        and record.get("event") in {"ready", "started"}):
                    with self.lock:
                        self.started = record
                    self.startup.set()
            except (ValueError, AttributeError):
                pass
        if self.tokens is None:  # Rootless foreground runs discard diagnostics.
            return
        text = raw.decode("utf-8", errors="replace")
        for token in self.tokens:
            text = text.replace(token, "[redacted]")
        with self.lock:
            self.retained.extend(text.encode())
            del self.retained[:-MAX_LOG]

    def _startup_line(self, line):
        # Never retain the raw report in the public lifecycle record. A
        # malformed or second candidate also invalidates a prior valid one.
        if self._omit_failure or startup_observation.SCHEMA.encode() not in line:
            return
        if self._startup_failure is not None:
            self._omit_failure = True
        else:
            self._startup_failure = startup_observation.observe(line).get("report")
            self._omit_failure = self._startup_failure is None

    def startup_failure(self):
        require(not self.worker.is_alive() and self.failure is None, "node-output-drain-unconfirmed")
        if self._omit_failure or self.started is not None:
            return None
        return self._startup_failure

    def _drain(self):
        try:
            buffers = {self.child.stdout: bytearray(), self.child.stderr: bytearray()}
            dropping = set()
            for stream, raw in pipe_chunks(self.child):
                if not raw:
                    if buffers[stream] and stream not in dropping:
                        if stream is self.child.stderr:
                            self._omit_failure = True
                        # An incomplete JSON status cannot prove shutdown.
                        self._line(bytes(buffers[stream]), False)
                    continue
                if stream is self.child.stderr and not self._omit_failure:
                    self._stderr_bytes += len(raw)
                    self._omit_failure = (self.started is not None or
                                          self._stderr_bytes > startup_observation.MAX_DIAGNOSTICS)
                for part in raw.splitlines(keepends=True):
                    buffer = buffers[stream]
                    if stream not in dropping:
                        if len(buffer) + len(part) > startup_observation.MAX_REPORT:
                            if stream is self.child.stderr:
                                self._omit_failure = True
                            buffer.clear()
                            dropping.add(stream)
                            self._line(b"[oversized node diagnostic omitted]\n", False)
                        else:
                            buffer.extend(part)
                    if part.endswith(b"\n"):
                        if stream not in dropping:
                            if stream is self.child.stderr:
                                self._startup_line(bytes(buffer))
                            self._line(bytes(buffer), stream is self.child.stdout)
                        buffer.clear()
                        dropping.discard(stream)
        except BaseException:
            self.failure = "node-output-read-failed"

    def logs(self):
        with self.lock:
            return self.retained.decode("utf-8", errors="replace")

    def bound(self, config, exited, deadline):
        """Wait for this child to report its actual listener before any authenticated RPC."""
        while not self.startup.is_set():
            require(not exited(), "owned-runtime-exited-before-readiness")
            remaining = deadline - time.monotonic()
            require(remaining > 0 and self.worker.is_alive(), "node-startup-identity-unavailable")
            self.startup.wait(timeout=min(0.1, remaining))
        require(not exited() and self.failure is None, "owned-runtime-exited-before-readiness")
        with self.lock:
            require(self.started.get("nodeId") == config["nodeId"]
                    and self.started.get("endpoint") == config["bind"], "node-startup-identity-mismatch")
            records = self.started.get("providers", [])
            require(isinstance(records, list) and len(records) <= 16
                    and all(isinstance(row, dict) for row in records), "node-provider-startup-format")
            return records

    def finish(self):
        self.worker.join(timeout=3)
        require(not self.worker.is_alive() and self.failure is None, "node-output-drain-unconfirmed")
