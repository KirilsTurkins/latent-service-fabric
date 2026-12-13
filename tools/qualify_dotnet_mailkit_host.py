"""Run released MailKit with an explicit public guest name through the normal .NET socket profile."""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from threading import Event
import urllib.request
from xml.sax.saxutils import quoteattr

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dotnet_dependency_authoring, dotnet_managed_socket_workload as managed_socket
from tools import dotnet_socket_tenant_recovery as recovery
from tools.sdk_resolution_cost import candidate_cost, installed_cost, timed_resolve
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.c_thread_runtime_node import usage
from tools.dotnet_application_dependencies import resolve
from tools.dotnet_mailkit_message_peer import MESSAGES, message_exchange
from tools.dotnet_guest.build import build
from tools.dotnet_guest.compiler import Compiler
from tools.dotnet_guest.project import create
from tools.dotnet_guest.runtime import ACTIVATION, CLOCK, MANAGED_SOCKET_PROFILE, NONBLOCKING, RANDOM, SOCKET_PROFILE, STREAM, WALL
from tools.go_standard_http_node import audit_cleanup_ready
from tools.installed_smtp_rotation import original_stream_operations
from tools.java_http_release_preparation import prepare as prepare_release
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.sdk_client_residency import ReplyGate, measured_read
from tools.resource_tenant_node import require_denied_before_guest
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision
from tools.rust_capsule_project import ROOT, digest, fresh, read_file
from tools.rust_standard_tcp_node import clock_and_seed_grants, installed, stream_operator

NAME = 'client.capsule.test'
FIXTURE = ROOT / 'tools/fixtures/dotnet-mailkit-host-name'
PACKAGES = {
    'mailkit': ('5.0.0', 'sha256:1807e35af3a3ebe25e28a26c67303fb8d381d8fc9e2c5e9c3eef67db45f1cf99', 6551006),
    'mimekit.core': ('5.0.0', 'sha256:cdb6cb8d07b3f08fc229133eff3159d48489a9320faf28d01ab05c75294cfc28', 8637112),
    'system.formats.asn1': ('10.0.0', 'sha256:2bd2b191aece6d3172789241c8fb5e482cea136e97d002a4940ccfc9c9834a3f', 366629),
}


def acquire(feed, packages):
    for package, (version, identity, size) in PACKAGES.items():
        name = f'{package}.{version}.nupkg'
        if packages is None:
            url = f'https://api.nuget.org/v3-flatcontainer/{package}/{version}/{name}'
            with urllib.request.urlopen(url, timeout=60) as response:
                raw = response.read(size + 1)
        else:
            raw = read_file(packages / name, size)
        require(len(raw) == size and digest(raw) == identity, 'mailkit-original-nuget-' + package)
        (feed / name).write_bytes(raw)


def pack_polling_library(compiler, work, feed, fixture, config):
    directory = fresh(work / 'polling-library')
    project = directory / 'Example.WorkSignals.csproj'
    project.write_bytes(read_file(fixture / project.name))
    (directory / 'WorkSignals.cs').write_bytes(read_file(fixture / 'WorkSignals.cs'))
    compiler.run('pack-polling-library', compiler.dotnet, 'pack', project, '-c', 'Release', '-o', feed,
                 '-p:RestoreConfigFile=' + str(config), '-p:RestorePackagesPath=' + str(work / 'packages'),
                 '-nodeReuse:false')
    package = read_file(feed / 'Example.WorkSignals.1.0.0.nupkg')
    return {'digest': digest(package), 'size': len(package)}


