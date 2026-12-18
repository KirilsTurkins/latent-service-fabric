"""Exercise the pending result of an ordinary managed Go export on an installed node."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from tools import guest_runtime_grants
from tools.build_process_signals import owned_cancellation
from tools.go_capsule_build import build
from tools.go_capsule_project import create
from tools.go_guest.stacks import PROFILE
from tools.go_standard_http_node import ACTIVATION, audit_cleanup_ready, runtime_grants
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_resource_tenants import stop_observation_peer
from tools.rust_capsule_node import RecordingClient, call, configure, delete_all, deploy, sample, selected_revision
from tools.sdk_provider_scenario import start_provider

SERVICE = 'examples/my-greeting'
MODES = ('fast', 'joined', 'worker', 'fast', 'declared', 'timer', 'panic', 'fast')
VALUES = {'fast': {'ok': 'immediate'}, 'joined': {'ok': 'joined'},
          'worker': {'ok': 'worker drained'}, 'declared': {'err': 'declared after drain'},
          'timer': {'ok': 'timer drained'}}


def build_fixture(destination, native, offline_cache):
    project = destination / 'project'
    create(project, 'greeting', runtime_profile=PROFILE)
    fixture = ROOT / 'tools/fixtures/go-pending-export-result/main.go'
    (project / 'src/main.go').write_bytes(fixture.read_bytes())
    package = destination / 'package'
    build(project, package, native / 'capsule_contracts', native / 'package',
          'https://github.com/KirilsTurkins/latent-service-fabric', offline_cache=offline_cache)
    return package


def run_signed(package, native, output, slots):
    output.mkdir()
    component = file_identity(package / 'component.wasm')['sha256']
    limits = read_json(package / 'capsule.json')['execution']['limits']
    with tempfile.TemporaryDirectory(prefix='go-result-') as name, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(name)
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, package],
                       check=True, capture_output=True, timeout=60)
        for directory in ('client', 'peer'):
            (work / directory).mkdir(mode=0o700)
        client = RecordingClient(native / 'latent', work / 'client', cancel, time.monotonic() + 360,
                                 evidence=output / 'controls', invocation_timeout_millis=120_000,
                                 control_timeout_millis=125_000)
        peer, port = start_provider(client, work / 'peer', maximum_seconds=340)
        owners.callback(peer.close)
        (work / 'node').mkdir(mode=0o700)
        original, settings = configure(work / 'node', signed, port, language='go')
        settings['providers']['bindings'] = []
        guest_runtime_grants.configure(settings, ['greeting'], 'go')
        config = original.with_name('result-limits.json')
        settings['audit'].update(records=4096, diskBytes=64 * 1024 * 1024, queuedOperations=64)
        providers = settings['providers']
        providers['activationRuntime'] = {
            'identity': {'id': 'activation', 'tenant': 'examples', 'service': 'activation-host', 'epoch': 1},
            'limits': {'tasks': 16, 'executors': 2, 'queuedWork': 16, 'waits': 4,
                       'timers': 2, 'results': slots, 'nativeOwners': 2}}
        providers['bindings'].append({'name': 'activation-standard', 'tenant': 'examples',
            'consumerService': SERVICE, 'providerService': 'activation-host',
            'contract': ACTIVATION, 'providerBinding': 'activation-installed'})
        write_json(config, settings)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        source = signed / 'my-greeting'
        published = client.call('release', 'publish-package', source / 'package', '--evidence',
                                source / 'evidence/index.json', '--operation-id', 'result-publish',
                                '--expected-generation', '0')
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component,
                'go-result-publication')
        publication = published['data']['operation']['publication']['id']
        target = deploy(client, source / 'deployment.json', publication)
        denied = call(client, target, 'greeting', 'greet', ['fast'], 'result-no-grants')
        require(denied['exitCode'] == 4 and denied['response']['outcomeKnown']
                and denied['response']['error']['code'] == 'permission-denied'
                and int(denied['response']['data']['consumption']['cpuFuel']) == 0, 'go-result-preguest-denial')
        grants = runtime_grants(client, node, publication, SERVICE)
        target = deploy(client, source / 'deployment.json', publication, grants=grants,
                        generation=str(target['generation']))
        revision = selected_revision(client, target)
        cases = []
        for ordinal, mode in enumerate(MODES):
            activation = f'result-{ordinal}-{mode}'
            row = call(client, target, 'greeting', 'greet', [mode], activation)
            response = row['response']
            data = response['data']
            usage = data['consumption']
            require(row['processReaped'] and response['outcomeKnown'] and data['resolvedRevision'] == revision
                    and 0 < int(usage['cpuFuel']) <= limits['cpuFuel']
                    and 0 < int(usage['peakMemoryBytes']) <= limits['memoryBytes']
                    and not int(usage['outboundRequests']), 'go-result-original-budget')
            inventory = sample(client, probe, activation, 1)['inventory']
            case = {'mode': mode, 'value': row['decoded'], 'category': response['category'],
                    'error': (response.get('error') or {}).get('code'), 'consumption': usage,
                    'queueDepth': inventory['queueDepth'], 'quotas': inventory['quotas']['usage'],
                    'activeCells': sum(int(cell['active']) for cell in inventory['cellCapacity']),
                    'quarantinedCells': sum(int(cell['quarantined']) for cell in inventory['cellCapacity'])}
            cases.append(case)
        audit = audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        sample(client, probe, 'removed', 0)
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'go-result-clean-shutdown')
        return {'component': component, 'node': file_identity(native / 'latentd')['sha256'],
                'resultSlots': slots, 'runtimeLimits': settings['providers']['activationRuntime']['limits'],
                'cases': cases, 'deniedWithoutGrants': 'permission-denied', 'cleanShutdown': True,
                'peer': stop_observation_peer(peer), 'audit': audit}


def check(report):
    slots = report['resultSlots']
    require(slots in (0, 1) and slots == report['runtimeLimits']['results']
            and [case['mode'] for case in report['cases']] == list(MODES), 'go-result-case-matrix')
    peer = report['peer']
    require(report['cleanShutdown'] and peer['closed'] and peer['reaped'] and peer['exitCode'] == 0
            and not any(peer['counts'].values()) and report['deniedWithoutGrants'] == 'permission-denied',
            'go-result-node-retirement')
    for case in report['cases']:
        mode = case['mode']
        refused = report['resultSlots'] == 0 and mode in ('worker', 'declared', 'timer')
        if refused or mode == 'panic':
            require(case['category'] == 'platform-failure' and case['error'] == 'guest-trap'
                    and case['value'] is None, 'go-result-refusal-or-accepted-worker-panic')
        else:
            category = 'declared-error' if mode == 'declared' else 'success'
            require(case['category'] == category and case['error'] is None
                    and case['value'] == [VALUES[mode]], 'go-result-ordinary-export')
        require(not any((int(case['queueDepth']), case['activeCells'], case['quarantinedCells']))
                and not any(int(v) for v in case['quotas'].values()), 'go-result-physical-retirement')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--offline-cache', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    native = args.native.resolve(strict=True)
    package = build_fixture(output, native, args.offline_cache)
    for slots in (0, 1):
        parent = output / f'results-{slots}'
        report = run_signed(package, native, parent, slots)
        write_json(parent / 'result.json', report)
        check(report)


if __name__ == '__main__':
    main()
