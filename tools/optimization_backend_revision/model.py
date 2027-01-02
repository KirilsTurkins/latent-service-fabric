"""Finite diagnostic population and supplied identity construction."""
from tools.optimization_revision_runner.model import population

COLLECTOR = "standalone::measurements::comparison::revision::phase1_revision_backend_collector"


def plan(profile: str, repetition: int = 1) -> dict:
    full = profile == "full"
    return {"schema": "latent.phase1.paired-plan.v1", "profile": profile,
            "repetition": repetition, "warmup_samples": 40 if full else 2,
            "measured_samples": 400 if full else 4,
            "maximum_run_seconds": "600" if full else "120",
            "maximum_output_bytes": "16777216"}


def identity(builds, variant, environment):
    source = builds["builds"][variant]["source"]
    binary = builds["builds"][variant]["executables"]["backend"]
    echo = builds["harness"]["echo"]["component"]
    return {"schema": "latent.phase1.measurement-identity.v1",
            "source": {**{name: source[name] for name in ("commit", "tree", "cargo_lock_sha256")}, "dirty": False},
            "build": builds["build"], "environment": environment,
            "binary": {name: binary[name] for name in ("sha256", "bytes")},
            "fixtures": [{"name": "echo", **{name: echo[name] for name in ("sha256", "bytes")}}]}
