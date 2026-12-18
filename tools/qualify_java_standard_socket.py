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

from tools import java_socket_tenant_recovery as recovery
from tools import java_standard_socket_fixture as fixture
from tools import outbound_stream_operator as stream
from tools import resource_tenant_node as tenants
from tools.sdk_runtime_costs import snapshot as runtime_snapshot
from tools.sdk_resolution_cost import installed_cost
from tools.build_process_signals import owned_cancellation
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.java_capsule_build import build
from tools.java_checkpoint_gc_fixture import ACTIVATION, CLOCKS
from tools.java_checkpoint_gc_node import configuration
from tools.java_http_release_preparation import prepare
from tools.java_resource_runtime_node import OPERATIONS, _grant
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import NODE_ID, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.phase3_resource_profile import ACTIVE_COUNTERS
from tools.rust_capsule_node import AuditPageRecordingClient, TenantJournalReader, call, configure, delete_all, deploy, finish_call, selected_revision, start_call
from tools.stream_reachability_drain import PendingReadSampler, node_usage
from tools.sdk_runtime_costs import held_session
from tools.rust_capsule_project import ROOT, fresh

STREAM_OPERATIONS = ['connect', 'read', 'write', 'shutdown', 'close', 'chunk-bytes', 'ready']
COMPANIONS = {'latent:network-nonblocking/streams@0.2.0', 'latent:network-named-ipv4/addresses@0.1.0'}
BUDGET = {'operations': 64, 'inputBytes': 65536, 'outputBytes': 262144, 'wallTimeMillis': 5000}
SMTP_BUDGET = {**BUDGET, 'wallTimeMillis': 10000}
EXCHANGE = fixture.EXCHANGE


def identity(path):
    with path.open('rb') as source:
        return 'sha256:' + hashlib.file_digest(source, 'sha256').hexdigest()


