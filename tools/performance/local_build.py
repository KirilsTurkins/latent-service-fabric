"""Build the signed local-call workload with the reviewed installed Rust kit."""
from __future__ import annotations

import argparse
import copy
from pathlib import Path
import subprocess
import time

from tools.dev_workflow import build, paths, project, snapshot, state
from tools.dev_workflow.common import decode, encode, require
from .plan import ROOT

SOURCES = ROOT / "benchmarks/local-call"
ROLES = ("caller", "callee", "middle", "leaf")
CALLER = "run: async func(which: u32) -> u32;"
CALLEE = ("answer: async func(mode: u32, text: string) -> u32; "
          "fail: func() -> result<u32, string>; trap: func() -> u32;")
INVOKE = "latent:service/invoke@0.1.0"


def source(role):
    parent = role in ("caller", "middle")
    api = "greeting" if role == "caller" else "callee"
    functions = CALLER if role == "caller" else CALLEE
    service = f"import {INVOKE}; " if parent else ""
    wit = (f"package examples:{api}@1.0.0;\ninterface api {{ {functions} }}\n"
           f"world service {{ {service}export api; }}\n")
    mapping = f', with: {{"{INVOKE}": latent_guest::bindings::service}}' if parent else ""
    parts = ['#[cfg(target_arch = "wasm32")]\nmod component {',
             'wit_bindgen::generate!({path: "wit", world: "service", generate_all' + mapping + '});',
             (SOURCES / "common.rs").read_text()]
    if parent:
        parts.append((SOURCES / "dispatch.rs").read_text())
    if role == "caller":
        parts.append((SOURCES / "caller.rs").read_text())
    else:
        parts.append((SOURCES / "callee.rs").read_text())
        parts.append('async fn forward(text: &str) -> u32 { ' +
            ('dispatch("local-leaf", "examples:callee/api@1.0.0", 1, text).await'
             if role == "middle" else 'let _ = text; panic!("missing local service edge")') + ' }')
    return api, wit, "\n".join([*parts, "export!(Capsule);", "}", ""])


def author(payload, directory, role):
    entry = decode(paths.read(payload, "templates.json"))["templates"]["greeting"]
    template = payload / entry["path"]
    manifest = decode(paths.read(template, "template.json"))
    descriptor = copy.deepcopy(manifest["project"])
    require(descriptor["language"] == "rust" and role in ROLES, "local-rust-kit-required")
    project.scaffold(template, directory, manifest, entry["identity"])
    app = directory / "app"
    recipe = decode(paths.read(app, "capsule-project.json"))
    name = "local-" + ("callee" if role == "middle" else role)
    for filename in ("Cargo.toml", "Cargo.lock"):
        cargo = paths.read(app, filename).decode()
        old = 'name = "' + recipe["name"] + '"'
        require(cargo.count(old) == 1, "local-call-template-package")
        (app / filename).write_text(cargo.replace(old, 'name = "' + name + '"'), newline="\n")
    api, wit, component = source(role)
    descriptor.update(name=name, service="examples/" + name)
    recipe.update(name=name, service=descriptor["service"], world=f"examples:{api}/service@1.0.0")
    recipe["limits"].update(memoryBytes={"caller": 67108864, "middle": 25165824}.get(role, 8388608),
                            cpuFuel=1000000000, wallTimeLimitMillis=5000, childCalls=16)
    (app / "capsule-project.json").write_bytes(encode(recipe))
    (app / "src/lib.rs").write_text(component, newline="\n")
    (app / "wit/world.wit").write_text(wit, newline="\n")
    if role in ("caller", "middle"):
        invocation = app / "wit/deps/invocation"
        invocation.mkdir(parents=True)
        paths.write_new(invocation / "package.wit", paths.read(app, "vendor/lsf/wit/platform/invocation/package.wit"))
    (directory / "latent.project.json").write_bytes(encode(descriptor))
    return descriptor


def build_guest(work, role, payload, installation):
    directory = work / role
    descriptor = author(payload, directory, role)
    record, content = snapshot.observe(directory, descriptor["inputRoots"], tuple(descriptor["exclude"]))
    root = work / ("test-" + role)
    root.mkdir(mode=0o700)
    (root / "snapshots").mkdir(mode=0o700)
    target = root / "snapshots" / record["identity"][7:]
    snapshot.materialize(target, record, content)
    trust = project.trust_identity(descriptor)
    saved = {"descriptor": descriptor, "trust": trust, "source": str(target), "snapshot": record["identity"]}
    state.atomic(root, "project.json", saved)
    build.execute(root, target, descriptor, payload, trusted=trust, cli=installation / "bin/latent")
    return build.accepted(root, saved)[1]["artifacts"]["component"]


def sign(work, payload, signed, *, chain):
    inputs = []
    for role in (("caller", "middle", "leaf") if chain else ("caller", "callee")):
        root = work / ("test-" + role)
        saved = state.load(root, "project.json")
        directory, _ = build.accepted(root, saved)
        inputs.append(directory / saved["descriptor"]["build"]["outputRoot"])
    from tools.dev_workflow import tool_inventory
    descriptor = saved["descriptor"]
    tool_inventory.check(payload, descriptor, "linux-x86_64")
    signer, = [tool["path"] for tool in descriptor["build"]["tools"] if tool["name"] == "test-signer"]
    subprocess.run([payload / signer, "demo-sign", signed, *inputs], check=True, timeout=90,
                   stdout=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", required=True, type=Path)
    parser.add_argument("--installation", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    args.work.mkdir(mode=0o700)
    for role in ROLES:
        start = time.monotonic_ns()
        digest = build_guest(args.work, role, args.kit, args.installation)
        print(role, digest, time.monotonic_ns() - start, flush=True)


if __name__ == "__main__":
    main()
