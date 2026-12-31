"""Demonstrate the clock grant with the current compiler, engine and native tools."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_observation import build_environment
from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.run_rust_capsule_workflow import run
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, TEMPLATES, digest, fresh, inventory, read_file, read_json, snapshot, write_json
from tools.typescript_guest.build import build
from tools.qualify_typescript_dependencies import prepared_native, stage_native
from tools.typescript_guest.activation_engine import engine_input_paths
from tools.typescript_guest.native_build import source_splicer
from tools.typescript_guest.project import create
from tools.typescript_guest.runtime_profile import CLOCK_PROFILE, validate_engine
from tools.typescript_standard_clock_fixture import closed_project, selected_project

def engine_inputs(directory):
    core, receipt = directory/'engine.wasm', directory/'engine-input.json'
    sdk = {path: read_file(ROOT/path) for path in engine_input_paths(CLOCK_PROFILE)}
    raw = read_file(core, 64*1024**2)
    envelope = read_file(receipt, 65536)
    validate_engine(json.loads(envelope), raw, sdk,
                    read_file(ROOT/'wit/platform/activation-runtime/package.wit'), profile=CLOCK_PROFILE)
    return core, receipt, {'engine': digest(raw), 'receipt': digest(envelope), 'sdkInputs': len(sdk)}


def compiler_inputs(prepared, engine, splicer, output):
    original, identity = prepared_native(prepared)
    core, receipt, selected = engine_inputs(engine)
    selected['splicer'] = source_splicer(splicer)
    products = stage_native(original, output/'native', identity['nativeProducts'])
    return products, core, receipt, {'native': identity, 'engine': selected}


def check_inputs(prepared, engine, splicer, products, expected):
    require(prepared_native(prepared)[1] == expected['native']
            and {**engine_inputs(engine)[2], 'splicer': source_splicer(splicer)} == expected['engine']
            and {name: file_identity(path, 512*1024**2) for name, path in products.items()}
                == expected['native']['nativeProducts'], 'typescript-clock-compiler-inputs-changed')


def snapshot_controls(project, core, envelope, splicer, products, tools, output):
    from tools.qualify_typescript_dependency_refusals import CASES, observed_refusal
    source = project/'src/main.ts'
    original = read_file(source)
    before = inventory(snapshot(project))
    rows = []
    for label, prefix in (('direct', b'Date.now();\n'), ('reference', b'const startupClock = Date.now; startupClock();\n')):
        source.write_bytes(prefix+original)
        selected = inventory(snapshot(project))
        artifact = output/('snapshot-'+label)
        try:
            completed = run_bounded_result([sys.executable, '-B', str(ROOT/'tools/typescript_capsule.py'), 'build', str(project),
                '--tools', str(tools), '--contracts-tool', str(products['capsule_contracts']),
                '--packager', str(products['package']), '--repository', 'https://github.com/KirilsTurkins/latent-service-fabric',
                '--runtime-engine', str(core), '--runtime-engine-receipt', str(envelope),
                '--runtime-splicer', str(splicer/'splicer'), '--runtime-splicer-receipt', str(splicer/'splicer-input.json'),
                '--output', str(artifact)],
                cwd=ROOT, env=build_environment(output), timeout_seconds=300, max_output_bytes=4*1024**2)
            observed = observed_refusal(artifact, next(row for row in CASES if row[0] == 'snapshot-clock'), completed)
            require(inventory(snapshot(project)) == selected and read_file(artifact/'source-inputs.json') == selected,
                    'typescript-clock-snapshot-project-changed')
            rows.append({**observed, 'observationForm': label, 'sourceDigest': digest(selected),
                         'failedBuild': file_identity(artifact/'BUILD-FAILED.json')})
        finally:
            source.write_bytes(original)
        require(inventory(snapshot(project)) == before, 'typescript-clock-snapshot-original-not-restored')
    return rows


def qualify(prepared, engine, splicer, tools, output):
    require(sys.platform == 'linux' and sys.version_info >= (3, 13), 'typescript-clock-Linux-Python313')
    output = fresh(output)
    record = {'schemaVersion': 'latent.typescript.standard-clock-qualification.v2',
              'status': 'incomplete', 'publisherAuthenticated': False}
    stage, commands = 'compiler-inputs', None
    try:
        products, core, envelope, identity = compiler_inputs(prepared, engine, splicer, output)
        record['compiler'] = identity
        commands = Commands(ROOT, output, build_environment(output))
        stage = 'normal-outside-npm-capture'
        app, captured = selected_project(output/'project-greeting', output/'outside-owned-clock-modules')
        closed = closed_project(output/'project-word-count')
        write_json(output/'capture.json', captured)
        builds, fresh_builds = {}, {}
        projects = {'greeting': app, 'word-count': closed}
        for name in TEMPLATES:
            project = projects.get(name) or create(output/('project-'+name), name)
            stage = 'fresh-clock-component-'+name
            before = inventory(snapshot(project))
            options = {'runtime_engine': core, 'runtime_engine_receipt': envelope,
                       'runtime_splicer': splicer/'splicer',
                       'runtime_splicer_receipt': splicer/'splicer-input.json'} if name == 'greeting' else {}
            builds[name] = build(project, output/('build-'+name), products['capsule_contracts'],
                products['package'], 'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools, **options)
            require(inventory(snapshot(project)) == before and read_file(builds[name]/'source-inputs.json') == before,
                    'typescript-clock-fresh-project-changed')
            bundle = read_json(builds[name]/'bundle-selected-inputs.json') if name == 'greeting' else None
            if bundle is not None:
                require(bundle['standardClockProfile'] == 'lsf-standard-clock-native-v1',
                        'typescript-clock-actual-selected-bundle')
            fresh_builds[name] = read_json(builds[name]/'BUILD-COMPLETE.json')
        record['freshBuilds'] = fresh_builds
        stage = 'actual-selected-engine-snapshot-refusals'
        record['snapshotRefusals'] = snapshot_controls(app, core, envelope, splicer, products, tools, output)
        stage = 'fresh-normal-demo-signing'
        commands.run('clock-demo-sign', products['capsule_authoring'], 'demo-sign', output/'signed', *(builds[name] for name in TEMPLATES))
        stage = 'signed-original-and-clock-programme'
        node = run(products['latent'], products['latentd'], output/'signed', output/'node', language='typescript', standard_typescript_clocks=True)
        require(node['status'] == 'passed' and len(node['invocations']) == 47
                and len(node['typescriptClockAuthority']['denials']) == 3
                and len(node['typescriptStandardClocks']['cases']) == 13
                and len(node['typescriptStandardClocks']['recovery']) == 2
                and all(row['processReaped'] for row in node['invocations'])
                and node['nodeShutdown']['reaped'] and node['nodeShutdown']['record']['clean'],
                'typescript-clock-all-original-and-new-outcomes')
        check_inputs(prepared, engine, splicer, products, identity)
        record.update(status='passed', outcomes=47, workflow=file_identity(output/'node/workflow.json'), commands=commands.records)
        write_json(output/'qualification.json', record)
        return record
    except BaseException as error:
        record.update(status='failed', stage=stage, errorCategory=type(error).__name__)
        write_json(output/'FAILED.json', record)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('prepared-qualification', 'engine', 'splicer', 'tools', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(qualify(args.prepared_qualification, args.engine, args.splicer, args.tools, args.output)))
