"""Run the original C client through signed publication, operator grants and real TCP."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
import subprocess
import tempfile
from threading import Event
import time

from tools import c_thread_runtime_node, qualify_c_stream_authority as authority
from tools import outbound_stream_operator as stream
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.java_http_release_preparation import prepare
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_c_libcurl import stream_operator
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, finish_call, selected_revision, start_call


class ReplyGate:
    def __init__(self):
        self.request_received = Event()
        self.release = Event()

    def hold_reply(self):
        self.request_received.set()
        require(self.release.wait(5), 'c-client-response-not-released')


def process_metrics(probe):
    sample = probe.sample()
    require(sample['treeComplete'], 'c-client-process-tree')
    keys = ('rssBytes', 'highWaterRssBytes', 'threads', 'handles', 'tcpConnections', 'processes')
    return {key: sample['metrics'][key] for key in keys}


def measured_read(client, target, argument, key, probe, gate):
    before = process_metrics(probe)
    process = start_call(client, target, 'greeting', 'greet', [argument], key)
    try:
        until = time.monotonic() + 4
        while not process.owner.exited() and time.monotonic() < until:
            if not gate.request_received.wait(0.01):
                continue
            usage = c_thread_runtime_node.usage(client, target, idle=False)['nodeUsage']
            if (not usage['unavailable'] and int(usage['counters']['stream_pending_operations']) == 1
                    and int(usage['counters']['stream_connections']) == 1):
                held = process_metrics(probe)
                gate.release.set()
                result = finish_call(client, process)
                return result, {'before': before, 'pendingRead': held, 'after': process_metrics(probe),
                                'requestReceived': True, 'pendingOperations': 1, 'connections': 1,
                                'waitingReads': usage.get('streamWaitingReads')}
            time.sleep(0.01)
        raise ValueError('c-client-original-pending-read-not-observed')
    finally:
        gate.release.set()
        process.close()


def signed(artifact, native, output, stock, *, name, mode_for, exchange, denied, writes_on_lost, measure_case):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    built = read_json(artifact / 'BUILD-COMPLETE.json')
    require(built['packageAssembled'] and built['componentDigest'] == component['sha256']
            and manifest['spec']['resources']['outboundRequests'] == 2, f'{name}-component')
    rows = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix=f'lsf-{name}-node-')))
        cancellation = owners.enter_context(owned_cancellation())
        signed_package = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed_package, artifact],
                       check=True, capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=4)) for _ in range(2)]
        endpoints = [{'host': '127.0.0.1', 'port': p.getsockname()[1], 'transport': 'tcp'} for p in peers]
        endpoint = endpoints[0]
        directory = work / 'node'
        config = authority.configuration(directory, signed_package, native / 'latentd', endpoint,
                                         nonblocking=True, additional_endpoints=endpoints[1:])
        client = RecordingClient(native / 'latent', work, cancellation, time.monotonic() + 300,
                                 evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', directory, config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        package = signed_package / manifest['metadata']['name']
        published = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', f'{name}-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
                f'{name}-signed-publication')
        preparation = prepare(client, publication, 'examples', component['sha256'], output)
        descriptors = {entry['capability']: entry for entry in node.startup_record['providers']}
        grants = authority.runtime_grants(client, node, descriptors, publication)
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants)

        def observe(case, port, expected=None, peer=None, gate=None):
            invocation = {**target, 'budget': {**target['budget'], 'outboundRequests': 1}}
            key = f'{name}-' + case
            start = time.time_ns() // 1_000_000
            mode = mode_for(case)
            argument = mode + str(port)
            measurement = None
            if gate is None:
                row = call(client, invocation, 'greeting', 'greet', [argument], key)
            else:
                row, measurement = measured_read(client, invocation, argument, key, probe, gate)
            response = row['response']
            use = response['data']['consumption']
            revision = selected_revision(client, target)
            require(row['processReaped'] and response['outcomeKnown'] and revision['releaseDigest'] == component['sha256']
                    and response['data']['resolvedRevision'] == revision, f'{name}-invocation-' + case)
            if expected is None:
                require_denied_before_guest(row)
            else:
                require(row['decoded'] == [expected] and row['exitCode'] == (0 if 'ok' in expected else 3)
                        and 0 < int(use['cpuFuel']) <= 1_000_000_000 and 0 < int(use['peakMemoryBytes']) <= 32*1024*1024,
                        f'{name}-original-outcome-' + case)
            observed = peer.result(timeout=12) if peer else None
            if peer:
                require(observed == stock[case]['peer'], f'{name}-stock-peer-agreement-' + case)
            require(int(use['outboundRequests']) == int(peer is not None)
                    and not select.select(peers, [], [], 0.1)[0], f'{name}-peer-and-replay-' + case)
            journal = original_stream_operations(client, key, start, time.time_ns() // 1_000_000 + 1,
                                                 operations=stream.NAMED_OPERATIONS)
            if case == 'lost':
                completed = [event['operation'] for event in journal['events']
                             if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
                require(completed.count('connect') == completed.count('close') == 1
                        and completed.count('write') == writes_on_lost
                        and 'read' in completed and observed['acceptedMutation'] and not observed['reply'],
                        f'{name}-single-accepted-mutation-without-reply')
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    f'{name}-retired-stream-owners-' + case)
            receipt = {'case': case, 'value': row['decoded'], 'exitCode': row['exitCode'],
                       'error': (response.get('error') or {}).get('code'), 'consumption': use, 'peer': observed,
                       'operations': journal['events'], 'streamOwners': usage['counters']['stream_owners'],
                       'quarantined': usage['streamQuarantinedConnections']}
            if measurement is not None:
                receipt['nodeProcessTree'] = measurement
            write_json(output / (case + '.json'), receipt)
            rows.append(receipt)

        port = endpoint['port']
        observe('missing', port)
        typed, _ = authority.http_policy(client, descriptors[authority.HTTP], publication, endpoint)
        operator = stream_operator(client, native, work, descriptors[stream.CAPABILITY], publication, [endpoint],
                                   policy_id=f'{name}-tcp')
        grant = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, {'capability': stream.CAPABILITY, 'policy': typed}])
        observe('http-only', port, {'err': denied})
        target = deploy(client, artifact / 'deployment.json', publication,
                        generation=str(target['generation']), grants=[*grants, grant])
        observe('alternate', endpoints[1]['port'], {'err': denied})
        with ThreadPoolExecutor(1) as worker:
            for case, reference in stock.items():
                expected = {reference['outcome']: reference['value']}
                gate = ReplyGate() if case == measure_case else None
                peer = worker.submit(exchange, peers, case, gate=gate)
                observe(case, port, expected, peer, gate)
        operator.revoke()
        observe('revoked', port)
        audit = audit_cleanup_ready(client, expected_unknown_outcomes=0)
        delete_all(client, [target['name']])
        stop(client, node)
        stopped = stopped_record(node)
        require(stopped['reaped'] and stopped['record']['clean'], f'{name}-clean-node-stop')
    return {'status': 'passed', 'component': component, 'cases': rows, 'publication': publication,
            'preparation': preparation, 'unknownStreamOutcomes': audit['audit_unknown_outcomes'],
            'alternateContacts': 0, 'cleanShutdown': True}