def prepare(work, tools, packages, *, runtime_profile=SOCKET_PROFILE, resolution_output=None):
    app = create(work / 'project', 'greeting', runtime_profile=runtime_profile, guest_host_name=NAME)
    managed = runtime_profile == MANAGED_SOCKET_PROFILE
    managed_fixture = ROOT / 'tools/fixtures/dotnet-managed-socket'
    sources = ([FIXTURE / 'Delivery.cs', FIXTURE / 'MessageDelivery.cs', managed_fixture / 'TimedExchange.cs', managed_fixture / 'ContextExchange.cs',
                managed_fixture / 'PeriodicExchange.cs', managed_fixture / 'WaitExchange.cs',
                managed_fixture / 'AsyncCancellationExchange.cs', managed_fixture / 'HeapExchange.cs',
                managed_fixture / 'EventWaitExchange.cs', managed_fixture / 'SemaphoreExchange.cs', managed_fixture / 'SpinExchange.cs',
                managed_fixture / 'ApmExchange.cs', managed_fixture / 'FlushExchange.cs'] if managed else
               [FIXTURE / name for name in ('Delivery.cs', 'Deadlines.cs', 'MessageDelivery.cs')])
    entry = (managed_fixture if managed else FIXTURE) / 'Main.cs'
    for source in [entry, *sources]:
        (app / 'src' / source.name).write_bytes(read_file(source))
    descriptor = read_json(app / 'capsule-project.json')
    descriptor['limits']['outboundRequests'] = 2
    (app / 'capsule-project.json').write_text(json.dumps(descriptor, indent=2) + '\n', encoding='utf-8')
    feed, stock, logs = (fresh(work / name) for name in ('feed', 'stock', 'logs'))
    acquire(feed, packages)
    (stock / 'global.json').write_bytes(read_file(app / 'global.json'))
    cmds = Commands(stock, logs, build_environment(work))
    compiler = Compiler(tools, cmds, app / 'vendor/lsf', offline=True, captured=True)
    (stock / 'NuGet.Config').write_text('<configuration><packageSources><clear/><add key="reviewed" value=' +
                                         quoteattr(str(feed)) + '/></packageSources></configuration>')
    polling = pack_polling_library(compiler, work, feed, managed_fixture / 'polling', stock / 'NuGet.Config') if managed else None
    for source in sources:
        (stock / source.name).write_bytes(read_file(source))
    if managed:
        (stock / 'Program.cs').write_bytes(read_file(managed_fixture / 'Stock.cs'))
    else:
        (stock / 'Program.cs').write_text(
            'int port = int.Parse(args[0]); string name = args[1];\n'
            'System.Console.WriteLine(args[2] switch { "buffered" => OrdinaryMail.Delivery.ConnectStream(port, name), '
            '"plain" => OrdinaryMail.Delivery.ConnectStream(port, name, false), "deadline" => OrdinaryMail.Deadlines.Read(port), '
            '"write" => OrdinaryMail.Deadlines.Write(port, true), "message" => OrdinaryMail.MessageDelivery.Send(port, name), '
            '"direct" => OrdinaryMail.Delivery.Connect(port, name), _ => throw new System.ArgumentException() });\n')
    (stock / 'Reference.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType><UseAppHost>false</UseAppHost><Nullable>enable</Nullable>'
        '<UseSharedCompilation>false</UseSharedCompilation><NuGetAudit>false</NuGetAudit></PropertyGroup>'
        '<ItemGroup><PackageReference Include="MailKit" Version="[5.0.0]"/>' +
        ('<PackageReference Include="Example.WorkSignals" Version="[1.0.0]"/>' if managed else '') +
        '</ItemGroup></Project>')
    compiler.run('stock-published-mailkit', compiler.dotnet, 'build', stock / 'Reference.csproj', '-c', 'Release',
                 '-p:RestoreConfigFile=' + str(stock / 'NuGet.Config'), '-p:RestorePackagesPath=' + str(work / 'packages'),
                 '-nodeReuse:false')
    compiler.check_unchanged()
    captured = capture_mailkit(app, feed, tools, compiler.dotnet, work / 'mailkit-candidate.json', resolution_output, polling=polling)
    return app, compiler.dotnet, stock / 'bin/Release/net10.0/Reference.dll', captured


def capture_mailkit(app, feed, tools, dotnet, candidate, resolution_output=None, *, polling=None):
    dotnet_dependency_authoring.edit(app, 'add', identity='MailKit', version='5.0.0')
    expected = {name: {'digest': PACKAGES[name][1], 'size': PACKAGES[name][2]} for name in ('mailkit', 'mimekit.core')}
    patterns = set(PACKAGES)
    if polling is not None:
        dotnet_dependency_authoring.edit(app, 'add', identity='Example.WorkSignals', version='1.0.0')
        expected['example.worksignals'] = polling
        patterns.add('example.worksignals')
    lock, elapsed = timed_resolve(resolve, app, candidate, dotnet=dotnet, tools=tools, policy={'sources': [
        {'name': 'released-packages', 'path': str(feed), 'patterns': sorted(patterns)}]})
    captured = {row['metadata']['package']: row['original'] for row in lock['artifacts']}
    require(captured == expected and not lock['transformations'], 'mailkit-immutable-closure')
    dotnet_dependency_authoring.review(app, candidate, digest(read_file(candidate)))
    require(dotnet_dependency_authoring.status(app)['status'] == 'verified', 'mailkit-reviewed-capture')
    if resolution_output is not None:
        write_json(resolution_output, candidate_cost(candidate, elapsed))
    return captured


