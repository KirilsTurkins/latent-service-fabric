"""Construct the Rust WASI socket provider from the maintained TCP implementation."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import tomllib

from tools.build_observation import file_identity
from tools.dotnet_guest import composer
from tools.rust_capsule_project import ROOT, checked_path, digest, fresh, inventory, read_file, write_json

PROFILE = 'rust-wasi-p2-tcp-v1'
TARGET = 'wasm32-wasip2'
WASI = '0.2.9'
SDK = 'sdk/rust-wasi-socket'
SHARED = 'sdk/dotnet-guest/runtime'
MODULES = {'poll.rs': 'socket/poll.rs', 'quota.rs': 'http/quota.rs', 'streams.rs': 'socket/streams.rs',
           'tcp.rs': 'socket/tcp.rs', 'udp.rs': 'socket/udp.rs', 'closed_support.rs': 'closed_support.rs'}
WIT = {'io': 'socket/wit/deps/io.wit', 'sockets': 'socket/wit/deps/sockets.wit',
       **{name: 'wit/deps/' + name + '.wit' for name in ('clocks', 'cli', 'filesystem', 'random')}}
PLATFORM = ('clock', 'network', 'network-nonblocking', 'random')
RECIPE = ('tools/rust_wasi_socket.py', 'tools/rust_wasi_socket_compose.py',
          'tools/dotnet_guest/internal_io.py', 'tools/dotnet_guest/composer.py',
          'tools/toolchain.toml', *(SDK + '/' + n for n in ('Cargo.toml.in', 'Cargo.lock', 'lib.rs', 'ip-name-lookup.wit.in')),
          SHARED + '/socket/wit/world.wit', *(SHARED + '/' + f for f in (*MODULES.values(), *WIT.values())),
          *('wit/platform/' + name + '/package.wit' for name in PLATFORM))
RUNTIME_DIGEST = 'sha256:2d36a923c2ad92eedfb288ebaa0aae5005fe6f56aa86abf3011f9cfba7487c05'
RUNTIME_SIZE = 150_597


def source_inventory():
    return inventory({name: read_file(ROOT / name) for name in RECIPE})


def insert_once(text, marker, addition):
    if text.count(marker) != 1:
        raise ValueError('rust-wasi-socket-interface-preimage')
    return text.replace(marker, addition + marker, 1)


def stage(directory: Path):
    src = directory / 'src'
    deps = directory / 'wit/deps'
    src.mkdir(parents=True)
    deps.mkdir(parents=True)
    shutil.copyfile(ROOT / SDK / 'Cargo.toml.in', directory / 'Cargo.toml')
    shutil.copyfile(ROOT / SDK / 'Cargo.lock', directory / 'Cargo.lock')
    shutil.copyfile(ROOT / SDK / 'lib.rs', src / 'lib.rs')
    for name, original in MODULES.items():
        shutil.copyfile(ROOT / SHARED / original, src / name)
    for name in PLATFORM:
        shutil.copyfile(ROOT / 'wit/platform' / name / 'package.wit', deps / ('latent-' + name + '.wit'))
    for name, original in WIT.items():
        text = read_file(ROOT / SHARED / original).decode()
        if 'package wasi:' not in text or '@0.2.6;' not in text:
            raise ValueError('rust-wasi-socket-package-preimage')
        text = text.replace('@0.2.6', '@' + WASI)
        if name == 'random':
            text += '\ninterface insecure-seed { insecure-seed: func() -> tuple<u64, u64>; }\n'
        if name == 'sockets':
            text = insert_once(text, '  enum ip-address-family {',
                '  variant ip-address {\n    ipv4(ipv4-address),\n    ipv6(ipv6-address),\n  }\n\n')
            text += '\n' + read_file(ROOT / SDK / 'ip-name-lookup.wit.in').decode()
        (deps / (name + '.wit')).write_text(text, encoding='utf-8')
    world = read_file(ROOT / SHARED / 'socket/wit/world.wit').decode()
    world = world.replace('latent:dotnet-socket-runtime', 'latent:rust-wasi-socket-runtime').replace('@0.2.6', '@' + WASI)
    world = insert_once(world, '    export wasi:io/poll',
        '    import latent:random/random@0.1.0;\n    export wasi:random/insecure-seed@0.2.9;\n'
        '    export wasi:sockets/ip-name-lookup@0.2.9;\n')
    (directory / 'wit/world.wit').write_text(world, encoding='utf-8')


def build_component(project: Path, output: Path, *, cargo: Path, rustc: Path, wasm: Path, cargo_home: Path, fetch=False):
    from tools.rust_capsule_build import Commands

    stage(project)
    pins = tomllib.loads(read_file(ROOT / 'tools/toolchain.toml').decode())
    environment = {'PATH': os.pathsep.join((str(rustc.parent), str(wasm.parent), os.defpath)),
        'HOME': str(output), 'CARGO_HOME': str(cargo_home), 'RUSTC': str(rustc),
        'CARGO_TARGET_DIR': str(project / 'target'), 'CARGO_INCREMENTAL': '0',
        'CARGO_NET_OFFLINE': 'true', 'RUSTUP_AUTO_INSTALL': '0', 'LANG': 'C.UTF-8',
        'CARGO_ENCODED_RUSTFLAGS': '\x1f'.join(('--remap-path-prefix=' + str(project) + '=/runtime',
                                                 '--remap-path-prefix=' + str(cargo_home) + '=/cargo'))}
    commands = Commands(project, output, environment)
    rust_version = commands.run('rust-version', rustc, '--version').decode().split()
    tool_version = commands.run('wasm-tools-version', wasm, '--version').decode().split()
    if rust_version[:2] != ['rustc', pins['rust']['toolchain']] or tool_version[:2] != ['wasm-tools', pins['contracts']['wasm-tools']]:
        raise ValueError('rust-wasi-socket-toolchain-pin')
    if fetch:
        environment['CARGO_NET_OFFLINE'] = 'false'
        try:
            commands.run('fetch-runtime-crates', cargo, 'fetch', '--locked', '--target', 'wasm32-unknown-unknown')
        finally:
            environment['CARGO_NET_OFFLINE'] = 'true'
    commands.run('compile', cargo, 'build', '--locked', '--offline', '--release', '--lib', '--target', 'wasm32-unknown-unknown')
    core = project / 'target/wasm32-unknown-unknown/release/latent_rust_wasi_socket.wasm'
    component = output / 'socket-runtime.wasm'
    commands.run('component', wasm, 'component', 'new', core, '-o', component)
    commands.run('validate', wasm, 'validate', '--features', 'all', component)
    return file_identity(component, 'socket-runtime')


def observe(directory: Path):
    component = file_identity(checked_path(directory / 'socket-runtime.wasm'), 'socket-runtime', RUNTIME_SIZE)
    wac = file_identity(checked_path(directory / 'wac'), 'component-composer', composer.SIZE)
    if component['digest'] != RUNTIME_DIGEST or component['size'] != RUNTIME_SIZE:
        raise ValueError('rust-wasi-socket-runtime-identity')
    if wac['digest'] != composer.DIGEST or wac['size'] != composer.SIZE:
        raise ValueError('rust-wasi-socket-composer-identity')
    return {'formatVersion': 1, 'profile': PROFILE, 'target': TARGET,
            'recipeDigest': digest(source_inventory()), 'component': component, 'composer': wac}


def prepare(output: Path, *, cargo: Path, rustc: Path, wasm: Path, wac: Path, cargo_home: Path, fetch=False):
    original = file_identity(checked_path(wac), 'component-composer', composer.SIZE)
    if original['digest'] != composer.DIGEST or original['size'] != composer.SIZE:
        raise ValueError('rust-wasi-socket-composer-identity')
    output = fresh(checked_path(output))
    with tempfile.TemporaryDirectory(prefix='lsf-prepared-wasi-socket-') as work:
        build_component(Path(work), output, cargo=checked_path(cargo), rustc=checked_path(rustc),
                        wasm=checked_path(wasm), cargo_home=checked_path(cargo_home), fetch=fetch)
    shutil.copyfile(wac, output / 'wac')
    (output / 'wac').chmod(0o700)
    receipt = observe(output)
    write_json(output / 'INSTALL-COMPLETE.json', receipt)
    return receipt
