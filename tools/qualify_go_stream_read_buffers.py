"""Measure ordinary Go TCP read buffers against the original activation budget."""
from __future__ import annotations

import argparse
import json
from contextlib import ExitStack
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from tools import outbound_stream_operator as stream
from tools.build_process_signals import owned_cancellation
from tools.go_capsule_build import build
from tools.go_capsule_project import create
from tools.go_guest.stacks import PROFILE
from tools.go_standard_http_node import audit_cleanup_ready, runtime_grants
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.qualify_installed_go_smtp import file_digest, node_configuration, operator
from tools.rust_capsule_node import RecordingClient, delete_all, deploy, finish_call, start_call
from tools.rust_capsule_project import digest, snapshot

SERVICE = 'examples/my-greeting'
WIDTH = {'small': 256, 'large': 16 * 1024}


def build_application(output, native, offline_cache):
    project = create(output / 'project', 'greeting', runtime_profile=PROFILE)
    source = (ROOT / 'tools/fixtures/go-stream-read-buffers/main.go').read_bytes()
    (project / 'src/main.go').write_bytes(source)
    world = project / 'wit/world.wit'
    original = world.read_text()
    require(original.count('world service {') == 1, 'go-window-project-world')
    world.write_text(original.replace('world service {', 'world service {\n    import latent:network/streams@0.1.0;'))
    for name, raw in snapshot(ROOT / 'wit/platform/network').items():
        target = project / 'wit/deps/network' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    descriptor = project / 'capsule-project.json'
    selection = read_json(descriptor)
    selection['limits']['outboundRequests'] = 1
    descriptor.write_text(json.dumps(selection, indent=2) + '\n', encoding='utf-8')
    lock = project / 'sdk-lock.json'
    inputs = read_json(lock)
    inputs['template'] = {'name': 'go-stream-read-buffers', 'sourceDigest': digest(source),
                          'witDigest': digest(world.read_bytes())}
    lock.write_text(json.dumps(inputs, indent=2) + '\n', encoding='utf-8')
    package = output / 'package'
    build(project, package, native / 'capsule_contracts', native / 'package',
          'https://github.com/KirilsTurkins/latent-service-fabric', offline_cache=offline_cache)
    return package


def usage(client, target):
    value = client.call('capability', 'list', '--deployment', target['name'], '--provider', stream.PROFILE,
                        '--contract-prefix', stream.CAPABILITY, '--include-node-usage', '--page-size', '1')
    report = value['data']['nodeUsage']
    require(not report['unavailable'], 'go-window-node-inspection')
    live = ('io_buffers', 'io_calls', 'io_metadata_bytes', 'io_occupied_running_slots', 'io_queued_calls',
            'io_result_bytes', 'io_staged_bytes', 'io_streams', 'stream_connections', 'stream_pending_operations',
            'stream_live_accepted_write_bytes', 'stream_live_delivered_read_bytes', 'stream_retained_chunks',
            'stream_owners', 'stream_retired_generations')
    counters = {key: int(report['counters'][key]) for key in live}
    counters['quarantinedConnections'] = int(report['streamQuarantinedConnections'])
    return counters


