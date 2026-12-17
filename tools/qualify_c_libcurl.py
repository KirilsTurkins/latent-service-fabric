"""Build published libcurl and exercise its easy and multi APIs on the installed stream node."""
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
from threading import Event
import time

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_capsule_build, c_libcurl_configure, c_libcurl_fixture, c_libcurl_tenant_recovery, c_thread_runtime_node
from tools import outbound_stream_operator as stream, qualify_c_stream_authority as authority
from tools.c_libcurl_post import cancellation_cases, post_exchange, receive_headers
from tools.build_process_signals import owned_cancellation
from tools.dev_workflow.client import Client as ProtectedClient
from tools.go_standard_http_node import audit_cleanup_ready
from tools.java_http_release_preparation import prepare
from tools import socket_client_tenant_recovery
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, finish_call, selected_revision, start_call
from tools.rust_capsule_project import fresh, read_json

BODY = b'qualified-body'
SOURCE = 'https://github.com/KirilsTurkins/latent-service-fabric'


def http_exchange(peers: list[socket.socket], *, status: int = 200, payload: bytes = BODY,
                  declared_length: int | None = None, await_timeout: bool = False,
                  listener=None, path='/status', location=None, authorization=False, hostname='127.0.0.1',
                  callback_refusal=False, request_gate=None) -> dict:
    listener = peers[0] if listener is None else listener
    ready, _, _ = select.select(peers, [], [], 10)
    require(ready == [listener], 'c-libcurl-expected-peer')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(4)
        lines, body = receive_headers(connection)
        host = ('host: ' + hostname + ':' + str(listener.getsockname()[1])).encode('ascii')
        require(lines[0] == f'GET {path} HTTP/1.1'.encode('ascii') and host in [v.lower() for v in lines[1:]]
                and not body, 'c-libcurl-request')
        auth = [line.partition(b':')[2].strip() for line in lines[1:]
                if line.partition(b':')[0].lower() == b'authorization']
        require(auth == ([b'SDK-Fixture'] if authorization else []), 'c-libcurl-authorization-scope')
        received_at = time.monotonic()
        length = len(payload) if declared_length is None else declared_length
        if not await_timeout:
            status_line = {200: b'200 OK', 302: b'302 Found', 404: b'404 Not Found'}[status]
            redirect = b'Location: ' + location.encode('ascii') + b'\r\n' if location is not None else b''
            headers = (b'HTTP/1.1 ' + status_line + b'\r\nContent-Length: ' + str(length).encode('ascii')
                       + b'\r\n' + redirect + b'Connection: close\r\n\r\n')
            if request_gate is not None:
                received, release = request_gate
                connection.sendall(headers + payload[:1])
                received.set()
                require(release.wait(5), 'c-libcurl-root-peer-release')
                connection.sendall(payload[1:])
            elif callback_refusal:
                # The client may abort as soon as its first body callback refuses.
                connection.sendall(headers + payload)
            else:
                connection.sendall(headers + payload[:4])
                if payload[4:]:
                    connection.sendall(payload[4:])
                connection.shutdown(socket.SHUT_WR)
        try:
            require(connection.recv(1) == b'', 'c-libcurl-client-closed')
            close = 'eof'
        except ConnectionResetError:
            if not callback_refusal:
                raise
            close = 'reset'
    return {'requestLine': lines[0].decode('ascii'), 'authorizationPresent': bool(auth), 'status': None if await_timeout else status,
            **({'responseBodyHex': payload.hex()} if not await_timeout and not payload.isascii() else
               {'responseBody': None if await_timeout else payload.decode('ascii')}),
            **({'callbackRefusalClose': close} if callback_refusal else {}),
            'declaredLength': None if await_timeout else length,
            'millisUntilClientClose': round(1000 * (time.monotonic() - received_at))}


def root_result(*, joined):
    admission = 'A/child-1' if joined else 'R/child-0'
    return 'curl-000/http-200/bytes-04/body-1/owner-1/prefix-1/spawn-' + admission


def audit_usage(client, target):
    counters = c_thread_runtime_node.usage(client, target, idle=False)['nodeUsage']['counters']
    return {name: int(counters[name]) for name in (
        'audit_retained_records', 'audit_reserved_records', 'audit_retained_bytes', 'audit_node_metadata_maximum_bytes',
        'audit_unavailable_events', 'audit_unknown_outcomes')}


