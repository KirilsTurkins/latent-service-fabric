"""Private, bounded Linux subprocess ownership for the operator workflow test.

Uses the maintained unreaped-group owner. No reader threads, retained log files,
shells, daemon adoption, or signaling of a reaped PID. These are trusted test
executables; deliberate session escape and supervisor SIGKILL remain excluded.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time

from tools.build_process_linux import OwnedProcess


class WorkflowError(RuntimeError):
    """Only fixed test-stage diagnostics may be supplied."""


def require(condition, reason):
    if not condition:
        raise WorkflowError(reason)


def startup_diagnostic(stderr):
    if len(stderr) > 160:
        return "unavailable"
    match = re.fullmatch(rb"latentd: ([a-z-]{1,32}): ([a-z-]{1,40})\r?\n", stderr)
    if match is None:
        return "unavailable"
    stage, code = (value.decode("ascii") for value in match.groups())
    if stage not in {"configuration", "execution-profile", "startup", "signal", "runtime", "status", "shutdown"}:
        return "unavailable"
    if code not in {"invalid-argument", "unavailable", "permission-denied", "resource-exhausted",
                    "corrupt-artifact", "internal", "deadline-exceeded", "state-conflict"}:
        return "unavailable"
    return f"{stage}-{code}"


def diagnostic_code(value):
    """Keep only the CLI's bounded code token, never messages or error details."""
    if not isinstance(value, dict) or value.get("schemaVersion") != "latent.cli.result.v1":
        return "unavailable"
    error = value.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", code):
        return code
    return "unavailable"


def diagnostic_grpc(value):
    """Only the finite gRPC status vocabulary already projected by the CLI."""
    if not isinstance(value, dict) or value.get("schemaVersion") != "latent.cli.result.v1":
        return "absent"
    error = value.get("error")
    code = error.get("grpcCode") if isinstance(error, dict) else None
    allowed = ("ok", "cancelled", "unknown", "invalid-argument", "deadline-exceeded",
               "not-found", "already-exists", "permission-denied", "resource-exhausted",
               "failed-precondition", "aborted", "out-of-range", "unimplemented",
               "internal", "unavailable", "data-loss", "unauthenticated")
    return code if isinstance(code, str) and code in allowed else "absent"


def failed_call_record(value, call, status):
    """One closed observation, never argv, identifiers, messages or details.

    Commands/categories are from the CLI's existing fixed names. Public codes
    are the platform vocabulary plus selected fixed CLI failures; unknown new
    values stay unclassified. Missing certainty is not evidence of either bool.
    The original error decision does not depend on this diagnostic projection.
    """
    commands = (
        "package build", "package inspect", "package verify", "package push", "package pull",
        "node get", "node list", "release publish", "release publish-package", "release get",
        "release list", "release operation", "release lifecycle", "release revoke", "release retire",
        "release renew-evidence", "deployment apply", "deployment get", "deployment list",
        "deployment delete", "deployment operation", "route get", "invoke", "activation get",
        "activation cancel", "rollout start", "rollout get", "rollout list", "rollout operation",
        "rollout advance", "rollout pause", "rollout resume", "rollout abort", "rollout evaluate",
        "rollout promote", "rollout rollback", "audit query",
    )
    categories = ("success", "local-error", "declared-error", "platform-failure",
                  "transport-failure", "not-found", "interrupted")
    codes = (
        "unavailable", "deadline-exceeded", "cancelled", "resource-exhausted", "permission-denied",
        "unauthenticated", "invalid-argument", "not-found", "already-exists", "incompatible-contract",
        "state-conflict", "dependency-failed", "guest-trap", "corrupt-artifact", "route-unavailable",
        "admission-rejected", "internal", "invalid-configuration", "invalid-error-response",
        "rpc-failed", "unimplemented", "interrupted",
    )
    if not isinstance(value, dict) or value.get("schemaVersion") != "latent.cli.result.v1":
        value = {}
    error = value.get("error")
    code = error.get("code") if isinstance(error, dict) else None

    def selected(candidate, allowed):
        return candidate if isinstance(candidate, str) and candidate in allowed else "unclassified"

    def certainty(name):
        observed = value.get(name)
        return observed if type(observed) is bool else "unavailable"

    return {
        "call": call if type(call) is int and 0 < call < 2 ** 63 else None,
        "exitStatus": status if type(status) is int and -(2 ** 31) <= status < 2 ** 31 else None,
        "command": selected(value.get("command"), commands),
        "category": selected(value.get("category"), categories),
        "publicCode": selected(code, codes), "grpcCode": diagnostic_grpc(value),
        "outcomeKnown": certainty("outcomeKnown"),
        "requestDispatched": certainty("requestDispatched"),
    }