def exercise(client, target, listener, mode, label, expected, *, memory=None):
    width = WIDTH[mode.split('-')[1]]
    argument = f'{mode}|127.0.0.1:{listener.getsockname()[1]}'
    process = start_call(client, target, 'greeting', 'greet', [argument], 'window-' + label, memory=memory)
    observed = None
    connected = False
    closed = False
    delivered = 0
    sample_at = 0.0
    deadline = time.monotonic() + 125
    with ExitStack() as owners:
        owners.callback(process.close)
        connection = None
        while not process.owner.exited() or connected and not closed:
            process.drain()
            require(time.monotonic() < deadline, 'go-window-peer-deadline')
            if connection is None:
                try:
                    connection, _ = listener.accept()
                except BlockingIOError:
                    pass
                else:
                    owners.callback(connection.close)
                    connection.setblocking(False)
                    connected = True
            if connected and not closed:
                try:
                    value = connection.recv(1)
                except BlockingIOError:
                    pass
                else:
                    require(value == b'', 'go-window-unexpected-client-bytes')
                    closed = True
                if not closed and observed is None and time.monotonic() >= sample_at:
                    sample = usage(client, target)
                    if (sample['stream_connections'] == sample['stream_pending_operations'] == 1
                            and sample['io_buffers'] == 2 and sample['io_staged_bytes'] == 2 * width):
                        observed = sample
                        connection.sendall(b'K')
                        delivered = 1
                    sample_at = time.monotonic() + 0.025
            time.sleep(0.003)
        row = finish_call(client, process)
        try:
            extra, _ = listener.accept()
        except BlockingIOError:
            pass
        else:
            extra.close()
            raise ValueError('unexpected Go reconnect')
    retired = usage(client, target)
    data = row['response']['data']
    case = {'mode': mode, 'label': label, 'connections': int(connected), 'delivered': delivered,
            'readOwners': observed, 'peerEof': closed, 'requestedBytes': width, 'memoryLimitBytes': memory,
            'category': row['response']['category'], 'decoded': row['decoded'],
            'error': (row['response'].get('error') or {}).get('code'), 'retired': retired,
            'usage': data['consumption'], 'exitCode': row['exitCode']}
    require(row['processReaped'] and row['response']['outcomeKnown'] and not any(retired.values()),
            'go-window-retirement-' + label)
    require(int(case['usage']['outboundRequests']) == int(connected), 'go-window-original-requests')
    require(expected in {'no-grant', 'read', 'bounded'}, 'go-read-buffer-case')
    if expected == 'no-grant':
        require(row['exitCode'] == 4 and case['error'] == 'permission-denied' and not connected
                and int(case['usage']['cpuFuel']) == 0, 'go-window-missing-grant')
        case['result'] = 'no-grant'
    elif observed is not None:
        require(row['exitCode'] == 0 and row['decoded'] == [{'ok': 'read/K'}] and closed and delivered == 1,
                'go-window-original-physical-read-' + label)
        case['result'] = 'read'
    elif row['exitCode'] == 0:
        require(expected == 'bounded' and connected and closed and delivered == 0
                and row['decoded'] == [{'ok': 'read-error/lsf-stream-exhausted/0/0/false'}],
                'go-window-original-read-budget-' + label)
        case['result'] = 'read-refused'
    else:
        require(expected == 'bounded' and row['exitCode'] == 4 and case['error'] == 'resource-exhausted'
                and delivered == 0 and connected == closed and (not connected or int(case['usage']['cpuFuel']) > 0),
                'go-window-original-activation-budget-' + label)
        case['result'] = 'activation-refused'
    write_json(client.evidence / (label + '-peer.json'), case)
    return case


def probe_read_memory(client, target, listener, mode, baseline):
    # The same compiled guest can have a different memory peak on another kernel.
    # Start at the successful read's measured peak and stay within the original grant.
    upper = target['budget']['memoryBytes']
    lower = 0
    limit = min(int(baseline['usage']['peakMemoryBytes']), upper)
    require(limit > 0, 'go-window-measured-memory-' + mode)
    cases = []
    for index in range(16):
        case = exercise(client, target, listener, mode, f'{mode}-probe-{index}-{limit}',
                        'bounded', memory=limit)
        cases.append(case)
        if case['result'] == 'read-refused':
            return cases
        if case['result'] == 'read':
            upper = limit
        else:
            lower = limit
        # A read that succeeds leaves room to approach the boundary from above.
        # Once the activation itself has failed, bisect the observed interval.
        limit = (lower + upper) // 2 if lower else upper - max(1, upper // 16)
        if not lower < limit < upper:
            break
    require(False, 'go-window-catchable-zero-byte-refusal-' + mode)


