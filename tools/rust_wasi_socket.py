"""Construct the Rust WASI socket provider from the maintained TCP implementation."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import tomllib

from tools.build_observation import file_identity
from tools.dotnet_guest import composer
from tools.rust_standard_logging_inputs import (WASI_SOCKETS, WASI_TCP as PROFILE, WASI_WALL_ENTROPY,
    WASI_TIMERS, WASI_WALL_ENTROPY_TIMERS, WASI_WITH_TIMERS, WASI_WITH_WALL)
from tools.rust_capsule_project import ROOT, checked_path, digest, fresh, inventory, read_file, write_json

TARGET = 'wasm32-wasip2'
WASI = '0.2.9'
SDK = 'sdk/rust-wasi-socket'
V3_TIMER_RUNTIME_DIGEST = 'sha256:3b8e63ed24276dc3c02ece97a156b3b22523827ad7734abfa68ff811d7c7703d'
TIMER_RUNTIME_DIGEST = 'sha256:90b8cd529986d549ccd86361f84991d968732a9dd6e468d364199dc27bb72a73'
V3_TIMER_RUNTIME_SIZE = 162512
TIMER_RUNTIME_SIZE = 162_338
V3_SECURE_TIMER_RUNTIME_DIGEST = 'sha256:c796396259da5113fc9e11de827c541e7773cf5c940ed0c8fe26e957fa7512ae'
SECURE_TIMER_RUNTIME_DIGEST = 'sha256:d1cd6f04c2b6ce7ab15e3622ca8c7734f69092c33bd6127f09cae9319b1369cf'
V3_SECURE_TIMER_RUNTIME_SIZE = 167675
SECURE_TIMER_RUNTIME_SIZE = 167_774
SHARED = 'sdk/dotnet-guest/runtime'
MODULES = {'quota.rs': 'http/quota.rs', 'streams.rs': 'socket/streams.rs',
           'tcp.rs': 'socket/tcp.rs', 'udp.rs': 'socket/udp.rs', 'closed_support.rs': 'closed_support.rs'}
WIT = {'io': 'socket/wit/deps/io.wit', 'sockets': 'socket/wit/deps/sockets.wit',
       **{name: 'wit/deps/' + name + '.wit' for name in ('clocks', 'cli', 'filesystem', 'random')}}
PLATFORM = ('clock', 'network', 'network-nonblocking', 'random')
RECIPE = ('tools/rust_wasi_socket.py', 'tools/rust_wasi_socket_compose.py', 'tools/rust_standard_clock_profile.py',
          'tools/dotnet_guest/internal_io.py', 'tools/dotnet_guest/composer.py',
          'tools/toolchain.toml', *(SDK + '/' + n for n in ('Cargo.toml.in', 'Cargo.lock', 'lib.rs', 'poll.rs')),
          SHARED + '/socket/wit/world.wit', *(SHARED + '/' + f for f in (*MODULES.values(), *WIT.values())),
          *('wit/platform/' + name + '/package.wit' for name in PLATFORM))
LEGACY_RUNTIME_DIGEST = 'sha256:2d36a923c2ad92eedfb288ebaa0aae5005fe6f56aa86abf3011f9cfba7487c05'
V2_RUNTIME_DIGEST = 'sha256:44760f78b3bf61dfc9487721594ffb3dc7afb8f324b13aa1a80693ee7615ca9e'
V3_RUNTIME_DIGEST = 'sha256:e67e5b0731082d8383dfc2d8773bafc7515d720201bb1050f1ef303375a68fbf'
RUNTIME_DIGEST = 'sha256:dff89e38376bcd08ac11f3f53c0829faf96492dfd7ccdbcde5f0930a574a2724'
LEGACY_RUNTIME_SIZE = 150_597
V2_RUNTIME_SIZE = 150_593
V3_RUNTIME_SIZE = 150_601
RUNTIME_SIZE = 150_711
LEGACY_SECURE_RUNTIME_DIGEST = 'sha256:d1cdfab1947f5c76f2c35e59d4385fb717fc677312bb83853e7f2796ef6a980f'
V2_SECURE_RUNTIME_DIGEST = 'sha256:920d8753864c4aa1926dc39fde969eb4cb1f6af947ee844fbe012ac0f7106cdc'
V3_SECURE_RUNTIME_DIGEST = 'sha256:508c740de8e1f0d0fd748c70de0014bcfb9cc7d92e47302824ff242799a9332c'
SECURE_RUNTIME_DIGEST = 'sha256:83a4dee911315b4436ae0a3eff13654538e0752fd0abd4a5fe619a9056291eab'
LEGACY_SECURE_RUNTIME_SIZE = 154_963
V2_SECURE_RUNTIME_SIZE = 154_958
V3_SECURE_RUNTIME_SIZE = 155_188
SECURE_RUNTIME_SIZE = 155_030
# The original numeric recipe retains its pinned provider and composer identities.
ORIGINAL_NUMERIC_RECIPE = 'sha256:974365955a718f8fe2032de47275ece2d7fd6044888827df28b678b34ecdb138'


def recipe_files(profile=PROFILE):
    if profile not in WASI_SOCKETS:
        raise ValueError('rust-wasi-socket-profile')
    sources = RECIPE
    if profile in WASI_WITH_WALL:
        sources = (*sources, SDK + '/granted_time_random.rs', SDK + '/blocking_write.rs.in')
    if profile in WASI_WITH_TIMERS:
        sources = (*sources, SDK + '/timer_wait.rs', 'wit/platform/activation-runtime/package.wit')
    return sources


def source_inventory(profile=PROFILE):
    return inventory({name: read_file(ROOT / name) for name in recipe_files(profile)})


def insert_once(text, marker, addition):
    if text.count(marker) != 1:
        raise ValueError('rust-wasi-socket-interface-preimage')
    return text.replace(marker, addition + marker, 1)


def stage_granted_support(src: Path):
    support = (src / 'closed_support.rs').read_text(encoding='utf-8')
    begin = support.index('impl clocks::wall_clock::Guest for ClosedRuntime {')
    end = support.index('impl filesystem::preopens::Guest for ClosedRuntime {', begin)
    if digest(support[begin:end].encode()) != 'sha256:070bf719619bedf1a88ee34e46564d38d45de446f8d139e5e89914365f6fac03':
        raise ValueError('rust-wasi-socket-clock-and-random-preimage')
    (src / 'closed_support.rs').write_text(
        support[:begin] + 'include!("granted_time_random.rs");\n' + support[end:], encoding='utf-8')
    shutil.copyfile(ROOT / SDK / 'granted_time_random.rs', src / 'granted_time_random.rs')
    streams = src / 'streams.rs'
    streams.write_text(insert_once(streams.read_text(encoding='utf-8'),
        '    fn blocking_flush(&self) -> Result<(), WasiError> {',
        read_file(ROOT / SDK / 'blocking_write.rs.in').decode()), encoding='utf-8')


def stage(directory: Path, *, profile=PROFILE):
    if profile not in WASI_SOCKETS:
        raise ValueError('rust-wasi-socket-profile')
    src = directory / 'src'
    deps = directory / 'wit/deps'
    src.mkdir(parents=True)
    deps.mkdir(parents=True)
    shutil.copyfile(ROOT / SDK / 'Cargo.toml.in', directory / 'Cargo.toml')
    shutil.copyfile(ROOT / SDK / 'Cargo.lock', directory / 'Cargo.lock')
    # The Rust WASI ABI owns its blocking Pollable. CLR profiles drive their own timer pump.
    for name in ('lib.rs', 'poll.rs'):
        shutil.copyfile(ROOT / SDK / name, src / name)
    for name, original in MODULES.items():
        shutil.copyfile(ROOT / SHARED / original, src / name)
    if profile in WASI_WITH_WALL:
        stage_granted_support(src)
    for name in PLATFORM:
        shutil.copyfile(ROOT / 'wit/platform' / name / 'package.wit', deps / ('latent-' + name + '.wit'))
    for name, original in WIT.items():
        text = read_file(ROOT / SHARED / original).decode()
        if 'package wasi:' not in text or '@0.2.6;' not in text:
            raise ValueError('rust-wasi-socket-package-preimage')
        text = text.replace('@0.2.6', '@' + WASI)
        if name == 'random':
            text += '\ninterface insecure-seed { insecure-seed: func() -> tuple<u64, u64>; }\n'
        if profile in WASI_WITH_WALL and name == 'random':
            text = insert_once(text, '    get-random-bytes:', '    get-random-u64: func() -> u64;\n')
        if profile in WASI_WITH_WALL and name == 'io':
            text = insert_once(text, '      blocking-flush: async func()',
                '      blocking-write-and-flush: async func(contents: list<u8>) -> result<_, stream-error>;\n')
        if profile in WASI_WITH_WALL and name == 'clocks':
            text = insert_once(text, '    now: func() -> datetime;', '    resolution: func() -> datetime;\n')
        (deps / (name + '.wit')).write_text(text, encoding='utf-8')
    world = read_file(ROOT / SHARED / 'socket/wit/world.wit').decode()
    world = world.replace('latent:dotnet-socket-runtime', 'latent:rust-wasi-socket-runtime').replace('@0.2.6', '@' + WASI)
    world = insert_once(world, '    export wasi:sockets/ip-name-lookup',
        '    import latent:random/random@0.1.0;\n    export wasi:random/insecure-seed@0.2.9;\n')
    if profile in WASI_WITH_WALL:
        world = insert_once(world, '    export wasi:io/poll', '    import latent:clock/wall@0.1.0;\n')
    if profile in WASI_WITH_TIMERS:
        shutil.copyfile(ROOT / 'wit/platform/activation-runtime/package.wit', deps / 'latent-runtime.wit')
        world = insert_once(world, '    export wasi:io/poll', '    import latent:runtime/activation@0.1.0;\n')
        shutil.copyfile(ROOT / SDK / 'timer_wait.rs', src / 'timer_wait.rs')
        lib = src / 'lib.rs'
        lib.write_text(insert_once(lib.read_text(encoding='utf-8'), 'mod poll;', 'mod timer_wait;\n'), encoding='utf-8')
        poll = src / 'poll.rs'
        body = insert_once(poll.read_text(encoding='utf-8'), '            if targets.is_empty() {',
            '            if targets.is_empty() && ready.is_empty() {\n'
            '                crate::timer_wait::until(deadline.expect("missing timer"), now);\n'
            '                continue;\n'
            '            }\n')
        poll.write_text(body, encoding='utf-8')
    (directory / 'wit/world.wit').write_text(world, encoding='utf-8')


def build_component(project: Path, output: Path, *, cargo: Path, rustc: Path, wasm: Path, cargo_home: Path, fetch=False, profile=PROFILE):
    from tools.rust_capsule_build import Commands
    from tools.rust_standard_clock_profile import RUST_COMMIT

    stage(project, profile=profile)
    pins = tomllib.loads(read_file(ROOT / 'tools/toolchain.toml').decode())
    environment = {'PATH': os.pathsep.join((str(rustc.parent), str(wasm.parent), os.defpath)),
        'HOME': str(output), 'CARGO_HOME': str(cargo_home), 'RUSTC': str(rustc),
        'CARGO_TARGET_DIR': str(project / 'target'), 'CARGO_INCREMENTAL': '0',
        'CARGO_NET_OFFLINE': 'true', 'RUSTUP_AUTO_INSTALL': '0', 'LANG': 'C.UTF-8',
        'CARGO_ENCODED_RUSTFLAGS': '\x1f'.join(('--remap-path-prefix=' + str(project) + '=/runtime',
                                                 '--remap-path-prefix=' + str(cargo_home) + '=/cargo'))}
    commands = Commands(project, output, environment)
    rust_version = commands.run('rust-version', rustc, '--version', '--verbose').decode().splitlines()
    tool_version = commands.run('wasm-tools-version', wasm, '--version').decode().split()
    if (f"release: {pins['rust']['toolchain']}" not in rust_version or f'commit-hash: {RUST_COMMIT}' not in rust_version
            or tool_version[:2] != ['wasm-tools', pins['contracts']['wasm-tools']]):
        raise ValueError('rust-wasi-socket-toolchain-pin')
    sysroot = Path(commands.run('rust-sysroot', rustc, '--print', 'sysroot').decode().strip())
    if not sysroot.is_absolute() or '\x1f' in str(sysroot):
        raise ValueError('rust-wasi-socket-sysroot-path')
    # When rust-src is installed, rustc expands inlined core panic locations to
    # local paths. Match the names embedded in the official target libraries.
    library = sysroot / 'lib/rustlib/src/rust'
    environment['CARGO_ENCODED_RUSTFLAGS'] += '\x1f--remap-path-prefix=' + str(library) + '=/rustc/' + RUST_COMMIT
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


def build_type(profile, *, version=4, historical=False):
    name = {PROFILE: 'rust-wasi-socket-capsule', WASI_WALL_ENTROPY: 'rust-wasi-socket-wall-entropy-capsule',
            WASI_TIMERS: 'rust-wasi-socket-timers-capsule',
            WASI_WALL_ENTROPY_TIMERS: 'rust-wasi-socket-wall-entropy-timers-capsule'}[profile]
    if historical:
        version = 1
    if version not in (1, 2, 3, 4) or (profile in WASI_WITH_TIMERS and version < 3):
        raise ValueError('rust-wasi-socket-version')
    return f'https://latent.dev/build/{name}/v{version}'


def observe(directory: Path, *, profile=PROFILE, version=4, historical=False):
    if profile not in WASI_SOCKETS:
        raise ValueError('rust-wasi-socket-profile')
    versions = {
        WASI_TIMERS: {3: (V3_TIMER_RUNTIME_DIGEST, V3_TIMER_RUNTIME_SIZE),
                      4: (TIMER_RUNTIME_DIGEST, TIMER_RUNTIME_SIZE)},
        WASI_WALL_ENTROPY_TIMERS: {3: (V3_SECURE_TIMER_RUNTIME_DIGEST, V3_SECURE_TIMER_RUNTIME_SIZE),
                                  4: (SECURE_TIMER_RUNTIME_DIGEST, SECURE_TIMER_RUNTIME_SIZE)},
        PROFILE: {1: (LEGACY_RUNTIME_DIGEST, LEGACY_RUNTIME_SIZE), 2: (V2_RUNTIME_DIGEST, V2_RUNTIME_SIZE),
                  3: (V3_RUNTIME_DIGEST, V3_RUNTIME_SIZE),
                  4: (RUNTIME_DIGEST, RUNTIME_SIZE)},
        WASI_WALL_ENTROPY: {1: (LEGACY_SECURE_RUNTIME_DIGEST, LEGACY_SECURE_RUNTIME_SIZE),
                            2: (V2_SECURE_RUNTIME_DIGEST, V2_SECURE_RUNTIME_SIZE),
                            3: (V3_SECURE_RUNTIME_DIGEST, V3_SECURE_RUNTIME_SIZE),
                            4: (SECURE_RUNTIME_DIGEST, SECURE_RUNTIME_SIZE)},
    }
    if (1 if historical else version) not in versions[profile]:
        raise ValueError('rust-wasi-socket-version')
    expected_digest, expected_size = versions[profile][1 if historical else version]
    component = file_identity(checked_path(directory / 'socket-runtime.wasm'), 'socket-runtime', expected_size)
    wac = file_identity(checked_path(directory / 'wac'), 'component-composer', composer.SIZE)
    if component['digest'] != expected_digest or component['size'] != expected_size:
        raise ValueError('rust-wasi-socket-runtime-identity')
    if wac['digest'] != composer.DIGEST or wac['size'] != composer.SIZE:
        raise ValueError('rust-wasi-socket-composer-identity')
    return {'formatVersion': 1, 'profile': profile, 'target': TARGET,
            'recipeDigest': digest(source_inventory(profile)), 'component': component, 'composer': wac}


def prepare(output: Path, *, cargo: Path, rustc: Path, wasm: Path, wac: Path, cargo_home: Path, fetch=False, profile=PROFILE):
    original = file_identity(checked_path(wac), 'component-composer', composer.SIZE)
    if original['digest'] != composer.DIGEST or original['size'] != composer.SIZE:
        raise ValueError('rust-wasi-socket-composer-identity')
    output = fresh(checked_path(output))
    with tempfile.TemporaryDirectory(prefix='lsf-prepared-wasi-socket-') as work:
        build_component(Path(work), output, cargo=checked_path(cargo), rustc=checked_path(rustc),
                        wasm=checked_path(wasm), cargo_home=checked_path(cargo_home), fetch=fetch, profile=profile)
    shutil.copyfile(wac, output / 'wac')
    (output / 'wac').chmod(0o700)
    receipt = observe(output, profile=profile)
    write_json(output / 'INSTALL-COMPLETE.json', receipt)
    return receipt
