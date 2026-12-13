#!/usr/bin/env python3
"""Build exact compiler inputs and optional core diagnostic; no guest qualification."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import rust_standard_sysroot_build as std
from tools import rust_thread_guard_controls as result_controls
from tools.build_observation import build_environment, file_identity
from tools.captured_compiler_isolation import distribution
from tools.dev_workflow.common import encode, require
from tools.qualify_rust_standard_clocks import source_archive
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import checked_path, decode_json, digest, fresh, read_file, write_json

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = '.github/workflows/rust-owned-thread-inputs.yml'
CRATE = 'crates/latent-component-threading/'
REQUIRED_SOURCE_CONTROLS = {
    b'legacy_delta_tests::tests::selected_catalogue_never_admits_the_other_authenticated_origin',
    b'rust_objects::tests::rust_original_catalogue_checks_complete_bodies_and_every_real_global_import_referent',
    b'rust_objects::tests::rust_original_derivation_closes_private_owner_dispatch_result_area_and_system_failure',
    b'rust_component::tests::rust_normal_component_recomputes_original_graph_and_rejects_envelope_or_main_changes',
}
NATIVE_TLS_TEST = 'sdk/rust-standard-runtime/tests/thread_tls_native.rs'
NATIVE_TIMER_TEST = 'sdk/rust-standard-runtime/tests/timer_registry_native.rs'
NATIVE_OWNER_TEST = 'sdk/rust-standard-runtime/tests/runtime_owner_native.rs'
NATIVE_WAIT_TEST = 'sdk/rust-standard-runtime/tests/thread_wait_driver_native.rs'
NATIVE_SYNC_TEST = 'sdk/rust-standard-runtime/tests/thread_sync_native.rs'
NATIVE_ROOT_TEST = 'sdk/rust-standard-runtime/tests/executor_root_native.rs'
CRATE_SOURCES = tuple(CRATE + 'src/' + name for name in (
    'lib.rs', 'thread_entry.rs', 'root.rs', 'public_root.rs', 'admission.rs', 'component.rs',
    'c_abi.rs', 'c_component.rs', 'c_context.rs', 'c_lifecycle.rs',
    'c_preimage.rs', 'c_root.rs', 'c_template.rs', 'bin/c-context.rs', 'bin/rust-context.rs',
    'rust_objects.rs', 'rust_objects/timer_original.rs', 'rust_original_delta.rs',
    'rust_component.rs', 'rust_component/worker_http.rs', 'rust_catalogue.rs',
    *('rust_catalogue/timer-v1/' + asset for asset in (
        'catalogue.rs', 'original-body-image.bin', 'origin.json',
        'ordinary-delay-original.wasm', 'concurrent-delays.delta')),
    *('rust_catalogue/' + generation + '/' + asset
      for generation in ('timer-idle-v1', 'timer-progress-v1')
      for asset in ('catalogue.rs', 'original-body-image.bin', 'origin.json', 'normal-component-shell.bin',
                    'reused-worker.delta', 'concurrent-deadlines.delta', 'reuse-normal.delta', 'overlap-normal.delta')),
    'admission/names.rs', 'admission/derived_names.rs', 'admission/tests/names.rs',
    *('rust_catalogue/guard-progress-v1/' + asset for asset in (
        'catalogue.rs', 'original-body-image.bin', 'origin.json')),
    *('rust_catalogue/worker-u64-v1/' + asset for asset in (
        'catalogue.rs', 'original-body-image.bin', 'origin.json', 'normal-component-shell.bin',
        'original-core.wasm', 'normal-component.wasm')),
    'rust_catalogue/original-body-image.bin', 'rust_catalogue/origin.json',
    'rust_catalogue/normal-component-shell.bin', 'rust_catalogue/original-wit-metadata.bin',
    'rust_catalogue/adapted-wit-metadata.bin',
    'rust_catalogue/original-producers.bin', 'rust_catalogue/encoded-producers.bin',
    'rust_catalogue/catalogue-original-core.wasm', 'rust_catalogue/catalogue-normal-component.wasm',
    'rust_catalogue/reviewed-original-core.wasm', 'rust_catalogue/reviewed-normal-component.wasm'))
RECIPE = tuple(dict.fromkeys((
    'tools/compile_rust_owned_thread_inputs.py', WORKFLOW, '.cargo/config.toml',
    'tools/requirements.lock', 'tools/qualify_rust_standard_clocks.py',
    'tools/qualify_rust_standard_clock.py', CRATE + 'Cargo.toml', CRATE + 'build.rs',
    CRATE + 'build-support/legacy_delta.rs',
    *(CRATE + f'src/rust_catalogue/legacy/legacy-delta-{index}.bin' for index in range(5)),
    'tools/rust_capsule_project.py', 'tools/build_snapshot.py',
    'tools/dev_workflow/common.py', 'tools/application_dependency_store.py',
    'tools/rust_standard_logging_inputs.py', 'tools/rust_application_dependencies.py',
    'tools/rust_standard_thread_capture.py', 'tools/rust_owned_thread_component.py',
    *result_controls.RECIPE, *CRATE_SOURCES, *std.recipe(threads=True),
    NATIVE_TLS_TEST, NATIVE_WAIT_TEST, NATIVE_SYNC_TEST, NATIVE_ROOT_TEST,
    NATIVE_TIMER_TEST, NATIVE_OWNER_TEST, 'sdk/rust-standard-runtime/timer_registry.rs',
    'sdk/rust-standard-runtime/timer_waker.rs', 'sdk/rust-standard-runtime/timer_driver.rs',
    'sdk/rust-standard-runtime/tests/timer_driver_native.rs.inc',
    'sdk/rust-standard-runtime/tests/timer_idle_registry.rs.inc')))


def executed_source_controls(listing, execution):
    listed = [line.removesuffix(b': test') for line in listing.splitlines() if line.endswith(b': test')]
    passed = [line[5:-7] for line in execution.splitlines()
              if line.startswith(b'test ') and line.endswith(b' ... ok')]
    count = len(listed)
    summary = f'test result: ok. {count} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;'.encode()
    require(0 < count <= 512 and len(set(listed)) == count and REQUIRED_SOURCE_CONTROLS <= set(listed)
            and sorted(passed) == sorted(listed) and summary in execution,
            'rust-thread-inputs-exact-source-mechanism-controls')
    return count


def git(*args, input=None):
    result = subprocess.run(['git', *args], input=input, cwd=ROOT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        env=build_environment(ROOT))
    require(result.returncode == 0 and len(result.stdout) <= 16 * 1024 * 1024
            and len(result.stderr) <= 65536, 'rust-thread-inputs-git-read')
    return result.stdout


def sources(expected, application_diagnostic=False):
    require(re.fullmatch('[0-9a-f]{40}', expected) is not None,
            'rust-thread-inputs-expected-head')
    require(git('rev-parse', '--verify', 'HEAD').decode().strip() == expected
            and not git('status', '--porcelain=v1', '--untracked-files=no'),
            'rust-thread-inputs-clean-exact-head')
    require(type(application_diagnostic) is bool, 'rust-thread-inputs-diagnostic-selector')
    selected = RECIPE
    if application_diagnostic:
        from tools import compile_rust_owned_thread_application as application
        selected = tuple(dict.fromkeys((*RECIPE, *application.RECIPE)))
    # The full application diagnostic includes all three timer catalogues.
    # Keep the existing per-file and aggregate byte limits for both profiles.
    require(len(selected) <= 320, 'rust-thread-inputs-source-count')
    queries = ''.join(expected + ':' + name + '\n' for name in selected).encode()
    raw = git('cat-file', '--batch', input=queries)
    offset, total, rows = 0, 0, []
    for name in selected:
        end = raw.find(b'\n', offset)
        require(end >= offset, 'rust-thread-inputs-git-header')
        fields = raw[offset:end].split()
        require(len(fields) == 3 and fields[1] == b'blob' and fields[2].isdigit(),
                'rust-thread-inputs-git-blob')
        size = int(fields[2]); offset = end + 1; total += size
        require(size <= 4 * 1024 * 1024 and total <= 16 * 1024 * 1024,
                'rust-thread-inputs-source-byte-bound')
        value = raw[offset:offset + size]; offset += size
        require(raw[offset:offset + 1] == b'\n'
                and value == read_file(ROOT / name, 4 * 1024 * 1024),
                'rust-thread-inputs-source-preimage')
        offset += 1
        rows.append({'path': name, 'gitBlob': fields[0].decode(),
                     'digest': digest(value), 'size': size})
    require(offset == len(raw), 'rust-thread-inputs-git-trailing-data')
    return {'head': expected, 'tree': git('rev-parse', 'HEAD^{tree}').decode().strip(),
            'files': rows, 'totalBytes': total}


def emitted_tool(raw, target):
    require(len(raw) <= 4 * 1024 * 1024, 'rust-thread-inputs-cargo-output-bound')
    selected, finished = [], False
    rows = raw.splitlines()
    require(len(rows) <= 8192, 'rust-thread-inputs-cargo-record-bound')
    for line in rows:
        item = decode_json(line)
        require(isinstance(item, dict) and not finished, 'rust-thread-inputs-cargo-terminal')
        if item.get('reason') == 'build-finished':
            require(item.get('success') is True, 'rust-thread-inputs-tool-build-failed')
            finished = True
        if item.get('reason') != 'compiler-artifact' or item.get('target', {}).get('name') != 'rust-context':
            continue
        require(item['target'].get('kind') == ['bin'] and item.get('profile', {}).get('test') is False
                and item.get('manifest_path') == str(ROOT / CRATE / 'Cargo.toml'),
                'rust-thread-inputs-tool-target')
        value = item.get('executable')
        require(isinstance(value, str), 'rust-thread-inputs-tool-path')
        path = checked_path(Path(value))
        require(path.is_relative_to(target), 'rust-thread-inputs-tool-outside-target')
        selected.append(path)
    require(finished and len(selected) == 1, 'rust-thread-inputs-tool-emission-closure')
    return selected[0]


def retained_files(output):
    rows, total = [], 0
    for path in sorted(output.rglob('*')):
        checked_path(path)
        if path.is_dir():
            continue
        size = path.stat().st_size; total += size
        require(size <= std.MAX_ARTIFACT_BYTES and total <= 128 * 1024 * 1024
                and len(rows) < 512, 'rust-thread-inputs-artifact-bound')
        raw = read_file(path, std.MAX_ARTIFACT_BYTES)
        rows.append({'path': path.relative_to(output).as_posix(), 'digest': digest(raw), 'size': len(raw)})
    return rows


def run(output, rust_bin, expected_head, *, application_diagnostic=False):
    started = time.monotonic()
    output = fresh(output); rust_bin = checked_path(rust_bin)
    summary = {'schemaVersion': 'latent.rust.owned-thread-inputs.v1', 'status': 'in-progress',
        'actualGuestExecuted': False, 'ordinaryThreadPoolQualified': False,
        'privateExecutorGraphAuthenticated': False, 'canonicalCreationEnabled': False,
        'installedCompilerChanged': False, 'runtimeHostProductsBuilt': False,
        'kernelBuiltOrBooted': False, 'stage': 'source'}
    commands = None
    try:
        original = sources(expected_head, application_diagnostic)
        write_json(output / 'source-inputs.json', original)
        tools = {name: checked_path(rust_bin / name) for name in ('cargo', 'rustc')}
        identities = {name: file_identity(path, name) for name, path in tools.items()}
        compiler = distribution(rust_bin.parent)
        compiler_raw = encode(compiler)
        require(len(compiler_raw) <= 1024 * 1024, 'rust-thread-inputs-compiler-inventory-bound')
        (output / 'compiler-distribution.json').write_bytes(compiler_raw)
        summary['tools'] = identities
        summary['compilerDistributionDigest'] = digest(compiler_raw)
        summary['stage'] = 'source-archive'
        archive = output / 'rust-src-1.97.1.tar.xz'
        source_archive(archive)
        summary['sourceArchive'] = file_identity(archive, 'rust-src-1.97.1.tar.xz', 32 * 1024 * 1024)
        build_output = fresh(output / 'tool-build')
        environment = build_environment(build_output)
        target = ROOT / 'target'
        environment.update(CARGO_TARGET_DIR=str(target), CARGO_INCREMENTAL='0',
            CARGO_PROFILE_DEV_DEBUG='0', CARGO_PROFILE_DEV_DEBUG_ASSERTIONS='true',
            CARGO_PROFILE_DEV_OVERFLOW_CHECKS='true', CARGO_PROFILE_TEST_DEBUG='0',
            CARGO_PROFILE_TEST_DEBUG_ASSERTIONS='true', CARGO_PROFILE_TEST_OVERFLOW_CHECKS='true',
            RUSTUP_TOOLCHAIN='1.97.1', RUSTC=str(tools['rustc']))
        commands = Commands(ROOT, build_output, environment, deadline_seconds=600, command_seconds=180)
        summary['stage'] = 'tool-version'
        version = commands.run('rust-version', tools['rustc'], '--version', '--verbose').decode()
        require('release: 1.97.1\n' in version
                and 'commit-hash: 8bab26f4f68e0e26f0bb7960be334d5b520ea452\n' in version,
                'rust-thread-inputs-pinned-compiler')
        summary['stage'] = 'native-tls-controls'
        native_tls = build_output / 'thread-tls-native'
        commands.run('native-tls-build', tools['rustc'], '--edition=2024', '--test',
                     ROOT / NATIVE_TLS_TEST, '-o', native_tls)
        listed = commands.run('native-tls-list', native_tls, '--list')
        require(sum(line.endswith(b': test') for line in listed.splitlines()) == 10,
                'rust-thread-inputs-native-tls-case-closure')
        commands.run('native-tls-run', native_tls, '--test-threads=1')
        summary['nativeTlsControls'] = 10
        summary['stage'] = 'native-wait-controls'
        native_wait = build_output / 'thread-wait-native'
        commands.run('native-wait-build', tools['rustc'], '--edition=2024', '--test',
                     ROOT / NATIVE_WAIT_TEST, '-o', native_wait)
        listed = commands.run('native-wait-list', native_wait, '--list')
        require(sum(line.endswith(b': test') for line in listed.splitlines()) == 14,
                'rust-thread-inputs-native-wait-case-closure')
        commands.run('native-wait-run', native_wait, '--test-threads=1')
        for suite, source, expected, marker in (
                ('native-timer-registry', NATIVE_TIMER_TEST, 31,
                 b'callback_can_rearm_and_cancellation_keeps_slot_until_callback_returns: test'),
                ('native-timer-owner', NATIVE_OWNER_TEST, 11,
                 b'captured_timer_waker_retains_its_native_owner_through_wake_and_drop: test')):
            binary = build_output / suite
            commands.run(suite + '-build', tools['rustc'], '--edition=2024', '--test',
                         ROOT / source, '-o', binary)
            listed = commands.run(suite + '-list', binary, '--list')
            cases = [line for line in listed.splitlines() if line.endswith(b': test')]
            require(len(cases) == expected and marker in cases, 'rust-thread-inputs-' + suite + '-coverage')
            commands.run(suite + '-run', binary, '--test-threads=1')
            binary.unlink()
        summary['nativeTimerRegistryControls'] = 31
        summary['nativeTimerOwnerControls'] = 11
        native_sync = build_output / 'thread-sync-native'
        commands.run('native-sync-build', tools['rustc'], '--edition=2024', '--test',
                     ROOT / NATIVE_SYNC_TEST, '-o', native_sync)
        listed = commands.run('native-sync-list', native_sync, '--list')
        sync_cases = [line for line in listed.splitlines() if line.endswith(b': test')]
        require(len(sync_cases) == 24
                and b'broadcast_leaves_a_new_waiter_queued_when_an_original_waiter_retires: test' in sync_cases
                and b'rwlock_failed_writer_wait_preserves_existing_readers_and_releases_the_gate: test' in sync_cases,
                'rust-thread-inputs-native-sync-case-closure')
        commands.run('native-sync-run', native_sync, '--test-threads=1')
        summary['nativeWaitControls'] = 14
        summary['nativeSyncControls'] = len(sync_cases)
        summary['stage'] = 'native-executor-root-controls'
        native_root = build_output / 'executor-root-native'
        commands.run('native-executor-root-build', tools['rustc'], '--edition=2024', '--test',
                     ROOT / NATIVE_ROOT_TEST, '-o', native_root)
        listed = commands.run('native-executor-root-list', native_root, '--list')
        require(sum(line.endswith(b': test') for line in listed.splitlines()) == 7,
                'rust-thread-inputs-native-executor-root-case-closure')
        commands.run('native-executor-root-run', native_root, '--test-threads=1')
        summary['nativeExecutorRootControls'] = 7
        # The bounded evidence keeps the exact build/list/run logs and control
        # counts.  The four native runner executables are transient products,
        # not compiler inputs or runtime products, so do not duplicate them in
        # the retained compiler-input artifact after their tests have run.
        for native_control in (native_tls, native_wait, native_sync, native_root):
            native_control.unlink()
        summary['stage'] = 'tool-build'
        catalogue_features = ('--features', 'rust-thread-worker-u64-catalogue') if application_diagnostic else ()
        cargo = commands.run('rust-context-build', tools['cargo'], 'build', '--locked',
            '--package', 'latent-component-threading', *catalogue_features, '--bin', 'rust-context', '--message-format=json')
        emitted = emitted_tool(cargo, target)
        identity = file_identity(emitted, 'rust-context', 32 * 1024 * 1024)
        (output / 'tool').mkdir()
        copied = output / 'tool/rust-context'
        shutil.copyfile(emitted, copied); copied.chmod(0o755)
        require(file_identity(copied, 'rust-context', 32 * 1024 * 1024) == identity,
                'rust-thread-inputs-tool-copy')
        summary['contextTool'] = identity
        if application_diagnostic:
            summary['stage'] = 'emitted-result-guard-engine-controls'
            summary['emittedResultGuardControls'] = result_controls.run(
                commands, copied, output / 'result-guard-controls')
        summary['stage'] = 'owned-sysroot-build'
        built = std.build(archive, output / 'owned-sysroot', rust_bin, threads=True)
        require(built['profile'] == std.THREAD_PROFILE
                and built['standardThreadSourceSelected'] is True
                and built['standardThreadRuntimeQualified'] is False
                and built['compilerDistributionDigest'] == summary['compilerDistributionDigest'],
                'rust-thread-inputs-sysroot-profile')
        summary['sysrootIdentity'] = built['identity']
        if application_diagnostic:
            from tools import compile_rust_owned_thread_application as application
            summary['stage'] = 'ordinary-application-core-diagnostic'
            summary['applicationDiagnostic'] = application.run(output / 'application-diagnostic',
                rust_bin, output / 'owned-sysroot', copied, deadline=started + 600)
            # Retain unsigned diagnostic encoding before historical-pair controls.
            # Every native library source control still must pass for owner success.
            summary['stage'] = 'source-mechanism-controls'
            test_command = (tools['cargo'], 'test', '--locked', '--package',
                            'latent-component-threading', *catalogue_features, '--lib', '--')
            listing = commands.run('owned-core-source-mechanism-list', *test_command, '--list')
            controls = commands.run('owned-core-source-mechanism-controls', *test_command, '--test-threads=1')
            summary['sourceMechanismControlsPassed'] = executed_source_controls(listing, controls)
        summary['stage'] = 'recheck'
        require(sources(expected_head, application_diagnostic) == original, 'rust-thread-inputs-source-mutated')
        require(distribution(rust_bin.parent) == compiler
                and {name: file_identity(path, name) for name, path in tools.items()} == identities,
                'rust-thread-inputs-compiler-mutated')
        require(file_identity(archive, 'rust-src-1.97.1.tar.xz', 32 * 1024 * 1024) == summary['sourceArchive']
                and file_identity(copied, 'rust-context', 32 * 1024 * 1024) == identity,
                'rust-thread-inputs-products-mutated')
        write_json(output / 'artifact-files.json', retained_files(output))
        summary.update(status='passed-compiler-inputs-only', stage='complete',
            commands=commands.records, sourceMatchedContextToolBuilt=True,
            ownedThreadSysrootBuilt=True)
        write_json(output / 'report.json', summary)
        retained_files(output)
        return summary
    except Exception as error:
        summary.update(status='failed', commands=[] if commands is None else commands.records,
                       errorType=type(error).__name__, reason=str(error))
        write_json(output / 'FAILED.json', summary)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rust-bin', type=Path, required=True)
    parser.add_argument('--expected-head', required=True)
    parser.add_argument('--application-diagnostic', action='store_true')
    args = parser.parse_args(argv)
    try:
        value = run(args.output, args.rust_bin, args.expected_head,
                    application_diagnostic=args.application_diagnostic)
        print(json.dumps({key: value[key] for key in ('status', 'contextTool', 'sysrootIdentity')}))
        return 0
    except (ValueError, OSError, RuntimeError) as error:
        print(f'Owned Rust compiler inputs failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__': raise SystemExit(main())
