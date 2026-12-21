"""Compile the plain, export-only Rust adapter without rebuilding the host macro stack."""
from __future__ import annotations

from pathlib import Path
import re
import tomllib

from tools.rust_capsule_project import digest, read_file

MACRO = b'wit_bindgen::generate!({path: "wit", world: "service"});'
BRIDGE = b'#[cfg(target_arch = "wasm32")]\nmod component {\n    ' + MACRO
GENERATED = "src/lsf_service.rs"
SDK = b'latent-guest = { path = "vendor/lsf/sdk/rust-guest" }'


def select(files, pins):
    """Conservatively leave custom bindings and dependency graphs to Cargo."""
    if (pins["template"]["name"] not in {"greeting", "shipping", "word-count"}
            or any(name not in {"src/lib.rs", "wit/world.wit"} for name in files
                   if name.startswith(("src/", "wit/")))
            or "latent.dependencies.json" in files
            or b"import " in files.get("wit/world.wit", b"")):
        return None
    code = files["src/lib.rs"]
    if (code.count(BRIDGE) != 1 or code.count(b"wit_bindgen") != 1
            or re.search(rb"latent_guest|wit_bindgen_rust_macro|include(?:_bytes|_str)?\s*!|extern\s+crate", code)):
        return None
    manifest = files["Cargo.toml"]
    cargo = tomllib.loads(manifest.decode())
    if (set(cargo) - {"package", "workspace", "lib", "target", "profile"}
            or set(cargo["target"]) != {'cfg(target_arch = "wasm32")'}
            or "build.rs" in files or "build" in cargo["package"]):
        return None
    version = pins["toolchain"]["rust"]["dependencies"]["wit-bindgen"]
    original = f'wit-bindgen = "={version}"'.encode()
    if manifest.count(SDK) != 1 or manifest.count(original) < 1:
        return None

    # Keep both dependencies in the unchanged lock. Only the pinned runtime
    # crate and its support features are needed by standalone CLI output.
    runtime = (f'wit-bindgen = {{ version = "={version}", default-features = false, '
               'features = ["realloc", "async", "std", "bitflags"] }').encode()
    projected = manifest.replace(original, runtime, 1).replace(SDK, SDK[:-2] + b", optional = true }")
    selected = tomllib.loads(projected.decode())
    target = 'cfg(target_arch = "wasm32")'
    if (selected["workspace"] != cargo["workspace"]
            or not selected["target"][target]["dependencies"]["latent-guest"].get("optional")
            or selected["target"][target]["dependencies"]["wit-bindgen"].get("default-features") is not False):
        return None
    return {"Cargo.toml": projected, "src/lib.rs": code.replace(MACRO, b'include!("lsf_service.rs");')}


def prepare(work: Path, files, pins, commands, generator):
    inputs = select(files, pins)
    if inputs is None:
        return None
    output = work.parent / "export-bindings"
    commands.run("export-bindings", generator, "rust", "--out-dir", output, "--world", "service", "wit")
    inputs[GENERATED] = read_file(output / "service.rs", 1024 * 1024)
    for name, value in inputs.items():
        path = work / name
        if name == GENERATED:
            with path.open("xb") as stream:
                stream.write(value)
        else:
            path.write_bytes(value)
    return inputs


def recheck(actual, source, inputs):
    """Check all compiler bytes before reconciling the original source capture."""
    if any(actual.get(path) != value for path, value in inputs.items()):
        raise ValueError("Rust export adapter changed during compilation")
    del actual[GENERATED]
    actual.update({path: source[path] for path in ("src/lib.rs", "Cargo.toml")})
    return [{"name": name, "digest": digest(inputs[path]), "size": len(inputs[path])}
            for name, path in (("rust-export-bindings", GENERATED), ("rust-export-manifest", "Cargo.toml"),
                               ("rust-export-module", "src/lib.rs"))]
