"""Explicit host tests for trusted Rust starters using the installed offline SDK."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile

from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.dev_guest_tools import linker, stage_registry, unpack_zig
from tools.dev_workflow.common import require
from tools.guest_authoring_install import verified_project
from tools.rust_capsule_build import validate_project


def command(sdk: Path, test_filter: str | None) -> list[str]:
    args = [str(sdk / "rust/bin/cargo"), "test", "--offline", "--locked", "--lib"]
    if test_filter is not None:
        require(re.fullmatch(r"[\w:][\w:.-]{0,255}", test_filter), "use-a-rust-unit-test-name-or-substring")
        args.append(test_filter)
    return args


def run(project: Path, test_filter: str | None) -> int:
    payload, inputs, _ = verified_project(project, "rust")
    sdk = payload / "sdk"
    args = command(sdk, test_filter)
    validate_project(inputs.files)
    require("latent.dependencies.json" not in inputs.files, "rust-host-tests-use-only-the-installed-starter-graph")
    print("Rust host unit tests (trusted local code, offline Cargo)", flush=True)
    with tempfile.TemporaryDirectory(prefix="lsf-rust-host-") as directory:
        root = Path(directory)
        # Keep parent .cargo configuration and all target, registry and
        # writable lock state separate from the author's project.
        work = root / "app"
        for name, raw in inputs.files.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                target.write(raw)
        home = root / "cargo"
        stage_registry(sdk / "registry", home / "registry", lambda: None)
        zig = unpack_zig(sdk / "zig.tar.xz", root / "zig", lambda: None)
        env = build_environment(root)
        env.update(PATH=str(sdk / "rust/bin") + os.pathsep + os.defpath, HOME=directory,
                   CARGO_HOME=str(home), CARGO_NET_OFFLINE="true", CARGO_TARGET_DIR=str(root / "target"),
                   RUSTC=str(sdk / "rust/bin/rustc"), RUSTUP_AUTO_INSTALL="0",
                   CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=str(linker(zig, root)))
        result = run_bounded_result(args, work, env, 600, 4 * 1024 * 1024)
        inputs.check_unchanged()
        sys.stdout.buffer.write(result.stdout)
        sys.stderr.buffer.write(result.stderr)
        return result.returncode
