"""Build the portable Linux node with a fresh profile from the same source."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

from tools.native_runtime import files
from tools.native_runtime.common import require

ROOT = Path(__file__).resolve().parents[1]
TARGET = "x86_64-unknown-linux-gnu"
LIMIT = 128 * 1024**2
RECIPE = "tools/performance/training.py"


def checked(path):
    with files.regular(path, LIMIT) as fd:
        require(os.fstat(fd).st_uid == os.geteuid(), "foreign-compiler-profile")
        digest, size = files.digest_fd(fd, LIMIT)
        require(size > 0, "empty-compiler-profile")
        return digest


def build(run, environment, toolchain, command, source, features):
    """The two stages share the reviewed build flags and never import a profile."""
    base = environment["RUSTFLAGS"]
    target = Path(environment["CARGO_TARGET_DIR"])
    require(base == "-C target-cpu=x86-64" and "--locked" in command
            and "--release" in command and TARGET in command, "unexpected-native-profile")
    require("LLVM_PROFILE_FILE" not in environment, "external-profile-path")
    sysroot = Path(run(["rustc", "+" + toolchain, "--print", "sysroot"]).decode().strip())
    llvm = sysroot / "lib/rustlib" / TARGET / "bin/llvm-profdata"
    version = run([str(llvm), "--version"]).decode().strip()
    require("LLVM" in version, "install-pinned-llvm-tools-preview")
    echo = target / "capsules/echo"
    inputs = {name: files.digest(echo / name) for name in
              ("capsule.json", "contracts.json", "deployment.json", "echo-capsule.wasm")}
    recipe = files.digest(ROOT / RECIPE)
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="native-profile-", dir=target) as owned:
        root = Path(owned)
        require(not any(c.isspace() for c in owned), "profile-path-with-spaces")
        merged = root / "node.profdata"
        try:
            with tempfile.TemporaryDirectory(dir=root) as stage:
                instrumented = Path(stage)
                raw = instrumented / "node.profraw"
                environment.update(CARGO_TARGET_DIR=stage, RUSTFLAGS=base + " -Cprofile-generate=" + stage)
                generate = ["cargo", "+" + toolchain, "build", "--locked", "--release", "--target", TARGET,
                            "-p", "latent", "-p", "latentd", "--bin", "latent", "--bin", "latentd", *features]
                print('{"nativeBuildStage":"instrumented-node"}', flush=True)
                run(generate, timeout=7200, maximum=8_388_608)
                bins = instrumented / TARGET / "release"
                print('{"nativeBuildStage":"package-self-test"}', flush=True)
                run([sys.executable, "-B", "-m", "tools.performance.training", str(bins), str(echo), stage],
                    timeout=300, maximum=1_048_576)
                checked(raw)
                run([str(llvm), "merge", "-o", str(merged), str(raw)], timeout=120)
                profile = checked(merged)
            require(files.digest(ROOT / RECIPE) == recipe
                    and all(files.digest(echo / name) == digest for name, digest in inputs.items())
                    and run(["git", "rev-parse", "HEAD"]).decode().strip() == source, "profile-input-changed")
            environment.update(CARGO_TARGET_DIR=str(target), RUSTFLAGS=base + " -Cprofile-use=" + str(merged))
            print('{"nativeBuildStage":"profiled-native-executables"}', flush=True)
            run(command, timeout=7200, maximum=8_388_608)
            require(checked(merged) == profile, "changed-compiler-profile")
            return {"profileSha256": profile, "sourceCommit": source, "llvm": version,
                    "crateLockSha256": files.digest(ROOT / "Cargo.lock"), "generate": generate,
                    "training": RECIPE, "recipeSha256": recipe, "inputs": inputs,
                    "rustflags": base + " -Cprofile-use=<generated-profile>"}
        finally:
            environment.update(RUSTFLAGS=base, CARGO_TARGET_DIR=str(target))
