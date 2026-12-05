"""Build three ordinary Go projects and exercise their heap limits on a signed installed node."""
import argparse
import json
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from tools.build_process_signals import owned_cancellation
from tools.go_capsule_build import build
from tools.go_capsule_project import create
from tools.go_guest.heap import PROFILE
from tools.go_standard_http_node import audit_cleanup_ready, runtime_grants
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_installed_go_smtp import node_configuration
from tools.qualify_resource_tenants import stop_observation_peer
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, sample, selected_revision
from tools.sdk_provider_scenario import start_provider

MIB = 1 << 20
VARIANTS = {
    'limited': (2 * MIB, ('plain', 'reclaim', 'large', 'plain', 'aggregate', 'plain')),
    'wider': (8 * MIB, ('plain', 'reclaim', 'large', 'aggregate', 'plain')),
    'limited-initializer': (2 * MIB, ('plain', 'plain')),
}


def build_variant(name, limit, destination, native, offline_cache):
    project = destination / 'project'
    create(project, 'greeting', runtime_profile=PROFILE)
    source = (ROOT / 'tools/fixtures/go-managed-heap/main.go').read_bytes()
    if name == 'limited-initializer':
        declaration = b'const initialSize = 192 << 10'
        require(source.count(declaration) == 1, 'go-heap-initializer-source')
        source = source.replace(declaration, b'const initialSize = 3 << 20')
    (project / 'src/main.go').write_bytes(source)
    manifest = project / 'capsule-project.json'
    settings = read_json(manifest)
    manifest.write_text(json.dumps({**settings, 'managedHeapBytes': limit}), encoding='utf-8')
    artifact = destination / 'package'
    build(project, artifact, native / 'capsule_contracts', native / 'package',
          'https://github.com/KirilsTurkins/latent-service-fabric', offline_cache=offline_cache)
    return artifact


def check_result(row, variant, mode, limit, limits, revision):
    response = row['response']
    data = response['data']
    usage = data['consumption']
    require(row['processReaped'] and response['outcomeKnown'] and data['resolvedRevision'] == revision,
            'go-heap-original-invocation')
    require(0 < int(usage['cpuFuel']) <= limits['cpuFuel']
            and 0 < int(usage['peakMemoryBytes']) <= limits['memoryBytes']
            and int(usage['outboundRequests']) == 0, 'go-heap-original-budget')
    error = (response.get('error') or {}).get('code')
    refused = variant == 'limited-initializer' or (variant == 'limited' and mode in ('large', 'aggregate'))
    if refused:
        require(response['category'] == 'platform-failure' and error == 'guest-trap'
                and row['decoded'] is None, 'go-heap-expected-refusal')
        values = []
    else:
        require(response['category'] == 'success' and error is None and row['exitCode'] == 0,
                'go-heap-expected-success')
        label, *fields = row['decoded'][0]['ok'].split('/')
        require(label == mode and all(v.isascii() and v.isdecimal() for v in fields), 'go-heap-result-format')
        values = list(map(int, fields))
        if mode == 'reclaim':
            require(len(values) == 3 and 0 < values[1] < min(values[0], values[2])
                    and max(values) <= limit, 'go-heap-reclaimed-spans')
        elif mode == 'plain':
            require(len(values) == 1 and 0 < values[0] <= limit, 'go-heap-fresh-initializer')
        else:
            require(len(values) == 2 and values[0] == 43 and 3 * MIB <= values[1] <= limit,
                    'go-heap-original-live-allocation')
    return {'mode': mode, 'category': response['category'], 'error': error, 'guestValues': values,
            'consumption': usage}


def run_signed(artifact, native, output, variant):
    limit, modes = VARIANTS[variant]
    component = file_identity(artifact / 'component.wasm')['sha256']
    limits = read_json(artifact / 'capsule.json')['execution']['limits']
    require(limits['memoryBytes'] == 64 * MIB and limits['cpuFuel'] == 1_000_000_000
            and limits['wallTimeLimitMillis'] == 120_000, 'go-heap-invocation-manifest')
    with tempfile.TemporaryDirectory(prefix='go-heap-') as name, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(name)
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact], check=True,
                       capture_output=True, timeout=60)
        (work / 'client').mkdir(mode=0o700)
        (work / 'peer').mkdir(mode=0o700)
        client = RecordingClient(native / 'latent', work / 'client', cancel, time.monotonic() + 360,
                                 evidence=output / 'controls', invocation_timeout_millis=120_000,
                                 control_timeout_millis=125_000)
        peer, port = start_provider(client, work / 'peer', maximum_seconds=340)
        owners.callback(peer.close)
        config, _ = node_configuration(work / 'node', signed, native / 'latentd', port, 'examples/my-greeting')
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        source = signed / 'my-greeting'
        published = client.call('release', 'publish-package', source / 'package', '--evidence',
                                source / 'evidence/index.json', '--operation-id', 'heap-publish',
                                '--expected-generation', '0')
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component,
                'go-heap-publication')
        publication = published['data']['operation']['publication']['id']
        target = deploy(client, source / 'deployment.json', publication)
        denied = call(client, target, 'greeting', 'greet', ['plain'], 'heap-no-grant')
        require(denied['processReaped'] and denied['exitCode'] == 4 and denied['response']['outcomeKnown']
                and denied['response']['error']['code'] == 'permission-denied'
                and int(denied['response']['data']['consumption']['cpuFuel']) == 0, 'go-heap-preguest-denial')
        grants = runtime_grants(client, node, publication, 'examples/my-greeting')
        target = deploy(client, source / 'deployment.json', publication, grants=grants,
                        generation=str(target['generation']))
        revision = selected_revision(client, target)
        cases = []
        for ordinal, mode in enumerate(modes):
            activation = f'heap-{ordinal}-{mode}'
            case = check_result(call(client, target, 'greeting', 'greet', [mode], activation),
                                variant, mode, limit, limits, revision)
            inventory = sample(client, probe, activation, 1)['inventory']
            case['retired'] = {'queueDepth': inventory['queueDepth'], 'usage': inventory['quotas']['usage'],
                               'activeCells': sum(int(cell['active']) for cell in inventory['cellCapacity']),
                               'quarantinedCells': sum(int(cell['quarantined']) for cell in inventory['cellCapacity'])}
            cases.append(case)
        audit = audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        sample(client, probe, 'removed', 0)
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'go-heap-clean-shutdown')
        return {'component': component, 'node': file_identity(native / 'latentd')['sha256'],
                'limits': limits, 'managedHeapBytes': limit, 'cases': cases, 'runtimeGrants': grants,
                'deniedWithoutGrants': 'permission-denied', 'peer': stop_observation_peer(peer),
                'audit': audit, 'cleanShutdown': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--offline-cache', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    options = parser.parse_args()
    output = options.output.resolve()
    output.mkdir(parents=True)
    native = options.native.resolve(strict=True)
    for name, (limit, _) in VARIANTS.items():
        dest = output / name
        dest.mkdir()
        artifact = build_variant(name, limit, dest, native, options.offline_cache)
        write_json(dest / 'signed.json', run_signed(artifact, native, dest, name))


if __name__ == '__main__':
    main()