def exchange(listener):
    require(select.select([listener], [], [], 12)[0] == [listener], 'mailkit-smtp-contact')
    connection, _ = listener.accept()
    commands = []
    with connection, connection.makefile('rb') as wire:
        connection.settimeout(8)
        connection.sendall(b'220 mx.example.test ESMTP\r\n')
        for command, reply in (('EHLO ' + NAME, b'250 mx.example.test\r\n'),
                               ('NOOP', b'250 OK\r\n'), ('QUIT', b'221 Bye\r\n')):
            line = wire.readline(512)
            require(line == command.encode('ascii') + b'\r\n', 'mailkit-smtp-command')
            commands.append(command)
            connection.sendall(reply)
    return commands


def deadline_exchange(listener):
    require(select.select([listener], [], [], 12)[0] == [listener], 'networkstream-deadline-contact')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(8)
        require(connection.recv(1) == b'R', 'networkstream-read-start')
        require(not select.select([connection], [], [], 0.075)[0], 'networkstream-long-read-waits-for-peer')
        connection.sendall(b'G')
        started = time.monotonic()
        require(connection.recv(1) == b'T', 'networkstream-read-expired')
        elapsed = time.monotonic() - started
        require(0.10 <= elapsed < 8, 'networkstream-finite-wait')
        connection.sendall(b'P')
        require(connection.recv(1) == b'U', 'networkstream-recovered')
        connection.sendall(b'I')
    return {'request': 'RTU', 'reply': 'GPI', 'elapsedSeconds': elapsed}


def configure_receiver(listener, *, write_pressure):
    # Bound queued payload on loopback before the peer can fill the transfer budget.
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 if write_pressure else 4096)
    if write_pressure and sys.platform == 'linux':
        listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1024)


def verify_write_deadline_audit(journal):
    writes = [event for event in journal['events'] if event['operation'] == 'write']
    attempts = [event['sequence'] for event in writes if event['kind'] == 'attempt']
    outcomes = [event for event in writes if event['kind'] == 'outcome']
    require(len(attempts) >= 2 and attempts == [event['attemptSequence'] for event in outcomes]
            and all(int(event['sequence']) > int(event['attemptSequence']) for event in outcomes),
            'networkstream-original-write-attempts-settled')
    require(all(event['result'] == 'AUDIT_OPERATION_RESULT_COMMITTED' and event['reason'] == 'committed'
                for event in outcomes[:-1]), 'networkstream-original-write-prefix-committed')
    last = outcomes[-1]
    result = (last['result'], last['reason'])
    allowed = {('AUDIT_OPERATION_RESULT_COMMITTED', 'committed'): 0,
               ('AUDIT_OPERATION_RESULT_NOT_STARTED', 'not-started'): 0,
               ('AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain'): 1}
    require(result in allowed and journal['scopeUnknownOutcomes'] == allowed[result],
            'networkstream-original-final-write-accounted')
    return allowed[result]


def stalled_write(listener, drain):
    require(select.select([listener], [], [], 12)[0] == [listener], 'networkstream-stalled-contact')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(8)
        require(connection.recv(1) == b'W', 'networkstream-write-start')
        started = time.monotonic()
        connection.sendall(b'G')
        require(connection.recv(1) == bytes([0]), 'networkstream-write-prefix')
        require(drain.wait(10), 'networkstream-write-terminal-before-drain')
        elapsed = time.monotonic() - started
        count = 1
        window = 16 * 1024
        pattern = bytes((offset ^ (offset >> 8)) & 255 for offset in range(window))
        while chunk := connection.recv(window - count % window):
            index, offset = divmod(count, window)
            expected = pattern[offset:offset + len(chunk)]
            if offset == 0:
                expected = bytes([index]) + expected[1:]
            require(chunk == expected, 'networkstream-ordered-write-prefix')
            count += len(chunk)
            require(count < 256 * window, 'networkstream-write-prefix-bound')
    require(0.15 <= elapsed < 10, 'networkstream-finite-write-wait')
    return {'prefixBytes': count, 'elapsedSeconds': elapsed}


