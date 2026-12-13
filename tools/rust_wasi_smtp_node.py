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

from tools import c_thread_runtime_node, socket_client_tenant_recovery
from tools.embedded_resource_fixture import EXPECTED as RESOURCE_VALUES
from tools.c_libcurl_starttls import session as starttls_peer
from tools.guest_runtime_profiles import RUNTIME
from tools.qualify_c_stream_authority import install_policy
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.sdk_client_residency import ReplyGate, measured_read
from tools.java_http_release_preparation import prepare
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision
from tools.rust_standard_tcp_node import clock_and_seed_grants, installed, stream_operator
from tools.rust_wasi_smtp_peer import CASES, PARSER_CASES, TLS_CASES, TLS_MESSAGE, exchange, issuer_digests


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


def runtime_grants(client, node, publication, service, *, guest_tls):
    if not guest_tls:
        clock, seed = clock_and_seed_grants(client, node, publication, service, clock_policy='rust-smtp-clock')
        return {'clockMonotonic': clock, 'random': seed}
    providers = {p['id']: p for p in node.startup_record['providers']}
    grants = {}
    for name, (capability, profile, operation, kind) in RUNTIME.items():
        descriptor = providers[name]
        require(descriptor['capability'] == capability and descriptor['profile'] == profile,
                'rust-smtp-installed-runtime-' + name)
        operations = ['bytes', 'u64-value'] if kind == 'random' else [operation]
        grants[name] = install_policy(client, descriptor, name + '-installed', 'rust-smtp-' + name.lower(),
            publication, {'kind': kind}, operations, {'operations': 256, 'inputBytes': 8 if kind == 'random' else 0,
            'outputBytes': 2048, 'wallTimeMillis': 5000}, service=service)
    return grants


ACTIVATION = 'latent:runtime/activation@0.1.0'


def timer_provider(settings, service):
    providers = settings['providers']
    require('activationRuntime' not in providers, 'rust-smtp-timer-provider-conflict')
    providers['activationRuntime'] = {
        'identity': {'id': 'smtp-timers', 'tenant': 'examples', 'service': 'activation-host', 'epoch': 1},
        'limits': {'tasks': 2, 'executors': 1, 'queuedWork': 2, 'waits': 2,
                   'timers': 1, 'results': 2, 'nativeOwners': 2}}
    providers['bindings'].append({'name': 'smtp-activation', 'tenant': 'examples',
        'consumerService': service, 'providerService': 'activation-host',
        'contract': ACTIVATION, 'providerBinding': 'smtp-timers-installed'})


