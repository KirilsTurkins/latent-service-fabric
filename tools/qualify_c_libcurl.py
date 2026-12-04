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
import time

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_capsule_build, c_libcurl_configure, c_libcurl_fixture, c_thread_runtime_node
from tools import outbound_stream_operator as stream, qualify_c_stream_authority as authority
from tools.build_process_signals import owned_cancellation
from tools.dev_workflow.client import Client as ProtectedClient
from tools.go_standard_http_node import audit_cleanup_ready
from tools.phase2_operator_process import require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision
from tools.rust_capsule_project import fresh, read_json

BODY = b'qualified-body'
SOURCE = 'https://github.com/KirilsTurkins/latent-service-fabric'


def http_exchange(peers: list[socket.socket], *, status: int = 200, payload: bytes = BODY,
                  declared_length: int | None = None, await_timeout: bool = False) -> dict:
    ready, _, _ = select.select(peers, [], [], 10)
    require(ready == [peers[0]], 'c-libcurl-expected-peer')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(4)
        request = bytearray()
        while b'\r\n\r\n' not in request:
            chunk = connection.recv(min(1024, 4096 - len(request)))
            require(bool(chunk), 'c-libcurl-incomplete-or-oversized-request')
            request.extend(chunk)
        headers, body = bytes(request).split(b'\r\n\r\n', 1)
        lines = headers.split(b'\r\n')
        host = b'host: 127.0.0.1:' + str(peers[0].getsockname()[1]).encode('ascii')
        require(lines[0] == b'GET /status HTTP/1.1' and host in [v.lower() for v in lines[1:]]
                and not body, 'c-libcurl-request')
        received_at = time.monotonic()
        length = len(payload) if declared_length is None else declared_length
        if not await_timeout:
            status_line = {200: b'200 OK', 404: b'404 Not Found'}[status]
            connection.sendall(b'HTTP/1.1 ' + status_line + b'\r\nContent-Length: ' + str(length).encode('ascii')
                               + b'\r\nConnection: close\r\n\r\n' + payload[:4])
            if payload[4:]:
                connection.sendall(payload[4:])
            connection.shutdown(socket.SHUT_WR)
        require(connection.recv(1) == b'', 'c-libcurl-client-closed')
    require(not select.select(peers, [], [], 0)[0], 'c-libcurl-extra-peer-contact')
    return {'requestLine': lines[0].decode('ascii'), 'status': None if await_timeout else status,
            'responseBody': None if await_timeout else payload.decode('ascii'),
            'declaredLength': None if await_timeout else length,
            'millisUntilClientClose': round(1000 * (time.monotonic() - received_at))}


def stream_operator(client, native, work, descriptor, publication, endpoint):
    state = work / 'stream-state'
    state.mkdir(mode=0o700)
    selected = {k: descriptor[k] for k in ('id', 'tenant', 'service', 'capability', 'profile',
                                            'configurationDigest', 'configurationEpoch')}
    return stream.StreamOperator(state, ProtectedClient(native / 'latent', client.config, state, deadline=client.deadline),
        node=NODE_ID, tenant='examples', consumer=authority.SERVICE, provider=selected, publication=publication,
        principal=authority.PRINCIPAL, destination=endpoint, binding_id='stream-installed', policy_id='curl-tcp',
        operations=['connect', 'ready', 'read', 'write', 'close'],
        ceiling={'operations': 64, 'inputBytes': 16384, 'outputBytes': 32768, 'wallTimeMillis': 5000})