def stock_exchange(dotnet, binary):
    results = {}
    for mode in ('direct', 'buffered', 'plain', 'deadline', 'write', *MESSAGES):
        with socket.create_server(('127.0.0.1', 0), backlog=3) as listener, ThreadPoolExecutor(1) as peer:
            configure_receiver(listener, write_pressure=True)
            drain = Event()
            exchange_result = (peer.submit(message_exchange, listener, mode, NAME) if mode in MESSAGES else
                               peer.submit(stalled_write, listener, drain) if mode == 'write' else
                               peer.submit(deadline_exchange if mode == 'deadline' else exchange, listener))
            try:
                value = subprocess.check_output([dotnet, binary, str(listener.getsockname()[1]), NAME,
                                                 'message' if mode in MESSAGES else mode],
                                                text=True, timeout=20).strip()
            finally:
                drain.set()
            expected = {'deadline': 'finite read timed out and recovered', 'write': 'finite write timed out', **MESSAGES}.get(mode, 'accepted NOOP and QUIT')
            require(value == expected, 'mailkit-stock-result-' + mode)
            results[mode] = {'result': value, 'observation' if mode in ('deadline', 'write') or mode in MESSAGES else 'commands': exchange_result.result(timeout=12)}
    require(results['direct'] == results['buffered'] == results['plain'], 'mailkit-stock-stream-commands')
    return dict(results['buffered'], entryPoints=results)


def audit_counts(node_usage):
    return {key: int(node_usage['counters'][key]) for key in
            ('audit_retained_records', 'audit_dropped_observations', 'audit_unavailable_events')}


def managed_failure(future):
    if future is None or not future.done():
        return 'pending'
    error = future.exception()
    if not error:
        return 'finished'
    if str(error) in ('managed-socket-timer-contact', 'managed-socket-start', 'managed-socket-callback',
                      'managed-socket-task-resumed', 'managed-socket-single-callback-eof') or re.fullmatch(
            r'managed-socket-finite-cancellation-ms-[0-9]{1,9}', str(error)):
        return str(error)
    return 'timeout' if isinstance(error, TimeoutError) else 'failed'


