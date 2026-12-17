"""Observe completed Thread reachability and restart rejection on the JDK and a signed component."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.java_capsule_build import FIBER_IO_PROFILE, build
from tools.java_checkpoint_gc_fixture import activation_project, REFERENCE_FLAGS
from tools.java_checkpoint_gc_node import execute
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT, fresh, read_file, write_json

FIXTURE = ROOT / 'tools/fixtures/java-completed-threads'
EXPECTED = {'gc': 'threads|runs=1|restart=rejected|worker=released|payload=released', 'fresh': 'threads|fresh=1'}


def reference(output):
    output = fresh(output)
    guest = ROOT / 'sdk/java-guest/runtime/dev/latent/guest'
    subprocess.run(['javac', '--release', '25', '-proc:none', '-d', output, FIXTURE / 'Capsule.java',
                    FIXTURE / 'Main.java', guest / 'Result.java', guest / 'Unit.java'], check=True, timeout=60)
    results = {}
    for mode, expected in EXPECTED.items():
        value = subprocess.check_output(['java', *REFERENCE_FLAGS, '-cp', output, 'Main', mode],
                                       text=True, timeout=30).strip()
        require(value == expected, 'java-completed-thread-reference-outcome')
        results[mode] = value
    return results


def qualify(native, wasi_sdk, output, cache):
    output = fresh(output)
    jdk = reference(output / 'reference')
    app = activation_project(output / 'project', read_file(FIXTURE / 'Capsule.java'), 'java-completed-threads')
    binaries = {name: native / name for name in ('latent', 'latentd', 'capsule_contracts', 'package', 'capsule_authoring')}
    artifact = build(app, output / 'authoring', binaries['capsule_contracts'], binaries['package'],
                     'https://github.com/KirilsTurkins/latent-service-fabric', wasi_sdk,
                     read_only_cache=cache, runtime_profile=FIBER_IO_PROFILE)
    component = file_identity(artifact / 'component.wasm')
    node = execute(artifact, binaries, output / 'node', time.monotonic() + 600, component['sha256'], expected=EXPECTED)
    record = {'status': node['status'], 'component': component, 'application': file_identity(FIXTURE / 'Capsule.java'),
              'native': {name: file_identity(path) for name, path in binaries.items()}, 'reference': jdk,
              'signedCases': len(node['cases']), 'grantDenials': len(node['grantDenials']),
              'nodeObservation': file_identity(output / 'node/qualified.json')}
    write_json(output / 'qualified.json', record)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('native', 'wasi-sdk', 'output'):
        parser.add_argument('--' + argument, type=Path, required=True)
    parser.add_argument('--read-only-cache', type=Path)
    args = parser.parse_args()
    print(qualify(args.native, args.wasi_sdk, args.output, args.read_only_cache)['status'])