def held_root_call(client, invocation, argument, activation, pool, peers):
    before = audit_usage(client, invocation)
    received, release = Event(), Event()
    incoming = pool.submit(http_exchange, peers, path='/drain', payload=b'done', request_gate=(received, release))
    process = start_call(client, invocation, 'greeting', 'greet', [argument], activation)
    held = None
    try:
        until = min(client.deadline, time.monotonic() + 4)
        while not received.wait(.01) and not process.owner.exited() and not incoming.done() and time.monotonic() < until:
            pass
        while received.is_set() and not process.owner.exited() and time.monotonic() < until:
            node = c_thread_runtime_node.usage(client, invocation, idle=False)['nodeUsage']
            counters = node['counters']
            if int(counters['stream_live_delivered_read_bytes']) > 0:
                held = {'connections': int(counters['stream_connections']), 'owners': int(counters['stream_owners']),
                        'deliveredReadBytes': int(counters['stream_live_delivered_read_bytes']),
                        'responseBodyPrefixBytes': 1, 'invocationPending': not process.owner.exited()}
                break
            time.sleep(.025)
        release.set()
        row = finish_call(client, process)
        write_json(client.evidence / (activation + '-observation.json'), {
            'whilePending': held, 'result': row['decoded'], 'auditBefore': before,
            'auditAfter': audit_usage(client, invocation)})
        wire = incoming.result(timeout=12)
        write_json(client.evidence / (activation + '-peer.json'), {'whilePending': held, 'wire': wire})
        require(held is not None and held['connections'] == 1 and held['owners'] >= 1 and held['invocationPending'],
                'c-libcurl-accepted-worker-before-peer-reply')
        return row, {**wire, 'whilePending': held}
    finally:
        release.set()
        process.close()


def stock_joined_root(binary, cases):
    from tools.build_process import run_bounded_result
    import os

    with socket.create_server(('127.0.0.1', 0), backlog=1) as listener, ThreadPoolExecutor(1) as peer:
        url = f'http://127.0.0.1:{listener.getsockname()[1]}/drain'
        incoming = peer.submit(http_exchange, [listener], path='/drain', payload=b'done')
        process = run_bounded_result([str(binary), 'O', url], binary.parent,
                                     {'PATH': os.defpath, 'LC_ALL': 'C'}, 15, 65536)
        wire = incoming.result(timeout=12)
    value = process.stdout.decode('ascii').strip()
    signed = next(row for row in cases if row['case'] == 'joined-client-root')
    require(process.returncode == 0 and value == root_result(joined=True) and signed['value'] == [{'ok': value}]
            and signed['contacts'] == 1 and signed['peer']['responseBody'] == wire['responseBody'] == 'done',
            'c-libcurl-joined-pthread-root-reference')
    return {'value': value, 'peer': wire, 'executable': file_identity(binary)}


def redirect_exchange(peers, destination, *, follow, repeat=False):
    redirected = peers[destination]
    location = '/final' if destination == 0 else f'http://127.0.0.1:{redirected.getsockname()[1]}/final'
    first = http_exchange(peers, status=302, payload=b'moved', location=location, authorization=True)
    requests = [first]
    if follow:
        second = http_exchange(peers, listener=redirected, path='/final', authorization=destination == 0,
                               status=302 if repeat else 200, payload=b'' if repeat else b'followed',
                               location='/third' if repeat else None)
        requests.append(second)
    return {'requests': requests, 'contacts': len(requests)}


def stream_operator(client, native, work, descriptor, publication, destinations, *, named_ipv4=False,
                    service=authority.SERVICE, wall_time_millis=5000, policy_id='curl-tcp'):
    state = work / 'stream-state'
    state.mkdir(mode=0o700)
    selected = {k: descriptor[k] for k in ('id', 'tenant', 'service', 'capability', 'profile',
                                            'configurationDigest', 'configurationEpoch')}
    return stream.StreamOperator(state, ProtectedClient(native / 'latent', client.config, state, deadline=client.deadline),
        node=NODE_ID, tenant='examples', consumer=service, provider=selected, publication=publication,
        principal=authority.PRINCIPAL, destinations=destinations, binding_id='stream-installed', policy_id=policy_id,
        operations=['connect', 'ready', 'read', 'write', 'close', *(['resolve-ipv4'] if named_ipv4 else [])],
        ceiling={'operations': 64, 'inputBytes': 16384, 'outputBytes': 32768, 'wallTimeMillis': wall_time_millis})


