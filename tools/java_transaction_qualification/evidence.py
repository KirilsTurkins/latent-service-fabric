"""Bounded original observations; an observer never supplies durable authority."""
from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time

from tools.phase2_operator_process import Client, Process, diagnostic_code, diagnostic_grpc
from tools.rust_capsule_project import read_file

from .inputs import decode, digest, require


def encoded(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


class Evidence:
    def __init__(self, directory: Path):
        directory.mkdir(mode=0o700)
        self.directory = directory
        self.files, self.cases, self.total = [], [], 0
        self.lock = threading.RLock()

    @staticmethod
    def verify(directory: Path, original: dict, *, sealed=False, observe=None):
        """Check original bytes and return only the named observations at final comparison."""
        require(directory.is_dir() and not directory.is_symlink()
                and isinstance(original, dict) and set(original) == {"files", "bytes", "cases"}
                and isinstance(original["files"], list) and len(original["files"]) <= 1024
                and isinstance(original["cases"], list) and len(original["cases"]) <= 64,
                "original-bounded-evidence-inventory")
        names, total, observations = set(), 0, {}
        for row in original["files"]:
            require(isinstance(row, dict) and set(row) == {"path", "bytes", "digest"}
                    and isinstance(row["path"], str) and re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,95}", row["path"])
                    and row["path"] not in names and type(row["bytes"]) is int and 0 <= row["bytes"] <= 1048576,
                    "original-distinct-evidence-file")
            path = directory / row["path"]
            require(path.is_file() and not path.is_symlink(), "original-evidence-regular-file")
            raw = read_file(path, 1048576)
            require(len(raw) == row["bytes"] and digest(raw) == row["digest"], "original-evidence-file-drift")
            if observe is not None:
                observe(path.name, raw)
            names.add(row["path"])
            total += len(raw)
            if sealed and path.name.startswith("case-") and path.suffix == ".json":
                case = path.stem[5:]
                value = decode(raw, 1048576)
                require(value["passed"] is True and isinstance(value["observed"], dict),
                        "original-case-result")
                observations[case] = value["observed"]
        if sealed:
            # inventory.json itself is bound by the caller's campaign receipt.
            require("inventory.json" not in names and observations.keys() == set(original["cases"]),
                    "original-sealed-cases")
            names.add("inventory.json")
        require({path.name for path in directory.iterdir()} == names and type(original["bytes"]) is int
                and original["bytes"] == total <= 33554432
                and all(isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name)
                        and "case-" + name + ".json" in names for name in original["cases"])
                and len(set(original["cases"])) == len(original["cases"]),
                "original-evidence-counts-or-files-drift")
        return observations

    @classmethod
    def retain(cls, directory: Path, original: dict):
        cls.verify(directory, original)
        value = cls.__new__(cls)
        value.directory, value.files, value.cases, value.total = directory, list(original["files"]), list(original["cases"]), original["bytes"]
        value.lock = threading.RLock()
        return value

    def write(self, name: str, raw: bytes) -> dict:
        # The one cancellation request may finish while a privileged read is
        # being recorded. Reserve bytes/files and publish together; concurrent
        # observations cannot each spend the same remaining evidence capacity.
        with self.lock:
            return self._write(name, raw)

    def _write(self, name: str, raw: bytes) -> dict:
        require(isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,95}", name),
                "closed-evidence-file-name")
        require(isinstance(raw, bytes) and len(raw) <= 1048576 and len(self.files) < 1024
                and self.total + len(raw) <= 33554432, "original-evidence-byte-bound")
        path = self.directory / name
        with path.open("xb") as target:
            target.write(raw)
        path.chmod(0o600)
        record = {"path": name, "bytes": len(raw), "digest": digest(raw)}
        self.files.append(record)
        self.total += len(raw)
        return record

    def record(self, name: str, value) -> dict:
        return self.write(name + ".json", encoded(value))

    def stream(self, name: str, raw: bytes) -> dict:
        require(isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,95}", name),
                "closed-evidence-file-name")
        require(isinstance(raw, bytes), "original-evidence-byte-bound")
        if not raw:
            return {"empty": True, "bytes": 0, "digest": digest(raw)}
        return self.write(name, raw)

    def passed(self, name: str, observed: dict):
        with self.lock:
            require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name)
                    and name not in self.cases and len(self.cases) < 64,
                    "bounded-distinct-measured-case")
            self.record("case-" + name, {"passed": True, "observed": observed})
            self.cases.append(name)

    def summary(self):
        with self.lock:
            return {"files": list(self.files), "bytes": self.total, "cases": list(self.cases)}


