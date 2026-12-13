"""Run the same ordinary Rust TCP library on the stock runtime and a signed one-cell node."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
import subprocess
import tempfile
from threading import Event
import time

from tools import c_thread_runtime_node, outbound_stream_operator as stream
from tools.build_process_signals import owned_cancellation
from tools.dev_workflow.client import Client as ProtectedClient
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import AuditPageRecordingClient, call, configure, delete_all, deploy, selected_revision
from tools.rust_capsule_project import ROOT, digest, read_file, read_json


def peer_reply(listeners, mode, finished):
    require(select.select(listeners, [], [], 8)[0] == [listeners[0]], 'rust-tcp-original-peer')
    conn, _ = listeners[0].accept()
    with conn:
        conn.settimeout(4)
        expected = bytes(i % 251 for i in range(16_403)) if mode in ('windows', 'vectored', 'vectored-nonblocking') else b'ping'
        body = bytearray()
        while len(body) <= len(expected):
            chunk = conn.recv(min(8192, len(expected) + 1 - len(body)))
            if not chunk:
                break
            body.extend(chunk)
        require(body == expected, 'rust-tcp-complete-request-and-send-eof')
        if mode == 'nonblocking-eof':
            conn.shutdown(socket.SHUT_WR)
            return {'request': body.hex(), 'sendEof': True, 'reply': ''}
        if mode in ('last-drop', 'shutdown-both'):
            return {'request': body.hex(), 'sendEof': True, 'reply': ''}
        if mode in ('windows', 'vectored', 'vectored-nonblocking'):
            conn.sendall(body)
            conn.shutdown(socket.SHUT_WR)
            return {'requestBytes': len(body), 'replyBytes': len(body), 'digest': digest(body), 'sendEof': True}
        reply = b''
        if mode == 'timeout':
            require(finished.wait(7), 'rust-tcp-withhold-until-guest-terminal')
        else:
            if mode == 'nonblocking':
                conn.sendall(b'pong')
            else:
                conn.sendall(b'po')
                conn.sendall(b'ng')
            conn.shutdown(socket.SHUT_WR)
            reply = b'pong'
        return {'request': body.hex(), 'sendEof': True, 'reply': reply.hex()}


def reference(work, rust_bin, library, *, nonblocking=False, named=False):
    source = work / 'captured-library/src/lib.rs'
    require(digest(read_file(source)) == library['source'], 'rust-tcp-native-original-source')
    lib = work / 'libapplication_dependency.rlib'
    binary = work / 'tcp-reference'
    subprocess.run([rust_bin / 'rustc', '--edition=2021', '--crate-name=application_dependency',
                    '--crate-type=rlib', source, '-o', lib], check=True, timeout=60, capture_output=True)
    subprocess.run([rust_bin / 'rustc', '--edition=2021', ROOT / 'tools/fixtures/rust-standard-tcp/reference.rs',
                    '--extern', 'application_dependency=' + str(lib), '-o', binary],
                   check=True, timeout=60, capture_output=True)
    results = []
    with socket.create_server(('127.0.0.1', 0)) as listener, ThreadPoolExecutor(max_workers=1) as peer:
        modes = ['echo', 'timeout', 'windows', 'vectored', 'clones', 'last-drop', 'peek', 'shutdown-both']
        if named:
            modes = ['native']
        elif nonblocking:
            modes.extend(['nonblocking', 'nonblocking-eof', 'vectored-nonblocking'])
        for mode in modes:
            finished = Event()
            observed = peer.submit(peer_reply, [listener], mode, finished)
            try:
                result = subprocess.check_output([binary, str(listener.getsockname()[1]), mode],
                                                 text=True, timeout=6).strip()
            finally:
                finished.set()
            expected = {'native': ('pong',), 'echo': ('pong',), 'timeout': ('WouldBlock', 'TimedOut'), 'windows': ('echoed 16403',),
                        'clones': ('shared pong',), 'last-drop': ('last handle closed',), 'peek': ('peeked pong',),
                        'shutdown-both': ('both directions closed',),
                        'vectored': ('vectored 16403',), 'vectored-nonblocking': ('vectored 16403',),
                        'nonblocking': ('nonblocking pong',), 'nonblocking-eof': ('nonblocking EOF',)}
            require(result in expected[mode],
                    'rust-tcp-stock-result')
            results.append({'mode': mode, 'value': result, 'peer': observed.result(timeout=8)})
    return results


def installed(directory, signed, native, endpoints, service, *, language='rust', nonblocking=False,
              maximum_transfer_bytes=24576, clock_and_seed=False, wall_entropy=False, managed_tasks=False,
              extra_credentials=(), configure_secondary=None, named_resolver=None, track_sessions=False):
    if managed_tasks and (language != 'dotnet' or not nonblocking):
        raise ValueError('managed CLR socket qualification requires the nonblocking .NET profile')
    directory.mkdir(mode=0o700)
    _, settings = configure(directory, signed, endpoints[0]['port'], language=language)
    if wall_entropy:
        from tools.guest_runtime_grants import configure as configure_runtime
        require(language == 'rust' and nonblocking and not clock_and_seed, 'rust-wall-entropy-profile')
        configure_runtime(settings, ['greeting'], language, facilities=('clockMonotonic', 'clockWall', 'random'),
                          service=service)
    elif language == 'dotnet' or clock_and_seed:
        from tools.guest_runtime_grants import configure as configure_runtime
        from tools.dotnet_guest.entropy_grants import configure as configure_entropy
        configure_runtime(settings, ['greeting'], language)
        configure_entropy(settings, service=service)
        if managed_tasks:
            from tools.dotnet_task_runtime_probe import configure_managed
            configure_managed(settings, service)
            # Keep the managed application and its recovery calls on one node.
            # Clock polling can fill the short TCP fixture's journal mid-call.
            settings['audit'].update(records=4096, diskBytes=64 * 1024 * 1024)
        for binding in settings['providers']['bindings']:
            if binding['name'] == 'clockMonotonic-greeting':
                binding['consumerService'] = service
    settings['credentials'].extend(extra_credentials)
    if configure_secondary is not None:
        configure_secondary(settings)
    if track_sessions or any(entry['tenant'] == 'foreign' for entry in settings['credentials']):
        settings['providers']['maximumSessionsPerTenant'] = 1
    settings['audit']['queuedOperations'] = 64
    base = directory / 'base.json'
    write_json(base, settings)
    installation = directory / 'stream-installation.json'
    write_json(installation, {
        'installation': {
            **({'nonblocking': True} if nonblocking else {}),
            'identity': {'id': 'streams', 'tenant': 'examples', 'service': 'stream-host', 'epoch': 1},
            'configuration': {'formatVersion': 1, 'profile': stream.PROFILE,
                **({'namedIpv4': True} if named_resolver is not None else {}),
                'destinations': [{'endpoint': endpoint,
                    'addresses': {'networks': ['127.0.0.1/32'], 'specialAddresses': ['127.0.0.1']},
                    'resolution': named_resolver or {'kind': 'static', 'addresses': ['127.0.0.1']}} for endpoint in endpoints],
                'limits': {'maximumTransferBytes': maximum_transfer_bytes, 'idleTimeoutMillis': 2000, 'absoluteTimeoutMillis': 5000}}},
        'bindings': [{'name': language + '-tcp', 'tenant': 'examples', 'consumerService': service,
                      'providerService': 'stream-host', 'providerBinding': 'stream-installed', 'contract': stream.CAPABILITY}]})
    prepared = directory / 'prepared.json'
    stream.prepare_configuration(base, installation, prepared, native / 'latentd', development_profile=True)
    return prepared


def clock_and_seed_grants(client, node, publication, service, *, clock_policy):
    from tools.dotnet_guest import entropy_grants
    from tools.guest_runtime_profiles import RUNTIME
    from tools.qualify_c_stream_authority import install_policy

    name = 'clockMonotonic'
    capability, profile, operation, kind = RUNTIME[name]
    clock = next(row for row in node.startup_record['providers'] if row['id'] == name)
    require(clock['capability'] == capability and clock['profile'] == profile, 'socket-clock-provider-identity')
    clock_grant = install_policy(client, clock, name + '-installed', clock_policy, publication,
        {'kind': kind}, [operation], {'operations': 4096, 'inputBytes': 0, 'outputBytes': 32768,
                                     'wallTimeMillis': 5000}, service=service)
    provider = next(row for row in node.startup_record['providers'] if row['id'] == entropy_grants.PROVIDER)
    require(provider['capability'] == 'latent:random/random@0.1.0' and provider['profile'] == entropy_grants.PROFILE,
            'socket-hash-seed-provider-identity')
    seed = install_policy(client, provider, entropy_grants.BINDING, entropy_grants.POLICY, publication,
        {'kind': 'random'}, ['bytes'], {'operations': 16, 'inputBytes': 8, 'outputBytes': 512,
                                       'wallTimeMillis': 5000}, service=service)
    return clock_grant, seed


def stream_operator(work, client, node, native, service, publication, endpoint, policy_id, *, nonblocking=False,
                    byte_ceiling=32768, named=False, operation_ceiling=64):
    descriptor = next(p for p in node.startup_record['providers'] if p['capability'] == stream.CAPABILITY)
    provider = {k: descriptor[k] for k in ('id', 'tenant', 'service', 'capability', 'profile',
                                           'configurationDigest', 'configurationEpoch')}
    state = work / 'stream-state'
    state.mkdir(mode=0o700)
    return stream.StreamOperator(state, ProtectedClient(native / 'latent', client.config, state,
        deadline=client.deadline), node=NODE_ID, tenant='examples', consumer=service, provider=provider,
        publication=publication, principal={'kind': 'administrator', 'subject': 'workflow-operator'}, destination=endpoint,
        binding_id='stream-installed', policy_id=policy_id,
        operations=['connect', 'read', 'write', 'shutdown', 'chunk-bytes', 'close'] + (['ready'] if nonblocking else [])
                   + (['resolve-ipv4'] if named else []),
        ceiling={'operations': operation_ceiling, 'inputBytes': byte_ceiling, 'outputBytes': byte_ceiling,
                 'wallTimeMillis': 5000})


def run(artifact, native, output, *, nonblocking=False, named=False):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    cases = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-rust-tcp-node-')))
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact],
                       check=True, capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=3)) for _ in range(2)]
        endpoints = [{'host': '127.0.0.1', 'port': p.getsockname()[1], 'transport': 'tcp'} for p in peers]
        resolver = None
        if named:
            from tools.harbor_registry.dns import Fixture
            dns = Fixture()
            owners.callback(dns.close)
            for endpoint in endpoints:
                endpoint['host'] = 'harbor.test'
            resolver = {'kind': 'dns', 'server': dns.address, 'maximumTtlSeconds': 1}
        config = installed(work / 'node', signed, native, endpoints, service, nonblocking=nonblocking,
                           named_resolver=resolver)
        client = AuditPageRecordingClient(native / 'latent', work, owners.enter_context(owned_cancellation()),
                                 time.monotonic() + 180, evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        package = signed / manifest['metadata']['name']
        published = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'rust-tcp-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
                'rust-tcp-signed-original')
        operator = stream_operator(work, client, node, native, service, publication, endpoints[0],
                                   'rust-tcp-destination', nonblocking=nonblocking, named=named)
        target = deploy(client, artifact / 'deployment.json', publication, grants=[])

        def observe(label, mode, endpoint, expected, executor=None, *, charge=None):
            if named:
                queries = dns.count
            finished = Event()
            peer = executor.submit(peer_reply, peers, mode, finished) if executor else None
            try:
                row = call(client, target, 'greeting', 'greet', [mode + ':' + str(endpoint['port'])], 'rust-tcp-' + label)
            finally:
                finished.set()
            result = row['response']
            use = result['data']['consumption']
            if expected is None:
                require_denied_before_guest(row)
            else:
                require(row['processReaped'] and result['outcomeKnown'] and row['decoded'] == [expected]
                        and row['exitCode'] == (0 if 'ok' in expected else 3)
                        and result['data']['resolvedRevision'] == selected_revision(client, target)
                        and 0 < int(use['cpuFuel']) <= target['budget']['cpuFuel']
                        and 0 < int(use['peakMemoryBytes']) <= target['budget']['memoryBytes'],
                        'rust-tcp-typed-result-' + label)
            observed = peer.result(timeout=8) if peer else None
            if named:
                queries = dns.count - queries
                # The first success must query both families. The provider can
                # reuse that answer for its TTL, but still charges each lookup.
                allowed_queries = (2,) if label == 'echo' else (0, 2) if charge else (0,)
                require(not dns.failed and queries in allowed_queries, 'rust-named-dns-' + label)
            require(int(use['outboundRequests']) == (int(peer is not None) if charge is None else charge)
                    and not select.select(peers, [], [], 0.1)[0], 'rust-tcp-contact-and-charge-' + label)
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'rust-tcp-actual-retirement-' + label)
            cases.append({'case': label, 'value': row['decoded'], 'error': (result.get('error') or {}).get('code'),
                          'consumption': use, 'peer': observed, **({'dnsQueries': queries} if named else {})})

        observe('missing', 'echo', endpoints[0], None)
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[operator.grant()])
        observe('alternate', 'echo', endpoints[1], {'err': 'PermissionDenied'})
        audit_cleanup_ready(client)
        if named:
            observe('unresolved-literal', 'literal', endpoints[0], {'err': 'PermissionDenied'})
            with ThreadPoolExecutor(max_workers=1) as executor:
                observe('echo', 'echo', endpoints[0], {'ok': 'pong'}, executor, charge=2)
            for mode, error in [('other-port', 'PermissionDenied'), ('other-address', 'PermissionDenied'),
                                ('timeout', 'Unsupported')]:
                observe(mode, mode, endpoints[0], {'err': error}, charge=1)
            with ThreadPoolExecutor(max_workers=1) as executor:
                observe('copy', 'copy', endpoints[0], {'ok': 'pong'}, executor, charge=2)
            unknown = 0
        else:
            with ThreadPoolExecutor(max_workers=1) as executor:
                observe('echo', 'echo', endpoints[0], {'ok': 'pong'}, executor)
                observe('multi-window', 'windows', endpoints[0], {'ok': 'echoed 16403'}, executor)
                transfer = original_stream_operations(client, 'rust-tcp-multi-window')
                committed = [event['operation'] for event in transfer['events']
                             if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
                require(committed.count('write') >= 2 and committed.count('read') >= 2
                        and transfer['scopeUnknownOutcomes'] == 0, 'rust-tcp-physical-transfer-windows')
                cases[-1]['committedReads'] = committed.count('read')
                cases[-1]['committedWrites'] = committed.count('write')
                for mode in ('vectored', 'vectored-nonblocking') if nonblocking else ('vectored',):
                    observe(mode, mode, endpoints[0], {'ok': 'vectored 16403'}, executor)
                    journal = original_stream_operations(client, 'rust-tcp-' + mode)
                    operations = [event['operation'] for event in journal['events']
                                  if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
                    require(operations.count('connect') == operations.count('close') == 1
                            and operations.count('read') >= 2 and operations.count('write') >= 2
                            and journal['scopeUnknownOutcomes'] == 0, 'rust-tcp-vectored-original-stream')
                    cases[-1]['committedStreamOperations'] = operations
                for mode, value in (('clones', 'shared pong'), ('last-drop', 'last handle closed'),
                                    ('peek', 'peeked pong'), ('shutdown-both', 'both directions closed')):
                    observe(mode, mode, endpoints[0], {'ok': value}, executor)
                    journal = original_stream_operations(client, 'rust-tcp-' + mode)
                    committed = [event['operation'] for event in journal['events']
                                 if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
                    require(committed.count('connect') == 1 and committed.count('close') == 1
                            and committed.count('write') == 2 and committed[-1] == 'close'
                            and journal['scopeUnknownOutcomes'] == 0, 'rust-tcp-shared-owner-' + mode)
                    if mode == 'shutdown-both':
                        require(committed == ['connect', 'write', 'write', 'shutdown', 'close'],
                                'rust-tcp-both-no-post-shutdown-io')
                    cases[-1]['committedStreamOperations'] = committed
                if nonblocking:
                    for mode, value in (('nonblocking', 'nonblocking pong'), ('nonblocking-eof', 'nonblocking EOF')):
                        observe(mode, mode, endpoints[0], {'ok': value}, executor)
                        audit = original_stream_operations(client, 'rust-tcp-' + mode)
                        committed = [event['operation'] for event in audit['events']
                                     if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
                        require(committed.count('connect') == 1 and committed.count('write') == 2
                                and committed.count('close') == 1 and audit['scopeUnknownOutcomes'] == 0,
                                'rust-tcp-nonblocking-one-connection-and-physical-close')
                        cases[-1]['committedStreamOperations'] = committed
                observe('read-timeout', 'timeout', endpoints[0], {'err': 'TimedOut'}, executor)
                journal = original_stream_operations(client, 'rust-tcp-read-timeout')
                write_json(client.evidence / 'rust-tcp-timeout-audit.json', journal)
                reads = [event for event in journal['events'] if event['operation'] == 'read']
                conclusions = {('AUDIT_OPERATION_RESULT_NOT_STARTED', 'not-started'): 0,
                               ('AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain'): 1}
                require(len(reads) == 2 and reads[0]['kind'] == 'attempt' and reads[1]['kind'] == 'outcome'
                        and reads[1]['attemptSequence'] == reads[0]['sequence']
                        and int(reads[1]['sequence']) > int(reads[0]['sequence'])
                        and conclusions.get((reads[1]['result'], reads[1]['reason'])) == journal['scopeUnknownOutcomes'],
                        'rust-tcp-original-timeout-and-scope')
                cases[-1]['readAudit'] = reads[1]
                audit_cleanup_ready(client, expected_unknown_outcomes=journal['scopeUnknownOutcomes'])
                observe('fresh-echo', 'echo', endpoints[0], {'ok': 'pong'}, executor)
            unknown = journal['scopeUnknownOutcomes']
        operator.revoke()
        observe('revoked', 'echo', endpoints[0], None)
        audit_cleanup_ready(client, expected_unknown_outcomes=unknown)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'rust-tcp-clean-shutdown')
    return {'status': 'passed', 'component': component, 'cases': cases, 'allowedContacts': sum(1 for case in cases if case['peer']),
            'alternateContacts': 0, 'cleanShutdown': True}
