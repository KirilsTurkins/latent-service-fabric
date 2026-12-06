"""Run the released Rust SMTP transport under the real publication-scoped node policy."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from tools import c_thread_runtime_node
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision
from tools.rust_standard_tcp_node import clock_and_seed_grants, installed, stream_operator
from tools.rust_wasi_smtp_peer import CASES, exchange


def lost_journal(client, invocation):
    journal = original_stream_operations(client, invocation['activation'], invocation['startedAtUnixMillis'],
        str(time.time_ns() // 1_000_000 + 1), max_pages=48)
    write_json(client.evidence / (invocation['activation'] + '-stream-journal.json'), journal)
    attempts = {event['sequence']: event['operation'] for event in journal['events'] if event['kind'] == 'attempt'}
    outcomes = [event for event in journal['events'] if event['kind'] == 'outcome']
    require(attempts and len(attempts) == len(outcomes) and {e['attemptSequence'] for e in outcomes} == set(attempts)
            and all(attempts[e['attemptSequence']] == e['operation'] and int(e['sequence']) > int(e['attemptSequence'])
                    for e in outcomes), 'rust-smtp-journal-pairing')
    committed = Counter(e['operation'] for e in outcomes if e['result'] == 'AUDIT_OPERATION_RESULT_COMMITTED')
    uncertain = [e['operation'] for e in outcomes if e['result'] == 'AUDIT_OPERATION_RESULT_UNKNOWN']
    require(committed['connect'] == 1 and committed['shutdown'] == 1 and committed['read'] and committed['write']
            and len(uncertain) == journal['scopeUnknownOutcomes'], 'rust-smtp-original-stream-disposition')
    # lettre calls shutdown and then releases its WASI resources. The node's
    # idle owner snapshot independently verifies their physical retirement.
    return {'pairedOperations': len(attempts), 'committed': dict(committed),
            'uncertainOperations': uncertain, 'unknownOutcomes': len(uncertain)}


def run(artifact: Path, native: Path, output: Path, stock):
    output.mkdir(mode=0o700)
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    imports = read_json(artifact / 'capsule.json')['imports']
    expected_imports = {'latent:network/streams@0.1.0', 'latent:network-nonblocking/streams@0.2.0',
                        'latent:clock/monotonic@0.1.0', 'latent:random/random@0.1.0'}
    require({row['contract'] for row in imports} == expected_imports and len(imports) == len(expected_imports)
            and all(row['optional'] is False for row in imports), 'rust-smtp-explicit-imports')
    rows = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-admitted-rust-smtp-')))
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact], check=True,
                       capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=3)) for _ in range(2)]
        endpoints = [{'host': '127.0.0.1', 'port': p.getsockname()[1], 'transport': 'tcp'} for p in peers]
        config = installed(work / 'node', signed, native, endpoints, service, nonblocking=True, clock_and_seed=True)
        client = RecordingClient(native / 'latent', work, owners.enter_context(owned_cancellation()),
            time.monotonic() + 210, evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        package = signed / manifest['metadata']['name']
        result = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'rust-smtp-publish', '--expected-generation', '0')
        publication = result['data']['operation']['publication']['id']
        require(result['outcomeKnown'] and result['data']['release']['digest'] == component['sha256'],
                'rust-smtp-original-publication')
        clock, seed = clock_and_seed_grants(client, node, publication, service, clock_policy='rust-smtp-clock')
        operator = stream_operator(work, client, node, native, service, publication, endpoints[0],
                                   'rust-smtp-destination', nonblocking=True)
        target = deploy(client, artifact / 'deployment.json', publication, grants=[clock, seed])

        def invoke(label, endpoint, *, before_guest=False, reference=None, pending=None):
            row = call(client, target, 'greeting', 'greet', ['smtp:' + str(endpoint['port'])], 'rust-smtp-' + label)
            data = row['response']['data']
            if before_guest:
                require_denied_before_guest(row)
            else:
                value = row['decoded']
                require(row['processReaped'] and row['response']['outcomeKnown']
                        and data['resolvedRevision'] == selected_revision(client, target)
                        and len(value) == 1 and row['exitCode'] == (0 if 'ok' in value[0] else 3),
                        'rust-smtp-typed-result-' + label)
                if reference is None:
                    require('err' in value[0], 'rust-smtp-alternate-endpoint-denied')
                else:
                    require(value == [reference['value']], 'rust-smtp-matched-stock-result-' + label)
            peer = pending.result(timeout=8) if pending else None
            if reference is not None:
                require(peer == reference['peer'], 'rust-smtp-original-peer-' + label)
            usage = data['consumption']
            require(int(usage['outboundRequests']) == int(peer is not None) and not select.select(peers, [], [], 0.1)[0],
                    'rust-smtp-contact-and-charge-' + label)
            ownership = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(ownership['streamQuarantinedConnections']) == int(ownership['counters']['stream_owners']) == 0,
                    'rust-smtp-physical-stream-retirement-' + label)
            rows.append({'case': label, 'value': row['decoded'], 'error': (row['response'].get('error') or {}).get('code'),
                'peer': peer, 'outboundRequests': int(usage['outboundRequests']), 'cpuFuel': int(usage['cpuFuel']),
                'peakMemoryBytes': int(usage['peakMemoryBytes']), 'wallTimeMicros': int(usage['wallTimeMicros']),
                'finalOwners': 0, 'quarantined': 0})
            return row

        invoke('no-stream-grant', endpoints[0], before_guest=True)
        network = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[clock, network])
        invoke('no-seed-grant', endpoints[0], before_guest=True)
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[clock, seed, network])
        invoke('alternate-port', endpoints[1])
        unknown = 0
        with ThreadPoolExecutor(max_workers=1) as pool:
            for (label, disposition), native_row in zip(CASES, stock['cases'], strict=True):
                require(label == native_row['case'], 'rust-smtp-original-case-order')
                pending = pool.submit(exchange, peers, disposition)
                row = invoke(label, endpoints[0], reference=native_row, pending=pending)
                if disposition == 'lost':
                    details = lost_journal(client, row)
                    rows[-1]['journal'] = details
                    unknown = details['unknownOutcomes']
        operator.revoke()
        invoke('revoked', endpoints[0], before_guest=True)
        audit_cleanup_ready(client, expected_unknown_outcomes=unknown)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'rust-smtp-clean-node-shutdown')
    return {'status': 'passed', 'component': component, 'cases': rows, 'allowedContacts': 4,
            'alternateContacts': 0, 'cleanShutdown': True}