def installed(directory, signed, node_binary, port, capsule, service, *, hostname, transfer_bytes, tls_peer=None,
              language='java', worker_capacity=None, smtp_delivery=False, managed_recovery=False, java_mail=False):
    require(not java_mail or (language == 'java' and tls_peer is not None and hostname),
            'java-smtp-installation')
    require(not smtp_delivery or (language == 'typescript' and tls_peer is not None and not hostname),
            'typescript-smtp-installation')
    directory.mkdir(mode=0o700)
    _, settings = configure(directory, signed, port, language=language)
    imports = capsule['imports']
    network = {stream.CAPABILITY, *COMPANIONS} if hostname else {stream.CAPABILITY}
    nonblocking = hostname or language == 'dotnet'
    if nonblocking:
        network.add('latent:network-nonblocking/streams@0.2.0')
    activation = language != 'dotnet' or any(row['contract'] == ACTIVATION for row in imports)
    contracts = {*CLOCKS, *network}
    if activation:
        contracts.add(ACTIVATION)
    if tls_peer is not None:
        contracts.add('latent:random/random@0.1.0')
        if language == 'typescript' or java_mail:
            # The two full mail clients include an embedded language runtime
            # and mbedTLS. Only these test nodes raise their upload limit.
            settings.setdefault('limits', {})['maximumComponentBytes'] = 32 * 1024 * 1024
    require(len(imports) == len(contracts) and all(row == {'contract': row['contract'], 'optional': False} for row in imports)
            and {row['contract'] for row in imports} == contracts, 'java-socket-explicit-required-imports')
    runtime = {**capsule, 'imports': [row for row in imports if row['contract'] not in network]}
    if activation:
        configuration(settings, runtime, entropy=tls_peer is not None, language=language)
    else:
        tenants.configure(settings, runtime, language)
    if service != 'my-greeting':
        if tls_peer is None:
            recovery.scope_primary_bindings(settings, service)
        else:
            # The signed neutral manifest uses this capsule's local service name.
            name = capsule['metadata']['name']
            if not service.startswith('examples/'):
                name = name.removeprefix('examples/')
            recovery.scope_primary_bindings(settings, service, expected_service=name, entropy=True, activation=activation)
    if managed_recovery:
        require(language == 'dotnet' and tls_peer is not None, 'dotnet-tls-recovery-client')
        from tools.dotnet_socket_tenant_recovery import configure_tls
        configure_tls(settings, activation=activation)
    if any(entry['tenant'] == 'foreign' for entry in settings['credentials']):
        settings['providers']['maximumSessionsPerTenant'] = 1
    if worker_capacity is not None:
        require(worker_capacity in (8, 16), 'java-worker-capacity-installation')
        settings['providers']['activationRuntime']['limits']['tasks'] = worker_capacity
    # The signed JS STARTTLS exchange filled a 4096-record journal before
    # deployment deletion. Keep a complete audit through operator cleanup.
    records = 8192 if language == 'typescript' and tls_peer is not None else 4096
    settings['audit'].update(records=records, diskBytes=64 * 1024 * 1024, queuedOperations=64)
    base = directory / 'base.json'
    write_json(base, settings)
    endpoint = {'host': '127.0.0.1', 'port': port, 'transport': 'tcp'}
    installation = directory / 'installation.json'
    write_json(installation, {
        'installation': {
            **({'nonblocking': True} if nonblocking else {}),
            'identity': {'id': 'streams', 'tenant': 'examples', 'service': 'stream-host', 'epoch': 1},
            'configuration': {'formatVersion': 1, 'profile': stream.PROFILE,
                **({'namedIpv4': True} if hostname else {}), 'destinations': [{
                'endpoint': {**endpoint, 'host': host},
                'addresses': {'networks': ['127.0.0.1/32'], 'specialAddresses': ['127.0.0.1']},
                'resolution': {'kind': 'static', 'addresses': ['127.0.0.1']}}
                for host in ('127.0.0.1', tls_peer or 'peer.sdk.test', 'alias.sdk.test')],
                'limits': {'maximumTransferBytes': transfer_bytes, 'idleTimeoutMillis': 2000,
                           'absoluteTimeoutMillis': (SMTP_BUDGET if smtp_delivery else BUDGET)['wallTimeMillis']}}},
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


def operator_arguments(client, work, node, endpoint, publication, service, *, hostname, smtp_delivery=False):
    policy_id = 'java-socket-hostname' if hostname else 'java-socket-allow'
    provider = next(row for row in node.startup_record['providers'] if row['capability'] == stream.CAPABILITY)
    keys = ('id', 'tenant', 'service', 'capability', 'profile', 'configurationDigest', 'configurationEpoch')
    spec = work / (policy_id + '-grant.json')
    write_json(spec, {'node': NODE_ID, 'tenant': 'examples', 'consumer': service,
        'provider': {key: provider[key] for key in keys}, 'publication': publication,
        'principal': {'kind': 'administrator', 'subject': 'workflow-operator'}, 'destination': endpoint,
        'operations': [*STREAM_OPERATIONS, 'resolve-ipv4', 'inspect'] if hostname else STREAM_OPERATIONS,
        'bindingId': 'stream-installed', 'policyId': policy_id,
        'ceiling': SMTP_BUDGET if smtp_delivery else BUDGET})
    state = fresh(work / (policy_id + '-state'))
    return ('--cli', client.executable, '--client-config', client.config, '--state-dir', state, '--specification', spec)


def pending_close(events, direction):
    attempts = {row['sequence']: row for row in events if row['kind'] == 'attempt'}
    unknown = [row for row in events if row.get('result') == 'AUDIT_OPERATION_RESULT_UNKNOWN']
    shutdown = [row for row in events if row.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED'
                and row['operation'] == 'shutdown']
    close = [row for row in attempts.values() if row['operation'] == 'close']
    require(len(unknown) == len(shutdown) == len(close) == 1, 'java-mail-one-original-close-' + direction)
    original, wake = unknown[0], shutdown[0]
    require(original['operation'] == direction and original['reason'] == 'mutation-uncertain'
            and attempts.get(original['attemptSequence'], {}).get('operation') == direction
            and attempts.get(wake['attemptSequence'], {}).get('operation') == 'shutdown'
            and int(original['attemptSequence']) < int(wake['attemptSequence']) < int(original['sequence'])
            and max(int(original['sequence']), int(wake['sequence'])) < int(close[0]['sequence']),
            'java-mail-pending-operation-retired-before-consuming-close-' + direction)


def invoke(client, reader, target, component, allowed, alternate, case, port, expected, events, output, unknown_outcomes, probe):
    start = len(allowed.events)
    start_millis = time.time_ns() // 1_000_000
    revision = selected_revision(client, target)
    tagged = (case.startswith(('named', 'address-', 'mail-', 'factory-', 'future-')) or case in
              ('duplex', 'queued-reads', 'timeout', 'unopened', 'values', 'timed-connect', 'untimed-connect', 'denied-connect', 'numeric-alias'))
    entry = 'mail-' + case.removeprefix('mail-gc-') if case.startswith('mail-gc-') else case
    if entry == 'mail-write-budget':
        entry = 'mail-write-deadline'
    argument = (entry + '/' if tagged else '') + str(port)
    overlap = None
    cost_case = case.startswith('mail-cost-')
    held_cost = case in ('mail-cost-direct', 'mail-cost-scheduled', 'mail-cost-gc-scheduled')
    duplex_gate = case == 'duplex' or held_cost
    if held_cost:
        allowed.duplex_written.clear()
        allowed.duplex_release.clear()
    cost_before = recovery.process_metrics(probe) if cost_case and probe is not None else None
    if cost_case:
        before = tenants.provider_idle(client, target)
        provider_before = recovery.provider_cost(before)
        if cost_before is not None:
            cost_before['runtimeCounters'] = runtime_snapshot(before)
    started = time.monotonic_ns() if cost_case else None
    if duplex_gate or case == 'mail-read-close':
        process = start_call(client, target, 'greeting', 'greet', [argument], 'java-socket-' + case)
        gate = allowed.duplex_written if duplex_gate else allowed.held_read
        sampler = PendingReadSampler()
        try:
            while not process.owner.exited() and time.monotonic() < client.deadline:
                if not gate.wait(0.01):
                    continue
                observation = sampler.sample(client, target)
                if observation is None:
                    time.sleep(0.005)
                    continue
                usage = observation['nodeUsage']
                if (not usage['unavailable'] and usage.get('streamWaitingReads') == '1'
                        and int(usage['counters']['stream_connections']) == 1):
                    require(not process.owner.exited() and time.monotonic() < client.deadline,
                            'java-socket-read-observation-expired')
                    overlap = {'waitingReads': 1, 'connections': 1, 'lostStatusSamples': sampler.lost}
                    if probe is not None:
                        overlap['nodeProcessTree'] = recovery.process_metrics(probe)
                        if held_cost:
                            overlap['nodeProcessTree']['runtimeCounters'] = runtime_snapshot(usage)
                            overlap['nodeProcessTree']['sessionMemory'] = held_session(observation)
                            overlap['provider'] = recovery.provider_cost(usage)
                    if case == 'duplex':
                        overlap['writerByteReceived'] = 46
                    break
                # The peer event stays set until this observer releases its reply.
                # Pace subsequent inventory queries while the guest enters read.
                time.sleep(0.05)
            if duplex_gate:
                allowed.duplex_release.set()
            row = finish_call(client, process)
        finally:
            if duplex_gate:
                allowed.duplex_release.set()
            process.close()
    else:
        row = call(client, target, 'greeting', 'greet', [argument], 'java-socket-' + case)
    elapsed = time.monotonic_ns() - started if cost_case else None
    if case == 'mail-write-deadline':
        allowed.drain_write.set()
    response = row['response']
    require(row['processReaped'] and response['outcomeKnown'] and revision['releaseDigest'] == component
            and response['data']['resolvedRevision'] == revision, 'java-socket-signed-revision-' + case)
    consumption = response['data']['consumption']
    comparison = row['decoded']
    heap = None
    if case == 'mail-cost-gc-scheduled' and row['exitCode'] == 0:
        require(len(comparison) == 1 and isinstance(comparison[0].get('ok'), str), 'java-managed-heap-result')
        raw = comparison[0]['ok']
        heap = fixture.managed_heap_observation(raw, verify_capture=True)
        comparison = [{'ok': raw.partition('|')[0]}]
    if entry in ('missing', 'revoked', 'named-missing', 'named-revoked', 'mail-missing', 'mail-revoked'):
        tenants.require_denied_before_guest(row)
    else:
        matches = (comparison == expected and row['exitCode'] == (3 if expected and 'err' in expected[0] else 0)
                   and 0 < int(consumption['cpuFuel']) <= 1_000_000_000
                   and 0 < int(consumption['peakMemoryBytes']) <= 64 * 1024 * 1024)
        if not matches:
            write_json(output / (case + '-failed.json'), {
                'case': case, 'component': component, 'exitCode': row['exitCode'],
                'category': response['category'], 'errorCode': (response.get('error') or {}).get('code'),
                'pendingReadObserved': overlap is not None, 'controlCalls': client.calls,
                'expectedResultMatched': comparison == expected, 'result': row['decoded'],
                'consumption': consumption, 'peerEvents': allowed.events[start:], 'alternateContacts': len(alternate.events)})
            journal = original_stream_operations(reader, 'java-socket-' + case, start_millis,
                                                 time.time_ns() // 1_000_000 + 1, operations=stream.NAMED_OPERATIONS,
                                                 page_size=128, record_limit=reader.record_limit)
            write_json(output / (case + '-failed-journal.json'), journal)
        require(matches, 'java-socket-outcome-' + case)
        if case in ('duplex', 'mail-read-close'):
            require(overlap is not None, 'java-socket-original-pending-read-' + case)
    end = time.monotonic() + 2
    while len(allowed.events) < start + len(events) and time.monotonic() < end:
        time.sleep(0.01)
    resolved = case in ('address-untimed', 'address-timed', 'address-scoped')
    expected_requests = int(bool(events)) + int(resolved)
    require(allowed.events[start:] == events and not alternate.events
            and allowed.failure is None and alternate.failure is None
            and int(consumption['outboundRequests']) == expected_requests, 'java-socket-peer-' + case)
    audit = audit_cleanup_ready(client, expected_unknown_outcomes=unknown_outcomes)
    usage = tenants.provider_idle(client, target)
    require(int(usage['streamQuarantinedConnections']) == 0, 'java-socket-quarantine-' + case)
    observation = {'case': case, 'result': row['decoded'], 'exitCode': row['exitCode'], 'consumption': consumption,
                   'peerEvents': allowed.events[start:], 'alternateContacts': len(alternate.events),
                   'idleCounters': {key: usage['counters'][key] for key in ACTIVE_COUNTERS},
                   'streamQuarantinedConnections': usage['streamQuarantinedConnections'],
                   'unknownAuditOutcomes': audit['audit_unknown_outcomes']}
    if cost_case:
        require(cost_before is not None and elapsed > 0 and
                (not held_cost or overlap is not None and 'nodeProcessTree' in overlap),
                'java-scheduler-cost-real-observation-' + case)
        size = 256 * 1024 if case == 'mail-cost-gc-scheduled' else 32 * 1024
        observation['cost'] = {'retainedApplicationBytes': size, 'clientElapsedNanos': elapsed,
                               'before': cost_before,
                               'after': {**recovery.process_metrics(probe), 'runtimeCounters': runtime_snapshot(usage)},
                               'providerBefore': provider_before, 'providerAfter': recovery.provider_cost(usage)}
        if heap is not None:
            observation['cost']['managedHeap'] = heap
    if case == 'queued-reads' or case.startswith(('address-', 'mail-')):
        journal = original_stream_operations(reader, 'java-socket-' + case, start_millis,
                                             time.time_ns() // 1_000_000 + 1, operations=stream.NAMED_OPERATIONS,
                                             page_size=128, record_limit=reader.record_limit)
        committed = [event['operation'] for event in journal['events']
                     if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
        if resolved:
            require(committed.count('resolve-ipv4') == 1 and committed.count('connect') == 1,
                    'java-socket-original-named-connect-' + case)
        if case == 'address-timed':
            require('ready' in committed, 'java-socket-pending-named-attempt-observed')
        if case == 'address-unresolved':
            require(not journal['events'], 'java-socket-explicitly-unresolved-made-no-stream-calls')
        if entry in ('mail-echo', 'mail-lost', 'mail-fresh'):
            require(committed.count('connect') == 1 and committed.count('write') == 1
                    and 'read' in committed and committed.count('close') == 1,
                    'java-mail-original-stream-operations-' + case)
        if case == 'mail-write-budget':
            require(committed.count('write') == 1 and committed.count('close') == 1 and 'shutdown' not in committed,
                    'java-mail-small-grant-refuses-before-payload')
        if case in ('mail-read-close', 'mail-write-deadline'):
            require(committed.count('connect') == 1 and committed.count('shutdown') == 1
                    and committed.count('close') == 1, 'java-mail-original-shutdown-' + case)
            pending_close(journal['events'], 'read' if case == 'mail-read-close' else 'write')
            observation['originalStreamEvents'] = journal['events']
        if case == 'queued-reads':
            require(committed.count('read') == 3 and committed.count('write') == 4
                    and committed.count('connect') == committed.count('shutdown') == committed.count('close') == 1,
                    'java-queued-readers-only-dispatched-the-three-delivered-reads')
            pending_close(journal['events'], 'read')
            observation['originalStreamEvents'] = journal['events']
        if case in ('mail-linked-types', 'mail-events'):
            require(not journal['events'], 'java-mail-local-control-made-stream-calls-' + case)
        if entry in ('mail-missing', 'mail-revoked'):
            require(not journal['events'], 'java-mail-admission-refused-before-stream-' + case)
        if cost_case:
            expected_operations = ['connect', 'write', 'read', 'close'] if held_cost else []
            require(committed == expected_operations, 'java-scheduler-cost-original-operations-' + case)
        observation['committedStreamOperations'] = committed
        observation['streamAuditCoverage'] = journal['coverage']
    if overlap is not None:
        observation['duplex' if case == 'duplex' else 'pendingRead'] = overlap
    if case == 'mail-write-deadline':
        observation['peerPrefixBytes'] = allowed.write_prefix_bytes
    write_json(output / (case + '.json'), observation)
    return observation


def installed_programme(artifact, native, output, *, hostname=False, published_mail=False, write_pressure=False,
                        recovery_artifact=None, gc_lifetime=False, queued_reads=False, future_deadlines=False,
                        summary_name='result.json', worker_capacity=None):
    output = fresh(output)
    require(not write_pressure or published_mail and not hostname, 'java-socket-mail-pressure-profile')
    # The general workload retains its original lifetime transfer limit. The
    # separately installed peer can fill the Linux send queue before expiry.
    transfer_bytes = 65536 if write_pressure else 16384
    require(recovery_artifact is None or published_mail, 'java-socket-mail-recovery-profile')
    component = identity(artifact / 'component.wasm')
    profile = read_json(artifact / 'java-socket-profile.json')
    require(profile['profile'] == fixture.PROFILE and profile['implicitGrant'] is False
            and profile['transport'] == 'tcp' and profile['maximumTransferBytes'] == 16384
            and profile['stringHostConstructor'] == 'publication-scoped-endpoint'
            and profile['resolvedSocketAddress'] == ('publication-scoped-named-ipv4' if hostname else 'numeric-ipv4')
            and profile['simultaneousOperationsPerSocket'] == 2 and profile['operationsPerDirection'] == 1
            and profile['streamContention'] == 'activation-owned-monitor' and profile['readTimeoutIncludesContention']
            and read_json(artifact / 'package/layers/java-socket-profile.json') == profile,
            'java-socket-source-profile-must-match-package')
    cli, binary, signer = (native / name for name in ('latent', 'latentd', 'capsule_authoring'))
    rows = []
    with tempfile.TemporaryDirectory(prefix='lsf-standard-java-socket-') as name, owned_cancellation() as cancellation, ExitStack() as owners:
        work = Path(name)
        signed = work / 'signed'
        if recovery_artifact is None:
            signing = ['demo-sign-neutral-resources', signed, artifact]
        else:
            signing = ['fixture-sign-client-and-recovery', signed, artifact, recovery_artifact]
        subprocess.run([signer, *signing], check=True, capture_output=True, timeout=90)
        if recovery_artifact is None:
            package = signed / 'my-greeting'
            deployment = tenants.scoped_deployment(read_json(package / 'deployment.json'), 'examples')
        else:
            package = signed / read_json(artifact / 'deployment.json')['metadata']['name']
            deployment = read_json(package / 'deployment.json')
            require(deployment == read_json(artifact / 'deployment.json'), 'java-mail-exact-primary-manifest')
        service = deployment['spec']['service']
        require(deployment['spec']['resources']['outboundRequests'] == (2 if hostname else 1),
                'java-socket-original-outbound-budget')
        manifest = work / 'deployment.json'
        write_json(manifest, deployment)
        allowed = owners.enter_context(fixture.Peer(mail_deadlines=published_mail))
        alternate = owners.enter_context(fixture.Peer())
        directory = work / 'node'
        config, endpoint = installed(directory, signed, binary, allowed.port, read_json(artifact / 'capsule.json'),
                                     service, hostname=hostname, transfer_bytes=transfer_bytes,
                                     worker_capacity=worker_capacity)
        client = AuditPageRecordingClient(cli, work, cancellation, time.monotonic() + 400, evidence=work / 'controls',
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
        foreign = probe = None
        observations = {}
        if recovery_artifact is None:
            target = tenants.install_grants(client, node, manifest, publication, target, list(CLOCKS), 'java', 'examples')
        else:
            target = recovery.primary_clocks(client, node, manifest, publication, target)
            foreign = recovery.JavaResourceService(client, node, work, output, signed, recovery_artifact,
                                                   {'component': component, 'publication': publication})
            probe = Probe(node, file_identity(binary))
            observations['idleBeforeCalls'] = recovery.process_metrics(probe)
        target = _grant(client, node, manifest, publication, target, 'examples', capability=ACTIVATION,
                        name='activation', profile='activation-owned-v1', kind='clock', operations=OPERATIONS,
                        service='activation-host')
        selected = {**endpoint, 'host': 'peer.sdk.test'} if hostname else endpoint
        arguments = operator_arguments(client, work, node, selected, publication, service, hostname=hostname)

        unknown_outcomes = 0

        reader = TenantJournalReader(client, work / 'journal-pages', read_json(config)['audit']['records'])

        def observe(case, port, expected=None, events=(), *, unknown=0):
            nonlocal unknown_outcomes
            unknown_outcomes += unknown
            rows.append(invoke(client, reader, target, component, allowed, alternate, case, port, expected, list(events),
                               output, unknown_outcomes, probe))

        scope = 'mail-' if published_mail else 'named-' if hostname else ''
        if gc_lifetime:
            scope = 'mail-gc-'
        observe(scope + 'missing', allowed.port)
        grant = operator('grant', arguments)
        target = deploy(client, manifest, publication, grants=[*target['grants'], grant], generation=str(target['generation']))
        echo = ['connected', 'mail-request-0050ff0d', 'mail-echo-eof']
        if worker_capacity is not None:
            result = '7 workers/70/refused' if worker_capacity == 8 else '12 workers/180/complete'
            observe('future-workers', allowed.port, [{'ok': result}], EXCHANGE)
        elif future_deadlines:
            for mode, result in fixture.FUTURE_DEADLINES.items():
                observe(mode, allowed.port, [{'ok': result}], EXCHANGE)
        elif queued_reads:
            observe('queued-reads', allowed.port, [{'ok': fixture.QUEUED_READ_RESULT}], fixture.QUEUED_READ_WIRE, unknown=1)
        elif write_pressure:
            observe('mail-write-deadline', allowed.port, [{'ok': 'Angus closed pending write'}],
                    ['connected', 'mail-write-prefix', 'mail-write-closed'], unknown=1)
            if foreign:
                foreign.resource_case((allowed, alternate), 'after-angus-write-deadline', 'independent')
                foreign.resource_case((allowed, alternate), 'trap-before-fresh-write', 'trap')
            observe('mail-fresh', allowed.port, [{'ok': 'echoed'}], echo)
        elif gc_lifetime:
            mode = 'cost-gc-scheduled'
            observe('mail-' + mode, allowed.port, [{'ok': fixture.cost_value(mode)}], fixture.COST_CASES[mode])
            foreign.resource_case((allowed, alternate), 'after-collected-mail-buffer', 'text')
            observations['memoryRefusal'] = recovery.memory_refusal(
                client, target, (allowed, alternate), 'mail-' + mode + '/' + str(allowed.port), 2 * 1024 * 1024)
            foreign.resource_case((allowed, alternate), 'after-original-memory-refusal', 'independent')
            observe('mail-gc-fresh', allowed.port, [{'ok': 'echoed'}], echo)
        elif published_mail:
            observe('mail-linked-types', allowed.port, [{'ok': 'linked mail and application types'}])
            observe('mail-events', allowed.port, [{'ok': 'connect/disconnect'}])
            if foreign:
                for mode, wire in fixture.COST_CASES.items():
                    if mode != 'cost-gc-scheduled':
                        observe('mail-' + mode, allowed.port, [{'ok': fixture.cost_value(mode)}], wire)
            observe('mail-echo', allowed.port, [{'ok': 'echoed'}], echo)
            observe('mail-denied', alternate.port,
                    [{'err': 'java.net.SocketException/connect: Denied, confirmed bytes 0, possible effects false'}])
            observe('mail-lost', allowed.port, [{'err': 'java.io.EOFException/missing reply'}],
                    ['connected', 'mail-request-0150ff0d', 'mail-reply-lost'])
            if foreign:
                foreign.resource_case((allowed, alternate), 'after-peer-reply-loss', 'text')
            observe('mail-write-budget', allowed.port,
                    [{'err': 'java.net.SocketException/write: Exhausted, confirmed bytes 0, possible effects false'}],
                    ['connected', 'mail-write-budget-eof'])
            observe('mail-read-close', allowed.port, [{'ok': 'sibling closed pending read'}],
                    ['connected', 'mail-read-held', 'mail-read-closed'], unknown=1)
            if foreign:
                foreign.resource_case((allowed, alternate), 'after-pending-read-close', 'independent')
                foreign.resource_case((allowed, alternate), 'trap-before-fresh-read', 'trap')
            observe('mail-fresh', allowed.port, [{'ok': 'echoed'}], echo)
        elif hostname:
            denied = [{'err': 'socket connect: Denied, confirmed bytes 0, possible effects false'}]
            observe('named', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('numeric-alias', allowed.port, denied)
            observe('factory-denied', allowed.port, denied)
            observe('named-alias', allowed.port, denied)
            observe('address-untimed', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('address-timed', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('address-scoped', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('address-alias', allowed.port, [{'ok': 'unresolved endpoint'}])
            observe('address-unresolved', allowed.port, [{'ok': 'unresolved endpoint'}])
            observe('named-fresh', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
        else:
            observe('allowed', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('alternate', alternate.port, [{'err': 'socket connect: Denied, confirmed bytes 0, possible effects false'}])
            observe('unopened', allowed.port, [{'ok': 'unopened socket states'}])
            for case in fixture.FACTORY_EXCHANGES:
                observe(case, allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('factory-local-address', allowed.port, [{'err': 'socket The provider selects the local TCP endpoint'}])
            observe('factory-listener', allowed.port, [{'err': 'socket Listening sockets are unavailable in the TCP client profile'}])
            observe('factory-options', allowed.port, [{'ok': 'provider owns local endpoint and buffers'}])
            observe('values', allowed.port, [{'ok': 'numeric addresses and factory permission'}])
            observe('timed-connect', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('untimed-connect', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
            observe('denied-connect', alternate.port, [{'err': 'socket connect: Denied, confirmed bytes 0, possible effects false'}])
            observe('duplex', allowed.port, [{'ok': 'concurrent read 47 and sibling write 46'}],
                    ['connected', 'duplex-writer-46', 'duplex-reply-47', 'duplex-peer-eof'])
            observe('timeout', allowed.port, [{'ok': 'read timed out with zero bytes'}], ['connected', 'held-response', 'timeout-peer-eof'], unknown=1)
            observe('fresh', allowed.port, [{'ok': 'socket reply 43'}], EXCHANGE)
        operator('revoke', arguments)
        observe(scope + 'revoked', allowed.port)
        if foreign:
            phase = 'after-gc-revocation' if gc_lifetime else 'after-primary-revocation'
            foreign.resource_case((allowed, alternate), phase, 'binary')
            observations['foreignRecovery'] = foreign.finish()
            observations['idleAfterForeignRemoval'] = recovery.process_metrics(probe)
        if published_mail:
            counters = node_usage(client, target)['counters']
            retained = int(counters['audit_retained_records'])
            limit = read_json(config)['audit']['records']
            require(0 < retained < limit and int(counters['audit_reserved_records']) == 0
                    and int(counters['audit_unavailable_events']) == 0, 'java-mail-funded-journal')
            observations['journal'] = {'recordLimit': limit, 'retainedRecords': retained,
                                       'reservedRecords': int(counters['audit_reserved_records']),
                                       'unavailableEvents': int(counters['audit_unavailable_events']),
                                       'nodeMetadataMaximumBytes': int(counters['audit_node_metadata_maximum_bytes'])}
        delete_all(client, [target['name']])
        stop(client, node)
        shutdown = stopped_record(node)
        observations['auditObservation'] = {'pages': reader.control_attempts, 'maximumPages': reader.maximum_calls,
                                           'retainedBytes': reader.retained, 'controlAttempts': client.control_attempts}
        require(shutdown['reaped'] and shutdown['record']['clean'], 'java-socket-clean-node-shutdown')
    record = {'status': 'passed', 'component': component, 'componentBytes': (artifact / 'component.wasm').stat().st_size,
              'profile': profile, 'native': {path.name: identity(path) for path in (cli, binary, signer)},
              'cases': rows, 'permittedContacts': allowed.events.count('connected'), 'alternateContacts': len(alternate.events),
              'maximumTransferBytes': transfer_bytes, 'cleanShutdown': True, **observations}
    record['publication'] = publication
    write_json(output / summary_name, record)
    return record


def execute(artifact, native, output, *, hostname=False, published_mail=False, write_pressure=False,
            recovery_artifact=None, source_resolution=None):
    if not published_mail or write_pressure or recovery_artifact is None:
        return installed_programme(artifact, native, output, hostname=hostname, published_mail=published_mail,
                                   write_pressure=write_pressure, recovery_artifact=recovery_artifact)

    regular = installed_programme(artifact, native, output, hostname=hostname, published_mail=True,
                                  recovery_artifact=recovery_artifact,
                                  summary_name='mail-transfers.json')
    collected = installed_programme(artifact, native, output / 'gc', hostname=hostname, published_mail=True,
                                    recovery_artifact=recovery_artifact, gc_lifetime=True)
    require(regular['component'] == collected['component'] and regular['native'] == collected['native']
            and regular['profile'] == collected['profile'], 'java-mail-same-package-and-runtime')
    installations = {'transfers': regular, 'collection': collected}
    rows = [{**row, 'installation': name, 'publication': result['publication']}
            for name, result in installations.items() for row in result['cases']]
    require(len({row['case'] for row in rows}) == len(rows), 'java-mail-distinct-installation-cases')
    record = {**regular, 'cases': rows,
              'permittedContacts': regular['permittedContacts'] + collected['permittedContacts'],
              'alternateContacts': regular['alternateContacts'] + collected['alternateContacts'],
              'memoryRefusal': collected['memoryRefusal'],
              'installations': {name: {key: result[key] for key in ('publication', 'journal', 'auditObservation',
                                                                     'cleanShutdown', 'foreignRecovery')}
                                for name, result in installations.items()}}
    record.pop('journal')
    record['foreignRecovery'] = {**regular['foreignRecovery'], 'cases': [
        {**row, 'installation': name, 'publication': result['foreignRecovery']['publication']}
        for name, result in installations.items()
        for row in result['foreignRecovery']['cases']]}
    record['auditObservation'] = {key: sum(result['auditObservation'][key] for result in installations.values())
                                  for key in regular['auditObservation']}
    if source_resolution is not None:
        record['sourceResolution'] = source_resolution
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
    from tools.build_observation import build_environment
    from tools.java_standard_http_library import compiler_cache
    from tools.rust_capsule_build import Commands
    commands = Commands(ROOT, fresh(output / 'compiler-commands'), build_environment(output), deadline_seconds=1800)
    cache = compiler_cache(commands, args.wasi_sdk, output, args.read_only_cache)
    app = fixture.project(output / 'project')
    artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                     'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
                     read_only_cache=cache)
    result = execute(artifact, args.native, output / 'node')
    queued = installed_programme(artifact, args.native, output / 'node/queued-reads', queued_reads=True)
    future_project = fixture.project(output / 'future-project', future_deadlines=True)
    future_artifact = build(future_project, output / 'future-authoring', args.native / 'capsule_contracts',
                            args.native / 'package', 'https://github.com/KirilsTurkins/latent-service-fabric',
                            args.wasi_sdk, read_only_cache=cache)
    futures = installed_programme(future_artifact, args.native, output / 'node/future-deadlines', future_deadlines=True)
    stock_deadlines = fixture.stock_future_deadlines()
    installed_programme(future_artifact, args.native, output / 'node/workers-8', worker_capacity=8)
    workers = installed_programme(future_artifact, args.native, output / 'node/workers-16', worker_capacity=16)
    for mode, reference in stock_deadlines['cases'].items():
        programme = workers if mode == 'future-workers' else futures
        signed = next(row for row in programme['cases'] if row['case'] == mode)
        require(signed['result'] == [{'ok': reference['value']}] and signed['peerEvents'] == reference['peerEvents'],
                'java-future-deadline-stock-and-signed-' + mode)
    write_json(output / 'node/stock-future-deadlines.json', stock_deadlines)
    stock_queued = fixture.stock_queued_reads()
    guest_queued = next(row for row in queued['cases'] if row['case'] == 'queued-reads')
    require(guest_queued['result'] == [{'ok': stock_queued['value']}] and
            guest_queued['peerEvents'] == stock_queued['peerEvents'], 'java-queued-readers-stock-and-signed')
    write_json(output / 'node/stock-queued-reads.json', stock_queued)
    named_project = fixture.project(output / 'hostname-project', named=True)
    named_artifact = build(named_project, output / 'hostname-authoring', args.native / 'capsule_contracts', args.native / 'package',
                          'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
                          read_only_cache=cache)
    named = execute(named_artifact, args.native, output / 'node/hostname', hostname=True)
    from tools.java_angus_socket_reference import compare
    mail_project = fixture.project(output / 'mail-project', published_mail=True)
    reference = compare(mail_project, output / 'stock-mail')
    mail = build(mail_project, output / 'mail-authoring', args.native / 'capsule_contracts', args.native / 'package',
                 'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
                 read_only_cache=cache)
    resource = recovery.build_resource(output / 'foreign-resource', commands, args.native, args.wasi_sdk, cache)
    resolution = installed_cost(mail, read_json(output / 'stock-mail/source-resolution.json'))
    mail_result = execute(mail, args.native, output / 'node/mail', published_mail=True, recovery_artifact=resource,
                          source_resolution=resolution)
    pressure = execute(mail, args.native, output / 'node/mail-pressure', published_mail=True,
                       write_pressure=True, recovery_artifact=resource)
    for case, stock in reference['cases'].items():
        check = {'values': result, 'write-deadline': pressure}.get(case, mail_result)
        label = 'values' if case == 'values' else 'mail-' + case
        guest = next(row for row in check['cases'] if row['case'] == label)
        actual = next(iter(guest['result'][0].values()))
        reference_value = stock['value']
        if case == 'cost-gc-scheduled':
            require(guest['cost']['managedHeap'] == fixture.managed_heap_observation(actual)
                    and stock['managedHeap'] == fixture.managed_heap_observation(reference_value),
                    'java-stock-and-signed-managed-heap-measurements')
            actual = actual.partition('|')[0]
            reference_value = reference_value.partition('|')[0]
        require(actual == reference_value and guest['peerEvents'] == stock['events'],
                'java-mail-stock-and-signed-agreement-' + case)
    write_json(output / 'node/published-mail-reference.json', reference)
    write_json(output / 'node/hostname.json', named)
    write_json(output / 'node/stock-hostnames.json', fixture.stock_hostnames())
    factories = fixture.stock_factories()
    factory_rows = {row['case']: row for row in result['cases'] if row['case'] in fixture.FACTORY_EXCHANGES}
    wire = []
    for case, stock_value in factories['results'].items():
        require(factory_rows[case]['result'] == [{'ok': stock_value}], 'java-factory-stock-and-signed-' + case)
        wire.extend(factory_rows[case]['peerEvents'])
    require(wire == factories['peerEvents'], 'java-factory-stock-and-signed-wire')
    write_json(output / 'node/stock-factories.json', factories)
    print(result['status'])


if __name__ == '__main__':
    main()
