"""One finite signed original ThreadPool programme using two immutable origins."""
from pathlib import Path
import argparse
import json
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_observation import build_environment
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity, inventory, source_identity
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, fresh, write_json
from tools.rust_thread_runtime_package import RETAINED, WORKER_U64, prepare
from tools.qualify_host_codec_native import PRODUCTS
from tools.rust_thread_runtime_node import run


def build_worker_host(target: Path, output: Path, *, worker_http=False):
    target = target.resolve()
    environment = build_environment(output)
    environment.update(CARGO_TARGET_DIR=str(target), CARGO_INCREMENTAL='0', CARGO_BUILD_JOBS='2',
        CARGO_PROFILE_DEV_DEBUG='0', CARGO_PROFILE_DEV_DEBUG_ASSERTIONS='true',
        CARGO_PROFILE_DEV_OVERFLOW_CHECKS='true')
    commands = Commands(ROOT, fresh(output / 'host-commands'), environment,
                        deadline_seconds=1800, command_seconds=1800)
    head = commands.run('worker-host-source', 'git', 'rev-parse', 'HEAD', 'HEAD^{tree}').decode().splitlines()
    require(len(head) == 2, 'rust-thread-current-host-source')
    commands.run('worker-host-clean-inputs', 'git', 'diff', '--exit-code', 'HEAD', '--')
    source = source_identity(ROOT)
    feature = ('latentd/development-rust-worker-http,latent-packaging/development-rust-worker-http'
               if worker_http else 'latent-component-threading/rust-thread-worker-u64-catalogue')
    commands.run('build-current-worker-host', 'cargo', '--config', ROOT / '.cargo/managed-guest.toml',
        '--config', 'profile.dev.package.latent-component-threading.opt-level=3',
        'build', '--locked', '-p', 'latent', '-p', 'latentd', '-p', 'latent-component-threading', '--bins',
        '-p', 'latent-packaging', '--example', 'package', '--example', 'capsule_contracts',
        '-p', 'latent-policy', '--example', 'capsule_authoring', '--features', feature)
    products = {Path(name).name: target / 'debug' / name for name in PRODUCTS}
    require(source_identity(ROOT) == source, 'rust-thread-current-host-source-changed')
    commands.run('worker-host-inputs-still-clean', 'git', 'diff', '--exit-code', 'HEAD', '--')
    return {'compiledSource': head[0], 'tree': head[1], 'source': source, 'feature': feature,
            'products': {name: file_identity(path) for name, path in products.items()},
            'commands': commands.records}, products


def qualify(prepared: Path | None, compiler_materials: Path, output: Path, *, worker_target: Path | None = None) -> dict:
    output = fresh(output)
    record = {'schemaVersion': 'latent.rust.thread-runtime.programme.v1', 'status': 'incomplete',
              'full743Qualified': False, 'checkpointQualified': False}
    stage, primary = 'exact-native-source-and-product-recheck', False
    try:
        require((prepared is None) != (worker_target is None), 'rust-thread-select-one-host')
        if worker_target is None:
            from tools import rust_thread_runtime_native_products as native_source
            native = native_source.verify_prepared(prepared)
            products = native_source.native_products(prepared)
            origin = RETAINED
        else:
            native, products = build_worker_host(worker_target, output)
            origin = WORKER_U64
        write_json(output / 'native-origin.json', native)
        commands = Commands(ROOT, fresh(output / 'commands'), build_environment(output),
                            deadline_seconds=600, command_seconds=60)
        stage = 'original-compiler-pair-and-explicit-policy-package'
        projection = prepare(compiler_materials, products, output / 'package', commands, origin=origin)
        write_json(output / 'compiler-projection.json', projection)
        stage = 'five-normal-signed-default-threadpool-calls'
        result = run(output / 'package', products, output / 'node', origin=origin)
        record.update(status='passed', package=projection, signedProgramme=result,
                      nativeCompiledSource=native['compiledSource'], commands=commands.records,
                      actualDefaultThreadPoolProgress=True)
        stage = 'bounded-public-evidence-retention'
        final = json.dumps(record, indent=2, ensure_ascii=False).encode() + b'\n'
        require(len(final) < 128 * 1024 * 1024, 'rust-thread-final-receipt-byte-bound')
        # Reserve the exact bytes and one directory entry for this receipt BEFORE
        # publishing passed. A retention refusal reaches FAILED, never qualified.
        inventory(output, maximum_files=255, maximum_bytes=128 * 1024 * 1024 - len(final))
        with (output / 'qualified.json').open('xb') as destination:
            destination.write(final)
        return record
    except BaseException:
        primary = True
        record.update(status='failed', stage=stage, qualification=False)
        raise
    finally:
        if primary:
            try:
                write_json(output / 'FAILED.json', record)
            except BaseException:
                pass
        # Both passing and failed payloads must obey the same declared retention
        # budget. Refusal leaves actual bytes in place for the always-upload step.
        try:
            inventory(output, maximum_files=256, maximum_bytes=128 * 1024 * 1024)
        except BaseException:
            if not primary:
                raise
            try:
                write_json(output / 'retention-refused.json', {
                    'status': 'refused', 'withinRetentionBudgetClaimed': False,
                    'originalFailurePreserved': True})
            except BaseException:
                pass


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--prepared', type=Path, help='Use the pinned historical native products')
    selection.add_argument('--build-worker-host', type=Path, metavar='CARGO_TARGET',
                           help='Build the current native host and run the authenticated 64-bit worker component')
    parser.add_argument('--compiler-materials', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = qualify(args.prepared, args.compiler_materials, args.output, worker_target=args.build_worker_host)
    print(json.dumps({'status': result['status'], 'full743Qualified': False}))
