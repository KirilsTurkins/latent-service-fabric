#!/usr/bin/env python3
"""Prepare or check the fixed stream component needed by workspace tests."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tomllib

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.rust_capsule_project import ROOT, checked_path, fresh, read_file, write_json


WAT = "crates/latent-wasmtime/src/host/native-stream-outers.wat"
FIXTURE_ENV = "LSF_TEST_STREAM_OUTERS_COMPONENT"


def fixture_identity(path: Path) -> dict:
    if not path.is_file() or path.is_symlink():
        raise ValueError("canonical-stream-outers-fixture-file")
    data = read_file(path, 64 * 1024)
    if len(data) <= 8 or not data.startswith(b"\0asm"):
        raise ValueError("canonical-stream-outers-fixture-wasm")
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def stream_component(directory: Path, *, prepare: bool) -> Path:
    directory = checked_path(directory)
    if "\n" in str(directory) or "\r" in str(directory) or not directory.is_relative_to(ROOT / "target"):
        raise ValueError("use a workspace directory under target/")
    component = directory / "native-stream-outers.wasm"
    manifest = directory / "inputs.json"
    wat = read_file(ROOT / WAT, 64 * 1024)
    if wat != subprocess.check_output(["git", "cat-file", "blob", "HEAD:" + WAT], cwd=ROOT, timeout=30):
        raise ValueError("use the committed native stream fixture")
    with (ROOT / "tools/toolchain.toml").open("rb") as stream:
        version = tomllib.load(stream)["contracts"]["wasm-tools"]
    inputs = {"watSha256": hashlib.sha256(wat).hexdigest(), "wasm-tools": version}
    if prepare and not directory.exists():
        reported = subprocess.check_output(["wasm-tools", "--version"], text=True, timeout=30)
        if reported.split()[:2] != ["wasm-tools", version]:
            raise ValueError(f"workspace stream fixture requires wasm-tools {version}")
        fresh(directory)
        # Parse exactly the bytes compared with HEAD, even if the file changes.
        subprocess.run(["wasm-tools", "parse", "-o", str(component)], input=wat, check=True, timeout=30)
        write_json(manifest, {**inputs, "component": fixture_identity(component)})
    elif not manifest.is_file():
        raise ValueError("missing stream inputs, run make workspace-prepare with a fresh WORKSPACE_ROOT")
    if json.loads(read_file(manifest, 4096)) != {**inputs, "component": fixture_identity(component)}:
        raise ValueError("stream fixture changed, prepare a fresh WORKSPACE_ROOT")
    return component


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "check"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(stream_component(args.directory, prepare=args.action == "prepare"))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Workspace stream input failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
