"""Package prepared Rust socket providers and select them in an installed build."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace

from tools import rust_standard_logging_inputs as standard
from tools.rust_capsule_project import checked_path, read_file, read_json

DIRECTORY = 'sdk/rust-socket-runtimes'
TARGET_C = 'sdk/rust-socket-target-c'


def build_sources(directory: Path, tools: dict[str, Path]) -> dict[str, Path]:
    """Build the maintained profiles from one compiler, lock and private Cargo cache."""
    from tools import rust_wasi_socket as socket
    from tools.dotnet_guest import composer
    directory.mkdir(mode=0o700)
    cache = directory / 'cargo-home'
    cache.mkdir(mode=0o700)
    wac = directory / 'wac'
    wac.write_bytes(composer.download())
    # prepare checks the pinned composer size and digest before it can run.
    # All variants use the same Cargo.lock. Only the first needs a fetch.
    paths = []
    for profile in sorted(standard.WASI_SOCKETS):
        destination = directory / profile
        socket.prepare(destination, cargo=tools['cargo'], rustc=tools['rustc'], wasm=tools['wasm-tools'],
                       wac=wac, cargo_home=cache, fetch=not paths, profile=profile)
        paths.append(destination)
    return sources(paths)


def sources(paths: list[Path]) -> dict[str, Path]:
    result = {}
    for path in paths:
        path = checked_path(path)
        receipt = read_json(path / 'INSTALL-COMPLETE.json')
        profile = receipt.get('profile') if isinstance(receipt, dict) else None
        if not isinstance(profile, str) or profile not in standard.WASI_SOCKETS:
            raise ValueError('unsupported prepared Rust socket provider')
        if profile in result:
            raise ValueError('duplicate prepared Rust socket profile: ' + profile)
        result[profile] = path
    return result


def prepare(payload: Path, providers: dict[str, Path], run) -> set[str]:
    from tools.dotnet_guest import composer
    from tools.rust_wasi_socket_compose import Runtime

    executables = set()
    for profile, source in providers.items():
        target = payload / DIRECTORY / profile
        target.mkdir(mode=0o700, parents=True)
        for name, maximum in [('INSTALL-COMPLETE.json', 65536), ('socket-runtime.wasm', 1024**2),
                              ('wac', composer.SIZE)]:
            (target / name).write_bytes(read_file(source / name, maximum))
        # The same verifier as a normal build authenticates the copied receipt,
        # provider, composer and the Wasip2 target in the toolchain we ship.
        Runtime(target, payload / 'sdk/rust/bin/rustc', payload / 'sdk/bin/wasm-tools',
                SimpleNamespace(run=run), profile=profile)
        executables.add((target / 'wac').relative_to(payload).as_posix())
    return executables


def fetch_target_c(output: Path, fetch_archive) -> Path:
    """Share the managed compiler cache and release checksum with Java and .NET."""
    from tools import dev_managed_distribution as managed

    archive = output / 'rust-wasi-sdk.tar.gz'
    fetch_archive(archive, managed.SOURCES['wasi-sdk'])
    return managed.extract(archive, output / 'rust-wasi-sdk', 'wasi-sdk')


def prepare_target_c(payload: Path, source: Path) -> None:
    from tools.dev_managed_distribution import pack
    from tools.dev_tool_distribution import ROOT, copy
    from tools.rust_wasi_cc import stage

    archive = payload / TARGET_C
    archive.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / 'wasi-sdk'
        stage(source, root)
        pack({'wasi-sdk': root}, archive)
    for name in ('SOURCES.md', 'wasi-sdk-LICENSE', 'llvm-LICENSE.TXT', 'llvm-clang-LICENSE.TXT',
                 'wasi-libc-LICENSE', 'wasi-libc-LICENSE-MIT', 'wasi-libc-LICENSE-APACHE',
                 'wasi-libc-libc-top-half-musl-COPYRIGHT', 'wasi-libc-libc-bottom-half-cloudlibc-LICENSE',
                 'wasi-libc-fts-musl-fts-COPYING'):
        copy(ROOT / 'tools/data/wasi-sdk-29' / name, payload / 'licenses/wasi-sdk-29' / name)


def compiler_options(payload: Path, project: Path, cache: Path, check) -> dict:
    from tools.application_dependencies import LOCK, MAX_LOCK
    from tools.guest_dependency_inputs import layout

    owner, application, _ = layout(project, 'rust')
    profile = standard.selection(read_json(application / 'capsule-project.json'))
    if profile not in standard.WASI_SOCKETS:
        return {}
    runtime = checked_path(payload / DIRECTORY / profile)
    if not runtime.is_dir():
        raise ValueError('installed Rust socket provider missing: ' + profile)
    selected = {'standard_runtime': runtime}
    archive = payload / TARGET_C
    if os.path.lexists(archive) and os.path.lexists(owner / LOCK):
        lock = read_json(owner / LOCK, MAX_LOCK)
        if not isinstance(lock, dict):
            raise ValueError('invalid captured Rust dependency lock')
        if lock.get('executableInputs'):
            from tools.dev_managed_tools import unpack
            selected['wasi_sdk'] = unpack(archive, cache / 'rust-socket-target-c', check) / 'wasi-sdk'
    return selected
