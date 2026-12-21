"""Close the stock Rust sysroot's private WASI calls over ordinary admitted imports."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from tools.build_observation import file_identity
from tools.dotnet_guest import internal_io
from tools.rust_capsule_project import checked_path, read_json, write_json
from tools.rust_wasi_socket import (ORIGINAL_NUMERIC_RECIPE, PROFILE, TARGET, WASI, WASI_WALL_ENTROPY,
    WASI_TIMERS, WASI_WALL_ENTROPY_TIMERS, WASI_WITH_TIMERS, WASI_WITH_WALL, build_type, observe)

# Historical installers are accepted only with the same authenticated component and composer.
PREVIOUS_RECIPES = {
    PROFILE: {ORIGINAL_NUMERIC_RECIPE, 'sha256:e546be6c5f0b0957d2e28c32506b0d697fabb4b7fbcd1d66d7ce91ada110f52e',
              'sha256:25a9baf6c9b090ebdea77f4f20619adf57a8b7dfbd35a152ceec075129a3feb8',
              'sha256:0d4d78ce28017f1337e966e886883e407e4e7df10feed7a69bd9e29d0457cca8',
              'sha256:da56ee6d38baf0ffa26caf029ba8620b67a19ffe1b217a0a62184b057f3fec86'},
    WASI_WALL_ENTROPY: {'sha256:3e99c78b7a537e53065472f4df64c1afab801c22a3bec33cd20ebed2aabcd4b8',
                        'sha256:063c68310da022d4ab8ef40ac1a52d0c109d91b1daa7b899ebaeb7def09aa228',
                        'sha256:8f8cd1e74ad86b268f2f4c00f39ec8fb5c5f7d028a517657007b615f3a6b1c36',
                        'sha256:538a4b970c84b6a3c62ce0db107394f9691a3c30fb45151537582e315fc92b7b'},
}

V2_RECIPES = {
    PROFILE: 'sha256:63013885fe3726f7dd56e9d1ca7821955241dd95dad8952754416bb4efb19541',
    WASI_WALL_ENTROPY: 'sha256:a47298cad0af3cc4e30e7fbe0c1baf7cbff0d467dde48b4f780ea4567463bbfb',
}


V3_RECIPES = {
    PROFILE: 'sha256:a86e77e26c4d0f76073d7f16a2023277367885ffa449bd6472065571c6941a10',
    WASI_WALL_ENTROPY: 'sha256:09a945330a9a5572573ead1194cacba69220dc2516a5275c02ae6ba762771b22',
}


V3_BEFORE_COMBINED = {
    PROFILE: 'sha256:d226a91614c6e388c65408a54b2760adca98de077c730df43619878b2c4f292c',
    WASI_TIMERS: 'sha256:ff0d47ef670432d589e2d569464bf4520bc73af38f2639bbdc41e4991ca1a0ff',
    WASI_WALL_ENTROPY: 'sha256:c9f3a7d2e66988b12bd4899fe0baf9edbf04b900dae3cad79fe83b369fa0cc13',
}


V3_BEFORE_BINDGEN_UPDATE = {
    PROFILE: 'sha256:3155cc04821c7f3f8fc0b1196e4a90bea220552d858cb5c48e68e461624275cb',
    WASI_WALL_ENTROPY: 'sha256:c814a83c224352eeffeed164ac0bc894037b9084210a6f4623bc42b9397930f9',
    WASI_TIMERS: 'sha256:6b48574d0b916e2d437097b94bdbd82f8d2146e21417b5564bcda655aae0f944',
    WASI_WALL_ENTROPY_TIMERS: 'sha256:8f0d65ff8c860679430b5b3236d5aed5d05d3bc5d61f040eb44bdcd78ee57b8e',
}


def recipe_version(profile, recipe):
    if any(profile in known and recipe == known[profile] for known in
           (V3_RECIPES, V3_BEFORE_COMBINED, V3_BEFORE_BINDGEN_UPDATE)):
        return 3
    if profile not in WASI_WITH_TIMERS:
        if isinstance(recipe, str) and recipe in PREVIOUS_RECIPES[profile]:
            return 1
        if recipe == V2_RECIPES[profile]:
            return 2
    return 4


TARGETS = {name.replace('@0.2.6', '@' + WASI): operations
           for name, operations in internal_io.SOCKET_TARGETS.items()}


def public_functions(graph):
    result = {}
    for iface, functions in internal_io.functions(graph, 'exports').items():
        result[iface] = {}
        for name, value in functions.items():
            if value['kind'] != 'async-freestanding':
                raise ValueError('rust-wasi-socket-public-async-value-contract-required')
            result[iface][name] = internal_io.shape(graph, value)
    if not result:
        raise ValueError('rust-wasi-socket-public-export-required')
    return result


def shipped_sysroot(rustc: Path, commands):
    sysroot = Path(commands.run('wasi-rust-sysroot', rustc, '--print', 'sysroot').decode().strip()).resolve(strict=True)
    libdir = sysroot / 'lib/rustlib' / TARGET / 'lib'
    files = sorted(path for path in libdir.rglob('*') if path.is_file())
    if not 1 <= len(files) <= 256 or sum(path.stat().st_size for path in files) > 384 * 1024 * 1024:
        raise ValueError('rust-wasi-socket-shipped-sysroot-bound')
    linker = sysroot / 'lib/rustlib/x86_64-unknown-linux-gnu/bin'
    if not any(path.name.startswith('libstd-') and path.suffix == '.rlib' for path in files):
        raise ValueError('rust-wasi-socket-standard-library-required')
    files.extend([linker / 'rust-lld', linker / 'wasm-component-ld'])
    return [file_identity(checked_path(path), str(path.relative_to(sysroot))) for path in files]


class Runtime:
    def __init__(self, path: Path, rustc: Path, wasm: Path, commands, *, profile=PROFILE):
        self.profile = profile
        self.path, self.rustc, self.wasm = checked_path(path), rustc, wasm
        self.commands = commands
        self.receipt = read_json(self.path / 'INSTALL-COMPLETE.json')
        self.check()
        self.sysroot = shipped_sysroot(self.rustc, self.commands)

    @property
    def build_type(self):
        return build_type(self.profile, version=recipe_version(self.profile, self.receipt['recipeDigest']))

    def check(self):
        recipe = self.receipt.get('recipeDigest')
        version = recipe_version(self.profile, recipe)
        expected = observe(self.path, profile=self.profile, version=version)
        if version < 4:
            expected['recipeDigest'] = recipe
        if expected != self.receipt or read_json(self.path / 'INSTALL-COMPLETE.json') != self.receipt:
            raise ValueError('rust-wasi-socket-prepared-runtime-changed')

    def compose(self, module: Path, output: Path):
        run = self.commands.run
        original = json.loads(run('wasi-original-wit', self.wasm, 'component', 'wit', module, '--json'))
        supplied = self.path / 'socket-runtime.wasm'
        adapter = json.loads(run('wasi-runtime-wit', self.wasm, 'component', 'wit', supplied, '--json'))
        exports = public_functions(original)
        imports = set(internal_io.functions(original, 'imports'))
        private = {name for name in imports if name.startswith('wasi:')}
        if not private or any(not name.endswith('@' + WASI) for name in private):
            raise ValueError('rust-wasi-socket-pinned-private-interface-required')
        compiler = SimpleNamespace(wasm=self.wasm, commands=self.commands, run=run)
        targets = TARGETS
        if self.profile in WASI_WITH_WALL:
            streams = 'wasi:io/streams@' + WASI
            targets = {**TARGETS, streams: TARGETS[streams] | {'[method]output-stream.blocking-write-and-flush'}}
        selected, projection = internal_io.prepare(compiler, module, supplied, output / 'wasi-private-io',
            original, targets=targets, profile=self.profile)
        final = output / 'component.wasm'
        run('wasi-compose', self.path / 'wac', 'plug', selected, '--plug', supplied, '-o', final)
        run('wasi-validate', self.wasm, 'validate', '--features', 'all', final)
        actual = json.loads(run('wasi-final-wit', self.wasm, 'component', 'wit', final, '--json'))
        expected = (imports - private) | set(internal_io.functions(adapter, 'imports'))
        if set(internal_io.functions(actual, 'imports')) != expected or public_functions(actual) != exports:
            raise ValueError('rust-wasi-socket-final-interface-mismatch')
        self.check()
        if self.sysroot != shipped_sysroot(self.rustc, self.commands):
            raise ValueError('rust-wasi-socket-sysroot-changed')
        write_json(output / 'rust-wasi-socket-composition.json', {'profile': self.profile, 'target': TARGET,
            'installed': self.receipt, 'shippedSysroot': self.sysroot, 'raw': file_identity(module, 'stock-compiler-output'),
            'actualPrivateImports': sorted(private), 'projection': projection, 'finalImports': sorted(expected),
            'component': file_identity(final, 'composed-component')})
