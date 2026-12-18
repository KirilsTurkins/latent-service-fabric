"""Exercise ordinary C sockets and canonical stream grants against two owned TCP endpoints."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_capsule_build, c_standard_logging_probe, c_stream_stdio_component_controls
from tools import c_thread_runtime_fixture, c_thread_runtime_node, guest_runtime_grants
from tools import outbound_stream_operator as stream
from tools.build_process_signals import owned_cancellation
from tools.c_guest import standard_facilities
from tools.c_guest.threading import LARGE_LIBRARY_PROFILE, PROFILE as THREADING
from tools.go_standard_http_node import audit_cleanup_ready
from tools.java_http_release_preparation import prepare
from tools.guest_runtime_profiles import profiles
from tools.dev_workflow.client import Client as ProtectedClient
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, configure, delete_all, deploy, selected_revision
from tools.rust_capsule_project import ROOT, fresh, read_json
from tools.static_api.node import policy

HTTP = 'latent:http/client@0.2.0'
PRINCIPAL = {'kind': 'administrator', 'subject': 'workflow-operator'}
SERVICE = 'examples/my-greeting'


def configuration(directory, signed, binary, endpoint, *, nonblocking=False, additional_endpoints=(),
                  named_resolvers=None, consumer_service=SERVICE, extra_credentials=(), threading_profile=THREADING,
                  recovery_runtime=False, track_sessions=False):
    directory.mkdir(mode=0o700)
    _, settings = configure(directory, signed, endpoint['port'], language='c')
    providers = settings['providers']
    providers['http']['configuration']['destinations'][0]['origin']['host'] = endpoint['host']
    providers['bindings'] = [{'name': 'c-http', 'tenant': 'examples', 'consumerService': SERVICE,
                              'providerService': 'http-host', 'contract': HTTP, 'providerBinding': 'http-installed'}]
    guest_runtime_grants.configure(settings, ['greeting'], 'c')
    c_standard_logging_probe.configure(settings)
    settings['audit']['queuedOperations'] = 64
    settings.setdefault('engine', {})['threadingProfile'] = threading_profile
    if threading_profile == LARGE_LIBRARY_PROFILE:
        # Fund one 96 MiB verification and both bounded 8 MiB inputs in
        # this two-entry fixture. The engine still reserves the real bytes.
        settings['cache']['sourceBytes'] = (96 + 2 * 8) * 1024 * 1024
        settings['execution']['maximumWallTimeMillis'] = 15000
    providers['activationRuntime'] = {
        'identity': {'id': 'c-activation', 'service': 'c-runtime-host', 'tenant': 'examples', 'epoch': 1},
        'limits': dict(c_thread_runtime_fixture.LIMITS), 'nativeThreads': True}
    for capability, (name, _, _, _) in c_thread_runtime_node.PROVIDERS.items():
        providers['bindings'].append({'name': name, 'tenant': 'examples', 'consumerService': SERVICE,
            'providerService': 'c-runtime-host', 'contract': capability, 'providerBinding': name + '-installed'})
    base, record, prepared = (directory / name for name in ('base.json', 'installation.json', 'prepared.json'))
    for binding in providers['bindings']:
        if binding['consumerService'] == SERVICE:
            binding['consumerService'] = consumer_service
    settings['credentials'].extend(extra_credentials)
    if recovery_runtime or track_sessions:
        providers['maximumSessionsPerTenant'] = 1
    if recovery_runtime:
        from tools.c_libcurl_tenant_recovery import configure as configure_recovery
        configure_recovery(settings)
    write_json(base, settings)
    write_json(record, {
        'installation': {**({'nonblocking': True} if nonblocking else {}),
            'identity': {'id': 'streams', 'tenant': 'examples', 'service': 'stream-host', 'epoch': 1},
            'configuration': {'formatVersion': 1, 'profile': stream.PROFILE,
                **({'namedIpv4': True} if named_resolvers is not None else {}), 'destinations': [{
                'endpoint': destination, 'addresses': {'networks': ['127.0.0.1/32'], 'specialAddresses': ['127.0.0.1']},
                'resolution': (named_resolvers or {}).get(destination['host'],
                    {'kind': 'static', 'addresses': ['127.0.0.1']})}
                for destination in (endpoint, *additional_endpoints)],
                'limits': {'maximumTransferBytes': 16384, 'idleTimeoutMillis': 2000,
                           'absoluteTimeoutMillis': 10000 if threading_profile == LARGE_LIBRARY_PROFILE else 5000}}},
        'bindings': [{'name': 'c-tcp', 'tenant': 'examples', 'consumerService': consumer_service,
            'providerService': 'stream-host', 'providerBinding': 'stream-installed', 'contract': stream.CAPABILITY}]})
    stream.prepare_configuration(base, record, prepared, binary, development_profile=True)
    return prepared


def install_policy(client, descriptor, binding, name, publication, resources, operations, ceiling, *, service=SERVICE):
    capability = descriptor['capability']
    policy(client, 'provider-binding', binding, {'formatVersion': 1, 'tenant': 'examples',
        'capability': capability, 'providerProfile': descriptor['profile'],
        'configurationDigest': descriptor['configurationDigest'], 'configurationEpoch': int(descriptor['configurationEpoch']),
        'restriction': {'operations': operations}})
    policy(client, 'policy', name, {'formatVersion': 1, 'tenant': 'examples', 'rules': [{
        'id': 'scoped', 'effect': 'allow', 'principals': [PRINCIPAL], 'services': [service],
        'publications': [publication], 'capability': capability, 'operations': operations,
        'resources': resources, 'ceiling': ceiling}]})
    return {'capability': capability, 'policy': name}


def runtime_grants(client, node, descriptors, publication, *, service=SERVICE):
    grants = c_thread_runtime_node.install(client, node, {'service': service, 'publication': publication})
    facilities = {**profiles('c'), 'log': ('latent:log/log@0.1.0', 'activation-log-v1', 'write', 'log')}
    for name, (capability, profile, operation, kind) in facilities.items():
        descriptor = descriptors[capability]
        require(descriptor['id'] == name and descriptor['profile'] == profile, 'c-stream-runtime-identity')
        resources = {'kind': kind}
        if kind == 'log':
            resources['levels'] = ['info', 'error']
        grants.append(install_policy(client, descriptor, name + '-installed', name + '-allow', publication,
            resources, [operation], {'operations': 64, 'inputBytes': 16384 if kind == 'log' else 128 if kind == 'random' else 0,
                                     'outputBytes': 0 if kind == 'log' else 65536, 'wallTimeMillis': 5000}, service=service))
    return grants


def http_policy(client, descriptor, publication, endpoint):
    origin = {'scheme': 'http', 'host': endpoint['host'], 'port': endpoint['port']}
    grant = install_policy(client, descriptor, 'http-installed', 'c-http-status', publication,
        {'kind': 'http', 'origins': [origin], 'methods': ['GET'], 'paths': ['/status'], 'pathPrefixes': []},
        ['send'], {'operations': 1, 'inputBytes': 4096, 'outputBytes': 16384, 'wallTimeMillis': 5000})
    decisions = {}
    for method, expected in (('GET', 'allow'), ('POST', 'deny')):
        source = client.directory / ('http-' + method + '.json')
        write_json(source, {'kind': 'http', 'origin': origin, 'method': method, 'path': '/status'})
        answer = client.call('policy', 'explain', '--id', grant['policy'], '--provider-binding', 'http-installed',
            '--service', SERVICE, '--publication-id', publication, '--capability', HTTP, '--operation', 'send',
            '--resource', source)['data']
        require(answer['decision'] == expected and answer['executionPermission'] is False, 'c-stream-http-explanation')
        decisions[method] = answer['decision']
    return grant['policy'], decisions


def observe_peers(peers, expected):
    """Each completed positive writes three bytes and closes before returning its result."""
    ready, _, _ = select.select(peers, [], [], 0.1)
    require(ready == ([peers[0]] if expected else []), 'c-stream-unexpected-peer')
    for listener in ready:
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(2)
            payload = bytearray()
            while len(payload) < 4:
                chunk = conn.recv(4 - len(payload))
                if not chunk:
                    break
                payload.extend(chunk)
            require(payload == b'xyz', 'c-stream-ordinary-peer-bytes')
    require(not select.select(peers, [], [], 0)[0], 'c-stream-extra-peer-contact')
    return len(ready)


def exchange_peer(peers):
    ready, _, _ = select.select(peers, [], [], 10)
    require(ready == [peers[0]], 'c-nonblocking-peer-contact')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(4)
        received = bytearray()
        while len(received) < 4:
            chunk = connection.recv(4 - len(received))
            require(bool(chunk), 'c-nonblocking-peer-premature-eof')
            received.extend(chunk)
        require(received == b'PING', 'c-nonblocking-peer-request')
        connection.sendall(b'PONG')
        connection.shutdown(socket.SHUT_WR)
        require(connection.recv(1) == b'', 'c-nonblocking-duplicate-write')
    require(not select.select(peers, [], [], 0)[0], 'c-nonblocking-extra-connection')
    return {'request': received.decode('ascii'), 'response': 'PONG', 'clientClosed': True}


def execute(artifact, native, output, *, nonblocking=False):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    build = read_json(artifact / 'BUILD-COMPLETE.json')
    require(build['packageAssembled'] and build['componentDigest'] == component['sha256']
            and manifest['spec']['service'] == SERVICE and manifest['spec']['resources']['outboundRequests'] == 1,
            'c-stream-ordinary-signed-input')
    cases = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-c-stream-authority-')))
        cancellation = owners.enter_context(owned_cancellation())
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact], check=True,
                       capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=4)) for _ in range(2)]
        allowed, alternate = [p.getsockname()[1] for p in peers]
        endpoint = {'host': '127.0.0.1', 'port': allowed, 'transport': 'tcp'}
        directory = work / 'node'
        config = configuration(directory, signed, native / 'latentd', endpoint, nonblocking=nonblocking)
        client = RecordingClient(native / 'latent', work, cancellation, time.monotonic() + 300,
                                 evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', directory, config, 'examples', 0)
        owners.callback(node.close)
        package = signed / manifest['metadata']['name']
        published = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'c-stream-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
                'c-stream-signed-publication')
        preparation = prepare(client, publication, 'examples', component['sha256'], output)
        descriptors = {d['capability']: d for d in node.startup_record['providers']}
        grants = runtime_grants(client, node, descriptors, publication)
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants)
        def observe(name, mode, port, expected, contacts=0, peer=None):
            row = call(client, target, 'greeting', 'greet', [mode + str(port)], 'authority-' + name)
            response = row['response']
            use = response['data']['consumption']
            require(row['processReaped'] and response['outcomeKnown'] and int(use['outboundRequests']) == contacts,
                    'c-stream-completed-case-and-charges')
            if expected is None:
                require_denied_before_guest(row)
            else:
                revision = selected_revision(client, target)
                require(row['exitCode'] == 0 and row['decoded'] == [{'ok': expected}]
                        and response['data']['resolvedRevision'] == revision and revision['releaseDigest'] == component['sha256']
                        and 0 < int(use['cpuFuel']) <= 1_000_000_000 and 0 < int(use['peakMemoryBytes']) <= 32*1024*1024,
                        'c-stream-exact-ordinary-result')
            exchange = peer.result(timeout=12) if peer else None
            seen = 1 if exchange else observe_peers(peers, contacts)
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'c-stream-live-owners-after-return')
            cases.append({'case': name, 'value': row['decoded'], 'error': (response.get('error') or {}).get('code'),
                          'consumption': use, 'contacts': seen, **({'peer': exchange} if exchange else {})})

        observe('missing', 'a', allowed, None)
        typed, decisions = http_policy(client, descriptors[HTTP], publication, endpoint)
        descriptor = descriptors[stream.CAPABILITY]
        state = work / 'stream-state'
        state.mkdir(mode=0o700)
        selected = {k: descriptor[k] for k in ('id', 'tenant', 'service', 'capability', 'profile',
                                               'configurationDigest', 'configurationEpoch')}
        protected = ProtectedClient(native / 'latent', client.config, state, deadline=client.deadline)
        operator = stream.StreamOperator(state, protected, node=NODE_ID, tenant='examples', consumer=SERVICE,
            provider=selected, publication=publication, principal=PRINCIPAL, destination=endpoint,
            binding_id='stream-installed', policy_id='c-tcp-allow', operations=['connect', 'write', 'close', *(['ready', 'read'] if nonblocking else [])],
            ceiling={'operations': 64 if nonblocking else 3, 'inputBytes': 16384, 'outputBytes': 32768, 'wallTimeMillis': 5000})
        tcp = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, {'capability': stream.CAPABILITY, 'policy': typed}])
        if nonblocking:
            observe('nonblocking-http-only', 'e', allowed, 'nonblocking-denied')
        observe('http-standard', 'd', allowed, 'standard-permission-denied')
        observe('http-null-node', 'h', allowed, 'standard-permission-denied')
        observe('http-canonical', 'w', allowed, 'canonical-denied-zero-prefix')
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, tcp])
        observe('allowed', 'a', allowed, 'wrote-three', 1)
        observe('null-loopback', 'l', allowed, 'wrote-three', 1)
        observe('passive-literal', 'p', allowed, 'wrote-three', 1)
        observe('passive-wildcard', 'r', allowed, 'wildcard-bind-unsupported')
        observe('wildcard-connect', 'z', allowed, 'standard-permission-denied')
        observe('null-alternate-port', 'h', alternate, 'standard-permission-denied')
        observe('alternate-standard', 'd', alternate, 'standard-permission-denied')
        observe('alternate-canonical', 'w', alternate, 'canonical-denied-zero-prefix')
        observe('fresh-allowed', 'a', allowed, 'wrote-three', 1)
        if nonblocking:
            observe('nonblocking-alternate', 'e', alternate, 'nonblocking-denied')
            observe('closed-standard-input', 'i', allowed, 'closed-standard-input')
            for name, mode in (('nonblocking-exchange', 'n'), ('fresh-nonblocking-exchange', 'v')):
                with ThreadPoolExecutor(max_workers=1) as worker:
                    observe(name, mode, allowed, 'nonblocking-pong-and-eof', 1, worker.submit(exchange_peer, peers))
        operator.revoke()
        observe('revoked', 'a', allowed, None)
        audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'c-stream-clean-stop')
    return {'status': 'passed', 'component': component, 'publication': publication, 'preparation': preparation,
            'httpPolicy': decisions,
            'cases': cases, 'allowedContacts': sum(case['contacts'] for case in cases), 'alternateContacts': 0, 'cleanShutdown': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('native', 'zig', 'wit-bindgen', 'wasm-tools', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--nonblocking', action='store_true', help='Select the optional v2 C stream profile')
    args = parser.parse_args()
    output = fresh(args.output)
    runtime = standard_facilities.NONBLOCKING_STDIO_PROFILE if args.nonblocking else standard_facilities.STREAM_STDIO_PROFILE
    project = c_stream_stdio_component_controls.prepare(output / 'project', ROOT / 'tools/fixtures/c-stream-authority/main.c',
                                                       runtime_profile=runtime)
    artifact = c_capsule_build.build(project, output / 'authoring', args.native / 'capsule_contracts',
        args.native / 'package', 'https://github.com/KirilsTurkins/latent-service-fabric',
        installed={'zig': args.zig, 'wit-bindgen': args.wit_bindgen, 'wasm-tools': args.wasm_tools})
    result = execute(artifact, args.native, output, nonblocking=args.nonblocking)
    write_json(output / 'qualification.json', result)
    print(f"Passed {len(result['cases'])} signed C authority controls.")


if __name__ == '__main__':
    main()