class RecordingClient(Client):
    """The original single-call CLI path, with raw output retained before checks.

    No argv or credential bytes are recorded. Failed or uncertain mutations are
    never retried. The inherited process owner positively reaps every CLI.
    """
    def __init__(self, executable, directory, cancellation, deadline, evidence, *, phase4=False, profile="operator"):
        require(type(phase4) is bool, "explicit-cli-transaction-profile")
        super().__init__(executable, directory, cancellation, deadline)
        self.evidence = evidence
        self.phase4 = phase4
        self.profile = profile

    def call(self, *arguments, codes=(0,), timeout=25, cutoff=None):
        self.cancellation.check()
        until = min(self.deadline, self.deadline if cutoff is None else cutoff)
        require(self.calls < 256 and time.monotonic() < until,
                "original-cli-campaign-bound")
        if self.node:
            self.node.drain()
        require(time.monotonic() < until, 'original-cli-campaign-bound')
        prefix = [self.executable, "--output", "json"]
        if self.phase4:
            prefix.append("--phase4")
        if self.config:
            prefix += ["--config", str(self.config)]
            if self.profile is not None:
                prefix += ["--profile", self.profile]
        self.calls += 1
        ordinal = self.calls
        process = Process(prefix + [str(value) for value in arguments], self.directory,
                          self.environment, self.cancellation, maximum=1048576)
        result = None
        try:
            result = process.complete(min(until, time.monotonic() + timeout))
        finally:
            process.close()
            stdout = self.evidence.stream(f"cli-{ordinal:03d}.stdout", bytes(process.buffers[0]))
            stderr = self.evidence.stream(f"cli-{ordinal:03d}.stderr", bytes(process.buffers[1]))
            self.evidence.record(f"cli-{ordinal:03d}-process", {
                "exitStatus": process.owner.process.returncode,
                "reaped": process.closed and process.owner.finished,
                "stdout": stdout, "stderr": stderr})
        if self.node:
            self.node.drain()
        value = decode(result.stdout, 1048576)
        if result.returncode not in codes and self.node is not None:
            # Observe the original node process before cleanup can change its
            # state. A live process is not evidence that its RPC or store works.
            status = self.node.owner.process.poll()
            self.evidence.record(f"cli-{ordinal:03d}-node-owner", {
                "exited": status is not None, "exitStatus": status,
                "observedBeforeCleanup": True})
        require(result.returncode in codes,
                f"cli-exit-call-{ordinal}-status-{result.returncode}-code-{diagnostic_code(value)}"
                f"-grpc-{diagnostic_grpc(value)}")
        require(isinstance(value, dict) and value.get("schemaVersion") == "latent.cli.result.v1"
                and type(value.get("outcomeKnown")) is bool and isinstance(value.get("data"), dict),
                "actual-cli-result-contract")
        require(result.returncode != 0 or value["category"] == "success", "actual-cli-success-category")
        return value


def waited_children():
    """Linux children retired in the observation interval, including helper descendants."""
    import resource
    value = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {"userMicros": round(value.ru_utime * 1_000_000),
            "systemMicros": round(value.ru_stime * 1_000_000),
            "inputBlocks": value.ru_inblock, "outputBlocks": value.ru_oublock,
            "minorFaults": value.ru_minflt, "majorFaults": value.ru_majflt}


def native(client: RecordingClient, executable: Path, stage: str, *arguments, timeout=60):
    """One owned native helper; its original output and actual exit are evidence."""
    require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", stage), "native-helper-stage")
    client.cancellation.check()
    before = waited_children() if stage.startswith("native-recovery-") else None
    started = time.monotonic_ns()
    process = Process([str(executable), *[str(value) for value in arguments]], client.directory,
                      client.environment, client.cancellation, maximum=1048576)
    result = None
    try:
        result = process.complete(min(client.deadline, time.monotonic() + timeout))
    finally:
        process.close()
        elapsed = time.monotonic_ns() - started
        cost = {}
        if before is not None:
            counters = {key: value - before[key] for key, value in waited_children().items()}
            cost["recoveryInterval"] = {"wallNs": elapsed, "waitedChildren": counters}
        stdout = client.evidence.stream(stage + ".stdout", bytes(process.buffers[0]))
        stderr = client.evidence.stream(stage + ".stderr", bytes(process.buffers[1]))
        client.evidence.record(stage + "-process", {**cost,
            "exitStatus": process.owner.process.returncode,
            "reaped": process.closed and process.owner.finished,
            "stdout": stdout, "stderr": stderr})
    require(result.returncode == 0, "native-helper-refused-" + stage)
    return result.stdout