def read_json(path: Path, maximum=262144):
    require(path.is_file() and not path.is_symlink(), "fixture-file")
    with path.open("rb") as source:
        data = source.read(maximum + 1)
    require(len(data) <= maximum, "fixture-size")
    return json.loads(data)


def write_json(path: Path, value):
    data = json.dumps(value, separators=(",", ":")).encode("utf-8")
    require(len(data) <= 262144, "fixture-size")
    with path.open("xb") as target:
        target.write(data)
    path.chmod(0o600)


def file_digest(path: Path, maximum, cancellation, deadline):
    """Hash bounded supplied identity bytes without retaining them or their path."""
    require(path.is_file() and not path.is_symlink(), "identity-file")
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as source:
        while True:
            cancellation.check()
            require(time.monotonic() < deadline, "workflow-deadline")
            chunk = source.read(16384)
            if not chunk:
                break
            total += len(chunk)
            require(total <= maximum, "identity-file-bound")
            digest.update(chunk)
    require(total > 0, "identity-file-empty")
    return "sha256:" + digest.hexdigest()


def stopped_record(node):
    """Accept the actual stopped message only after the real owner was reaped."""
    lines = bytes(node.buffers[0]).splitlines()
    require(len(lines) == 1 and len(lines[0]) <= 16384, "shutdown-record-bound")
    record = json.loads(lines[0])
    require(record["schemaVersion"] == "latent.standalone.status.v1"
            and record["event"] == "stopped" and record["clean"] is True
            and record["report"]["clean"] is True and node.closed
            and node.owner.finished and node.owner.process.returncode == 0,
            "shutdown-not-clean")
    return {"processId": node.owner.process.pid, "reaped": True, "record": record}


def bounded_receipt(value):
    encoded = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    require(len(encoded.encode("utf-8")) <= 65536, "receipt-byte-bound")
    return encoded


def write_selected_deployment(source: Path, output: Path, publication: str):
    """Copy a fixture into owned input and select its actual admission receipt."""
    require(isinstance(publication, str)
            and re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publication), "deployment-publication")
    manifest = read_json(source)
    require(manifest.get("kind") == "Deployment", "deployment-manifest")
    manifest["spec"]["publication"] = publication
    write_json(output, manifest)
    return output


def write_candidate_manifest(source: Path, output: Path, weight: int):
    """Create the operator's explicit candidate without rewriting its fixture."""
    require(weight in (1000, 5000), "candidate-weight")
    manifest = read_json(source)
    require(manifest.get("kind") == "Deployment", "candidate-manifest")
    manifest["spec"]["route"]["weight"] = weight
    write_json(output, manifest)
    return output


