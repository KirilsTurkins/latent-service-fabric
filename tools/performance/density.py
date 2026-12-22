"""Dormant service population for an active mixed traffic comparison."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

from tools import run_optimization_benchmarks as harness
from tools.optimization_runner import fixtures
from .plan import file_id
from .score import require


def prepare(directory: Path, packages, settings, count):
    """Add real publications without giving each idle service a new client or credential."""
    require(count in (8, 1000), "unsupported dormant population")
    source = packages[-1]
    require("credentials" in source and "signed" not in source, "a local RPC tenant is required")
    tenant = source["credentials"]["tenant"]
    wasm = source["component"].read_bytes()
    require(len(wasm) <= 64 * 1024, "unexpected dormant component size")
    require(shutil.disk_usage(directory).free >= 1024**3, "need one GiB free before preparing dormant services")
    manifest = json.loads(source["manifest"].read_bytes())
    deployment = json.loads(source["deployment"].read_bytes())
    require(manifest["metadata"]["tenant"] == deployment["metadata"]["tenant"] == tenant,
            "unexpected dormant service owner")
    # Each publish and deployment needs an attempt and outcome. The
    # development node's in-memory journal fills after 128 pairs.
    settings["audit"] = {"mode": "durable", "records": 8192}
    for field in ("releaseEntries", "deployments"):
        settings["catalogs"][field] = max(settings["catalogs"][field], len(packages) + count)
    name = b"lsf-dormant-service-v1"
    prefix = fixtures.leb(len(name)) + name
    header = wasm + b"\x00" + fixtures.leb(len(prefix) + 4) + prefix
    root = directory / "dormant"
    root.mkdir(mode=0o700)
    identities = hashlib.sha256()
    checks = []
    for index in range(count):
        label = f"idle-{index:04}"
        service = f"{tenant}/{label}"
        component = root / (label + ".wasm")
        component.write_bytes(header + index.to_bytes(4, "big"))
        checksum = file_id(component)
        manifest["metadata"]["name"] = service
        manifest["component"]["digest"] = checksum
        deployment["metadata"]["name"] = label
        deployment["spec"].update(service=service, release=checksum)
        package = {**source, "manifest": root / (label + "-manifest.json"),
                   "deployment": root / (label + "-deployment.json"), "component": component}
        fixtures.write(package["manifest"], manifest)
        fixtures.write(package["deployment"], deployment)
        packages.append(package)
        identities.update(f"{service} {checksum}\n".encode())
        if index in (0, count // 2, count - 1):
            checks.append((label, service, checksum))
    return {"count": count, "identity": "sha256:" + identities.hexdigest(), "checks": checks}


def verify(host, credentials, population, step):
    """Read metadata at the boundaries without preparing an idle component."""
    profile = fixtures.cli_config(host.path, host.address, f"idle-{step}.json", **credentials)
    for label, service, checksum in population["checks"]:
        reply = harness.cli(host.control, profile, ["deployment", "get", label],
                            host.path / f"inspect-{step}-{label}.json")
        row = reply["data"]["deployment"]["manifest"]["spec"]
        require(row["service"] == service and row["release"] == checksum, "dormant deployment changed")
