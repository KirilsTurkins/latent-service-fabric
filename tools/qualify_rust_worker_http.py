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
from tools.rust_capsule_project import ROOT, digest, fresh, inventory, read_json, snapshot, write_json
from tools.rust_thread_http_combined_node import run_normal


def qualify(output: Path, rust_bin: Path, cargo_target: Path):
    output = fresh(output)
    stage = 'matching-host'
    try:
        host, native = build_worker_host(cargo_target, output, worker_http=True)
        with tempfile.TemporaryDirectory(prefix='lsf-rust-worker-http-') as name:
            work = Path(name)
            stage = 'build-compiler-inputs'
            archive = work / 'rust-src-1.97.1.tar.xz'
            source_archive(archive)
            runtime = sysroot.build(archive, work / 'std', rust_bin, threads=True)
            http = rust_wasi_http_inputs.install(work / 'http')
            rust_wasi_http_worker_composer.install(http)
            stage = 'capture-outside-crates'
            app, outside, specs = fixture.prepare(work / 'source', secrets.token_hex(8))
            captured = fixture.capture(app, outside, specs, rust_bin / 'cargo')
            source = inventory(snapshot(app))
            commands = Commands(ROOT, fresh(output / 'authoring-commands'), build_environment(work),
                                deadline_seconds=1800, command_seconds=900)
            base = (sys.executable, '-B', ROOT / 'tools/rust_capsule.py', 'build', app, '--offline',
                    '--repository', 'https://example.org/independent-clients', '--packager', native['package'],
                    '--contracts-tool', native['capsule_contracts'], '--standard-runtime', work / 'std',
                    '--http-runtime', http)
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
            require(node['status'] == 'passed' and node['actualSignedSiblingProgress']
                    and node['acceptedPeerRequests'] == 4 and node['witness']['independentPools'] == 2,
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