def run(artifact, native, output, stock, *, managed=False, recovery_artifact=None):
    if recovery_artifact is not None and not managed:
        raise ValueError('The resource recovery workload requires the managed TCP profile')
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    imports = read_json(artifact / 'capsule.json')['imports']
    declarations = {CLOCK, NONBLOCKING, RANDOM, STREAM}
    if managed:
        declarations.update((ACTIVATION, WALL))
    require(len(imports) == len(declarations) and {row['contract'] for row in imports} == declarations
            and all(row['optional'] is False for row in imports), 'mailkit-closed-surface')
    passports = {key: read_json(artifact / (key + '-framework.json')) for key in ('network-properties', 'dns-host-name')}
    require(all(row['selection']['guestHostName'] == NAME for row in passports.values()), 'mailkit-framework-host-name')
    rows = []
    uncertain_writes = 0
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='mailkit-signed-')))
        signed = work / 'signed'
        signing = (['fixture-sign-client-and-recovery', signed, artifact, recovery_artifact] if recovery_artifact
                   else ['demo-sign', signed, artifact])
        subprocess.run([native / 'capsule_authoring', *signing], check=True, capture_output=True, timeout=90)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=3)) for _ in range(2)]
        configure_receiver(peers[0], write_pressure=not managed)
        endpoints = [{'host': '127.0.0.1', 'port': peer.getsockname()[1], 'transport': 'tcp'} for peer in peers]
        config = installed(work / 'node', signed, native, endpoints, service, language='dotnet',
                           nonblocking=True, maximum_transfer_bytes=65536, managed_tasks=managed, track_sessions=True,
                           configure_secondary=recovery.configure if recovery_artifact else None)
        if managed:
            journal_capacity = read_json(config)['audit']['records']
        client = RecordingClient(native / 'latent', work, owners.enter_context(owned_cancellation()),
            time.monotonic() + 300, evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        package = signed / manifest['metadata']['name']
        result = client.call('release', 'publish-package', package / 'package', '--evidence', package / 'evidence/index.json',
                             '--operation-id', 'mailkit-publish', '--expected-generation', '0')
        publication = result['data']['operation']['publication']['id']
        require(result['outcomeKnown'] and result['data']['release']['digest'] == component['sha256'], 'mailkit-signed-source')
        preparation = prepare_release(client, publication, 'examples', component['sha256'], output)
        secondary = None
        if recovery_artifact is not None:
            secondary = recovery.ManagedResource(client, node, work, output, signed, recovery_artifact,
                                                 {'component': component['sha256'], 'publication': publication}, peers)
        clock, seed = clock_and_seed_grants(client, node, publication, service, clock_policy='mailkit-clock')
        operator = stream_operator(work, client, node, native, service, publication, endpoints[0],
                                   'mailkit-destination', nonblocking=True, byte_ceiling=65536)
        required = [clock, seed]
        if managed:
            wall, activation = managed_socket.grants(client, node, publication, service)
            required.extend((wall, activation))
        target = deploy(client, artifact / 'deployment.json', publication, grants=required)
        missing = call(client, target, 'greeting', 'greet', [str(endpoints[0]['port'])], 'mailkit-missing')
        require_denied_before_guest(missing)
        require(not select.select(peers, [], [], 0)[0], 'mailkit-no-missing-grant-contact')
        if managed:
            target = deploy(client, artifact / 'deployment.json', publication, generation=target['generation'],
                            grants=[clock, seed, wall, operator.grant()])
            missing_activation = call(client, target, 'greeting', 'greet', [f"rearm:{endpoints[0]['port']}"],
                                      'managed-socket-missing-activation')
            require_denied_before_guest(missing_activation)
            require(not select.select(peers, [], [], 0)[0], 'managed-socket-no-missing-activation-contact')
        target = deploy(client, artifact / 'deployment.json', publication, generation=target['generation'],
                        grants=[*required, operator.grant()])
        revision = selected_revision(client, target)
        if managed:
            scenarios = managed_socket.scenarios(endpoints[0]['port'], endpoints[1]['port'], stock)
        else:
            scenarios = (('identity', 'identity', NAME), ('construct', 'construct', NAME),
                                          ('allowed', 'stream:' + str(endpoints[0]['port']), NAME + ' ' + stock['result']),
                                          ('unbuffered', 'plain:' + str(endpoints[0]['port']), NAME + ' ' + stock['result']),
                                          ('deadline', 'deadline:' + str(endpoints[0]['port']), NAME + ' ' + stock['entryPoints']['deadline']['result']),
                                          ('write-deadline', 'write:' + str(endpoints[0]['port']), NAME + ' ' + stock['entryPoints']['write']['result']),
                                          *((case, 'message:' + str(endpoints[0]['port']), NAME + ' ' + answer) for case, answer in MESSAGES.items()),
                                          ('alternate', 'message:' + str(endpoints[1]['port']), None),
                                          ('fresh', 'stream:' + str(endpoints[0]['port']), NAME + ' ' + stock['result']))
        for label, argument, expected in scenarios:
            measure = label in managed_socket.FLUSHES if managed else label == 'message-accepted'
            gate = ReplyGate() if measure else None
            measurement = None
            started_millis = time.time_ns() // 1_000_000
            with ThreadPoolExecutor(1) as worker:
                future = None
                drain = Event()
                if managed and label == 'apm':
                    future = worker.submit(managed_socket.apm_peer, peers[0])
                elif managed and label in managed_socket.MODES:
                    future = worker.submit(managed_socket.observe_peer, peers[0], label, gate)
                elif label in MESSAGES:
                    future = worker.submit(message_exchange, peers[0], label, NAME, gate=gate)
                elif label == 'write-deadline':
                    future = worker.submit(stalled_write, peers[0], drain)
                elif label == 'deadline':
                    future = worker.submit(deadline_exchange, peers[0])
                elif label in ('allowed', 'unbuffered', 'fresh', 'smtp-host'):
                    future = worker.submit(exchange, peers[0])
                try:
                    key = 'mailkit-' + label
                    if gate is None:
                        row = call(client, target, 'greeting', 'greet', [argument], key)
                    else:
                        row, measurement = measured_read(client, target, argument, key, probe, gate)
                finally:
                    drain.set()
                write_json(output / (label + '-invocation.json'), row)
                require(row['processReaped'] and row['response']['outcomeKnown'] and row['response']['data']['resolvedRevision'] == revision,
                        'mailkit-terminal-' + label)
                if row['exitCode'] == 4:
                    from tools.capsule_invocation_diagnostics import capture
                    capture(client, row, destination=output / (label + '-diagnostic.json'))
                if expected is not None:
                    if row['exitCode'] != 0 or row['decoded'] != [{'ok': expected}]:
                        category = 'unexpected-result'
                        if row['exitCode'] != 0:
                            category = 'exit-' + str(row['exitCode'])
                            error = row['decoded'][0].get('err') if row['decoded'] else None
                            if isinstance(error, str) and re.fullmatch(r'[A-Za-z0-9]{1,64}Exception', error):
                                category += '-' + error
                            requests = row['response']['data']['consumption']['outboundRequests']
                            category += '-requests-' + str(int(requests))
                            if future is not None:
                                category += '-peer-' + ('pending' if not future.done() else
                                                        'failed' if future.exception() else 'finished')
                            try:
                                if managed:
                                    snapshot = usage(client, target, idle=False)['nodeUsage']
                                    print('Managed peer', managed_failure(future),
                                          json.dumps(audit_counts(snapshot)), flush=True)
                                journal = original_stream_operations(client, key, started_millis,
                                                                     time.time_ns() // 1_000_000, page_size=64)
                                print('MailKit final operations', json.dumps(journal['events'][-6:]), flush=True)
                            except (KeyError, ValueError, RuntimeError, TimeoutError):
                                category += '-journal-unavailable'
                        elif label == 'reply-lost' and row['decoded'] in ([{'ok': 'IOException'}], [{'ok': NAME + ' IOException'}]):
                            category = 'io-exception'
                        require(False, 'mailkit-result-' + label + '-' + category)
                else:
                    require(row['exitCode'] == 3 and len(row['decoded']) == 1 and 'err' in row['decoded'][0], 'mailkit-denied-alternate')
                peer_result = future.result(timeout=12) if future else None
            commands = peer_result if isinstance(peer_result, list) else []
            if label == 'apm':
                require(peer_result == stock['entryPoints'][label]['observation'], 'managed-APM-reference-wire')
            if label in MESSAGES:
                require(peer_result == stock['entryPoints'][label]['observation'], 'mailkit-stock-signed-message-' + label)
            if managed and label in managed_socket.MODES:
                reference = stock['entryPoints'][label]['observation']
                require(all(peer_result[k] == reference[k] for k in ('request', 'reply')), 'managed-socket-reference-wire')
            if label == 'deadline':
                reference = stock['entryPoints']['deadline']['observation']
                require(all(peer_result[k] == reference[k] for k in ('request', 'reply')), 'networkstream-reference-exchange')
            require(not select.select(peers, [], [], 0)[0] and (not commands or commands == stock['commands']), 'mailkit-original-peer')
            current = usage(client, target, idle=True)['nodeUsage']
            consumption = row['response']['data']['consumption']
            require(int(current['streamQuarantinedConnections']) == int(current['counters']['stream_owners']) == 0,
                    'mailkit-original-owners-retired')
            require(int(consumption['outboundRequests']) == int(peer_result is not None), 'mailkit-original-outbound-' + label)
            rows.append({'case': label, 'value': row['decoded'], 'commands': commands, 'outboundRequests': consumption['outboundRequests'],
                         'cpuFuel': int(consumption['cpuFuel']), 'peakGuestBytes': int(consumption['peakMemoryBytes']),
                         'streamOwnersAfter': current['counters']['stream_owners'], 'quarantinedAfter': current['streamQuarantinedConnections']})
            if managed:
                rows[-1]['auditCounts'] = audit_counts(current)
            if measurement is not None:
                rows[-1]['nodeProcessTree'] = measurement
            if label in ('deadline', 'write-deadline', 'apm') or label in MESSAGES or managed and label in managed_socket.MODES:
                rows[-1]['peer'] = peer_result
            if label == 'write-deadline':
                journal = original_stream_operations(client, 'mailkit-write-deadline', started_millis,
                                                     time.time_ns() // 1_000_000, operations=('write',), page_size=64)
                uncertain_writes = verify_write_deadline_audit(journal)
                rows[-1]['writeAudit'] = journal
            if secondary is not None and label in ('wait-timeout', 'wait-cancel', *managed_socket.FLUSHES, *managed_socket.ASYNC_CANCELLATION,
                                                    *managed_socket.HEAP_CAPTURES, *managed_socket.EVENT_WAITS,
                                                    *managed_socket.SEMAPHORE_WAITS, *managed_socket.SPIN_WAITS):
                secondary.run(peers, 'after-original-' + label, 'fresh')
            if managed and label == 'heap-held':
                limit = 2 * 1024 * 1024
                limited = call(client, target, 'greeting', 'greet', [argument], 'mailkit-heap-limited', memory=limit)
                write_json(output / 'heap-limited-invocation.json', limited)
                response = limited['response']
                spent = response['data']['consumption']
                require(limited['processReaped'] and limited['exitCode'] == 4 and response['outcomeKnown']
                        and response['error']['code'] == 'resource-exhausted'
                        and int(spent['peakMemoryBytes']) <= limit and int(spent['outboundRequests']) == 0
                        and not select.select(peers, [], [], 0)[0], 'managed-heap-lower-original-memory')
                retired = usage(client, target, idle=True)['nodeUsage']
                require(not retired['unavailable'] and int(retired['counters']['stream_owners']) == 0
                        and int(retired['streamQuarantinedConnections']) == 0, 'managed-heap-lower-memory-retirement')
                memory_refusal = {'requestedBytes': limit, 'deploymentBytes': target['budget']['memoryBytes'],
                                  'error': response['error']['code'], 'consumption': spent, 'peerContacts': 0,
                                  'streamOwnersAfter': 0, 'quarantinedAfter': 0}
                if secondary is not None:
                    secondary.run(peers, 'after-original-heap-refusal', 'fresh')
            if secondary is not None and label == 'context':
                secondary.run(peers, 'after-original-callback', 'parallel')
                secondary.run(peers, 'trap-before-fresh-mail', 'trap')
        operator.revoke()
        revoked = call(client, target, 'greeting', 'greet', [str(endpoints[0]['port'])], 'mailkit-revoked')
        require_denied_before_guest(revoked)
        require(not select.select(peers, [], [], 0)[0], 'mailkit-no-revoked-contact')
        foreign = None
        if secondary is not None:
            secondary.run(peers, 'after-original-revocation', 'clear')
            secondary.run(peers, 'fresh-after-disposed-timer', 'fresh')
            foreign = secondary.finish()
        audit_cleanup_ready(client, expected_unknown_outcomes=uncertain_writes)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'mailkit-clean-shutdown')
    result = {'component': component['sha256'], 'componentBytes': component['bytes'], 'publication': publication,
              'preparation': preparation, 'frameworks': passports, 'signed': rows, 'missingGrant': 'permission-denied',
              'revokedGrant': 'permission-denied', 'cleanShutdown': True}
    if probe is not None:
        result['nodeExecutable'] = probe.identity['executableSha256']
    if foreign is not None:
        result['foreignRecovery'] = foreign
    if managed:
        result.update(missingActivationGrant='permission-denied', memoryRefusal=memory_refusal, runtimeProfile=MANAGED_SOCKET_PROFILE,
                      surface=sorted(declarations), journalCapacity=journal_capacity)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('tools', 'native', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--packages', type=Path, help='Directory containing the three original, digest-pinned NuGet packages')
    parser.add_argument('--managed', action='store_true', help='Qualify ordinary CLR cancellation on the original TCP stream')
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-published-mailkit-') as tmp:
        profile = MANAGED_SOCKET_PROFILE if args.managed else SOCKET_PROFILE
        resolution = Path(tmp) / 'source-resolution.json'
        app, dotnet, binary, packages = prepare(Path(tmp), args.tools, args.packages, runtime_profile=profile,
                                               resolution_output=resolution)
        stock = (managed_socket.reference(dotnet, binary, NAME, exchange) if args.managed else
                 stock_exchange(dotnet, binary))
        artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                         'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools, offline=True)
        secondary = recovery.build_resource(output / 'foreign-resource', args.tools, args.native) if args.managed else None
        result = run(artifact, args.native, output, stock, managed=args.managed, recovery_artifact=secondary)
        result['sourceResolution'] = installed_cost(artifact, read_json(resolution))
    write_json(output / 'qualification.json', dict(result, packages=packages, stock=stock))
    print(f'Passed {profile} stock and signed workload, grant lifecycle and physical owner cleanup.')


if __name__ == '__main__':
    main()
