"""Build the ordinary synchronous Java SDK project and compare its published Angus reader with the pinned JDK."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import resource_tenant_node as tenants
from tools.sdk_resolution_cost import candidate_cost, timed_resolve
from tools.application_dependency_store import Store
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.java_capsule_build import build
from tools.java_capsule_project import create
from tools.java_dependency_authoring import edit, review
from tools.java_public_maven_fixture import select_public_fixture_repository
from tools.java_http_release_preparation import prepare
from tools.java_standard_http_library import compiler_cache, resolve_candidate
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_resource_tenants import client_for_foreign, signed_inputs, stop_observation_peer
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import RecordingClient, call, configure, delete_all, deploy, sample, selected_revision
from tools.rust_capsule_project import ROOT, canonical, digest, fresh, read_file, read_json, write_json
from tools.sdk_provider_scenario import start_provider

COORDINATE = 'org.eclipse.angus:angus-mail:2.0.5'
JARS = {
    'jakarta.activation:jakarta.activation-api:2.1.4': 'c9db52100ce6c8aac95cc39075f95720d2e561b11f8051b81c121ad4effd7004',
    'jakarta.mail:jakarta.mail-api:2.1.5': 'aa493753acb7a8c45ba8f4c9cf1230a74e20237056dd5b5c8bc86c583e8cfa0e',
    'org.eclipse.angus:angus-activation:2.0.3': 'a6bd35c538cf90fff941ad6258c40c08fca0b5c9c3f536c657114f27ce0527a7',
    COORDINATE: 'b4d8c30d35f455def6c7a05fe595a1e62ea2b80cac3efec1e9ccf4118b23168a',
}
EXPECTED = {
    'reader': 'lines=4;octets=0,128,255;eof=true',
    'slice': 'whole=ff00,ff80,ffff;slice=2380,23ff;independent=true',
    'bounds': 'ranges=4;null-first=true',
    'table': 'live=true;replacement=true;reset=true',
    'properties': 'temp=/tmp;home=/;missing=default',
    'resource-providers': '214/480034241/35',
    'resource-service': '255/1000222757/111',
    'resource-stream': '46/-1087648187/111',
    'resource-missing': 'empty',
    'resource-null': 'null-pointer',
    'manager': 'absent/installs-refused=2/checks-denied=3',
}
CLOCKS = ('latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0')


def captured_jars(app, output, commands, *, resolution_output=None):
    select_public_fixture_repository(app)
    edit(app, 'add', coordinate=COORDINATE)
    candidate, elapsed = timed_resolve(resolve_candidate, commands, app, output / 'candidate.json',
                                       coordinate=COORDINATE, stage_name='angus-public-maven-resolve')
    graph = read_json(candidate)
    artifacts = {row['id']: row['original'] for row in graph['artifacts']
                 if row['role'] == 'application' and row['mount'].endswith('.jar')}
    require({k: v['digest'] for k, v in artifacts.items()} == {k: 'sha256:' + h for k, h in JARS.items()},
            'angus-original-published-closure')
    review(app, candidate, digest(read_file(candidate)))
    if resolution_output is not None:
        write_json(resolution_output, candidate_cost(candidate, elapsed))
    reference = fresh(output / 'reference')
    store = Store(app / 'dependency-inputs/objects')
    jars = []
    for index, artifact in enumerate(artifacts.values()):
        jar = reference / f'{index}.jar'
        jar.write_bytes(store.get(artifact['digest'], artifact['size']))
        jars.append(str(jar))
    cp = os.pathsep.join(jars)
    return artifacts, reference, cp


def capture_and_compare(output, commands):
    app = create(output / 'application', 'greeting')
    source = ROOT / 'tools/fixtures/java-angus-reader'
    for name in ('Capsule.java', 'OutsideLines.java', 'OutsideProviders.java'):
        (app / 'src/dev/latent/app' / name).write_bytes(read_file(source / name))
    artifacts, reference, cp = captured_jars(app, output, commands)
    commands.run('reference-compile', 'javac', '--release', '25', '-proc:none', '-cp', cp, '-d', reference,
                 source / 'OutsideLines.java', source / 'OutsideProviders.java')
    for mode in EXPECTED:
        if mode == 'properties':
            continue  # These two directory values describe the guest SDK.
        data = commands.run('reference-' + mode, 'java', '-cp', str(reference) + os.pathsep + cp,
                            'dev.latent.app.OutsideLines', mode)
        require(data.decode().strip() == EXPECTED[mode], 'angus-stock-jdk-' + mode)
    return app, artifacts


def signed_cases(artifact, native, output, commands):
    component = file_identity(artifact / 'component.wasm')['sha256']
    capsule = read_json(artifact / 'capsule.json')
    require(set(tenants.required_imports(capsule)) == set(CLOCKS), 'angus-only-explicit-clock-imports')
    signed = output / 'signed'
    commands.run('sign-current-component', native / 'capsule_authoring', 'demo-sign-neutral-resources', signed, artifact)
    signed_inputs(signed, component)
    rows, denials = [], []
    with ExitStack() as owners:
        cancellation = owners.enter_context(owned_cancellation())
        private = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-angus-lines-')))
        for name in ('examples', 'peer', 'node'):
            (private / name).mkdir(mode=0o700)
        client = RecordingClient(native / 'latent', private / 'examples', cancellation, commands.deadline,
                                 evidence=output / 'examples-controls', invocation_timeout_millis=120000,
                                 control_timeout_millis=15000)
        peer, port = start_provider(client, private / 'peer', maximum_seconds=300)
        owners.callback(peer.close)
        config, settings = configure(private / 'node', signed, port, language='java')
        config.write_bytes(canonical(tenants.configure(settings, capsule, 'java')) + b'\n')
        node = connect(client, native / 'latentd', private / 'node', config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        clients = {'examples': client, 'foreign': client_for_foreign(client, node, private / 'foreign',
                                                                      output / 'foreign-controls')}
        targets = {}
        for tenant, operator in clients.items():
            published = operator.call('release', 'publish-package', signed / 'my-greeting/package', '--evidence',
                                      signed / 'my-greeting/evidence/index.json', '--operation-id', 'angus-' + tenant,
                                      '--expected-generation', '0')
            require(published['outcomeKnown'] and published['data']['release']['digest'] == component,
                    'angus-signed-publication')
            publication = published['data']['operation']['publication']['id']
            prepare(operator, publication, tenant, component, output)
            manifest = operator.directory / 'deployment.json'
            write_json(manifest, tenants.scoped_deployment(read_json(signed / 'my-greeting/deployment.json'), tenant))
            target = deploy(operator, manifest, publication)
            denied = call(operator, target, 'greeting', 'greet', ['reader'], 'angus-missing-' + tenant)
            tenants.require_denied_before_guest(denied)
            denials.append({'tenant': tenant, 'code': denied['response']['error']['code'],
                            'consumption': denied['response']['data']['consumption']})
            targets[tenant] = tenants.install_grants(operator, node, manifest, publication, target, list(CLOCKS),
                                                      'java', tenant)
        for mode, expected in EXPECTED.items():
            for tenant, operator in clients.items():
                target = targets[tenant]
                label = 'angus-' + mode + '-' + tenant
                revision = selected_revision(operator, target)
                row = call(operator, target, 'greeting', 'greet', [mode], label)
                response = row['response']
                usage = response['data']['consumption']
                require(row['processReaped'] and row['exitCode'] == 0 and response['outcomeKnown']
                        and response['data']['resolvedRevision'] == revision and revision['releaseDigest'] == component
                        and row['decoded'] == [{'ok': expected}] and 0 < int(usage['cpuFuel']) <= 1_000_000_000
                        and 0 < int(usage['peakMemoryBytes']) <= 67_108_864
                        and all(int(usage[k]) == 0 for k in ('outboundRequests', 'childCalls', 'effectCount', 'logBytes',
                                                            'stateReadBytes', 'stateWriteBytes', 'blobReadBytes', 'blobWriteBytes')),
                        'angus-standard-result-and-original-limits')
                idle = tenants.provider_idle(operator, target)
                physical = sample(operator, probe, label, len(clients))
                result = {'mode': mode, 'tenant': tenant, 'decoded': row['decoded'], 'consumption': usage,
                          'provider': idle, 'physical': physical}
                write_json(output / (label + '.json'), result)
                rows.append(result)
        for tenant, operator in clients.items():
            delete_all(operator, [targets[tenant]['name']])
        sample(client, probe, 'angus-after-deletes', 0)
        clients['foreign'].node = None
        stop(client, node)
        stopped = stopped_record(node)
        observer = stop_observation_peer(peer)
        cancellation.check()
        require(stopped['reaped'] and stopped['record']['clean'], 'angus-clean-node-stop')
    return {'cases': rows, 'denials': denials, 'cleanShutdown': True, 'peer': observer}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--wasi-sdk', type=Path, required=True)
    parser.add_argument('--read-only-cache', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output)
    commands = Commands(ROOT, fresh(output / 'commands'), build_environment(output), deadline_seconds=1500,
                        command_seconds=120)
    app, jars = capture_and_compare(output, commands)
    cache = compiler_cache(commands, args.wasi_sdk, output, args.read_only_cache)
    artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                     'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
                     read_only_cache=cache, _deadline=commands.deadline)
    result = signed_cases(artifact, args.native, output, commands)
    write_json(output / 'qualification.json', {'status': 'passed', 'profile': 'ordinary-synchronous-java',
               'component': file_identity(artifact / 'component.wasm'), 'jars': jars, **result})
    print(f"Passed {len(result['cases'])} signed Java cases and {len(result['denials'])} missing-grant controls.")


if __name__ == '__main__':
    main()
