"""Captured futures-timer platform port for the explicit owned-thread profile.

This selects implementation infrastructure, not an application executor or a
crate-eligibility allowlist. It does not authenticate the final private graph or
qualify a signed component. Other targets/features retain their upstream source.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath

from tools.dev_workflow.common import DevError, require
from tools import rust_standard_thread_profile as threads
from tools.rust_capsule_project import ROOT, canonical, digest, inventory, read_file
from tools.rust_standard_clock_profile import RUST, RUST_COMMIT, TARGET

PROFILE = 'lsf-rust-futures-timer-source-v1'
APPLICATION_PROFILE = 'rust-standard-owned-thread-v1'
PACKAGE = 'futures-timer'
VERSION = '3.0.4'
ARCHIVE_SHA256 = 'af43fadb8a98512d547e37b4e92e0ced13e205c061b87b4623eff01d918d6968'
SELECTOR = ('all(target_arch = "wasm32", target_os = "unknown", '
            'target_vendor = "unknown", target_env = "", not(target_feature = "atomics"))')
ORIGINALS = {'src/lib.rs': '882a7f23e884f1735889c67fecd726bbf9ea3fa797168518053e3878a3ccfc63'}
PORT = 'sdk/rust-standard-runtime/futures_timer.rs'
PAL_SOURCES = tuple('sdk/rust-standard-runtime/' + name + '.rs' for name in (
    'timer_registry', 'timer_waker', 'timer_driver', 'timer_platform', 'timer_bridge'))
RECIPE = tuple(dict.fromkeys((
    'tools/rust_standard_timer_profile.py', PORT, *PAL_SOURCES,
    'sdk/rust-standard-runtime/runtime_owner.rs',
    'sdk/rust-standard-runtime/thread_runtime.rs',
    'sdk/rust-standard-runtime/thread_wait.rs',
    'sdk/rust-standard-runtime/thread_wait_driver.rs',
    'sdk/rust-standard-runtime/thread_wait_registry.rs',
    'sdk/rust-standard-runtime/executor_root.rs',
    'tools/rust_standard_thread_profile.py',
    'tools/rust_standard_thread_capture.py', *threads.RECIPE,
    'wit/platform/activation-runtime/package.wit',
    'wit/platform/clock/package.wit',
    'sdk/rust-standard-runtime/upstream/futures-timer-3.0.4/src/lib.rs',
    'sdk/rust-standard-runtime/upstream/futures-timer-3.0.4/LICENSE-MIT',
    'sdk/rust-standard-runtime/upstream/futures-timer-3.0.4/LICENSE-APACHE',
)))
MAX_TIMERS = 64
MAX_DELIVERIES_PER_TURN = 32
MAX_DURATION_NANOS = (1 << 64) - 1
MAX_FILES = 4096
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_PACKAGE_BYTES = 32 * 1024 * 1024
MAX_PORT_BYTES = 128 * 1024
API_SUBSET = ('futures_timer::Delay::new', 'futures_timer::Delay::reset',
              'Future<Output = ()>::poll', 'Delay::drop', 'Delay::fmt')
GAPS = (
    'complete-private-call-and-pointer-origin-authentication',
    'rebuilt-sysroot-and-signed-component-execution',
    'compiler-checkpoint-and-cpu-loop-fairness',
    'shared-memory-or-native-multithreading',
    'tokio-rayon-and-other-executor-reactor-apis',
    'networking-dns-tls-and-readiness-authority',
    'durable-or-cross-activation-timers',
    'native-allocation-rss-and-cold-cost-measurements',
)


def runtime_package(row: dict) -> bool:
    require(type(row) is dict, 'rust-timer-artifact-object')
    metadata = row.get('metadata', {})
    require(type(metadata) is dict, 'rust-timer-artifact-metadata-object')
    if (row.get('format') != 'directory' or metadata.get('ecosystem') != 'cargo'
            or metadata.get('package') != PACKAGE):
        return False
    checksum = metadata.get('vendorChecksum')
    if checksum is None:
        return False  # a same-name path dependency does not select infrastructure
    require(type(checksum) is dict, 'rust-timer-vendor-metadata-object')
    archive = checksum.get('package')
    if archive is None:
        return False  # a Git source has no reviewed registry archive identity
    require(type(archive) is str and re.fullmatch('[0-9a-f]{64}', archive) is not None,
            'rust-timer-vendor-archive-identity')
    return True


def sysroot_overlay(ordinary: dict[str, bytes], inputs: dict[str, bytes]) -> dict[str, bytes]:
    """Select timers only in the explicit owned-thread timer sysroot.

    Thread-only builds must not acquire timer imports or a timer service. The
    common root source already carries the physical-release identity fix; do
    not apply an obsolete textual patch to a second copy of that implementation.
    """
    base = 'std/src/sys/thread/lsf/runtime'
    runtime = base + '.rs'
    root = base + '/executor_root.rs'
    require(type(ordinary) is dict and type(inputs) is dict,
            'rust-timer-sysroot-input-object')
    sources = (*PAL_SOURCES, threads.SOURCES[runtime], threads.SOURCES[root])
    require(all(name in inputs and type(inputs[name]) is bytes
                and 0 < len(inputs[name]) <= MAX_PORT_BYTES for name in sources),
            'rust-timer-sysroot-source-bound')
    require(ordinary.get(runtime) == inputs[threads.SOURCES[runtime]]
            and ordinary.get(root) == inputs[threads.SOURCES[root]],
            'rust-timer-sysroot-thread-preimage')
    modules = {base + '/' + name.rsplit('/', 1)[-1]: inputs[name] for name in PAL_SOURCES}
    require(not (modules.keys() & ordinary.keys()), 'rust-timer-sysroot-module-collision')
    declarations = (b'pub(crate) mod timer_bridge;\npub(crate) mod timer_driver;\n'
                    b'mod timer_platform;\nmod timer_registry;\nmod timer_waker;\n')
    anchor = b'pub(crate) mod owner;\n'
    original = ordinary[runtime]
    require(original.count(anchor) == 1 and all(
                ('mod ' + name.rsplit('/', 1)[-1][:-3] + ';').encode() not in original
                for name in PAL_SOURCES), 'rust-timer-sysroot-module-preimage')
    modules[runtime] = original.replace(anchor, anchor + declarations, 1)
    return modules


def recipe() -> dict[str, bytes]:
    return {name: read_file(ROOT / name) for name in RECIPE}


def _members(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'rust-timer-duplicate-checksum-field')
        result[key] = value
    return result


def checked_files(files: dict[str, bytes]) -> dict:
    """Recheck the whole captured vendor inventory, not merely edited files."""
    require(type(files) is dict and 0 < len(files) <= MAX_FILES, 'rust-timer-vendor-file-bound')
    total = 0
    paths = set()
    for name, raw in files.items():
        require(type(name) is str and name and '\\' not in name
                and len(name) <= 1024 and ':' not in name
                and all(ord(character) >= 32 and ord(character) != 127 for character in name)
                and not PurePosixPath(name).is_absolute()
                and all(part not in ('', '.', '..') for part in name.split('/')),
                'rust-timer-vendor-relative-path')
        require(type(raw) is bytes and len(raw) <= MAX_FILE_BYTES, 'rust-timer-vendor-file-bytes')
        try:
            name.encode('utf-8', errors='strict')
        except UnicodeError as error:
            raise DevError('rust-timer-vendor-relative-path') from error
        paths.add(name)
        total += len(raw)
    require(not any('/'.join(name.split('/')[:index]) in paths
                    for name in paths for index in range(1, len(name.split('/')))),
            'rust-timer-vendor-file-directory-collision')
    require(total <= MAX_PACKAGE_BYTES, 'rust-timer-vendor-total-bound')
    require('.cargo-checksum.json' in files, 'rust-timer-vendor-checksum-required')
    try:
        checksum = json.loads(files['.cargo-checksum.json'], object_pairs_hook=_members,
                              parse_constant=lambda _: require(False, 'rust-timer-nonfinite-checksum'))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise DevError('rust-timer-vendor-checksum-json') from error
    require(type(checksum) is dict and set(checksum) in (
                {'package', 'files'}, {'package', 'files', '$comment'})
            and type(checksum.get('$comment', '')) is str
            and type(checksum['files']) is dict,
            'rust-timer-vendor-checksum-shape')
    require(checksum['package'] == ARCHIVE_SHA256
            and checksum['files'] == {name: hashlib.sha256(raw).hexdigest()
                for name, raw in files.items() if name != '.cargo-checksum.json'},
            'rust-timer-captured-vendor-checksum')
    return checksum


def module_replacement(original: dict[str, bytes], inputs: dict[str, bytes], *,
                       package=PACKAGE, version=VERSION, archive_sha256=ARCHIVE_SHA256,
                       target=TARGET, rust=RUST) -> bytes:
    require((package, version, archive_sha256) == (PACKAGE, VERSION, ARCHIVE_SHA256),
            'rust-timer-reviewed-package-archive-only')
    require((target, rust) == (TARGET, RUST), 'rust-timer-maintained-target-compiler-only')
    require(type(original) is dict and set(original) == set(ORIGINALS),
            'rust-timer-original-source-closure')
    require(all(type(raw) is bytes and hashlib.sha256(raw).hexdigest() == ORIGINALS[name]
                for name, raw in original.items()), 'rust-timer-upstream-selector-preimage')
    require(type(inputs) is dict and PORT in inputs and type(inputs[PORT]) is bytes and 0 < len(inputs[PORT]) <= MAX_PORT_BYTES,
            'rust-timer-port-source-bound')
    raw = original['src/lib.rs']
    native = b'#[cfg(not(all(target_arch = "wasm32", feature = "wasm-bindgen")))]'
    module = native + b'\nmod native;'
    export = native + b'\npub use self::native::Delay;'
    require(raw.count(module) == 1 and raw.count(export) == 1,
            'rust-timer-exact-upstream-module-export')
    condition = ('all(' + SELECTOR + ', not(feature = "wasm-bindgen"))').encode()
    original_condition = ('all(not(all(target_arch = "wasm32", feature = "wasm-bindgen")), '
                          'not(' + SELECTOR + '))').encode()
    original_native = b'#[cfg(' + original_condition + b')]'
    selected_module = (original_native + b'\nmod native;\n\n'
        + b'#[cfg(' + condition + b')]\nmod lsf_timer {\n' + inputs[PORT] + b'\n}')
    selected_export = (original_native + b'\npub use self::native::Delay;\n'
        + b'#[cfg(' + condition + b')]\npub use self::lsf_timer::Delay;')
    derived = raw.replace(module, selected_module, 1).replace(export, selected_export, 1)
    require(derived.replace(selected_module, module, 1).replace(selected_export, export, 1) == raw,
            'rust-timer-selector-only-overlay')
    return derived


def captured_changes(row: dict, files: dict[str, bytes], selected_profile: str):
    if selected_profile != APPLICATION_PROFILE or not runtime_package(row):
        return {}, None
    metadata = row['metadata']
    require(metadata.get('version') == VERSION
            and metadata['vendorChecksum']['package'] == ARCHIVE_SHA256,
            'rust-timer-unreviewed-runtime-package')
    checksum = checked_files(files)
    require(set(ORIGINALS) <= files.keys(), 'rust-timer-original-source-required')
    inputs = recipe()
    derived = module_replacement({name: files[name] for name in ORIGINALS}, inputs)
    changes = {'src/lib.rs': derived}
    checksum['files']['src/lib.rs'] = hashlib.sha256(derived).hexdigest()
    changes['.cargo-checksum.json'] = canonical(checksum) + b'\n'
    require(set(changes) <= files.keys(), 'rust-timer-capture-replacement-only')
    material = {
        'profile': PROFILE,
        'recipeDigest': digest(inventory(inputs)),
        'package': PACKAGE,
        'version': VERSION,
        'archiveSha256': ARCHIVE_SHA256,
        'originals': ORIGINALS,
        'target': TARGET,
        'rust': RUST,
        'rustCommit': RUST_COMMIT,
        'apiSubset': list(API_SUBSET),
        'maxTimers': MAX_TIMERS,
        'maxDeliveriesPerTurn': MAX_DELIVERIES_PER_TURN,
        'maxDurationNanos': MAX_DURATION_NANOS,
        'zeroDurationAllocates': False,
        'idleWorkerPolicy': 'untimed-wait-until-root-drain',
        'canonicalThreadRuntimeQualified': False,
        'privateExecutorGraphAuthenticated': False,
        'privateTimerGraphAuthenticated': False,
        'signedComponentQualified': False,
        'remainingGaps': list(GAPS),
    }
    return changes, material
