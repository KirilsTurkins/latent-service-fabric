"""Build an outside two-pool Rust HTTP application and execute its signed package."""
from __future__ import annotations

import argparse
from pathlib import Path
import secrets
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import rust_standard_sysroot_build as sysroot
from tools import rust_thread_http_sibling_fixture as fixture
from tools import rust_wasi_http_inputs, rust_wasi_http_worker_composer
from tools.build_observation import build_environment
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.qualify_rust_standard_clocks import source_archive
from tools.qualify_rust_thread_runtime import build_worker_host
from tools.qualify_rust_wasi_http_inputs import execution_request
from tools.qualify_rust_wasi_http_runtime import verify_executable_outputs
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, digest, fresh, inventory, read_file, read_json, snapshot, write_json
from tools.rust_standard_clock_profile import TARGET
from tools.rust_thread_http_combined_node import run_normal


def qualify(output: Path, rust_bin: Path, cargo_target: Path):
    output = fresh(output)
    stage = 'matching-host'
    try:
        host, native = build_worker_host(cargo_target, output, worker_http=True)
        with tempfile.TemporaryDirectory(prefix='lsf-rust-worker-http-') as name:
            work = Path(name)
            commands = Commands(ROOT, fresh(output / 'authoring-commands'), build_environment(work),
                                deadline_seconds=1800, command_seconds=900)
            stage = 'fetch-locked-sdk-compiler-sources'
            commands.run(stage, rust_bin / 'cargo', 'fetch', '--locked', '--manifest-path',
                         ROOT / 'tools/toolchain-smoke/Cargo.toml', '--target', TARGET,
                         '--target', 'x86_64-unknown-linux-gnu')
            stage = 'build-compiler-inputs'
            archive = work / 'rust-src-1.97.1.tar.xz'
            source_archive(archive)
            runtime = sysroot.build(archive, work / 'std', rust_bin, threads=True)
            stage = 'offline-sdk-http-adapter'
            try:
                http = rust_wasi_http_inputs.install(work / 'http', rust_bin=rust_bin)
            except Exception:
                failure = work / 'http/INSTALL-FAILED.json'
                if failure.is_file():
                    (output / 'http-install-failed.json').write_bytes(read_file(failure, 65536))
                # Only this fixed repository-owned adapter is compiled here.
                # Preserve the compiler diagnostic before its private source directory retires.
                for log in (work / 'http/logs').glob('*-standard-http-runtime-compile.stderr.txt'):
                    (output / 'http-compiler-stderr.txt').write_bytes(read_file(log, 4 * 1024 * 1024))
                raise
            rust_wasi_http_worker_composer.install(http)
            stage = 'capture-outside-crates'
            app, outside, specs = fixture.prepare(work / 'source', secrets.token_hex(8))
            captured = fixture.capture(app, outside, specs, rust_bin / 'cargo')
            source = inventory(snapshot(app))
            base = (sys.executable, '-B', ROOT / 'tools/rust_capsule.py', 'build', app, '--offline',
                    '--repository', 'https://example.org/independent-clients', '--packager', native['package'],
                    '--contracts-tool', native['capsule_contracts'], '--standard-runtime', work / 'std',
                    '--http-runtime', http, '--rust-bin', rust_bin)
            stage = 'explicit-executable-approval'
            denied = work / 'approval'
            try:
                commands.run(stage, *base, '--output', denied)
            except ValueError:
                approval = execution_request(denied, app)
            else:
                raise ValueError('rust-worker-http-unapproved-capture-executed')
            require(len(approval['specification']['executableInputs']) == 16
                    and approval['specification']['executableInputs'] == captured['executableInputs'],
                    'rust-worker-http-captured-executable-closure')
            stage = 'ordinary-offline-build'
            package = output / 'application-build'
            commands.run(stage, *base, '--executable-approval', approval['identity'], '--output', package)
            complete = read_json(package / 'BUILD-COMPLETE.json')
            verify_executable_outputs(read_json(package / 'executable-input-outputs.json'), approval, complete['commands'])
            require(complete['sourceDigest'] == digest(source) and inventory(snapshot(app)) == source,
                    'rust-worker-http-original-captured-inputs')
            stage = 'signed-node'
            node = run_normal(package, native, output / 'node')
            from tools.sdk_http_cases import worker_retirement
            checked = worker_retirement(node)
            require(node['status'] == 'passed' and node['actualSignedSiblingProgress']
                    and node['acceptedPeerRequests'] == 20 and node['witness']['independentPools'] == 2
                    and node['liveStop']['shutdown']['reaped'] and node['liveStop']['shutdown']['clean']
                    and node['drain']['unjoinedAtReturn'] and node['drain']['status'] == 'passed'
                    and len(checked['runtimeCosts']) == 7 and 'liveStop' in checked,
                    'rust-worker-http-original-sibling-progress')
            record = {'formatVersion': 1, 'status': 'passed', 'host': host, 'sysroot': runtime['identity'],
                      'component': node['component'], 'project': node['compilerProjection'],
                      'sourceDigest': digest(source), 'developerCrates': captured['developerCrates'],
                      'clients': captured['clients'], 'runtimeArtifact': captured['runtimeArtifact'],
                      'executableApprovalIdentity': approval['identity'], 'signedWitness': file_identity(output / 'node/witness.json')}
            write_json(output / 'qualified.json', record)
            return record
    except BaseException:
        write_json(output / 'FAILED.json', {'status': 'failed', 'stage': stage})
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rust-bin', type=Path, required=True)
    parser.add_argument('--cargo-target', type=Path, required=True)
    args = parser.parse_args()
    print(qualify(args.output, args.rust_bin, args.cargo_target)['status'])
