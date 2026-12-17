"""Execute the ordinary published Go SMTP client on a configured standalone node."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from functools import partial
import hashlib
import json
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import go_outside_smtp, guest_runtime_grants, installed_smtp_current_generation
from tools import outbound_stream_operator as stream
from tools.build_process_signals import owned_cancellation
from tools.java_http_release_preparation import prepare_installed_socket
from tools.installed_smtp_tls_peer import DELIVERIES, MESSAGE, StartTlsPeer, check_retired_root
from tools.go_standard_http_node import ACTIVATION, audit_cleanup_ready, runtime_grants
from tools.outbound_stream_adversarial import GatedSmtpPeer
from tools.installed_smtp_rotation import (adopt_generation, control_result, original_stream_operations,
    pending_revocation, pending_rotation, pin_restart_endpoint, rotation_read_outcome, signal_control, stop_with_pending_read)
from tools.outbound_stream_fixture import SmtpPeer
from tools.phase2_operator_process import WorkflowError, read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.sdk_client_residency import connected_sample, idle_sample
from tools.qualify_go_published_smtp import LIBRARIES, MTLS_SOURCE, SMTP_VERSION
from tools.rust_capsule_node import RecordingClient, configure, delete_all, deploy, finish_call, start_call
from tools.rust_capsule_project import ROOT, fresh
from tools.stream_operator_client import Operator, frontend_identity
from tools.static_api.node import policy

# These are the original limits of the signed v7 published SMTP runtime.
RUNTIME_LIMITS = {'tasks': 16, 'executors': 2, 'queuedWork': 16, 'waits': 4,
                  'timers': 2, 'results': 2, 'nativeOwners': 2}
STREAM_OPERATIONS = ['connect', 'read', 'write', 'close', 'chunk-bytes']


def file_digest(path):
    with path.open('rb') as source:
        return 'sha256:' + hashlib.file_digest(source, 'sha256').hexdigest()


def recovery_from(outside):
    """Reuse the independently signed resource client's original compiler output."""
    from tools.application_dependencies import LOCK
    result = read_json(outside / 'original-signed/result.json')
    artifact = outside / 'resource-build'
    lock = file_digest(outside / 'resource-project' / LOCK)
    previous = result['foreignRecovery']
    require(result['status'] == 'passed' and result['cleanShutdown'] is True
            and previous['component'] == file_digest(artifact / 'component.wasm')
            and previous['resourceLock'] == lock, 'smtp-recovery-compiler-output-changed')
    return artifact, lock


def operator(command, *args):
    return Operator(None, None)(command, *args)


def node_configuration(directory, signed, node_binary, port, service, *, track_sessions=False, foreign=False,
                       control=None, guest_mtls=False):
    directory.mkdir(mode=0o700)
    _, settings = configure(directory, signed, port, language='go')
    settings['audit'].update(records=4096, diskBytes=64 * 1024 * 1024, queuedOperations=64)
    providers = settings['providers']
    if track_sessions or foreign:
        providers['maximumSessionsPerTenant'] = 1
    # The same tenant also installs a real buffered HTTP provider for this endpoint.
    # A GET policy for this origin must leave an ordinary SMTP dial unauthorized.
    providers['http']['configuration']['destinations'][0]['origin']['host'] = '127.0.0.1'
    providers['bindings'] = [{'name': 'http-standard', 'tenant': 'examples', 'consumerService': service,
        'providerService': 'http-host', 'contract': 'latent:http/client@0.2.0', 'providerBinding': 'http-installed'}]
    guest_runtime_grants.configure(settings, ['greeting'], 'go')
    if guest_mtls:
        from tools.installed_smtp_client_identity import install
        install(directory, providers, service)
    providers['activationRuntime'] = {
        'identity': {'id': 'activation', 'tenant': 'examples', 'service': 'activation-host', 'epoch': 1},
        'limits': RUNTIME_LIMITS}
    providers['bindings'].append({'name': 'activation-standard', 'tenant': 'examples',
        'consumerService': service, 'providerService': 'activation-host', 'contract': ACTIVATION,
        'providerBinding': 'activation-installed'})
    if foreign:
        from tools.go_smtp_tenant_recovery import configure as configure_foreign
        configure_foreign(settings)
    base = directory / 'base.json'
    write_json(base, settings)
    endpoint = {'host': '127.0.0.1', 'port': port, 'transport': 'tcp'}
    record = directory / 'installation.json'
    write_json(record, {
        'installation': {'identity': {'id': 'streams', 'tenant': 'examples', 'service': 'stream-host', 'epoch': 1},
            'configuration': {'formatVersion': 1, 'profile': stream.PROFILE, 'destinations': [{
                'endpoint': endpoint, 'addresses': {'networks': ['127.0.0.1/32'], 'specialAddresses': ['127.0.0.1']},
                'resolution': {'kind': 'static', 'addresses': ['127.0.0.1']}}],
                'limits': {'maximumTransferBytes': 16384, 'idleTimeoutMillis': 2000, 'absoluteTimeoutMillis': 5000}}},
        'bindings': [{'name': 'smtp-stream', 'tenant': 'examples', 'consumerService': service,
                      'providerService': 'stream-host', 'providerBinding': 'stream-installed', 'contract': stream.CAPABILITY}]})
    prepared = directory / 'prepared.json'
    if control is None:
        stream.prepare_configuration(base, record, prepared, node_binary, development_profile=True)
    else:
        control('prepare', '--node', node_binary, '--base-config', base, '--installation-record', record,
                '--output', prepared, '--development-profile')
    return prepared, endpoint


