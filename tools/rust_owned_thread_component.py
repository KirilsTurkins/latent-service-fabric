"""Bind an ordinary Cargo product to the finite host-owned thread component verifier."""
from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass

from tools.rust_capsule_project import digest, read_file, write_json

RECIPE = ('tools/rust_owned_thread_component.py', 'tools/rust_owned_direct_async.py',
          'tools/rust_single_root_std.py',
          'tools/rust_thread_object_graph.py', 'tools/rust_thread_callback_paths.py',
          'tools/rust_timer_object_origin.py', 'tools/rust_cargo_runtime_objects.py',
          'tools/rust_thread_host_catalogue.py',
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


# This finite canonical ABI is shared by the independently compiled host verifier.
# Application package names and captured dependency coordinates are not inputs.
PUBLIC_WORLD = 'examples:greeting/service@1.0.0'
EXPORT = 'examples:greeting/api@1.0.0'
IMPORTS = ('latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0',
           'latent:clock/monotonic@0.1.0')
HTTP = 'latent:http/streaming@0.3.0'
WALL = 'latent:clock/wall@0.1.0'
RECEIPT = 'rust-thread-component.json'


def _declarations(world: bytes, name: str, imports: tuple[str, ...], exported: str) -> bool:
    # Parse only the normalized flat world emitted by the pinned WIT printer.
    text = world.decode().strip()
    prefix = 'world ' + name + ' {'
    if not text.startswith(prefix) or not text.endswith('}'):
        return False
    rows = [line.strip() for line in text[len(prefix):-1].splitlines() if line.strip()]
    return sorted(rows) == sorted([*(f'import {item};' for item in imports), f'export {exported};'])


@dataclass
class Route:
    output: Path
    staging: Path
    contracts: Path
    source_digest: str
    original_digest: str
    inputs: list[dict]
    profile: str
    worker_http: bool = False
    component_digest: str | None = None
    receipt_digest: str | None = None

    def authenticate(self, commands, stage, *arguments):
        try:
            commands.run(stage, self.contracts, *arguments)
        except ValueError as failure:
            # Only a structural rejection from the native verifier is a report
            # about guest compatibility. Tool failures retain their own cause.
            if commands.records and commands.records[-1]['stage'] == stage and commands.records[-1]['exitCode'] == 3:
                raise UnqualifiedLinkedProfile(self.profile, self.inputs) from failure
            raise

    def componentize(self, commands, wasm_tools: Path) -> None:
        original = self.output / 'raw-core.wasm'
        derived = self.staging / 'derived.wasm'
        normal = self.staging / 'normal.wasm'
        final = self.output / 'component.wasm'
        if self.worker_http:
            self.authenticate(commands, 'rust-thread-http-original', '--rust-thread-http-derive-v1', original, derived)
            commands.run('component', wasm_tools, 'component', 'new', derived, '-o', final)
            return
        self.authenticate(commands, 'rust-thread-original', '--rust-thread-derive-v1', original, derived)
        commands.run('component', wasm_tools, 'component', 'new', derived, '-o', normal)
        self.authenticate(commands, 'rust-thread-routing', '--rust-thread-bind-v1', original, normal, final)
        self.retain_component(derived, normal, final)

    def bind_http(self, commands) -> None:
        from tools.rust_original_delta import encode
        original = self.output / 'raw-core.wasm'
        normal = self.output / 'component.wasm'
        delta = self.staging / 'original.delta'
        bound = self.staging / 'authenticated.wasm'
        delta.write_bytes(encode(read_file(original, 1024 * 1024), read_file(normal, 2 * 1024 * 1024)))
        self.authenticate(commands, 'rust-thread-http-routing', '--rust-thread-http-bind-v1', original, normal, delta, bound)
        self.retain_component(self.staging / 'derived.wasm', normal, bound)
        normal.write_bytes(read_file(bound, 2 * 1024 * 1024))

    def retain_component(self, derived: Path, normal: Path, final: Path) -> None:
        self.component_digest = digest(read_file(final, 2 * 1024 * 1024))
        write_json(self.output / RECEIPT, {'formatVersion': 1, 'profile': self.profile,
            'sourceDigest': self.source_digest, 'originalCoreDigest': self.original_digest,
            'derivedCoreDigest': digest(read_file(derived, 1024 * 1024)),
            'normalComponentDigest': digest(read_file(normal, 2 * 1024 * 1024)),
            'componentDigest': self.component_digest, 'authority': 'none'})
        self.receipt_digest = digest(read_file(self.output / RECEIPT))

    def project_wit(self, commands, wasm_tools: Path, source: Path, files: dict[str, bytes],
                    world: str) -> dict[str, bytes]:
        observed = self.staging / 'component-wit'
        declared = self.staging / 'source-wit'
        for stage, input_path, destination in (
                ('rust-thread-final-wit', self.output / 'component.wasm', observed),
                ('rust-thread-source-wit', source / 'wit', declared)):
            commands.run(stage, wasm_tools, 'component', 'wit', input_path, '--no-docs', '--out-dir', destination)
        api = read_file(observed / 'deps/greeting.wit', 16 * 1024)
        shell = read_file(observed / 'component.wit', 16 * 1024)
        current = read_file(declared / 'greeting.wit', 16 * 1024)
        public, separator, source_world = current.partition(b'world service {')
        imports = (*IMPORTS, HTTP) if self.worker_http else IMPORTS
        normalized = api if self.worker_http else api.replace(b'greet: async func(', b'greet: func(', 1)
        if (world != PUBLIC_WORLD or api.count(b'greet: async func(') != 1 or public.split() != normalized.split()
                or not _declarations(separator + source_world, 'service', (*imports, WALL), 'api')
                or not shell.startswith(b'package root:component;')
                or not _declarations(shell.removeprefix(b'package root:component;'), 'root', imports, EXPORT)):
            raise UnqualifiedLinkedProfile(self.profile, self.inputs)
        # Preserve the captured original separately. Use the actual encoded
        # async interface and emitted imports for the package's named world.
        projected = {name: data for name, data in files.items()
                     if not (Path(name).parent.as_posix() == 'wit' and name.endswith('.wit'))}
        declarations = ''.join(f'  import {name};\n' for name in imports)
        projected['wit/world.wit'] = api.rstrip() + ('\n\nworld service {\n' + declarations
                                                      + '  export api;\n}\n').encode()
        return projected

    def verify_final(self, component: bytes, surface: dict) -> None:
        imports = (*IMPORTS, HTTP) if self.worker_http else IMPORTS
        if (digest(component) != self.component_digest or surface['world'] != PUBLIC_WORLD
                or set(surface['imports']) != set(imports) or surface['exports'] != [EXPORT]):
            raise UnqualifiedLinkedProfile(self.profile, self.inputs)

    def check(self) -> None:
        if (digest(read_file(self.output / 'raw-core.wasm', 1024 * 1024)) != self.original_digest
                or digest(read_file(self.output / 'component.wasm', 2 * 1024 * 1024)) != self.component_digest
                or digest(read_file(self.output / RECEIPT)) != self.receipt_digest):
            raise ValueError('rust-thread-component-changed-during-build')

    def materials(self) -> list[dict]:
        raw = read_file(self.output / RECEIPT)
        return [{'name': 'rust-thread-component', 'digest': digest(raw), 'size': len(raw)}]

    def assets(self):
        return ((RECEIPT, 'asset', 'application/vnd.latent.rust.thread-component.v1+json'),)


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
                  source_digest: str, capture_digest: str | None, *, commands=None, contracts: Path | None = None,
                  worker_http: bool = False) -> Route:
    """Observe the original application before any derivation or component encoding."""
    from tools import rust_thread_object_graph as graph
    from tools.rust_capsule_build import retain_raw_core

    try:
        raw = retain_raw_core(module, output, source_digest, maximum=graph.MAX_CORE_BYTES)
        material = prepared_std.material()
        inputs = [{'kind': 'runtime', 'profile': prepared_std.profile, 'digest': digest(material)},
                  {'kind': 'compiler', 'digest': prepared_std.value['tools']['rustc']['digest']}]
        if capture_digest is not None:
            inputs.append({'kind': 'application', 'digest': capture_digest})
        original_digest = digest(raw)
        observation = {'formatVersion': 1, 'profile': prepared_std.profile, 'inputs': inputs,
            'sourceDigest': source_digest, 'coreDigest': original_digest, 'coreBytes': len(raw),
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
    except (OSError, ValueError) as failure:
        raise UnqualifiedProfile() from failure
    if commands is None or contracts is None:
        raise UnqualifiedLinkedProfile(prepared_std.profile, inputs)
    if 'standardTimerSource' in prepared_std.value:
        from tools import rust_timer_object_origin
        rust_timer_object_origin.inspect_native(commands, contracts, output / 'raw-core.wasm', output)
    staging = commands.root.parent / 'rust-thread-component'
    staging.mkdir()
    return Route(output, staging, contracts, source_digest, original_digest, inputs, prepared_std.profile, worker_http)
