"""Build the common driver and immutable source arms in independent Cargo roots."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from .plan import REFERENCE, ROOT, file_id, signature
from .score import SHA, require

WEB = """set -euo pipefail
cargo build -p latent-toolchain-smoke --example web-contract --target wasm32-unknown-unknown --release --locked
mkdir -p target/capsules/web-contract
wasm-tools component new target/wasm32-unknown-unknown/release/examples/web_contract.wasm -o target/capsules/web-contract/component.wasm
wasm-tools validate target/capsules/web-contract/component.wasm
"""


def query(root, *argv):
    return subprocess.check_output(argv, cwd=root, text=True, timeout=30).strip()


def source(root):
    commit = query(root, "git", "rev-parse", "HEAD")
    require(SHA.fullmatch(commit) and not query(root, "git", "status", "--porcelain"),
            "use a clean checkout at the requested commit")
    require(Path(query(root, "git", "rev-parse", "--show-toplevel")).resolve() == root,
            "source must be the repository root")
    return {"commit": commit, "tree": query(root, "git", "rev-parse", "HEAD^{tree}"),
            "lock": file_id(root / "Cargo.lock"), "compiler": query(root, "rustc", "-Vv"),
            "recipe": file_id(root / "tools/build_optimization_bench.sh"),
            "profile": "release", "features": "locked workspace defaults"}


def build(root, role, *, reuse=False):
    before = source(root)
    target = root / "target"
    stamp = target / ("performance-" + role + ".json")
    require(not target.is_symlink() and "CARGO_TARGET_DIR" not in os.environ,
            "use independent target roots")
    if role == "reference":
        require(before["commit"] == REFERENCE, "wrong beta.1 source")
    if not reuse:
        if role == "driver":
            subprocess.run(["bash", "-euc", "source tools/phase0_build_environment.sh\n"
                            "phase0_reject_inherited_build_overrides\nphase0_reject_hidden_cargo_configuration\n"
                            "phase0_release_cargo build --locked --release -p latent-optimization-bench "
                            "--bin optimization-client --bin optimization-state"], cwd=root, check=True, timeout=3600)
        elif role == "diagnostic":
            subprocess.run(["bash", "-euc", "source tools/phase0_build_environment.sh\n"
                            "phase0_reject_inherited_build_overrides\nphase0_reject_hidden_cargo_configuration\n"
                            "phase0_release_cargo build --locked --release -p latent -p latentd "
                            "--features latentd/measurement-stages"], cwd=root, check=True, timeout=3600)
        else:
            subprocess.run(["bash", "tools/build_optimization_bench.sh", "full"], cwd=root, check=True, timeout=3600)
            if role == "reference":
                subprocess.run(["bash", "-c", WEB], cwd=root, check=True, timeout=900)
    names = (["release/optimization-client", "release/optimization-state"] if role == "driver" else ["release/latentd", "release/latent"])
    if role == "reference":
        names.extend(["release/optimization-native", "capsules/optimization/optimization-capsule.wasm",
                      "capsules/web-contract/component.wasm"])
    digests = {name: file_id(target / name) for name in names}
    require(before == source(root), "build changed source")
    identity = {**before, "files": digests}
    if role == "diagnostic":
        identity.update(features="measurement-stages", profile="diagnostic")
    if reuse:
        require(json.loads(stamp.read_bytes()) == identity, "stale build or different binary")
    else:
        stamp.write_text(json.dumps(identity, sort_keys=True) + "\n", encoding="utf-8")
    return identity


def prepare(args):
    control, candidate = args.reference.resolve(), args.candidate.resolve()
    require(args.mode not in ("full", "state", "portable") or control != candidate, "full comparison needs distinct roots")
    reference = build(control, "reference", reuse=args.reuse)
    role = "diagnostic" if args.mode == "profile" else "candidate"
    require(role != "diagnostic" or candidate != control, "profile needs a separate candidate")
    if getattr(args, "runtime_package", None):
        from .product import package
        selected = package(args.runtime_package, source(candidate))
    else:
        selected = reference if candidate == control else build(candidate, role, reuse=args.reuse)
    if getattr(args, "engine", "default") == "latency":
        from .product import LATENCY, ON_DEMAND_LATENCY
        selected = dict(selected, engine="latency", settings={"ordinary": LATENCY, "singleOrJava": ON_DEMAND_LATENCY})
    driver = build(ROOT, "driver", reuse=args.reuse)
    args.driver = ROOT / "target/release/optimization-client"
    require(reference["compiler"] == selected["compiler"], "compiler changed between arms")
    if args.mode in ("full", "state", "portable"):
        require(selected["commit"] != REFERENCE, "candidate is the control")
    return {"schema": "lsf.performance.campaign.v1", "plan": signature(), "reference": reference,
            "candidate": selected, "driver": driver, "mode": args.mode, "complete": False}