def request_cases(client, target, peers, work, recovery, observe, cases):
    allowed = peers[0].getsockname()[1]
    cancelled = cancellation_cases(client, target, peers, work / 'committed-before-cancel')
    cases.extend(cancelled)
    if recovery is not None:
        recovery.observe(peers, 'foreign-after-cancelled-post', 'fresh', 'fresh:1')
        recovery.observe(peers, 'foreign-resource-trap', 'trap', None)
    with ThreadPoolExecutor(max_workers=1) as peer:
        if recovery is not None:
            observe('libcurl-after-foreign-trap', 'e', allowed, {'ok': 'easy-qualified-body'},
                    peer.submit(http_exchange, peers))
        transfers = (
            ('easy', 'e', {'ok': 'easy-qualified-body'}, {}),
            ('multi', 'm', {'ok': 'multi-qualified-body'}, {}),
            ('http-error-response', 'h', {'ok': 'http-404/missing'}, {'status': 404, 'payload': b'missing'}),
            ('fail-on-http-error', 'f', {'err': 'curl-error-22/http-404/'}, {'status': 404, 'payload': b''}),
            ('partial-response', 'p', {'err': 'curl-error-18/http-200/first'}, {'payload': b'first', 'declared_length': 14}),
            ('callback-abort', 'a', {'err': 'curl-error-23/http-200/stop'}, {'payload': b'stop'}),
            ('requested-timeout', 't', {'err': 'curl-error-28/http-0/'}, {'await_timeout': True}),
        )
        for label, mode, expected, response in transfers:
            observe(label, mode, allowed, expected, peer.submit(http_exchange, peers, **response))
        redirects = (
            ('redirect-default', 'd', 1, 1, False, False, {'ok': 'http-302/moved'}),
            ('redirect-same-origin', 'r', 0, 2, True, False, {'ok': 'http-200/followed'}),
            ('redirect-other-origin', 'r', 1, 2, True, False, {'ok': 'http-200/followed'}),
            ('redirect-ungranted', 'r', 2, 2, False, False, {'err': 'curl-error-7/http-302/'}),
            ('redirect-one-request', 'r', 1, 1, False, False, {'err': 'curl-error-7/http-302/'}),
            ('redirect-limit', 'r', 0, 2, True, True, {'err': 'curl-error-47/http-302/'}),
        )
        for label, mode, destination, requests, follow, repeat, expected in redirects:
            response = peer.submit(redirect_exchange, peers, destination, follow=follow, repeat=repeat)
            observe(label, mode, allowed, expected, response, requests=requests)
        for label, mode, body, reply, expected in (
            ('post-borrowed', 'u', b'Z\x00B\xff', 'created', {'ok': 'http-201/saved'}),
            ('post-copied', 'k', b'A\x00B\xff', 'created', {'ok': 'http-201/saved'}),
            ('post-lost-response', 'u', b'Z\x00B\xff', 'lost', {'err': 'curl-error-52/http-0/'}),
        ):
            response = peer.submit(post_exchange, peers, work / label, body, reply)
            observe(label, mode, allowed, expected, response, requests=2)
    return cancelled[-1]['audit']['unknownOutcomes']