def run(artifact: Path, native: Path, output: Path, stock, *, tls_materials=None, recovery_artifact=None, timers=False,
        parser=False):
    require(not parser or (tls_materials is None and recovery_artifact is not None), 'rust-smtp-parser-installation')
    output.mkdir(mode=0o700)
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    imports = read_json(artifact / 'capsule.json')['imports']
    expected_imports = {'latent:network/streams@0.1.0', 'latent:network-nonblocking/streams@0.2.0',
                        'latent:clock/monotonic@0.1.0', 'latent:random/random@0.1.0'}
    if tls_materials is not None:
        expected_imports.add(RUNTIME['clockWall'][0])
    if timers:
        expected_imports.add(ACTIVATION)
    require({row['contract'] for row in imports} == expected_imports and len(imports) == len(expected_imports)
            and all(row['optional'] is False for row in imports), 'rust-smtp-explicit-imports')
    rows = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-admitted-rust-smtp-')))
        signed = work / 'signed'
        signing = (['fixture-sign-client-and-recovery', signed, artifact, recovery_artifact]
                   if recovery_artifact is not None else ['demo-sign', signed, artifact])
        subprocess.run([native / 'capsule_authoring', *signing], check=True, capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=3)) for _ in range(2)]
        endpoints = [{'host': '127.0.0.1', 'port': p.getsockname()[1], 'transport': 'tcp'} for p in peers]
        # A separate installation isolates lettre's 100,000-byte response boundary
        # from the ordinary route's smaller transfer and authority limits.
        parser_limits = {'maximum_transfer_bytes': 131072} if parser else {}
        parser_grant = {'byte_ceiling': 262144, 'operation_ceiling': 128} if parser else {}
        config = installed(work / 'node', signed, native, endpoints, service, nonblocking=True, **parser_limits,
                           clock_and_seed=tls_materials is None, wall_entropy=tls_materials is not None,
                           track_sessions=tls_materials is None,
                           configure_secondary=(lambda settings: timer_provider(settings, service)) if timers else None,
                           extra_credentials=[socket_client_tenant_recovery.credential()] if recovery_artifact else [])
        client = RecordingClient(native / 'latent', work, owners.enter_context(owned_cancellation()),
            time.monotonic() + 210, evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd')) if tls_materials is None else None
        package = signed / manifest['metadata']['name']
        result = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'rust-smtp-publish', '--expected-generation', '0')
        publication = result['data']['operation']['publication']['id']
        require(result['outcomeKnown'] and result['data']['release']['digest'] == component['sha256'],
                'rust-smtp-original-publication')
        preparation = prepare(client, publication, 'examples', component['sha256'], output)
        grants = runtime_grants(client, node, publication, service, guest_tls=tls_materials is not None)
        if timers:
            provider = next(row for row in node.startup_record['providers'] if row['id'] == 'smtp-timers')
            require(provider['capability'] == ACTIVATION and provider['profile'] == 'activation-owned-v1',
                    'rust-smtp-activation-profile')
            # One ordinary sleep per invocation. LocalCall::Task reserves 128
            # bytes for lowering, even though wait-for returns no user data.
            timer_ceiling = {'operations': 1, 'inputBytes': 0, 'outputBytes': 128, 'wallTimeMillis': 5000}
            grants['activation'] = install_policy(client, provider, 'smtp-timers-installed', 'rust-smtp-timers',
                publication, {'kind': 'clock'}, ['wait-for'], timer_ceiling, service=service)
        operator = stream_operator(work, client, node, native, service, publication, endpoints[0],
                                   'rust-smtp-destination', nonblocking=True, **parser_grant)
        target = deploy(client, artifact / 'deployment.json', publication, grants=list(grants.values()))

        recovery = None
        if recovery_artifact is not None:
            require(read_json(recovery_artifact / 'capsule.json')['imports'] == [], 'rust-smtp-foreign-without-imports')
            recovery = socket_client_tenant_recovery.ResourceService(
                client, node, work, output, signed, recovery_artifact,
                {'component': component['sha256'], 'publication': publication},
                argument_prefix='resources:', activation_prefix='rust-smtp-foreign-')

        def invoke(label, endpoint, *, before_guest=False, reference=None, pending=None, gate=None):
            argument = 'smtp:' + str(endpoint['port'])
            key = 'rust-smtp-' + label
            measurement = None
            if gate is None:
                row = call(client, target, 'greeting', 'greet', [argument], key)
            else:
                row, measurement = measured_read(client, target, argument, key, probe, gate)
            data = row['response']['data']
            if before_guest:
                require_denied_before_guest(row)
            else:
                value = row['decoded']
                if not isinstance(value, list):
                    code = (row['response'].get('error') or {}).get('code')
                    raise RuntimeError(f'rust-smtp-{label}-missing-typed-result-{code}')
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
            if measurement is not None:
                rows[-1]['nodeProcessTree'] = measurement
            return row

        invoke('no-stream-grant', endpoints[0], before_guest=True)
        network = operator.grant()
        for missing, label in [('random', 'no-seed-grant'), ('clockWall', 'no-wall-grant'),
                               ('activation', 'no-timer-grant')]:
            if missing in grants:
                selected = [grant for name, grant in grants.items() if name != missing]
                target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                                grants=[*selected, network])
                invoke(label, endpoints[0], before_guest=True)
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants.values(), network])
        invoke('alternate-port', endpoints[1])
        unknown = 0
        if tls_materials is None:
            cases = [(label, mode, (exchange, peers, mode)) for label, mode in (PARSER_CASES if parser else CASES)]
        else:
            cases = [(label, mode, (starttls_peer, peers, mode, version, tls_materials[material]))
                     for label, mode, version, material in TLS_CASES]
        with ThreadPoolExecutor(max_workers=1) as pool:
            for (label, disposition, arguments), native_row in zip(cases, stock['cases'], strict=True):
                require(label == native_row['case'], 'rust-smtp-original-case-order')
                peer_settings = {'greeting': b'EHLO [127.0.0.1]', 'message': TLS_MESSAGE} if tls_materials else {}
                gate = ReplyGate() if label == 'accepted' and probe is not None else None
                if parser:
                    gate = ReplyGate(prefix_bytes=native_row['peer']['greetingBytes'] - 1)
                if gate is not None:
                    peer_settings['gate'] = gate
                pending = pool.submit(*arguments, **peer_settings)
                row = invoke(label, endpoints[0], reference=native_row, pending=pending, gate=gate)
                if parser and disposition in ('overlong', 'aggregate', 'partial'):
                    recovery.observe(peers, 'after-' + label, 'text', RESOURCE_VALUES['rust']['text'])
                elif disposition in ('lost', 'response-lost'):
                    details = lost_journal(client, row)
                    rows[-1]['journal'] = details
                    unknown = details['unknownOutcomes']
                    if recovery is not None:
                        recovery.observe(peers, 'after-lost-final-reply', 'text', RESOURCE_VALUES['rust']['text'])
                        recovery.observe(peers, 'trap-before-fresh-delivery', 'trap', None)
                elif disposition == 'trust-refused' and recovery is not None:
                    name = 'after-root-refusal' if label == 'wrong-root' else 'after-certificate-refusal'
                    recovery.observe(peers, name, 'independent', RESOURCE_VALUES['rust']['independent'])
        operator.revoke()
        invoke('revoked', endpoints[0], before_guest=True)
        details = {}
        if parser:
            details['greetingPrefixSamples'] = True
            details['parserProfile'] = {'transferBytes': parser_limits['maximum_transfer_bytes'],
                                        'grantBytesPerDirection': parser_grant['byte_ceiling'],
                                        'operations': parser_grant['operation_ceiling']}
        if tls_materials is not None:
            details['issuerDigests'] = issuer_digests(tls_materials)
        if timers:
            details['waitForCeiling'] = timer_ceiling
        if recovery is not None:
            recovery.observe(peers, 'after-stream-revocation', 'binary', RESOURCE_VALUES['rust']['binary'])
            details['foreignRecovery'] = recovery.finish()
        audit_cleanup_ready(client, expected_unknown_outcomes=unknown)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'rust-smtp-clean-node-shutdown')
    if probe is not None:
        details['nodeExecutable'] = probe.identity['executableSha256']
    return {'status': 'passed', 'component': component, 'preparation': preparation, 'cases': rows, 'allowedContacts': sum(row['outboundRequests'] for row in rows),
            'alternateContacts': 0, 'cleanShutdown': True, **details}
