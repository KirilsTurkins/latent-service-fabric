"""Attribute Cargo artifacts to the immutable runtime source selected by the capture."""
from __future__ import annotations

from pathlib import Path

from tools import rust_standard_clock_profile as clock, rust_standard_thread_profile as threads
from tools.dev_workflow.common import require
from tools.rust_capsule_project import checked_path, decode_json, digest


def cargo_records(raw: bytes):
    require(len(raw) <= 4 * 1024 * 1024, 'rust-thread-app-cargo-output-bound')
    lines = raw.splitlines()
    require(len(lines) <= 8192, 'rust-thread-app-cargo-record-bound')
    finished = False
    for line in lines:
        row = decode_json(line)
        require(isinstance(row, dict) and not finished, 'rust-thread-app-cargo-terminal')
        if row.get('reason') == 'build-finished':
            require(row.get('success') is True, 'rust-thread-app-build-failed')
            finished = True
        yield row
    require(finished, 'rust-thread-app-cargo-missing-terminal')


def runtime_emission(raw: bytes, work: Path, target: Path, package: dict,
                     name: str, version: str, archive_digest: str):
    metadata = package['metadata']
    require(package['format'] == 'directory' and metadata['package'] == name
            and metadata['version'] == version and metadata['vendorChecksum']['package'] == archive_digest,
            'rust-thread-app-authentic-runtime-capture')
    manifest = checked_path(work / package['mount'] / 'Cargo.toml')
    require(manifest.is_relative_to(checked_path(work)), 'rust-thread-app-runtime-mount')
    source = checked_path(manifest.parent / 'src/lib.rs')
    directory = target / clock.TARGET / 'release/deps'
    selected = []
    for row in cargo_records(raw):
        if row.get('reason') != 'compiler-artifact' or row.get('target', {}).get('name') != name.replace('-', '_'):
            continue
        kind = row['target']
        features = row.get('features')
        require(isinstance(row.get('package_id'), str)
                and digest(row['package_id'].encode()) == metadata['nativeIdDigest']
                and row.get('manifest_path') == str(manifest)
                and kind.get('src_path') == str(source)
                and kind.get('kind') == ['lib'] and kind.get('crate_types') == ['lib']
                and kind.get('edition') == '2018'
                and isinstance(features, list) and len(features) <= 64
                and all(isinstance(value, str) for value in features)
                and len(features) == len(metadata['features'])
                and set(features) == set(metadata['features'])
                and row.get('profile', {}).get('test') is False
                and row.get('fresh') is False and row.get('executable') is None
                and isinstance(row.get('filenames'), list) and len(row['filenames']) <= 16,
                'rust-thread-app-runtime-emission-attribution')
        for value in row['filenames']:
            require(isinstance(value, str), 'rust-thread-app-runtime-emitted-path')
            path = checked_path(Path(value))
            require(path.parent == directory and path.suffix in {'.rlib', '.rmeta'},
                    'rust-thread-app-runtime-target-output')
            if path.suffix == '.rlib':
                selected.append((path, row))
    require(len(selected) == 1, 'rust-thread-app-runtime-emission-closure')
    return selected[0]


def emitted_executor(raw: bytes, work: Path, target: Path, package: dict):
    return runtime_emission(raw, work, target, package, threads.EXECUTOR, threads.EXECUTOR_VERSION,
                            threads.EXECUTOR_ARCHIVE_SHA256)


def emitted_timer(raw: bytes, work: Path, target: Path, package: dict):
    from tools import rust_standard_timer_profile as timer
    return runtime_emission(raw, work, target, package, timer.PACKAGE, timer.VERSION, timer.ARCHIVE_SHA256)