def callback_cases(peers, work, recovery, observe):
    from tools import c_libcurl_multi_http, c_libcurl_receive, c_libcurl_select, c_libcurl_upload

    allowed = peers[0].getsockname()[1]
    with ThreadPoolExecutor(max_workers=1) as peer:
        for label, mode, expected in c_libcurl_upload.CASES:
            observe(label, mode, allowed, expected, peer.submit(c_libcurl_upload.exchange, peers, mode))
        for label, mode, _, signed_result in c_libcurl_receive.ALLOCATION_CASES:
            if signed_result is None:
                observe(label, mode, allowed, None, memory_exhaustion=True)
                if recovery is not None:
                    recovery.observe(peers, 'foreign-after-' + label, 'fresh', 'fresh:1')
            else:
                marker = c_libcurl_receive.allocation_marker(mode)
                response = peer.submit(post_exchange, peers, work / label, marker, 'created')
                row = observe(label, mode, allowed, {'ok': signed_result + '/send-0/http-201'}, response)
                require(int(row['consumption']['peakMemoryBytes']) >= (8 if mode == 'H' else 4) * 1024 * 1024,
                        'c-libcurl-original-memory-observation-' + label)
        for label, mode, expected in c_libcurl_receive.CASES:
            observe(label, mode, allowed, expected,
                    peer.submit(http_exchange, peers, path='/receive', payload=c_libcurl_receive.BODY,
                                callback_refusal=mode == 'F'))
        if recovery is not None:
            recovery.observe(peers, 'foreign-after-receive-refusal', 'fresh', 'fresh:1')
        observe(c_libcurl_select.CASE, 'S', allowed, {'ok': c_libcurl_select.VALUE},
                peer.submit(c_libcurl_select.exchange, peers), requests=2)
        for label, mode, expected in c_libcurl_multi_http.CASES:
            observe(label, mode, allowed, {'ok': expected}, peer.submit(c_libcurl_multi_http.exchange, peers, mode), requests=2)
        thread_ports = f"{allowed},{peers[1].getsockname()[1]}"
        for label, mode, expected in c_libcurl_multi_http.THREAD_CASES:
            observe(label, mode, thread_ports, {'ok': expected},
                    peer.submit(c_libcurl_multi_http.exchange, peers, mode), requests=2)
        for label, mode, kind in (('joined-client-root', 'O', 'ok'), ('pending-client-root', 'N', 'ok'),
                                  ('pending-client-error-root', 'G', 'err')):
            observe(label, mode, allowed, {kind: root_result(joined=mode == 'O')}, root_pool=peer)
        if recovery is not None:
            recovery.observe(peers, 'foreign-after-pending-error-root', 'fresh', 'fresh:1')
        observe('fresh-easy', 'e', allowed, {'ok': 'easy-qualified-body'}, peer.submit(http_exchange, peers))


