"""Build the current Node Socket pipe fixture and run the stock and signed peers."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.qualify_typescript_dependencies import prepared_native, stage_native
from tools.rust_capsule_project import ROOT, fresh, read_file, write_json
from tools.typescript_guest.borrow_signed_controls import qualify_piped_reads
from tools.typescript_guest.build import build


def qualify(output, tools, engine, splicer, harness_dir, products, identities):
    out = fresh(output)
    native = stage_native(products, out / 'native', identities['nativeProducts'])
    harness = harness_dir / 'socket-tests'
    binary = file_identity(harness, 512 * 1024**2)
    require(binary['sha256'] == 'sha256:' + read_file(harness_dir/'sha256', 80).decode('ascii').strip()
            and read_file(harness_dir/'source', 48).strip() ==
            subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, timeout=15).strip(),
            'node-net-current-test-executable')
    harness.chmod(0o700)
    environment = build_environment(out)

    def run(label, *args, seconds, env=None):
        result = run_bounded_result(list(map(str, args)), ROOT, env or environment, seconds, 4*1024**2)
        (out/(label + '.stdout')).write_bytes(result.stdout)
        (out/(label + '.stderr')).write_bytes(result.stderr)
        require(result.returncode == 0, 'node-net-command-failed-' + label)
        return result.stdout

    def package(project, directory):
        return build(project, directory/'typescript-node-net-service', native['capsule_contracts'], native['package'],
                     'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools,
                     runtime_engine=engine/'engine.wasm', runtime_engine_receipt=engine/'engine-input.json',
                     runtime_splicer=splicer/'splicer', runtime_splicer_receipt=splicer/'splicer-input.json')

    observed = qualify_piped_reads(out/'prepared', package, run, environment, (harness,))
    write_json(out/'qualification.json', {'status': 'passed', 'harness': binary, 'native': identities, **observed})
    return observed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'tools', 'engine', 'splicer', 'prepared-qualification'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    products, identities = prepared_native(args.prepared_qualification)
    qualify(args.output, args.tools, args.engine, args.splicer, args.prepared_qualification/'socket-harness',
            products, identities)