def http_only_policy(client, node, endpoint, service, publication):
    capability = 'latent:http/client@0.2.0'
    provider = next(row for row in node.startup_record['providers'] if row['capability'] == capability)
    policy(client, 'provider-binding', 'http-installed', {'formatVersion': 1, 'tenant': 'examples',
        'capability': capability, 'providerProfile': provider['profile'],
        'configurationDigest': provider['configurationDigest'], 'configurationEpoch': int(provider['configurationEpoch']),
        'restriction': {'operations': ['send']}})
    name = 'smtp-http-get-only'
    policy(client, 'policy', name, {'formatVersion': 1, 'tenant': 'examples', 'rules': [{
        'id': 'get-status', 'effect': 'allow', 'principals': [{'kind': 'administrator', 'subject': 'workflow-operator'}],
        'services': [service], 'publications': [publication], 'capability': capability, 'operations': ['send'],
        'resources': {'kind': 'http', 'origins': [{'scheme': 'http', 'host': endpoint['host'], 'port': endpoint['port']}],
                      'methods': ['GET'], 'paths': ['/status'], 'pathPrefixes': []},
        'ceiling': {'operations': 1, 'inputBytes': 4096, 'outputBytes': 16384, 'wallTimeMillis': 5000}}]})
    origin = {'scheme': 'http', 'host': endpoint['host'], 'port': endpoint['port']}
    observations = []
    for method, expected in (('GET', 'allow'), ('POST', 'deny')):
        target = client.directory / ('smtp-http-policy-' + method + '.json')
        write_json(target, {'kind': 'http', 'origin': origin, 'method': method, 'path': '/status'})
        decision = client.call('policy', 'explain', '--id', name, '--provider-binding', 'http-installed',
                               '--service', service, '--publication-id', publication, '--capability', capability,
                               '--operation', 'send', '--resource', target)['data']
        require(decision['decision'] == expected and decision['executionPermission'] is False,
                'installed-smtp-http-policy-' + method)
        observations.append({'method': method, 'path': '/status', 'decision': decision['decision']})
    return name, observations


def step_peers(selector, peers, timeout):
    for key, events in selector.select(timeout):
        key.data.event(key, events)
    for peer in peers:
        peer.check()