def signed(package, native, output):
    output.mkdir()
    with tempfile.TemporaryDirectory(prefix='go-window-') as name, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(name)
        signed_package = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed_package, package],
                       check=True, capture_output=True, timeout=90)
        listener = owners.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(('127.0.0.1', 0))
        listener.listen(2)
        listener.setblocking(False)
        config, endpoint = node_configuration(work / 'node', signed_package, native / 'latentd',
                                              listener.getsockname()[1], SERVICE)
        client = RecordingClient(native / 'latent', work, cancel, time.monotonic() + 400,
                                 evidence=output / 'controls', invocation_timeout_millis=120000,
                                 control_timeout_millis=125000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        source = signed_package / 'my-greeting'
        publication = client.call('release', 'publish-package', source / 'package', '--evidence',
                                  source / 'evidence/index.json', '--operation-id', 'window-publish',
                                  '--expected-generation', '0')
        component = file_digest(package / 'component.wasm')
        require(publication['data']['release']['digest'] == component, 'go-window-source-publication')
        publication = publication['data']['operation']['publication']['id']
        grants = runtime_grants(client, node, publication, SERVICE)
        target = deploy(client, source / 'deployment.json', publication, grants=grants)
        initial = exercise(client, target, listener, 'work-large', 'missing', 'no-grant')
        item = next(p for p in node.startup_record['providers'] if p['capability'] == stream.CAPABILITY)
        specification = work / 'window-grant.json'
        write_json(specification, {'node': NODE_ID, 'tenant': 'examples', 'consumer': SERVICE,
            'provider': {key: item[key] for key in ('id', 'tenant', 'service', 'capability', 'profile',
                                                    'configurationDigest', 'configurationEpoch')},
            'publication': publication, 'principal': {'kind': 'administrator', 'subject': 'workflow-operator'},
            'destination': endpoint, 'operations': ['connect', 'read', 'chunk-bytes', 'close'], 'bindingId': 'stream-installed',
            'policyId': 'go-window', 'ceiling': {'operations': 16, 'inputBytes': 65536,
                                                'outputBytes': 262144, 'wallTimeMillis': 5000}})
        state = work / 'stream-state'
        state.mkdir(mode=0o700)
        arguments = ('--cli', native / 'latent', '--client-config', client.config,
                     '--state-dir', state, '--specification', specification)
        grants.append(operator('grant', *arguments))
        target = deploy(client, source / 'deployment.json', publication, grants=grants,
                        generation=str(target['generation']))
        cases = []
        # The native control checks the exact byte boundary. The installed node may also reach its
        # activation memory ceiling during preparation. Record that distinct terminal outcome.
        for owner in ('root', 'work'):
            for width in ('small', 'large'):
                mode = owner + '-' + width
                cases.append(exercise(client, target, listener, mode, mode + '-original', 'read'))
            mode = owner + '-large'
            cases.extend(probe_read_memory(client, target, listener, mode, cases[-1]))
            cases.append(exercise(client, target, listener, mode, mode + '-fresh', 'read'))
        operator('revoke', *arguments)
        revoked = exercise(client, target, listener, 'work-large', 'revoked', 'no-grant')
        audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'go-window-clean-node-stop')
        selection = read_json(package / 'standard-runtime-selection.json')
        require(selection['componentDigest'] == component and selection['profile'] == PROFILE,
                'go-read-buffer-package-selection')
        report = {'component': component, 'profile': PROFILE, 'sourceDigest': selection['sourceDigest'],
                  'native': {name: file_digest(native / name) for name in ('latent', 'latentd', 'capsule_authoring')},
                  'missing': initial, 'revoked': revoked, 'cases': cases, 'cleanShutdown': True}
        write_json(output / 'result.json', report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--offline-cache', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    native = args.native.resolve(strict=True)
    signed(build_application(output, native, args.offline_cache), native, output / 'signed')


if __name__ == '__main__':
    main()
