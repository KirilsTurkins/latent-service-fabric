"""Build the native archive's state-only counter with the maintained Rust SDK."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil

from tools import guest_compatibility_build as compatibility
from tools.rust_capsule_build import Commands, compile_contracts, package_inputs
from tools.rust_capsule_project import ROOT, create, fresh, read_file, read_json, snapshot

SOURCES = ROOT / "packaging/linux/examples/counter"
WORLD = "examples:native-counter/service@1.0.0"


def project_inputs(work: Path) -> dict[str, bytes]:
    """Reuse the SDK, dependency lock, ABI and schema of the transaction recipe."""
    template = work / "template"
    create(template, "transactional-aggregate", "native-counter")
    inputs = snapshot(template)
    project = json.loads(inputs["capsule-project.json"])
    project["world"] = WORLD
    project["limits"]["effectCount"] = 0
    inputs["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    inputs["src/lib.rs"] = read_file(SOURCES / "component.rs")
    inputs["wit/world.wit"] = read_file(SOURCES / "world.wit")
    # Capture both SDK interface sources. Only state is imported by this world.
    binding = json.loads(inputs["transaction-binding.json"])
    binding["operations"] = [row for row in binding["operations"] if row["operation"] in ("update", "query")]
    inputs["transaction-binding.json"] = json.dumps(binding, indent=2).encode() + b"\n"
    return inputs


def build(root: Path, contracts: Path, *, sources: Path = SOURCES):
    root = fresh(root)
    work, output = root / "project", fresh(root / "package")
    inputs = project_inputs(root)
    if sources != SOURCES:
        inputs["src/lib.rs"] = read_file(sources / "component.rs")
        inputs["wit/world.wit"] = read_file(sources / "world.wit")
    for name, raw in inputs.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    environment = dict(os.environ, CARGO_TARGET_DIR=str(root / "target"))
    # The native build targets x86_64. Its target-cpu flag cannot apply to Wasm.
    environment.pop("RUSTFLAGS", None)
    commands = Commands(work, root, environment, deadline_seconds=1500, command_seconds=1200)
    target = "wasm32-unknown-unknown"
    commands.run("counter-compile", "cargo", "build", "--locked", "--release", "--lib", "--target", target)
    wasm = Path(shutil.which("wasm-tools") or "wasm-tools").resolve(strict=True)
    component = output / "component.wasm"
    commands.run("counter-component", wasm, "component", "new", root / "target" / target / "release/native_counter.wasm",
                 "-o", component)
    surface = compile_contracts(commands, contracts, inputs, WORLD, root / "surface")
    if surface["imports"] != ["latent:state/key-value@0.2.0"]:
        raise ValueError("unexpected counter imports")
    for name in ("contracts.json", "wit-lock.json", "surface.json"):
        (output / name).write_bytes(read_file(root / "surface" / name))
    compatibility.inspect(commands, wasm, output, surface, files=inputs)
    package_inputs(output, read_json(work / "capsule-project.json"), surface, inputs, read_file(component))
    (output / "component.rs").write_bytes(inputs["src/lib.rs"])


def assets(directory: Path) -> dict[str, Path]:
    """Return the closed package inputs and the files used by the operator."""
    layers = read_json(directory / "package-source.json")["layers"]
    files = {"package-source.json", "deployment.json", "component.rs"}
    for layer in layers:
        path = Path(layer["source"])
        if path.is_absolute() or ".." in path.parts or path.as_posix() != layer["path"]:
            raise ValueError("counter layer outside example")
        files.add(layer["path"])
    return {"examples/counter/" + name: directory / name for name in sorted(files)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--contracts", required=True, type=Path)
    arguments = parser.parse_args()
    build(arguments.root, arguments.contracts.resolve(strict=True))
