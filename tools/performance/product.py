"""Select the deployable candidate and describe optimization choices explicitly."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import installed
from .plan import file_id
from .score import require

LATENCY = {"optimization": "fast-compile", "allocator": "pooling"}
ON_DEMAND_LATENCY = {"optimization": "fast-compile", "allocator": "on-demand"}


def configuration(arm):
    if arm.get("engine") != "latency":
        return None

    def apply(config):
        engine = config.setdefault("engine", {})
        require(set(engine) <= {"javaGuest"}, "unexpected engine settings")
        single = sum(cell["capacity"] for cell in config.get("cells", [])) == 1
        engine.update(ON_DEMAND_LATENCY if single or engine.get("javaGuest") else LATENCY)
    return apply


def select(fixture, policy):
    if policy is not None:
        # Keep the workload identity tied to the input fixture. Only the
        # product's declared allocator and compiler choices may vary.
        policy(fixture.settings)
        fixture.node = fixture.path / "engine.json"
        installed.write(fixture.node, fixture.settings)


def directory(args, side):
    if side == "candidate" and getattr(args, "runtime_package", None):
        return args.runtime_package / "bin"
    return getattr(args, side) / "target/release"


def package(root: Path, source: dict):
    """Match an already authenticated, extracted release to the clean checkout."""
    def read(name):
        path = root / name
        require(not path.is_symlink() and path.stat().st_size <= 1024**2, "invalid build identity")
        return json.loads(path.read_bytes())

    metadata = read("release-source.json")
    provenance = read("build-provenance.json")
    definition = provenance["predicate"]["buildDefinition"]
    params = definition["internalParameters"]
    profile = params["profile"]
    sha = source["commit"]
    require("developmentTest" not in metadata and metadata["target"] == "x86_64-unknown-linux-gnu"
            and re.fullmatch(r"[a-f0-9]{64}", profile["profileSha256"])
            and params["rustc"].strip() == source["compiler"] and profile["sourceCommit"] == sha
            and metadata["sourceCommit"] == definition["externalParameters"]["sourceCommit"] == sha
            and profile["crateLockSha256"] == source["lock"][7:]
            and params["rustflags"] == "-C target-cpu=x86-64 -Cprofile-use=<generated-profile>",
            "expected the normal profiled runtime from the selected commit")
    hashes = {}
    for name in ("latent", "latentd", "latent-aot-compiler"):
        local = "bin/" + name
        path = root / local
        require(path.resolve() == path and path.is_file(), "missing regular native product")
        actual = file_id(path)
        matches = [s["digest"]["sha256"] for s in provenance["subject"] if s["name"] == local]
        require(matches == [actual[7:]], "installed executable differs from build provenance")
        hashes[local] = actual
    return dict(source, files=hashes, features="native release", recipe=profile,
                provenance=file_id(root / "build-provenance.json"))