def installed(artifact, native, output, recovery_artifact, programme):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    built = read_json(artifact / 'BUILD-COMPLETE.json')
    require(built['packageAssembled'] and built['componentDigest'] == component['sha256']
            and manifest['spec']['service'] == authority.SERVICE
            and manifest['spec']['resources']['outboundRequests'] == 2, 'c-libcurl-built-component')
    cases = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-c-libcurl-')))
        cancellation = owners.enter_context(owned_cancellation())
        signed = work / 'signed'
        signing = ['fixture-sign-client-and-recovery', signed, artifact, recovery_artifact] if recovery_artifact else [
            'demo-sign', signed, artifact]
        subprocess.run([native / 'capsule_authoring', *signing], check=True, capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=4)) for _ in range(3)]
        endpoints = [{'host': '127.0.0.1', 'port': p.getsockname()[1], 'transport': 'tcp'} for p in peers]
        endpoint = endpoints[0]
        allowed, alternate = endpoint['port'], endpoints[2]['port']
        directory = work / 'node'
        config = authority.configuration(directory, signed, native / 'latentd', endpoint, nonblocking=True,
                                         additional_endpoints=endpoints[1:], extra_credentials=(
                                             [socket_client_tenant_recovery.credential()] if recovery_artifact else []),
                                         recovery_runtime=recovery_artifact is not None)
        client = RecordingClient(native / 'latent', work, cancellation, time.monotonic() + 300,
                                 evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', directory, config, 'examples', 0)
        owners.callback(node.close)
        package = signed / manifest['metadata']['name']
        published = client.call('release', 'publish-package', package / 'package', '--evidence',
            package / 'evidence/index.json', '--operation-id', 'curl-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['outcomeKnown'] and published['data']['release']['digest'] == component['sha256'],
                'c-libcurl-signed-release')
        preparation = prepare(client, publication, 'examples', component['sha256'], output)
        descriptors = {entry['capability']: entry for entry in node.startup_record['providers']
                       if entry['tenant'] == 'examples'}
        grants = authority.runtime_grants(client, node, descriptors, publication)
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants)
        recovery = None
        if recovery_artifact is not None:
            recovery = c_libcurl_tenant_recovery.RecoveryService(
                client, node, work, output, signed, recovery_artifact,
                {'component': component['sha256'], 'publication': publication})

        def observe(label, mode, port, expected, peer=None, *, requests=1, memory_exhaustion=False, root_pool=None):
            require(1 <= requests <= target['budget']['outboundRequests'], 'c-libcurl-invocation-budget')
            invocation = {**target, 'budget': {**target['budget'], 'outboundRequests': requests}}
            argument, activation = mode + str(port), 'curl-' + label
            if root_pool is None:
                row = call(client, invocation, 'greeting', 'greet', [argument], activation)
                seen = peer.result(timeout=12) if peer else None
            else:
                row, seen = held_root_call(client, invocation, argument, activation, root_pool, peers)
            response = row['response']
            use = response['data']['consumption']
            require(row['processReaped'] and response['outcomeKnown'], 'c-libcurl-original-result-' + label)
            if memory_exhaustion:
                failure = response['error']
                require(row['exitCode'] == 4 and response['category'] == 'platform-failure' and
                        failure['code'] == 'resource-exhausted' and failure['details'] == [
                            {'kind': 'activation.memory-exhausted', 'fields': {'dimension': 'memory-bytes'}}] and
                        0 < int(use['peakMemoryBytes']) <= invocation['budget']['memoryBytes'],
                        'c-libcurl-original-activation-memory-limit-' + label)
            elif expected is None:
                require_denied_before_guest(row)
            else:
                revision = selected_revision(client, target)
                require(row['exitCode'] == (0 if 'ok' in expected else 3) and row['decoded'] == [expected]
                        and response['data']['resolvedRevision'] == revision and revision['releaseDigest'] == component['sha256']
                        and 0 < int(use['cpuFuel']) <= 1_000_000_000 and 0 < int(use['peakMemoryBytes']) <= 32*1024*1024,
                        'c-libcurl-original-client-result-' + label)
            if label == 'requested-timeout':
                require(seen['requestLine'] == 'GET /status HTTP/1.1' and seen['status'] is None
                        and 1200000 <= int(use['wallTimeMicros']) < 5000000, 'c-libcurl-caller-timeout-after-request')
            contacts = seen.get('contacts', 1) if seen is not None else 0
            require(int(use['outboundRequests']) == contacts <= requests, 'c-libcurl-original-charge-' + label)
            require(not select.select(peers, [], [], 0.1)[0], 'c-libcurl-extra-peer-contact-' + label)
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'c-libcurl-retired-owners-' + label)
            cases.append({'case': label, 'value': row['decoded'], 'error': (response.get('error') or {}).get('code'),
                          'consumption': use, 'outboundRequestBudget': requests, 'contacts': contacts, 'peer': seen})
            return cases[-1]

        prefix = 'callbacks-' if programme == 'callbacks' else ''
        observe(prefix + 'missing', 'e', allowed, None)
        typed, decisions = authority.http_policy(client, descriptors[authority.HTTP], publication, endpoint)
        operator = stream_operator(client, native, work, descriptors[stream.CAPABILITY], publication, endpoints[:2])
        tcp = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, {'capability': stream.CAPABILITY, 'policy': typed}])
        observe(prefix + 'http-only', 'e', allowed, {'err': 'curl-error-7'})
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, tcp])
        observe(prefix + 'alternate', 'm', alternate, {'err': 'curl-error-7'})
        unknown_outcomes = 0
        if programme == 'requests':
            unknown_outcomes = request_cases(client, target, peers, work, recovery, observe, cases)
        else:
            callback_cases(peers, work, recovery, observe)
        operator.revoke()
        observe(prefix + 'revoked', 'e', allowed, None)
        recovery_result = {}
        if recovery is not None:
            phase = 'foreign-after-stream-revocation' if programme == 'callbacks' else 'foreign-after-request-revocation'
            recovery.observe(peers, phase, 'binary', 'binary:00ff4180')
            recovery_result['foreignRecovery'] = recovery.finish()
        audit_cleanup_ready(client, expected_unknown_outcomes=unknown_outcomes)
        final_audit = audit_usage(client, target)
        record_limit = read_json(config)['audit']['records']
        require(0 < final_audit['audit_retained_records'] < record_limit and final_audit['audit_reserved_records'] == 0
                and final_audit['audit_unavailable_events'] == 0, 'c-libcurl-complete-journal')
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'c-libcurl-clean-shutdown')
    return {'status': 'passed', 'component': component, 'publication': publication, 'preparation': preparation,
            'httpPolicy': decisions, 'audit': {'recordLimit': record_limit, **final_audit}, **recovery_result,
            'cases': cases, 'allowedContacts': sum(v['contacts'] for v in cases), 'alternateContacts': 0,
            'cleanShutdown': True}


