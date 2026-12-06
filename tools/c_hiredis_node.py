"""Run the original C client through signed publication, operator grants and real TCP."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from tools import c_hiredis_peer, c_thread_runtime_node, qualify_c_stream_authority as authority
from tools import outbound_stream_operator as stream
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.java_http_release_preparation import prepare
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.qualify_c_libcurl import stream_operator
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision


def signed(artifact, native, output, tag, stock):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    built = read_json(artifact / 'BUILD-COMPLETE.json')
    require(built['packageAssembled'] and built['componentDigest'] == component['sha256']
            and manifest['spec']['resources']['outboundRequests'] == 2, 'hiredis-component')
    rows = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-hiredis-node-')))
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
        package = signed_package / manifest['metadata']['name']
        published = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'hiredis-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
                'hiredis-signed-publication')
        preparation = prepare(client, publication, 'examples', component['sha256'], output)
        descriptors = {entry['capability']: entry for entry in node.startup_record['providers']}
        grants = authority.runtime_grants(client, node, descriptors, publication)
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants)

        def observe(case, port, expected=None, peer=None):
            invocation = {**target, 'budget': {**target['budget'], 'outboundRequests': 1}}
            key = 'hiredis-' + case
            start = time.time_ns() // 1_000_000
            mode = 's' if case in ('set', 'lost') else 'e'
            row = call(client, invocation, 'greeting', 'greet', [mode + str(port)], key)
            response = row['response']
            use = response['data']['consumption']
            revision = selected_revision(client, target)
            require(row['processReaped'] and response['outcomeKnown'] and revision['releaseDigest'] == component['sha256']
                    and response['data']['resolvedRevision'] == revision, 'hiredis-invocation-' + case)
            if expected is None:
                require_denied_before_guest(row)
            else:
                require(row['decoded'] == [expected] and row['exitCode'] == (0 if 'ok' in expected else 3)
                        and 0 < int(use['cpuFuel']) <= 1_000_000_000 and 0 < int(use['peakMemoryBytes']) <= 32*1024*1024,
                        'hiredis-original-outcome-' + case)
            observed = peer.result(timeout=12) if peer else None
            if peer:
                require(observed == stock[case]['peer'], 'hiredis-stock-peer-agreement-' + case)
            require(int(use['outboundRequests']) == int(peer is not None)
                    and not select.select(peers, [], [], 0.1)[0], 'hiredis-peer-and-replay-' + case)
            journal = original_stream_operations(client, key, start, time.time_ns() // 1_000_000 + 1,
                                                 operations=stream.NAMED_OPERATIONS)
            if case == 'lost':
                completed = [event['operation'] for event in journal['events']
                             if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
                require(completed.count('connect') == completed.count('write') == completed.count('close') == 1
                        and 'read' in completed and observed['acceptedMutation'] and not observed['reply'],
                        'hiredis-single-accepted-mutation-without-reply')
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'hiredis-retired-stream-owners-' + case)
            receipt = {'case': case, 'value': row['decoded'], 'exitCode': row['exitCode'],
                       'error': (response.get('error') or {}).get('code'), 'consumption': use, 'peer': observed,
                       'operations': journal['events'], 'streamOwners': usage['counters']['stream_owners'],
                       'quarantined': usage['streamQuarantinedConnections']}
            write_json(output / (case + '.json'), receipt)
            rows.append(receipt)

        port = endpoint['port']
        observe('missing', port)
        typed, _ = authority.http_policy(client, descriptors[authority.HTTP], publication, endpoint)
        operator = stream_operator(client, native, work, descriptors[stream.CAPABILITY], publication, [endpoint],
                                   policy_id='hiredis-tcp')
        grant = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, {'capability': stream.CAPABILITY, 'policy': typed}])
        observe('http-only', port, {'err': 'connect-1'})
        target = deploy(client, artifact / 'deployment.json', publication,
                        generation=str(target['generation']), grants=[*grants, grant])
        observe('alternate', endpoints[1]['port'], {'err': 'connect-1'})
        with ThreadPoolExecutor(1) as worker:
            for case, reference in stock.items():
                expected = {reference['outcome']: reference['value']}
                observe(case, port, expected, worker.submit(c_hiredis_peer.exchange, peers, case, tag))
        operator.revoke()
        observe('revoked', port)
        audit = audit_cleanup_ready(client, expected_unknown_outcomes=0)
        delete_all(client, [target['name']])
        stop(client, node)
        stopped = stopped_record(node)
        require(stopped['reaped'] and stopped['record']['clean'], 'hiredis-clean-node-stop')
    return {'status': 'passed', 'component': component, 'cases': rows, 'publication': publication,
            'preparation': preparation, 'unknownStreamOutcomes': audit['audit_unknown_outcomes'],
            'alternateContacts': 0, 'cleanShutdown': True}