def invoke(client, target, selector, peers, destination, label, mode, *, tls=None, on_accept=None, probe=None):
    address = json.dumps({'address': '127.0.0.1:' + str(destination), **(tls or {})})
    measurement = {'before': idle_sample(probe, client, target)} if probe is not None else None
    process = start_call(client, target, 'go-standard-network', 'run', [mode, address], 'smtp-' + label)
    before = [peer.attempts for peer in peers]
    control = None
    try:
        until = min(client.deadline, time.monotonic() + 120)
        while not process.owner.exited():
            process.drain()
            require(time.monotonic() < until, 'installed-smtp-invocation-deadline')
            step_peers(selector, peers, 0.01)
            if measurement is not None and 'pendingRead' not in measurement and peers[0].attempts == before[0] + 1:
                # This same thread drives the local peer. Its next reply waits until the sample finishes.
                measurement.update(connected_sample(probe, client, target, process, min(until, time.monotonic() + 4)))
            if on_accept is not None and control is None and peers[0].attempts == before[0] + 1:
                control = on_accept(process)
        result = finish_call(client, process)
    finally:
        process.close()
    # Observe the same open listeners after the guest and original CLI have both returned.
    started = time.monotonic()
    while time.monotonic() - started < 0.25 or (
            any(peer.clients for peer in peers) and time.monotonic() - started < 1):
        step_peers(selector, peers, 0.01)
    ownership = [{'listening': peer.listener is not None, 'expired': peer.expired,
                  'rejected': peer.rejected, 'openClients': len(peer.clients)} for peer in peers]
    response = result['response']
    require(result['processReaped'] and response['outcomeKnown'], 'installed-smtp-known-result')
    row = {'case': label, 'value': result['decoded'], 'exitCode': result['exitCode'],
           'errorCode': (response.get('error') or {}).get('code'), 'peerOwnership': ownership,
           'consumption': response['data'].get('consumption', {}),
           'peerContacts': [peer.attempts - count for peer, count in zip(peers, before)]}
    if measurement is not None:
        require('pendingRead' in measurement, 'installed-smtp-original-memory-observation')
        row['nodeProcessTree'] = {**measurement, 'after': idle_sample(probe, client, target), 'peerAccepted': True}
    if on_accept is not None:
        require(control is not None, 'installed-smtp-original-peer-accepted')
        row['providerControl'] = control
    if tls is not None and row['peerContacts'][0] == 1 and peers[0].sessions:
        row['peerSession'] = dict(peers[0].sessions[-1])
    return row


