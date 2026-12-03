"""Closed normal-builder boundary for the unqualified owned thread component.

The source/runtime selection is implemented separately. This boundary remains
closed until the actual private executor and canonical ABI graph is checked;
neither a source receipt nor an opaque guest pool handle opens it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

RECIPE = ('tools/rust_owned_thread_component.py',
          'tools/rust_thread_object_graph.py', 'tools/rust_thread_callback_paths.py',
          'crates/latent-component-threading/src/rust_catalogue/original-wit-metadata.bin',
          'crates/latent-component-threading/src/rust_catalogue/adapted-wit-metadata.bin')


def adapt_original_public_wit(core: bytes) -> bytes:
    """Selected THREAD metadata effect; ordinary synchronous Core ABI survives.

    Only the complete authenticated original WIT payload may be adapted. The
    exact original and adapted metadata remain captured recipe inputs. Default
    runtime profiles do not call this explicit thread-specific transformation.
    """
    from tools import rust_thread_object_graph as graph
    from tools.rust_thread_callback_paths import section
    from tools.rust_capsule_project import ROOT, read_file
    graph.require(len(core) <= 1024 * 1024, 'rust-thread-public-wit-core-bound')
    base = ROOT / 'crates/latent-component-threading/src/rust_catalogue'
    original = read_file(base / 'original-wit-metadata.bin', 16 * 1024)
    adapted = read_file(base / 'adapted-wit-metadata.bin', 16 * 1024)
    graph.require(core[:8] == b'\0asm\x01\0\0\0', 'rust-thread-public-wit-core-encoding')
    reader = graph.Reader(core[8:])
    output = bytearray(core[:8])
    changed = False
    count = 0
    while reader.p < len(reader.raw):
        graph.require(count < 512, 'rust-thread-public-wit-section-bound')
        count += 1
        kind = reader.byte()
        payload = reader.blob(reader.number())
        name = graph.Reader(payload).name() if kind == 0 else None
        if name and name.startswith('component-type'):
            graph.require(not changed and payload == original,
                          'rust-thread-authentic-original-wit-required')
            payload = adapted
            changed = True
        output.extend(section(kind, payload))
    graph.require(changed, 'rust-thread-authentic-original-wit-required')
    return bytes(output)


class Route(Protocol):
    def materials(self, output: Path) -> list[dict]: ...
    def assets(self) -> tuple[tuple[str, str, str], ...]: ...
    def check(self) -> None: ...
    def componentize(self, commands, wasm_tools: Path, module: Path,
                     output: Path, source_digest: str) -> None: ...
    def verify_final(self, component: bytes, surface: dict) -> None: ...


class UnqualifiedProfile(ValueError):
    def __init__(self):
        super().__init__('rust-thread-private-executor-and-canonical-graph-unqualified')


def select(prepared_std, rustc: Path) -> Route:
    # The prepared sysroot alone supplies no private executor or canonical ABI proof.
    raise UnqualifiedProfile()


class UnqualifiedLinkedProfile(UnqualifiedProfile):
    def __init__(self, profile: str, inputs: list[dict]):
        super().__init__()
        self.profile = profile
        self.inputs = inputs


def select_linked(prepared_std, rustc: Path, module: Path, output: Path,
                  source_digest: str, capture_digest: str | None) -> Route:
    """Bind the refusal to the ordinary Cargo product and selected runtime."""
    from tools import rust_thread_object_graph as graph
    from tools.rust_capsule_build import retain_raw_core
    from tools.rust_capsule_project import digest, write_json

    try:
        return select(prepared_std, rustc)
    except UnqualifiedProfile as refusal:
        # The original error remains authoritative if diagnostic retention fails.
        try:
            raw = retain_raw_core(module, output, source_digest, maximum=graph.MAX_CORE_BYTES)
            material = prepared_std.material()
            inputs = [{'kind': 'runtime', 'profile': prepared_std.profile, 'digest': digest(material)},
                      {'kind': 'compiler', 'digest': prepared_std.value['tools']['rustc']['digest']}]
            if capture_digest is not None:
                inputs.append({'kind': 'application', 'digest': capture_digest})
            observation = {'formatVersion': 1, 'profile': prepared_std.profile, 'inputs': inputs,
                'sourceDigest': source_digest, 'coreDigest': digest(raw), 'coreBytes': len(raw),
                'preparedBuildIdentity': prepared_std.value['identity'], 'authority': 'none'}
            try:
                _, imports, _ = graph.code(raw)
            except ValueError:
                observation['importInspection'] = 'unsupported-core-encoding'
            else:
                modules = ('$root', 'latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0')
                observation.update(importInspection='linked-function-declarations',
                    functionImports=len(imports), runtimeFunctionImports={
                        name: sum(module_name == name for module_name, _ in imports) for name in modules})
            (output / 'rust-standard-runtime.json').write_bytes(material)
            write_json(output / 'rust-thread-linked-core.json', observation)
        except (OSError, ValueError):
            raise refusal
        raise UnqualifiedLinkedProfile(prepared_std.profile, inputs) from refusal
