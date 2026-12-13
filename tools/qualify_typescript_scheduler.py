"""Run signed Promise lifetime and limit cases with the current Fetch compiler and node."""
import argparse
from pathlib import Path
import sys

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import qualify_typescript_root_lifecycle as lifecycle
from tools import qualify_typescript_runtime_limits as limits
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity, inventory as tree_inventory
from tools.qualify_typescript_dependencies import prepared_native, stage_native
from tools.rust_capsule_project import ROOT, digest, fresh, inventory, snapshot, write_json
from tools.typescript_guest.build import build
from tools.typescript_guest.runtime_profile import IMPORT_PROFILE


def qualify(output, tools, engine, splicer, prepared_qualification):
    require(ROOT not in output.parents and output != ROOT, 'scheduler-output-inside-source')
    products, identity = prepared_native(prepared_qualification)
    fresh(output)
    native = stage_native(products, output / 'native', identity['nativeProducts'])
    evidence = {'schemaVersion': 'latent.typescript.signed-scheduler.v1', 'status': 'incomplete',
                'profile': IMPORT_PROFILE, 'native': identity, 'programmes': {}}
    inputs = {'engine': engine / 'engine.wasm', 'engineReceipt': engine / 'engine-input.json',
              'splicer': splicer / 'splicer', 'splicerReceipt': splicer / 'splicer-input.json'}

    def identities():
        tree = tree_inventory(inputs['splicer'], maximum_files=128, maximum_bytes=64 * 1024**2)
        files = {key: file_identity(path, 64 * 1024**2) for key, path in inputs.items() if key != 'splicer'}
        return {**files, 'splicer': {'sha256': tree['filesDigest'], 'bytes': tree['bytes']}}

    evidence['compiler'] = identities()
    failures = []
    for name, runner in (('lifecycle', lifecycle), ('limits', limits)):
        work = fresh(output / name)
        try:
            app = runner.cases.project(work / 'project')
            source = inventory(snapshot(app))
            artifact = build(app, work / 'build', native['capsule_contracts'], native['package'],
                'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools,
                runtime_engine=inputs['engine'], runtime_engine_receipt=inputs['engineReceipt'],
                runtime_splicer=inputs['splicer'], runtime_splicer_receipt=inputs['splicerReceipt'])
            options = {'activation_owned_stack': True} if name == 'limits' else {}
            observed = runner.execute(artifact, native, work / 'node', **options)
            require(observed['status'] == 'passed' and inventory(snapshot(app)) == source
                    and identities() == evidence['compiler'], 'typescript-scheduler-input-changed')
            evidence['programmes'][name] = {
                'source': digest(source), 'component': observed['artifact']['component'],
                'calls': len(observed['cases']), 'report': file_identity(work / 'node/qualification.json')}
        except Exception as exc:
            # Try the independent programme once. Never rerun a failed invocation.
            failures.append(exc)
            evidence['programmes'][name] = {'status': 'failed', 'type': type(exc).__name__}
    if failures:
        write_json(output / 'FAILED.json', evidence)
        raise ExceptionGroup('TypeScript scheduler qualification', failures)
    require(prepared_native(prepared_qualification)[1] == identity
            and all(file_identity(binary, 512 * 1024**2) == identity['nativeProducts'][name]
                    for name, binary in native.items()), 'typescript-scheduler-native-changed')
    evidence['status'] = 'passed'
    write_json(output / 'qualification.json', evidence)
    return evidence


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('output', 'tools', 'engine', 'splicer', 'prepared-qualification'):
        parser.add_argument('--' + key, type=Path, required=True)
    qualify(**{key: path.resolve() for key, path in vars(parser.parse_args()).items()})
