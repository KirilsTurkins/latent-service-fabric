"""Compile an ordinary Java Socket project and run it against a protected standalone node."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import java_standard_socket_fixture as fixture
from tools import outbound_stream_operator as stream
from tools import resource_tenant_node as tenants
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.java_capsule_build import FIBER_IO_PROFILE, build
from tools.java_checkpoint_gc_fixture import ACTIVATION, CLOCKS
from tools.java_checkpoint_gc_node import configuration
from tools.java_http_release_preparation import prepare
from tools.java_resource_runtime_node import OPERATIONS, _grant
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_profile import ACTIVE_COUNTERS
from tools.rust_capsule_node import RecordingClient, call, configure, delete_all, deploy, finish_call, selected_revision, start_call
from tools.stream_reachability_drain import node_usage
from tools.rust_capsule_project import ROOT, fresh

STREAM_OPERATIONS = ['connect', 'read', 'write', 'shutdown', 'close', 'chunk-bytes', 'ready']
BUDGET = {'operations': 64, 'inputBytes': 65536, 'outputBytes': 262144, 'wallTimeMillis': 5000}
EXCHANGE = ['connected', 'request-42-fin', 'response-43-fin']


def identity(path):
    with path.open('rb') as source:
        return 'sha256:' + hashlib.file_digest(source, 'sha256').hexdigest()


def installed(directory, signed, node_binary, port, capsule, service):
    directory.mkdir(mode=0o700)
    _, settings = configure(directory, signed, port, language='java')
    imports = capsule['imports']
    require(len(imports) == 4 and all(row == {'contract': row['contract'], 'optional': False} for row in imports)
            and {row['contract'] for row in imports} == {*CLOCKS, ACTIVATION, stream.CAPABILITY},
            'java-socket-explicit-required-imports')
    configuration(settings, {**capsule, 'imports': [row for row in imports if row['contract'] != stream.CAPABILITY]})
    settings['audit'].update(records=4096, diskBytes=64 * 1024 * 1024, queuedOperations=64)
    base = directory / 'base.json'
    write_json(base, settings)
    endpoint = {'host': '127.0.0.1', 'port': port, 'transport': 'tcp'}
    installation = directory / 'installation.json'
    write_json(installation, {
        'installation': {
            'identity': {'id': 'streams', 'tenant': 'examples', 'service': 'stream-host', 'epoch': 1},
            'configuration': {'formatVersion': 1, 'profile': stream.PROFILE, 'destinations': [{
                'endpoint': endpoint, 'addresses': {'networks': ['127.0.0.1/32'], 'specialAddresses': ['127.0.0.1']},
                'resolution': {'kind': 'static', 'addresses': ['127.0.0.1']}}],
                'limits': {'maximumTransferBytes': 16384, 'idleTimeoutMillis': 2000, 'absoluteTimeoutMillis': 5000}}},
        'bindings': [{'name': 'java-socket', 'tenant': 'examples', 'consumerService': service,
                      'providerService': 'stream-host', 'providerBinding': 'stream-installed', 'contract': stream.CAPABILITY}]})
    prepared = directory / 'prepared.json'
    stream.prepare_configuration(base, installation, prepared, node_binary, development_profile=True)
    return prepared, endpoint


def operator(command, arguments, *extra):
    result = subprocess.run([sys.executable, '-B', '-m', 'tools.outbound_stream_operator', command,
                             *map(str, arguments), *map(str, extra)], cwd=ROOT, capture_output=True, timeout=100)
    require(result.returncode == 0, 'java-socket-operator-' + command)
    response = json.loads(result.stdout)
    require(response['status'] == 'completed', 'java-socket-incomplete-' + command)
    return response['result']


def operator_arguments(client, work, node, endpoint, publication, service):
    provider = next(row for row in node.startup_record['providers'] if row['capability'] == stream.CAPABILITY)
    keys = ('id', 'tenant', 'service', 'capability', 'profile', 'configurationDigest', 'configurationEpoch')
    spec = work / 'stream-grant.json'
    write_json(spec, {'node': NODE_ID, 'tenant': 'examples', 'consumer': service,
        'provider': {key: provider[key] for key in keys}, 'publication': publication,
        'principal': {'kind': 'administrator', 'subject': 'workflow-operator'}, 'destination': endpoint,
        'operations': STREAM_OPERATIONS, 'bindingId': 'stream-installed', 'policyId': 'java-socket-allow',
        'ceiling': BUDGET})
    state = fresh(work / 'operator-state')
    return ('--cli', client.executable, '--client-config', client.config, '--state-dir', state, '--specification', spec)


def invoke(client, target, component, allowed, alternate, case, port, expected, events, output):
    start = len(allowed.events)
    revision = selected_revision(client, target)
    tagged = case in ('duplex', 'timeout', 'unopened', 'timed-connect', 'untimed-connect', 'denied-connect')
    argument = (case + '/' if tagged else '') + str(port)
    overlap = None
    if case == 'duplex':
        process = start_call(client, target, 'greeting', 'greet', [argument], 'java-socket-' + case)
        try:
            while not process.owner.exited() and time.monotonic() < client.deadline:
                if not allowed.duplex_written.wait(0.01):
                    continue
                usage = node_usage(client, target)
                if (not usage['unavailable'] and usage.get('streamWaitingReads') == '1'
                        and int(usage['counters']['stream_connections']) == 1):
                    overlap = {'waitingReads': 1, 'connections': 1, 'writerByteReceived': 46}
                    break
            allowed.duplex_release.set()
            row = finish_call(client, process)
        finally:
            allowed.duplex_release.set()
            process.close()
    else:
        row = call(client, target, 'greeting', 'greet', [argument], 'java-socket-' + case)
    response = row['response']
    require(row['processReaped'] and response['outcomeKnown'] and revision['releaseDigest'] == component
            and response['data']['resolvedRevision'] == revision, 'java-socket-signed-revision-' + case)
    consumption = response['data']['consumption']
    if case in ('missing', 'revoked'):
        tenants.require_denied_before_guest(row)
    else:
        matches = (row['decoded'] == expected and row['exitCode'] == (3 if case in ('alternate', 'denied-connect') else 0)
                   and 0 < int(consumption['cpuFuel']) <= 1_000_000_000
                   and 0 < int(consumption['peakMemoryBytes']) <= 64 * 1024 * 1024)
        if not matches:
            write_json(output / (case + '-failed.json'), {
                'case': case, 'component': component, 'exitCode': row['exitCode'],
                'category': response['category'], 'errorCode': (response.get('error') or {}).get('code'),
                'expectedResultMatched': row['decoded'] == expected,
                'consumption': consumption, 'peerEvents': allowed.events[start:], 'alternateContacts': len(alternate.events)})
        require(matches, 'java-socket-outcome-' + case)
        if case == 'duplex':
            require(overlap is not None, 'java-socket-duplex-original-pending-read')
    end = time.monotonic() + 2
    while len(allowed.events) < start + len(events) and time.monotonic() < end:
        time.sleep(0.01)
    require(allowed.events[start:] == events and not alternate.events
            and allowed.failure is None and alternate.failure is None
            and int(consumption['outboundRequests']) == int(bool(events)), 'java-socket-peer-' + case)
    # The peer received the request before the timed-out read. The journal
    # retains that single unknown outcome across fresh and revoked invocations.
    count = int(case in ('timeout', 'fresh', 'revoked'))
    audit = audit_cleanup_ready(client, expected_unknown_outcomes=count)
    usage = tenants.provider_idle(client, target)
    require(int(usage['streamQuarantinedConnections']) == 0, 'java-socket-quarantine-' + case)
    observation = {'case': case, 'result': row['decoded'], 'exitCode': row['exitCode'], 'consumption': consumption,
                   'peerEvents': allowed.events[start:], 'alternateContacts': len(alternate.events),
                   'idleCounters': {key: usage['counters'][key] for key in ACTIVE_COUNTERS},
                   'streamQuarantinedConnections': usage['streamQuarantinedConnections'],
                   'unknownAuditOutcomes': audit['audit_unknown_outcomes']}
    if overlap is not None:
        observation['duplex'] = overlap
    write_json(output / (case + '.json'), observation)
    return observation


def execute(artifact, native, output):
    output = fresh(output)
    component = identity(artifact / 'component.wasm')
    profile = read_json(artifact / 'java-socket-profile.json')
    require(profile['profile'] == fixture.PROFILE and profile['implicitGrant'] is False
            and profile['transport'] == 'tcp' and profile['maximumTransferBytes'] == 16384
            and profile['simultaneousOperationsPerSocket'] == 2 and profile['operationsPerDirection'] == 1
            and read_json(artifact / 'package/layers/java-socket-profile.json') == profile,
            'java-socket-source-profile-must-match-package')
    cli, binary, signer = (native / name for name in ('latent', 'latentd', 'capsule_authoring'))
    rows = []
    with tempfile.TemporaryDirectory(prefix='lsf-standard-java-socket-') as name, owned_cancellation() as cancellation, ExitStack() as owners:
        work = Path(name)
        signed = work / 'signed'
        subprocess.run([signer, 'demo-sign-neutral-resources', signed, artifact], check=True, capture_output=True, timeout=90)
        package = signed / 'my-greeting'
        deployment = tenants.scoped_deployment(read_json(package / 'deployment.json'), 'examples')
        service = deployment['spec']['service']
        require(deployment['spec']['resources']['outboundRequests'] == 1, 'java-socket-original-outbound-budget')
        manifest = work / 'deployment.json'
        write_json(manifest, deployment)
        allowed, alternate = (owners.enter_context(fixture.Peer()) for _ in range(2))
        directory = work / 'node'
        config, endpoint = installed(directory, signed, binary, allowed.port, read_json(artifact / 'capsule.json'), service)
        client = RecordingClient(cli, work, cancellation, time.monotonic() + 400, evidence=work / 'controls',
                                 invocation_timeout_millis=120000, control_timeout_millis=15000)
        node = connect(client, binary, directory, config, 'examples', 0)
        owners.callback(node.close)
        released = client.call('release', 'publish-package', package / 'package', '--evidence', package / 'evidence/index.json',
                               '--operation-id', 'standard-java-socket-publish', '--expected-generation', '0')
        require(released['outcomeKnown'] and released['data']['release']['digest'] == component,
                'java-socket-published-component')
        publication = released['data']['operation']['publication']['id']
        prepare(client, publication, 'examples', component, output)
        target = deploy(client, manifest, publication)
        target = tenants.install_grants(client, node, manifest, publication, target, list(CLOCKS), 'java', 'examples')
        target = _grant(client, node, manifest, publication, target, 'examples', capability=ACTIVATION,
                        name='activation', profile='activation-owned-v1', kind='clock', operations=OPERATIONS,
                        service='activation-host')
        arguments = operator_arguments(client, work, node, endpoint, publication, service)

        def observe(case, port, expected=None, events=()):
            rows.append(invoke(client, target, component, allowed, alternate, case, port, expected, list(events), output))

        observe('missing', allowed.port)
        grant = operator('grant', arguments)
        target = deploy(client, manifest, publication, grants=[*target['grants'], grant], generation=str(target['generation']))
        observe('allowed', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
        observe('alternate', alternate.port, [{'err': 'socket connect: Denied, confirmed bytes 0, possible effects false'}])
        observe('unopened', allowed.port, [{'ok': 'unopened socket states'}])
        observe('timed-connect', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
        observe('untimed-connect', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
        observe('denied-connect', alternate.port, [{'err': 'socket connect: Denied, confirmed bytes 0, possible effects false'}])
        observe('duplex', allowed.port, [{'ok': 'concurrent read 47 and sibling write 46'}],
                ['connected', 'duplex-writer-46', 'duplex-reply-47', 'duplex-peer-eof'])
        observe('timeout', allowed.port, [{'ok': 'read timed out with zero bytes'}], ['connected', 'held-response', 'timeout-peer-eof'])
        observe('fresh', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
        operator('revoke', arguments)
        observe('revoked', allowed.port)
        delete_all(client, [target['name']])
        stop(client, node)
        shutdown = stopped_record(node)
        require(shutdown['reaped'] and shutdown['record']['clean'], 'java-socket-clean-node-shutdown')
    record = {'status': 'passed', 'component': component, 'componentBytes': (artifact / 'component.wasm').stat().st_size,
              'profile': profile, 'native': {path.name: identity(path) for path in (cli, binary, signer)},
              'cases': rows, 'permittedContacts': allowed.events.count('connected'), 'alternateContacts': len(alternate.events),
              'cleanShutdown': True}
    write_json(output / 'result.json', record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--wasi-sdk', type=Path, required=True)
    parser.add_argument('--read-only-cache', type=Path)
    args = parser.parse_args()
    output = fresh(args.output)
    app = fixture.project(output / 'project')
    artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                     'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
                     read_only_cache=args.read_only_cache, runtime_profile=FIBER_IO_PROFILE)
    print(execute(artifact, args.native, output / 'node')['status'])


if __name__ == '__main__':
    main()