def execute(artifact: Path, native: Path, output: Path) -> dict:
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    built = read_json(artifact / 'BUILD-COMPLETE.json')
    require(built['packageAssembled'] and built['componentDigest'] == component['sha256']
            and manifest['spec']['service'] == authority.SERVICE
            and manifest['spec']['resources']['outboundRequests'] == 1, 'c-libcurl-built-component')
    cases = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='lsf-c-libcurl-')))
        cancellation = owners.enter_context(owned_cancellation())
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact], check=True,
                       capture_output=True, timeout=60)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=4)) for _ in range(2)]
        allowed, alternate = [p.getsockname()[1] for p in peers]
        endpoint = {'host': '127.0.0.1', 'port': allowed, 'transport': 'tcp'}
        directory = work / 'node'
        config = authority.configuration(directory, signed, native / 'latentd', endpoint, nonblocking=True)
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
        descriptors = {entry['capability']: entry for entry in node.startup_record['providers']}
        grants = authority.runtime_grants(client, node, descriptors, publication)
        target = deploy(client, artifact / 'deployment.json', publication, grants=grants)

        def observe(label, mode, port, expected, peer=None):
            row = call(client, target, 'greeting', 'greet', [mode + str(port)], 'curl-' + label)
            response = row['response']
            use = response['data']['consumption']
            require(row['processReaped'] and response['outcomeKnown']
                    and int(use['outboundRequests']) == int(peer is not None), 'c-libcurl-original-charge-' + label)
            if expected is None:
                require_denied_before_guest(row)
            else:
                revision = selected_revision(client, target)
                require(row['exitCode'] == (0 if 'ok' in expected else 3) and row['decoded'] == [expected]
                        and response['data']['resolvedRevision'] == revision and revision['releaseDigest'] == component['sha256']
                        and 0 < int(use['cpuFuel']) <= 1_000_000_000 and 0 < int(use['peakMemoryBytes']) <= 32*1024*1024,
                        'c-libcurl-original-client-result-' + label)
            seen = peer.result(timeout=12) if peer else None
            if peer is None:
                require(not select.select(peers, [], [], 0.1)[0], 'c-libcurl-denied-peer-contact-' + label)
            usage = c_thread_runtime_node.usage(client, target, idle=True)['nodeUsage']
            require(int(usage['streamQuarantinedConnections']) == int(usage['counters']['stream_owners']) == 0,
                    'c-libcurl-retired-owners-' + label)
            cases.append({'case': label, 'value': row['decoded'], 'error': (response.get('error') or {}).get('code'),
                          'consumption': use, 'contacts': int(seen is not None), 'peer': seen})

        observe('missing', 'e', allowed, None)
        typed, decisions = authority.http_policy(client, descriptors[authority.HTTP], publication, endpoint)
        operator = stream_operator(client, native, work, descriptors[stream.CAPABILITY], publication, endpoint)
        tcp = operator.grant()
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, {'capability': stream.CAPABILITY, 'policy': typed}])
        observe('http-only', 'e', allowed, {'err': 'curl-error-7'})
        target = deploy(client, artifact / 'deployment.json', publication, generation=str(target['generation']),
                        grants=[*grants, tcp])
        observe('alternate', 'm', alternate, {'err': 'curl-error-7'})
        with ThreadPoolExecutor(max_workers=1) as peer:
            transfers = (
                ('easy', 'e', {'ok': 'easy-qualified-body'}, {}),
                ('multi', 'm', {'ok': 'multi-qualified-body'}, {}),
                ('http-error-response', 'h', {'ok': 'http-404/missing'}, {'status': 404, 'payload': b'missing'}),
                ('fail-on-http-error', 'f', {'err': 'curl-error-22/http-404/'}, {'status': 404, 'payload': b''}),
                ('partial-response', 'p', {'err': 'curl-error-18/http-200/first'}, {'payload': b'first', 'declared_length': 14}),
                ('callback-abort', 'a', {'err': 'curl-error-23/http-200/stop'}, {'payload': b'stop'}),
                ('requested-timeout', 't', {'err': 'curl-error-28/http-0/'}, {'await_timeout': True}),
                ('fresh-easy', 'e', {'ok': 'easy-qualified-body'}, {}),
            )
            for label, mode, expected, response in transfers:
                observe(label, mode, allowed, expected, peer.submit(http_exchange, peers, **response))
        operator.revoke()
        observe('revoked', 'e', allowed, None)
        audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'c-libcurl-clean-shutdown')
    return {'status': 'passed', 'component': component, 'publication': publication, 'httpPolicy': decisions,
            'cases': cases, 'allowedContacts': sum(v['contacts'] for v in cases), 'alternateContacts': 0,
            'cleanShutdown': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'native', 'zig', 'wit-bindgen', 'wasm-tools', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output)
    installed = {'zig': args.zig, 'wit-bindgen': args.wit_bindgen, 'wasm-tools': args.wasm_tools}
    project = c_libcurl_fixture.create(output / 'project')
    configured = c_libcurl_configure.configure(args.archive, project, output, installed)
    selected = c_libcurl_fixture.capture(project, args.archive, configured)
    write_json(output / 'release-selection.json', selected)
    artifact = c_capsule_build.build(project, output / 'authoring', args.native / 'capsule_contracts',
                                     args.native / 'package', SOURCE, installed=installed)
    result = execute(artifact, args.native, output)
    write_json(output / 'qualification.json', {**result, 'selection': selected})
    print(f"Passed {len(result['cases'])} signed libcurl controls.")


if __name__ == '__main__':
    main()