class Process:
    """A leader stays unreaped until its complete owned group is finished."""

    def __init__(self, argv, cwd, environment, cancellation, maximum=1048576, *, service=None):
        self.owner = OwnedProcess()
        self.cancellation = cancellation
        self.maximum = maximum
        self.service = service
        self._pipe_lock = threading.Lock()
        self.total = 0
        self.buffers = [bytearray(), bytearray()]
        self.streams = []
        self.closed = False
        try:
            with cancellation.defer():
                self.owner.spawn(argv, cwd, environment, time.monotonic() + 30)
                self.streams = [self.owner.process.stdout, self.owner.process.stderr]
                for stream in self.streams:
                    os.set_blocking(stream.fileno(), False)
        except BaseException:
            self.close()
            raise

    def drain(self):
        self.cancellation.check()
        with self._pipe_lock:
            require(self.total <= self.maximum, "process-output-limit")
            for index, stream in enumerate(self.streams):
                if stream is None:
                    continue
                # At most two fixed-size reads per turn. Accounting is cumulative
                # even if a caller consumes an earlier startup line.
                try:
                    chunk = os.read(stream.fileno(), min(16384, self.maximum - self.total + 1))
                except BlockingIOError:
                    continue
                self.total += len(chunk)
                require(self.total <= self.maximum, "process-output-limit")
                self.buffers[index].extend(chunk)
                if not chunk:
                    self.streams[index] = None

    def line(self, deadline):
        while time.monotonic() < deadline:
            self.drain()
            buffer = self.buffers[0]
            if b"\n" in buffer:
                line, _, tail = buffer.partition(b"\n")
                require(len(line) <= 16384, "node-startup-size")
                self.buffers[0] = bytearray(tail)
                return json.loads(line)
            require(len(buffer) <= 16384, "node-startup-size")
            if self.owner.exited():
                self.drain()
                from tools.node_startup_observation import observe
                error = WorkflowError("node-startup-exit-" + startup_diagnostic(bytes(self.buffers[1])))
                error.startup_failure = observe(bytes(self.buffers[1]))
                raise error
            time.sleep(0.01)
        raise WorkflowError("node-startup-deadline")

    def complete(self, deadline):
        while True:
            # A serving node may write to its bounded diagnostics before it can
            # answer this CLI. Concurrent calls share the reader on that node.
            if self.service is not None:
                self.service.drain()
            self.drain()
            if self.owner.exited():
                # finish retains the leader reservation while cleaning children.
                with self.cancellation.defer():
                    self.owner.finish(time.monotonic() + 5)
                for _ in range(128):
                    if not any(self.streams):
                        break
                    self.drain()
                require(not any(self.streams), "process-pipe-cleanup")
                require(time.monotonic() < deadline, "process-deadline")
                return subprocess.CompletedProcess([], self.owner.process.returncode,
                                                   bytes(self.buffers[0]), bytes(self.buffers[1]))
            require(time.monotonic() < deadline, "process-deadline")
            time.sleep(0.005)

    def stop(self):
        try:
            if not self.owner.exited():
                # Signal only while this owner reserves the unreaped leader.
                os.kill(self.owner.process.pid, signal.SIGTERM)
            result = self.complete(time.monotonic() + 10)
            require(result.returncode == 0, "node-shutdown-exit")
        finally:
            self.close()

    def close(self):
        if self.closed:
            return
        try:
            with self.cancellation.defer():
                try:
                    self.owner.finish(time.monotonic() + 5)
                finally:
                    self.owner.close()
        finally:
            self.closed = True


class Client:
    def __init__(self, executable, directory, cancellation, deadline):
        self.executable = str(executable)
        self.directory = directory
        self.cancellation = cancellation
        self.deadline = deadline
        self.config = None
        self.node = None
        self.calls = 0
        self.last_exit_status = None
        self.failed_call = None
        self.environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(directory),
                            "LANG": "C.UTF-8", "RUST_BACKTRACE": "0"}

    def observe_failed_call(self, value, call, status):
        """Closed observation only; subclasses cannot change the error decision."""
        return failed_call_record(value, call, status)

    def call(self, *arguments, codes=(0,), timeout=25):
        self.cancellation.check()
        require(time.monotonic() < self.deadline, "workflow-deadline")
        if self.node:
            self.node.drain()
        prefix = [self.executable, "--output", "json"]
        if self.config:
            prefix += ["--config", str(self.config), "--profile", "operator"]
        argv = prefix + [str(value) for value in arguments]
        process = Process(argv, self.directory, self.environment, self.cancellation, service=self.node)
        try:
            result = process.complete(min(self.deadline, time.monotonic() + timeout))
        finally:
            process.close()
        if self.node:
            self.node.drain()
        self.calls += 1
        self.last_exit_status = result.returncode
        try:
            value = json.loads(result.stdout)
        except (ValueError, UnicodeError):
            value = None
        try:
            require(result.returncode in codes,
                    f"cli-exit-call-{self.calls}-status-{result.returncode}-code-{diagnostic_code(value)}"
                    f"-grpc-{diagnostic_grpc(value)}")
            require(isinstance(value, dict) and value.get("schemaVersion") == "latent.cli.result.v1",
                    "cli-result-schema")
            require(isinstance(value.get("outcomeKnown"), bool), "cli-certainty")
            require(isinstance(value.get("data"), dict), "cli-data")
            if result.returncode == 0:
                require(value["category"] == "success", "cli-success-category")
        except WorkflowError:
            # The process's existing complete/close scope has already finished.
            # Keep one fixed-size record, not an unbounded log or a retry plan.
            try:
                if self.failed_call is None:
                    self.failed_call = self.observe_failed_call(value, self.calls, result.returncode)
            except Exception:
                # Observation failure cannot replace the original CLI failure.
                pass
            raise
        return value