def execute(artifact: Path, native: Path, output: Path, *, recovery_artifact: Path | None = None) -> dict:
    callback_output = output / 'callbacks'
    callback_output.mkdir(mode=0o700)
    requests = installed(artifact, native, output, recovery_artifact, 'requests')
    callbacks = installed(artifact, native, callback_output, recovery_artifact, 'callbacks')
    require(requests['component'] == callbacks['component'], 'c-libcurl-same-numeric-component')
    installations = {}
    combined = []
    for name, result in (('requests', requests), ('callbacks', callbacks)):
        installations[name] = {key: value for key, value in result.items() if key != 'cases'}
        combined.extend({**row, 'installation': name, 'publication': result['publication']} for row in result['cases'])
    require(len({row['case'] for row in combined}) == len(combined), 'c-libcurl-distinct-numeric-cases')
    return {**requests, 'installations': installations, 'cases': combined,
            'allowedContacts': requests['allowedContacts'] + callbacks['allowedContacts'],
            **({'foreignRecovery': {**requests['foreignRecovery'], 'cases': [
                {**row, 'installation': name} for name, result in installations.items()
                for row in result['foreignRecovery']['cases']]}} if recovery_artifact is not None else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'native', 'zig', 'wit-bindgen', 'wasm-tools', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--named-ipv4', action='store_true', help='Qualify the optional address ABI and host resolver')
    parser.add_argument('--guest-tls', type=Path, metavar='MBEDTLS_ARCHIVE',
                        help='Build and qualify the named IPv4 client with the released guest TLS backend')
    args = parser.parse_args()
    output = fresh(args.output)
    installed = {'zig': args.zig, 'wit-bindgen': args.wit_bindgen, 'wasm-tools': args.wasm_tools}
    tls_prefix = tls_dependencies = tls_receipt = None
    named = args.named_ipv4 or args.guest_tls is not None
    if args.guest_tls is not None:
        from tools import c_libcurl_mbedtls
        crypto_source = c_libcurl_mbedtls.extract(args.guest_tls, output / 'crypto-source')
        crypto_work = output / 'wasm-crypto'
        tls_prefix = c_libcurl_mbedtls.build(crypto_source, crypto_work, args.zig)
        tls_dependencies, tls_receipt = c_libcurl_mbedtls.dependencies(args.guest_tls, crypto_work, output)
    project = c_libcurl_fixture.create(output / 'project', named_ipv4=named, guest_tls=tls_prefix is not None)
    configured = c_libcurl_configure.configure(args.archive, project, output, installed, smtp=named, tls_prefix=tls_prefix)
    selected = c_libcurl_fixture.capture(project, args.archive, configured, tls_dependencies=tls_dependencies)
    if tls_receipt is not None:
        selected['guestTls'] = tls_receipt
    write_json(output / 'release-selection.json', selected)
    artifact = c_capsule_build.build(project, output / 'authoring', args.native / 'capsule_contracts',
                                     args.native / 'package', SOURCE, installed=installed)
    if args.guest_tls is not None:
        from tools import c_libcurl_https, c_libcurl_https_responses, c_libcurl_starttls
        from tools.c_libcurl_named_ipv4 import execute_named
        stock_crypto = c_libcurl_mbedtls.build(crypto_source, output / 'native-crypto')
        require(file_identity(stock_crypto / 'include/mbedtls/mbedtls_config.h')['sha256'] ==
                tls_receipt['generatedConfiguration'], 'c-libcurl-same-native-and-guest-tls-configuration')
        binary, library, _ = c_libcurl_configure.build_reference(output / 'release' / c_libcurl_fixture.RELEASE,
            output / 'stock-https', 'tls-reference', tls_prefix=stock_crypto)
        with tempfile.TemporaryDirectory(prefix='lsf-curl-https-peer-') as private:
            materials = c_libcurl_https.materials(Path(private))
            stock = c_libcurl_https.stock_cases(binary, materials)
            responses = c_libcurl_https_responses.stock_cases(binary, materials['endpoint'])
            from tools import c_libcurl_https_pool
            pairs = c_libcurl_https_pool.stock_cases(binary, materials['endpoint'])
            cookies = c_libcurl_https_pool.stock_cases(binary, materials['endpoint'], cases=c_libcurl_https_pool.COOKIE_CASES)
            smtp = c_libcurl_starttls.stock(binary, materials)
            from tools.c_guest.threading import LARGE_LIBRARY_PROFILE
            recovered = c_libcurl_tenant_recovery.build_resource(
                output, args.native, SOURCE, installed, profile=LARGE_LIBRARY_PROFILE)
            result = execute_named(artifact, args.native, output, tls_materials=materials, recovery_artifact=recovered)
        observed = {row['case']: row for row in result['cases']}
        for row in stock:
            guest = observed[row['case']]
            require(row['value'] == next(iter(guest['value'][0].values()))
                    and row['peer']['authenticatedRequest'] == guest['peer']['authenticatedRequest'],
                    'c-libcurl-https-stock-guest-agreement')
        for reference in responses:
            guest = observed[reference['case']]
            if reference['case'] == 'https-redirect-denied':
                require(reference['peer']['contacts'] == 2 and guest['peer']['contacts'] == 1
                        and guest['dnsQueries'] == 0, 'c-libcurl-redirect-authority-before-resolution')
            else:
                require(reference['value'] == next(iter(guest['value'][0].values()))
                        and reference['peer'] == guest['peer'], 'c-libcurl-https-response-stock-guest-agreement')
        result['nativeHttpsResponses'] = {'binary': file_identity(binary), 'libcurl': file_identity(library),
                                          'cases': responses}
        for reference in (*pairs, *cookies):
            guest = observed[reference['case']]
            if reference['case'] == 'https-denied-second':
                require(reference['peer']['contacts'] == 2 and guest['peer']['contacts'] == 1
                        and guest['dnsQueries'] == 0, 'c-libcurl-pool-second-authority')
            else:
                require(reference['value'] == next(iter(guest['value'][0].values()))
                        and reference['peer'] == guest['peer'], 'c-libcurl-pool-stock-guest-agreement')
        result['nativeHttpsPool'] = {'binary': file_identity(binary), 'libcurl': file_identity(library),
                                     'cases': pairs}
        result['nativeHttpsCookies'] = {'binary': file_identity(binary), 'libcurl': file_identity(library),
                                        'cases': cookies}
        for reference in smtp:
            guest = observed[reference['case']]
            require(reference['value'] == next(iter(guest['value'][0].values()))
                    and reference['peer'] == guest['peer'], 'smtp-starttls-stock-guest-agreement')
        result['nativeStarttlsReference'] = {'binary': file_identity(binary), 'libcurl': file_identity(library),
                                             'cases': smtp}
        result['nativeHttpsReference'] = {'binary': file_identity(binary), 'libcurl': file_identity(library),
                                          'cases': stock}
    elif args.named_ipv4:
        from tools.c_libcurl_named_ipv4 import execute_named
        from tools.c_libcurl_smtp import native_reference
        result = execute_named(artifact, args.native, output)
        result['nativeSmtpReference'] = native_reference(output / 'release' / c_libcurl_fixture.RELEASE,
                                                         output / 'stock-smtp', result['cases'])
    else:
        from tools import c_libcurl_multi_http, c_libcurl_select
        from tools.c_libcurl_upload import stock_reference
        recovered = c_libcurl_tenant_recovery.build_resource(output, args.native, SOURCE, installed)
        result = execute(artifact, args.native, output, recovery_artifact=recovered)
        result['nativeUploadReference'] = stock_reference(output / 'release' / c_libcurl_fixture.RELEASE,
                                                          output / 'stock-upload', result['cases'])
        result['nativeMultiReference'] = c_libcurl_multi_http.stock_reference(
            output / 'stock-upload/upload-reference', result['cases'])
        result['nativeJoinedRootReference'] = stock_joined_root(output / 'stock-upload/upload-reference', result['cases'])
        result['nativeThreadReference'] = c_libcurl_multi_http.stock_reference(
            output / 'stock-upload/upload-reference', result['cases'], threaded=True)
        from tools import c_libcurl_receive
        result['nativeAllocationReference'] = c_libcurl_receive.stock_allocation_reference(
            output / 'stock-upload/upload-reference', result['cases'], post_exchange)
        result['nativeReceiveReference'] = c_libcurl_receive.stock_reference(
            output / 'stock-upload/upload-reference', result['cases'], http_exchange)
        result['nativeSelectReference'] = c_libcurl_select.stock_reference(
            output / 'stock-upload/upload-reference', result['cases'])
    write_json(output / 'qualification.json', {**result, 'selection': selected})
    print(f"Passed {len(result['cases'])} signed libcurl controls.")


if __name__ == '__main__':
    main()
