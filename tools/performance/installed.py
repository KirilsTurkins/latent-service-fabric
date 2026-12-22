"""Private, disposable copies of signed, stopped lsf test fixtures on Linux."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
from types import SimpleNamespace

from tools import run_optimization_benchmarks as harness
from . import machine
from .plan import file_id, fingerprint, PLAN, ROOT


def private(path, directory=False):
    mode = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(mode.st_mode) or mode.st_uid != os.geteuid() or mode.st_mode & 0o077:
        raise ValueError(f"requires private test fixture {path.name}")
    return path


def read(path):
    if private(path).stat().st_size > 65536:
        raise ValueError("fixture metadata exceeds 64 KiB")
    return json.loads(path.read_bytes())


def write(path, value):
    with open(path, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        json.dump(value, stream, sort_keys=True, separators=(",", ":"), allow_nan=False)


def clone(source: Path, folder: Path, *, state=False, options=None):
    """Use only the stopped local test runtime. Never start the live installation."""
    if (not re.fullmatch(r"test-[a-f0-9]{24}", source.name) or source.resolve() != source
            or source.parent.name != "r"):
        raise ValueError("expected an installed disposable test workspace")
    import fcntl

    private(source, True)
    private(folder, True)
    runtime = private(source / "runtime", True)
    origin = private(runtime / "data", True)
    config = read(runtime / "config/node.json")
    if (config["dataDirectory"] != str(origin) or not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", config["bind"])
            or state != ("state" in config) or "isolatedAot" in config or set(config.get("engine", {})) - {"javaGuest"}):
        raise ValueError("unexpected installed test configuration")
    with (runtime / "run.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        total = 0
        for path in origin.rglob("*"):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError("non-local entry in fixture")
            total += path.stat().st_size
            if total > PLAN["state"]["maximum_file_bytes"]:
                raise ValueError("oversized fixture")
        if shutil.disk_usage(folder).free < total + 2 * PLAN["state"]["maximum_file_bytes"]:
            raise ValueError("insufficient free space")
        data = folder / "data"
        shutil.copytree(origin, data)
    config["dataDirectory"] = str(data)
    if state:
        settings = config["state"]
        if (settings["checkpointRoot"] != str(origin / "state-checkpoint")
                or settings["store"]["maximumFileBytes"] != PLAN["state"]["maximum_file_bytes"]
                or settings["createIfMissing"]):
            raise ValueError("protected state fixture required")
        settings["checkpointRoot"] = str(data / "state-checkpoint")
    if options:
        options(config)
    write(folder / "node.json", config)
    client = read(runtime / "config/client/client.json")
    write(folder / "operator.json", client)
    owner = read(source / "last-deployment.json")
    components = [p for p in (data / "releases").rglob("*") if p.is_file() and p.suffix == ".wasm"]
    if not any(file_id(p) == owner["componentDigest"] for p in components):
        raise ValueError("installed release does not contain selected portable bytes")
    return SimpleNamespace(path=folder, source=source, settings=config, state=state, deployed=owner,
                           identity=fingerprint([owner["publication"], owner["componentDigest"],
                                                 config.get("engine", {}), config["execution"], config["cells"]]))


def call(control, fixture, args, *, payload=None, app=False, timeout=30):
    client = fixture.source / "transaction-caller.json" if app else fixture.path / "operator.json"
    command = [control, "--config", private(client), "--output", "json"]
    if fixture.state:
        command.append("--phase4")
    result = subprocess.run(command + args, input=payload, timeout=timeout, capture_output=True)
    if len(result.stdout) > 1024 * 1024:
        raise ValueError("oversized control response")
    doc = json.loads(result.stdout)
    if result.returncode or doc["category"] != "success" or doc["outcomeKnown"] is not True:
        raise RuntimeError(f"unexpected {args[0]} result {doc.get('category')} {doc.get('error', {}).get('code')}")
    return doc["data"]


@contextlib.contextmanager
def serve(binary, control, fixture, *, enforce, cpus, client_cpus, diagnostic=None, shared_group=None,
          ready_seconds=30, diagnostic_stride=1):
    command = [str(binary), "serve", "--config", str(getattr(fixture, 'node', fixture.path / 'node.json'))]
    env = {k: v for k, v in os.environ.items() if not k.startswith("LSF_STAGE_")}
    if diagnostic:
        env.update(LSF_STAGE_STRIDE=str(diagnostic_stride), LSF_STAGE_OUTPUT=str(diagnostic))
    with (machine.node_group(enforce) if shared_group is None
          else contextlib.nullcontext(shared_group)) as group:
        harness.digest(binary)
        harness.digest(control)
        with machine.launch(group, cpus):
            fixture.launches = getattr(fixture, "launches", 0) + 1
            owner = harness.OwnedProcess(command, fixture.path / f"server-{fixture.launches}.log",
                                         "installed", 900, ROOT, env=env)
        try:
            event = owner.ready(timeout=ready_seconds)
            if harness.endpoint(event) != "http://" + fixture.settings["bind"]:
                raise ValueError("unexpected installed endpoint")
            with machine.affinity(client_cpus):
                for _ in range(40):
                    inventory = call(control, fixture, ["node", "get", fixture.settings["nodeId"]])["inventory"]
                    if inventory["health"]["ready"] is True:
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError("installed node did not report readiness")
                yield SimpleNamespace(owner=owner, control=control, group=group, fixture=fixture,
                                      startup_ns=time.monotonic_ns() - owner.started_ns, inventory=inventory)
            owner.stop()
        finally:
            owner.close()