def run(fixture, cli, node_binary, signer, output, *, guest_starttls=False, rotate_provider=False,
        observe_current_provider=False, outside_module=None, guest_delivery=False, recovery=None, frontend=None,
        guest_mtls=False):
    require(recovery is None or guest_delivery or guest_mtls, 'installed-smtp-recovery-needs-tls-peer')
    require(sum((guest_starttls, rotate_provider, observe_current_provider, guest_delivery, guest_mtls)) <= 1,
            'installed-smtp-one-peer-scenario-per-node')
    output = fresh(output)
    cli, node_binary, signer = (path.resolve(strict=True) for path in (cli, node_binary, signer))
    artifact = fixture.resolve(strict=True) / 'authoring'
    compile_record = read_json(fixture / 'GO-SMTP-PUBLISHED-COMPILE.json')
    graph = compile_record['dependencyClosure']
    component = file_digest(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    expected_source = file_digest(ROOT / 'sdk/go-guest/runtime/published-smtp-conformance/main.go')
    if guest_mtls:
        from tools import installed_smtp_client_identity as identities
        require(outside_module is None and graph.get('guestClientAuthentication') ==
                'crypto/tls.X509KeyPair via protected secret reader', 'installed-smtp-client-identity-source')
        expected_source = file_digest(ROOT / MTLS_SOURCE / 'main.go')
    if outside_module is not None:
        outside = graph['outsideLibrary']
        require(outside['module'] == outside_module and outside['sourceDigest'] == expected_source
                and outside['originalDirectoryRemovedBeforeBuild'] and len(graph['applicationLibraries']) == 1
                and graph['applicationLibraries'][0]['artifact'] == outside['artifact']
                and graph['applicationLibraries'][0]['module'] == outside_module,
                'installed-smtp-captured-outside-library')
        expected_source = 'sha256:' + hashlib.sha256(go_outside_smtp.entry_source(outside_module)).hexdigest()
        require(outside['entrySourceDigest'] == expected_source, 'installed-smtp-original-user-entry')

    require(service == 'examples/my-greeting' and manifest['spec']['resources']['outboundRequests'] == 1
            and compile_record['authoringPackageAssembled'] and compile_record['componentDigest'] == component
            and compile_record['profile'] == 'go-component-activation-v7'
            and compile_record['sourceDigest'] == expected_source
            and {row['module']: row['version'] for row in graph['moduleSources']}.get('github.com/emersion/go-smtp') == SMTP_VERSION
            and set(LIBRARIES) <= {row['module'] for row in graph['moduleSources']}
            and graph['workerTimer'] == 'separate RxGo/backoff stage before network',
            'installed-smtp-captured-package')
    report = {'componentDigest': component, 'componentBytes': (artifact / 'component.wasm').stat().st_size,
              'compile': compile_record, 'runtimeLimits': RUNTIME_LIMITS, 'streamOperations': STREAM_OPERATIONS,
              'nativeBinaries': {name: file_digest(path) for name, path in
                                 (('latent', cli), ('latentd', node_binary), ('capsule_authoring', signer))}, 'cases': []}
    with tempfile.TemporaryDirectory(prefix='installed-go-smtp-') as tmp, owned_cancellation() as cancellation, ExitStack() as owners:
        work = Path(tmp)
        packaged = frontend_identity(frontend) if frontend is not None else None
        operator = Operator(frontend, work)
        signed = work / 'signed'
        signing = (['fixture-sign-client-and-recovery', signed, artifact, recovery[0]] if recovery
                   else ['demo-sign', signed, artifact])
        subprocess.run([signer, *signing], check=True, capture_output=True, timeout=90)
        selector = owners.enter_context(selectors.DefaultSelector())
        if rotate_provider:
            allowed = GatedSmtpPeer(selector, scenario='mutation')
        elif guest_starttls or guest_delivery or guest_mtls:
            allowed = StartTlsPeer(work / 'smtp-certificates')
        else:
            allowed = SmtpPeer(selector)
        owners.callback(allowed.close)
        alternate = SmtpPeer(selector)
        owners.callback(alternate.close)
        peers = (allowed, alternate)
        node_dir = work / 'node'
        config, endpoint = node_configuration(node_dir, signed, node_binary, allowed.port, service,
                                              track_sessions=rotate_provider or outside_module is not None or guest_mtls,
                                              foreign=recovery is not None, control=operator, guest_mtls=guest_mtls)
        client = RecordingClient(cli, work, cancellation, time.monotonic() + 400, evidence=work / 'controls',
                                 invocation_timeout_millis=120000, control_timeout_millis=125000)
        if guest_mtls:
            refusals = identities.startup_refusals(client, node_binary, config)
        node = connect(client, node_binary, node_dir, config, 'examples', 0)
        owners.callback(node.close)
        if guest_mtls:
            identities.replace_installed_inputs(node_dir)
            report['protectedInputs'] = {'refusals': refusals, 'replacedAfterStartup': 2, 'secretEpoch': 1}
        probe = Probe(node, file_identity(node_binary)) if outside_module is not None else None
        package = signed / manifest['metadata']['name']
        published = client.call('release', 'publish-package', package / 'package', '--evidence', package / 'evidence/index.json',
                                '--operation-id', 'installed-smtp-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['data']['release']['digest'] == component, 'installed-smtp-published-component')
        report['preparation'] = prepare_installed_socket(client, publication, component, output)
        grants = runtime_grants(client, node, publication, service)
        if guest_mtls:
            grants.append(identities.grant(client, node, publication, service, identities.FIRST))
            identity_input = {'identity': identities.FIRST, 'rootPEM': allowed.root_pem,
                              'serverName': allowed.server_name}
        # A deployed capsule with its runtime grants still has no stream authority.
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants)
        desc = next(row for row in node.startup_record['providers'] if row['capability'] == stream.CAPABILITY)
        specification = work / 'smtp-grant.json'
        write_json(specification, {'node': NODE_ID, 'tenant': 'examples', 'consumer': service,
            'provider': {key: desc[key] for key in ('id', 'tenant', 'service', 'capability', 'profile',
                                                    'configurationDigest', 'configurationEpoch')},
            'publication': publication, 'principal': {'kind': 'administrator', 'subject': 'workflow-operator'},
            'destination': endpoint, 'operations': STREAM_OPERATIONS, 'bindingId': 'stream-installed',
            'policyId': 'smtp-allow', 'ceiling': {'operations': 64, 'inputBytes': 65536,
                                                'outputBytes': 262144, 'wallTimeMillis': 5000}})
        state = work / 'stream-state'
        state.mkdir(mode=0o700)
        def operator_arguments():
            return ('--cli', cli, '--client-config', client.config, '--state-dir', state, '--specification', specification)
        arguments = operator_arguments()
        foreign = None
        if recovery:
            from tools.go_smtp_tenant_recovery import Recovery
            foreign = Recovery(client, node, work, output, signed, recovery,
                               {'component': component, 'publication': publication})

        intervals = []

        def preserve_journal(label, started, finished):
            try:
                journal = original_stream_operations(client, 'smtp-' + label, started, finished)
            except (WorkflowError, OSError, ValueError, KeyError):
                journal = {'status': 'unavailable'}
            write_json(output / (label + '-audit.json'), journal)

        def check_cleanup(expected_unknown=0):
            try:
                return audit_cleanup_ready(client, expected_unknown_outcomes=expected_unknown)
            except (WorkflowError, ValueError):
                # Query the original activation intervals while this node still owns its journal.
                for interval in intervals:
                    preserve_journal(*interval)
                raise

        def observe(label, port, expected_value, error, contacts, mode=0, tls=None, on_accept=None):
            started = time.time_ns() // 1_000_000
            row = invoke(client, target, selector, peers, port, label, mode, tls=tls, on_accept=on_accept,
                         probe=probe if label == 'delivery-accepted' else None)
            finished = time.time_ns() // 1_000_000
            intervals.append((label, started, finished))
            report['cases'].append(row)
            # Preserve the invocation before collecting the later signal observation.
            if on_accept is not None:
                write_json(output / (label + '-invocation.json'), row)
            try:
                if on_accept is not None:
                    installed_smtp_current_generation.complete(row, client, node, target)
                write_json(output / (label + '.json'), row)
                require(all(peer['listening'] and not (peer['expired'] or peer['rejected'] or peer['openClients'])
                            for peer in row['peerOwnership']), 'installed-smtp-peer-ownership-' + label)
                require(row['exitCode'] == (4 if error else 0) and row['errorCode'] == error
                        and row['value'] == expected_value and row['peerContacts'] == contacts
                        and row['consumption'].get('outboundRequests') == sum(contacts),
                        'installed-smtp-result-' + label)
            except WorkflowError:
                # The original row is already durable. A failed diagnostic must
                # preserve that failure and must never cause a second invocation.
                if on_accept is not None:
                    write_json(output / (label + '-control.json'), row['providerControl'])
                preserve_journal(label, started, finished)
                raise
            if guest_mtls and foreign and label in (
                    'ungranted-identity', 'ungranted-port', 'retired-identity', 'superseded-grant'):
                foreign.check(peers, 'after-' + label)
                if label == 'retired-identity':
                    foreign.check(peers, 'trap-after-retired-identity', 'trap')
                    foreign.check(peers, 'after-trap')

        observe('missing-grant', allowed.port, None, 'permission-denied', [0, 0],
                tls=identity_input if guest_mtls else None)
        if foreign:
            foreign.check(peers, 'after-missing-grant')
        stream_grant = operator('grant', *arguments)
        typed, report['httpPolicyExplanation'] = http_only_policy(client, node, endpoint, service, publication)
        # This capsule imports streams. Present the valid HTTP-only policy at
        # that binding and exercise the real dial after deployment.
        target = deploy(client, artifact / 'deployment.json', publication,
                        grants=[*grants, {'capability': stream.CAPABILITY, 'policy': typed}],
                        generation=str(target['generation']))
        if guest_mtls:
            observe('http-get-only', allowed.port, ['session-refused'], None, [0, 0], tls=identity_input)
        else:
            observe('http-get-only', allowed.port, ['published-smtp-stream-denied'], None, [0, 0], mode=7)
        if foreign:
            foreign.check(peers, 'after-http-only')
        grants.append(stream_grant)
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants, generation=str(target['generation']))
        if guest_mtls:
            def replace_identity(reference):
                nonlocal target
                replacement = identities.grant(client, node, publication, service, reference)
                renewed = [item for item in grants if item['capability'] != replacement['capability']]
                target = deploy(client, artifact / 'deployment.json', publication,
                                grants=[*renewed, replacement], generation=str(target['generation']))
                identity_input['identity'] = reference

            report['guestClientAuthentication'] = identities.exercise(
                allowed, alternate, node_dir, observe, replace_identity)
            retired = operator('inspect', *arguments, '--deployment', target['name'], '--capacity',
                               '--require-current', '--wait-idle', '--include-sessions')
            require(retired['ownedPlanCurrent'] is True and not any(retired['sessionBalance'].values())
                    and int(retired['nodeUsage']['broker_memory_released']) >= 5,
                    'installed-smtp-authenticated-session-retirement')
            report['clientIdentityRetirement'] = retired
        else:
            observe('allowed', allowed.port, ['published-smtp-plain'], None, [1, 0])
            observe('alternate', alternate.port, ['published-smtp-stream-denied'], None, [0, 0], mode=7)
            if foreign:
                foreign.check(peers, 'after-alternate')
            observe('fresh-allowed', allowed.port, ['published-smtp-plain'], None, [1, 0])
        if observe_current_provider:
            for action in ('unchanged-reload', 'publish-current'):
                observe(action, allowed.port, ['published-smtp-plain'], None, [1, 0],
                        on_accept=partial(installed_smtp_current_generation.observe, action, client, node, target, allowed))
        if guest_starttls:
            tls = {'serverName': allowed.server_name, 'rootPEM': allowed.root_pem}
            for label, mode, value, version in (
                    ('starttls13', 1, 'published-smtp-tls13', 'TLSv1.3'),
                    ('starttls12', 4, 'published-smtp-tls12', 'TLSv1.2'),
                    ('wrong-hostname', 2, 'published-starttls-hostname-refused', None),
                    ('untrusted-root', 3, 'published-starttls-trust-refused', None),
                    ('fresh-starttls13', 5, 'published-smtp-tls13', 'TLSv1.3')):
                observe(label, allowed.port, [value], None, [1, 0], mode, tls)
                session = report['cases'][-1]['peerSession']
                require(session['upgraded'] and session['version'] == version
                        and session['handshakeRefused'] == (version is None)
                        and session['noop'] == session['quit'] == (version is not None),
                        'installed-smtp-guest-verification-' + label)
            report['guestTls'] = {'serverName': allowed.server_name, 'endpointTransport': endpoint['transport'],
                                  'trust': 'explicit temporary public root', 'sessions': allowed.sessions}
        if guest_delivery:
            tls = {'serverName': allowed.server_name, 'rootPEM': allowed.root_pem}
            for label, scenario, value in DELIVERIES:
                if scenario == 'retired-root':
                    report['guestTrustRotation'] = allowed.rotate(work / 'replacement-certificates')
                if label == 'delivery-fresh':
                    tls = {'serverName': allowed.server_name, 'rootPEM': allowed.root_pem}
                allowed.next_delivery(scenario)
                observe(label, allowed.port, [value], None, [1, 0], 6, tls)
                session = report['cases'][-1]['peerSession']
                if scenario == 'retired-root':
                    check_retired_root(session)
                    if foreign:
                        foreign.check(peers, 'after-retired-root')
                    continue
                committed = scenario != 'refuse-recipient'
                expected_digest = hashlib.sha256(MESSAGE).hexdigest() if committed else None
                require(session['version'] == 'TLSv1.3' and session['noop']
                        and session['committedBytes'] == (len(MESSAGE) if committed else 0)
                        and session['committedDigest'] == expected_digest
                        and session['quit'] == session['acknowledged'] == (scenario == 'accept'),
                        'installed-smtp-delivery-outcome-' + label)
                if scenario == 'lose-reply':
                    journal = original_stream_operations(client, 'smtp-' + label, intervals[-1][1],
                        intervals[-1][2] + 1, max_pages=48, page_size=128)
                    write_json(output / (label + '-audit.json'), journal)
                    events = journal['events']
                    attempts = {e['sequence']: e['operation'] for e in events if e['kind'] == 'attempt'}
                    outcomes = [e for e in events if e['kind'] == 'outcome']
                    require(len(attempts) == len(outcomes) and {e['attemptSequence'] for e in outcomes} == set(attempts)
                            and all(attempts[e['attemptSequence']] == e['operation']
                                    and int(e['sequence']) > int(e['attemptSequence'])
                                    and e['result'] == 'AUDIT_OPERATION_RESULT_COMMITTED' for e in outcomes)
                            and sum(e['operation'] == 'connect' for e in outcomes) == 1
                            and sum(e['operation'] == 'close' for e in outcomes) == 1
                            and {'write', 'read'} <= set(attempts.values()) and journal['scopeUnknownOutcomes'] == 0,
                            'installed-smtp-original-delivery-operations')
                    report['lostDeliveryJournal'] = journal
                if foreign and scenario == 'refuse-recipient':
                    foreign.check(peers, 'after-recipient-refusal', 'clear')
                if foreign and scenario == 'lose-reply':
                    foreign.check(peers, 'after-lost-reply')
                    foreign.check(peers, 'trap-after-lost-reply', 'trap')
                    foreign.check(peers, 'after-trap')
        usage = operator('inspect', *arguments, '--deployment', target['name'])['nodeUsage']
        require(not usage['unavailable'] and int(usage['counters']['stream_owners']) == 0
                and int(usage['streamQuarantinedConnections']) == 0, 'installed-smtp-retirement')
        expected_unknown = 0
        if guest_mtls:
            from tools.sdk_network_cases import refused_identity_audit
            ((label, start, end),) = (item for item in intervals if item[0] == 'retired-identity')
            journal = original_stream_operations(client, 'smtp-' + label, start, end)
            write_json(output / 'retired-handshake.json', journal)
            report['retiredHandshake'] = refused_identity_audit(journal)
            expected_unknown = report['retiredHandshake']['unknownOutcomes']
            summary = operator('audit', *arguments, '--root-activation', 'smtp-' + label,
                               '--from-unix-millis', start, '--to-unix-millis', end)
            write_json(output / 'operator-audit.json', summary)
            operations = summary['operations']
            require(summary['executionPermission'] is False and summary['scope'] == 'tenant'
                    and set(operations) == {'connect', 'read', 'write', 'close'}
                    and sum(item['attempts'] for item in operations.values()) == report['retiredHandshake']['attempts']
                    and operations['connect']['committed'] == operations['close']['committed'] == 1
                    and operations['write']['unknown'] == summary['coverage']['unknownOutcomes'] == expected_unknown
                    and all(item['unpairedAttempts'] == item['unpairedOutcomes'] == 0 for item in operations.values()),
                    'installed-smtp-refused-identity-operator-audit')
            report['operatorAudit'] = summary
        if rotate_provider:
            check_cleanup()
            def current_plan(epoch):
                summary = operator('inspect', *arguments, '--deployment', target['name'],
                                   '--capacity', '--require-current')
                observed = summary['nodeUsage']['stream_configuration_epoch']
                require(summary['ownedPlanCurrent'] is True and summary['executionPermission'] is False
                        and observed == str(epoch), 'installed-stream-owned-plan')
                return observed

            report['currentPlanEpochs'] = [current_plan(1)]
            descriptor, report['rotation'] = pending_rotation(
                client, node, config, node_binary, target, selector, peers, step_peers, output, operator, arguments)
            expected_unknown = report['rotation']['readAudit']['unknownOutcomes']
            def refused_plan(*reasons):
                return operator('inspect', *arguments, '--deployment', target['name'], '--capacity',
                                '--require-current', expected_refusal=reasons)

            report['planRefusals'] = {'reloaded': refused_plan('stream-operator-plan-provider-changed',
                'stream-operator-plan-revision-changed', 'stream-operator-plan-unavailable')}
            observe('stale-generation', allowed.port, None, 'permission-denied', [0, 0])
            adopt_generation(operator, arguments, specification, descriptor)
            report['planRefusals']['adopted'] = refused_plan('stream-operator-no-owned-plan')
            observe('adopted-without-grant', allowed.port, None, 'permission-denied', [0, 0])
            require(operator('grant', *arguments) == stream_grant, 'installed-rotation-same-publication-grant')
            signal_control(node, signal.SIGUSR1)
            published = control_result(node, client, 'publish-bindings', output)
            require(published['provider'] == descriptor, 'installed-rotation-published-original-descriptor')
            observe('new-generation', allowed.port, ['published-smtp-plain'], None, [1, 0])
            report['currentPlanEpochs'].append(current_plan(2))
            after = operator('inspect', *arguments, '--deployment', target['name'])['nodeUsage']
            require(not after['unavailable'] and int(after['counters']['stream_owners']) == 0
                    and int(after['counters']['runtime_roots']) == 0
                    and int(after['streamQuarantinedConnections']) == 0, 'installed-rotation-retirement')
            check_cleanup(expected_unknown)
            identity = node.reported_identity
            owner = file_digest(client.config)
            stopped = stop_with_pending_read(client, node, config, target, selector, peers, step_peers, output)
            pin_restart_endpoint(config, node.startup_record['endpoint'])
            # The enforced authority persists its clock lease across restart.
            # Wait out that lease once, with the original peers still open.
            resume = time.monotonic() + 5
            while time.monotonic() < resume:
                cancellation.check()
                step_peers(selector, peers, 0.025)
            node = connect(client, node_binary, node_dir, config, 'examples', 1)
            owners.callback(node.close)
            arguments = operator_arguments()
            require(file_digest(client.config) == owner, 'installed-restart-operator-profile')
            require(node.reported_identity == identity and node.owner.process.pid != stopped['nodeProcess']
                    and descriptor in node.startup_record['providers'], 'installed-restart-same-provider')
            idle = operator('inspect', *arguments, '--deployment', target['name'], '--capacity', '--wait-idle',
                            '--require-current')
            require(idle['outcome'] == 'stream-usage-idle' and idle['ownedPlanCurrent'] is True
                    and 1 <= idle['observations'] <= 16
                    and idle['executionPermission'] is False, 'installed-restart-operator-idle')
            restored = idle['nodeUsage']
            require(restored['unavailableCount'] == 0 and int(restored['streamQuarantinedConnections']) == 0
                    and int(restored['runtime_roots']) == 0
                    and all(int(restored['stream_' + key]) == 0
                            for key in ('owners', 'connections', 'pending_operations', 'occupied_slots'))
                    and int(restored['streamAvailableConnectionSlots']) == int(restored['stream_connection_limit']) > 0,
                    'installed-restart-empty')
            stopped['readAudit'] = rotation_read_outcome(client, stopped['activation'], stopped['startedAt'],
                                                         stopped['endedAt'], prior_unknown=expected_unknown)
            expected_unknown += stopped['readAudit']['unknownOutcomes']
            report['restart'] = {**stopped, 'newProcess': node.owner.process.pid,
                                 'restoredEpoch': descriptor['configurationEpoch'], 'capacity': restored,
                                 'idleObservations': idle['observations']}
            observe('fresh-after-restart', allowed.port, ['published-smtp-plain'], None, [1, 0])
            report['revocation'] = pending_revocation(
                client, config, target, selector, peers, step_peers, output,
                lambda: operator('revoke', *arguments), expected_unknown)
            expected_unknown += report['revocation']['readAudit']['unknownOutcomes']
        else:
            operator('revoke', *arguments)
        observe('revoked', allowed.port, None, 'permission-denied', [0, 0],
                tls=identity_input if guest_mtls else None)
        if foreign:
            foreign.check(peers, 'after-revocation')
            report['foreignRecovery'] = foreign.finish()
        report['finalAudit'] = check_cleanup(expected_unknown)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'installed-smtp-clean-stop')
        if packaged is not None:
            require(frontend_identity(frontend) == packaged, 'installed-smtp-operator-changed')
            report.update(packagedOperator=packaged, operatorCommands=operator.commands)
        report.update(status='passed', publication=publication, streamOwners=0, quarantinedConnections=0,
                      acceptedConnections=allowed.attempts, alternateConnections=alternate.attempts,
                      deploymentDeleted=True, cleanShutdown=True)
    write_json(output / 'result.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('fixture', 'cli', 'node', 'signer', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--guest-starttls', action='store_true')
    modes.add_argument('--guest-mtls', action='store_true')
    modes.add_argument('--guest-delivery', action='store_true')
    modes.add_argument('--rotate-provider', action='store_true')
    modes.add_argument('--observe-current-provider', action='store_true')
    parser.add_argument('--outside-module', help='verify the captured external module at this coordinate')
    parser.add_argument('--recovery-from', type=Path, help='reuse the resource build of this outside SMTP run')
    parser.add_argument('--frontend', type=Path, help='use the packaged Linux operator')
    args = parser.parse_args()
    print(run(args.fixture, args.cli, args.node, args.signer, args.output,
              guest_starttls=args.guest_starttls, rotate_provider=args.rotate_provider,
              observe_current_provider=args.observe_current_provider, outside_module=args.outside_module,
              guest_delivery=args.guest_delivery, guest_mtls=args.guest_mtls,
              recovery=recovery_from(args.recovery_from) if args.recovery_from else None, frontend=args.frontend)['status'])
