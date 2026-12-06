"""Run released MailKit with an explicit public guest name through the normal .NET socket profile."""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from xml.sax.saxutils import quoteattr

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dotnet_dependency_authoring
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.c_thread_runtime_node import usage
from tools.dotnet_application_dependencies import resolve
from tools.dotnet_guest.build import build
from tools.dotnet_guest.compiler import Compiler
from tools.dotnet_guest.project import create
from tools.dotnet_guest.runtime import CLOCK, NONBLOCKING, RANDOM, SOCKET_PROFILE, STREAM
from tools.go_standard_http_node import audit_cleanup_ready
from tools.java_http_release_preparation import prepare as prepare_release
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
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


def prepare(work, tools, packages):
    app = create(work / 'project', 'greeting', runtime_profile=SOCKET_PROFILE, guest_host_name=NAME)
    for name in ('Main.cs', 'Delivery.cs'):
        (app / 'src' / name).write_bytes(read_file(FIXTURE / name))
    descriptor = read_json(app / 'capsule-project.json')
    descriptor['limits']['outboundRequests'] = 2
    (app / 'capsule-project.json').write_text(json.dumps(descriptor, indent=2) + '\n', encoding='utf-8')
    feed, stock, logs = (fresh(work / name) for name in ('feed', 'stock', 'logs'))
    acquire(feed, packages)
    cmds = Commands(stock, logs, build_environment(work))
    compiler = Compiler(tools, cmds, app / 'vendor/lsf', offline=True, captured=True)
    (stock / 'global.json').write_bytes(read_file(app / 'global.json'))
    (stock / 'NuGet.Config').write_text('<configuration><packageSources><clear/><add key="reviewed" value=' +
                                         quoteattr(str(feed)) + '/></packageSources></configuration>')
    (stock / 'Delivery.cs').write_bytes(read_file(FIXTURE / 'Delivery.cs'))
    (stock / 'Program.cs').write_text(
        'int port = int.Parse(args[0]); string name = args[1];\n'
        'System.Console.WriteLine(args[2] == "buffered" ? OrdinaryMail.Delivery.ConnectStream(port, name) : '
        'OrdinaryMail.Delivery.Connect(port, name));\n')
    (stock / 'Reference.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
        '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType><UseAppHost>false</UseAppHost><Nullable>enable</Nullable>'
        '<UseSharedCompilation>false</UseSharedCompilation><NuGetAudit>false</NuGetAudit></PropertyGroup>'
        '<ItemGroup><PackageReference Include="MailKit" Version="[5.0.0]"/></ItemGroup></Project>')
    compiler.run('stock-published-mailkit', compiler.dotnet, 'build', stock / 'Reference.csproj', '-c', 'Release',
                 '-p:RestoreConfigFile=' + str(stock / 'NuGet.Config'), '-p:RestorePackagesPath=' + str(work / 'packages'),
                 '-nodeReuse:false')
    compiler.check_unchanged()
    dotnet_dependency_authoring.edit(app, 'add', identity='MailKit', version='5.0.0')
    candidate = work / 'mailkit-candidate.json'
    lock = resolve(app, candidate, dotnet=compiler.dotnet, tools=tools, policy={'sources': [
        {'name': 'released-packages', 'path': str(feed), 'patterns': sorted(PACKAGES)}]})
    captured = {row['metadata']['package']: row['original'] for row in lock['artifacts']}
    require(captured == {name: {'digest': PACKAGES[name][1], 'size': PACKAGES[name][2]}
                         for name in ('mailkit', 'mimekit.core')} and not lock['transformations'], 'mailkit-immutable-closure')
    dotnet_dependency_authoring.review(app, candidate, digest(read_file(candidate)))
    require(dotnet_dependency_authoring.status(app)['status'] == 'verified', 'mailkit-reviewed-capture')
    return app, compiler.dotnet, stock / 'bin/Release/net10.0/Reference.dll', captured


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


def stock_exchange(dotnet, binary):
    results = {}
    for mode in ('direct', 'buffered'):
        with socket.create_server(('127.0.0.1', 0), backlog=3) as listener, ThreadPoolExecutor(1) as peer:
            exchange_result = peer.submit(exchange, listener)
            value = subprocess.check_output([dotnet, binary, str(listener.getsockname()[1]), NAME, mode],
                                            text=True, timeout=20).strip()
            require(value == 'accepted NOOP and QUIT', 'mailkit-stock-result-' + mode)
            results[mode] = {'result': value, 'commands': exchange_result.result(timeout=12)}
    require(results['direct'] == results['buffered'], 'mailkit-stock-stream-commands')
    return dict(results['buffered'], entryPoints=results)


def run(artifact, native, output, stock):
    component = file_identity(artifact / 'component.wasm')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    imports = read_json(artifact / 'capsule.json')['imports']
    require(len(imports) == 4 and {row['contract'] for row in imports} == {CLOCK, NONBLOCKING, RANDOM, STREAM}
            and all(row['optional'] is False for row in imports), 'mailkit-closed-surface')
    passports = {key: read_json(artifact / (key + '-framework.json')) for key in ('network-properties', 'dns-host-name')}
    require(all(row['selection']['guestHostName'] == NAME for row in passports.values()), 'mailkit-framework-host-name')
    rows = []
    with ExitStack() as owners:
        work = Path(owners.enter_context(tempfile.TemporaryDirectory(prefix='mailkit-signed-')))
        signed = work / 'signed'
        subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact], check=True,
                       capture_output=True, timeout=90)
        peers = [owners.enter_context(socket.create_server(('127.0.0.1', 0), backlog=3)) for _ in range(2)]
        endpoints = [{'host': '127.0.0.1', 'port': peer.getsockname()[1], 'transport': 'tcp'} for peer in peers]
        config = installed(work / 'node', signed, native, endpoints, service, language='dotnet',
                           nonblocking=True, maximum_transfer_bytes=65536)
        client = RecordingClient(native / 'latent', work, owners.enter_context(owned_cancellation()),
            time.monotonic() + 300, evidence=output / 'controls', invocation_timeout_millis=120000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        package = signed / manifest['metadata']['name']
        result = client.call('release', 'publish-package', package / 'package', '--evidence', package / 'evidence/index.json',
                             '--operation-id', 'mailkit-publish', '--expected-generation', '0')
        publication = result['data']['operation']['publication']['id']
        require(result['outcomeKnown'] and result['data']['release']['digest'] == component['sha256'], 'mailkit-signed-source')
        prepare_release(client, publication, 'examples', component['sha256'], output)
        clock, seed = clock_and_seed_grants(client, node, publication, service, clock_policy='mailkit-clock')
        operator = stream_operator(work, client, node, native, service, publication, endpoints[0],
                                   'mailkit-destination', nonblocking=True, byte_ceiling=65536)
        target = deploy(client, artifact / 'deployment.json', publication, grants=[clock, seed])
        missing = call(client, target, 'greeting', 'greet', [str(endpoints[0]['port'])], 'mailkit-missing')
        require_denied_before_guest(missing)
        require(not select.select(peers, [], [], 0)[0], 'mailkit-no-missing-grant-contact')
        target = deploy(client, artifact / 'deployment.json', publication, generation=target['generation'],
                        grants=[clock, seed, operator.grant()])
        revision = selected_revision(client, target)
        for label, argument, expected in (('identity', 'identity', NAME), ('construct', 'construct', NAME),
                                          ('allowed', 'stream:' + str(endpoints[0]['port']), NAME + ' ' + stock['result']),
                                          ('alternate', 'stream:' + str(endpoints[1]['port']), None),
                                          ('fresh', 'stream:' + str(endpoints[0]['port']), NAME + ' ' + stock['result'])):
            with ThreadPoolExecutor(1) as worker:
                future = worker.submit(exchange, peers[0]) if label in ('allowed', 'fresh') else None
                row = call(client, target, 'greeting', 'greet', [argument], 'mailkit-' + label)
                write_json(output / (label + '-invocation.json'), row)
                require(row['processReaped'] and row['response']['outcomeKnown'] and row['response']['data']['resolvedRevision'] == revision,
                        'mailkit-terminal-' + label)
                if row['exitCode'] == 4:
                    from tools.capsule_invocation_diagnostics import capture
                    capture(client, row, destination=output / (label + '-diagnostic.json'))
                if expected is not None:
                    require(row['exitCode'] == 0 and row['decoded'] == [{'ok': expected}], 'mailkit-result-' + label)
                else:
                    require(row['exitCode'] == 3 and len(row['decoded']) == 1 and 'err' in row['decoded'][0], 'mailkit-denied-alternate')
                commands = future.result(timeout=12) if future else []
            require(not select.select(peers, [], [], 0)[0] and (not commands or commands == stock['commands']), 'mailkit-original-peer')
            current = usage(client, target, idle=True)['nodeUsage']
            consumption = row['response']['data']['consumption']
            require(int(current['streamQuarantinedConnections']) == int(current['counters']['stream_owners']) == 0,
                    'mailkit-original-owners-retired')
            require(int(consumption['outboundRequests']) == int(bool(commands)), 'mailkit-original-outbound-' + label)
            rows.append({'case': label, 'value': row['decoded'], 'commands': commands, 'outboundRequests': consumption['outboundRequests'],
                         'streamOwnersAfter': current['counters']['stream_owners'], 'quarantinedAfter': current['streamQuarantinedConnections']})
        operator.revoke()
        revoked = call(client, target, 'greeting', 'greet', [str(endpoints[0]['port'])], 'mailkit-revoked')
        require_denied_before_guest(revoked)
        require(not select.select(peers, [], [], 0)[0], 'mailkit-no-revoked-contact')
        audit_cleanup_ready(client)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'mailkit-clean-shutdown')
    return {'component': component['sha256'], 'frameworks': passports, 'signed': rows, 'missingGrant': 'permission-denied',
            'revokedGrant': 'permission-denied', 'cleanShutdown': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('tools', 'native', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--packages', type=Path, help='Directory containing the three original, digest-pinned NuGet packages')
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-published-mailkit-') as tmp:
        app, dotnet, binary, packages = prepare(Path(tmp), args.tools, args.packages)
        stock = stock_exchange(dotnet, binary)
        artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                         'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools, offline=True)
        result = run(artifact, args.native, output, stock)
    write_json(output / 'qualification.json', dict(result, packages=packages, stock=stock))
    print('Passed the signed MailKit host name, SMTP exchange, grant lifecycle and owner cleanup.')


if __name__ == '__main__':
    main()
