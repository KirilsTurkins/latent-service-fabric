"""Qualify the same outside NuGet assembly with stock .NET and a signed NativeAOT component."""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from threading import Event
import zipfile

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dotnet_dependency_authoring
from tools.application_dependencies import LOCK
from tools.build_observation import build_environment
from tools.dotnet_application_dependencies import resolve
from tools.dotnet_guest.build import build
from tools.dotnet_guest.compiler import Compiler
from tools.dotnet_guest.project import create
from tools.dotnet_guest.runtime import SOCKET_PROFILE
from tools.dotnet_standard_socket_node import limited_request, run, transfer_reply
from tools.phase2_operator_process import read_json, require, write_json
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, digest, fresh, read_file
from tools.rust_standard_tcp_node import peer_reply

FIXTURE = ROOT / 'tools/fixtures/dotnet-standard-socket'


def prepare(work, tools):
    project = create(work / 'project', 'greeting', runtime_profile=SOCKET_PROFILE)
    (project / 'src/Main.cs').write_bytes(read_file(FIXTURE / 'Main.cs'))
    descriptor = read_json(project / 'capsule-project.json')
    descriptor['limits']['outboundRequests'] = 2
    (project / 'capsule-project.json').write_text(json.dumps(descriptor, indent=2) + '\n')
    outside, library, feed = work / 'outside', work / 'outside/library', work / 'outside/feed'
    native = outside / 'reference'
    for folder in (outside, library, feed, native, work / 'preparation'):
        folder.mkdir(mode=0o700)
    identity = 'Outside.Standard.Tcp.' + secrets.token_hex(8)
    properties = ('<TargetFramework>net10.0</TargetFramework><Nullable>enable</Nullable>'
                  '<UseSharedCompilation>false</UseSharedCompilation><NuGetAudit>false</NuGetAudit>')
    for location in (library, native):
        (location / 'global.json').write_bytes(read_file(project / 'global.json'))
        (location / 'nuget.config').write_text('<configuration><packageSources><clear /></packageSources></configuration>')
    (library / 'Library.cs').write_bytes(read_file(FIXTURE / 'Library.cs'))
    (library / 'Library.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>' + properties
        + '<AssemblyName>' + identity + '</AssemblyName><Version>1.0.0</Version>'
        + '<Description>Ordinary TcpClient dependency</Description></PropertyGroup></Project>')
    cmds = Commands(library, work / 'preparation', build_environment(work))
    compiler = Compiler(tools, cmds, project / 'vendor/lsf', offline=True, captured=True)
    compiler.run('outside-ordinary-tcp', compiler.dotnet, 'build', library / 'Library.csproj', '-c', 'Release',
                 '-p:RestoreConfigFile=' + str(library / 'nuget.config'), '-nodeReuse:false')
    compiler.run('outside-ordinary-nuget', compiler.dotnet, 'pack', library / 'Library.csproj',
                 '-c', 'Release', '--no-build', '--no-restore', '-o', feed)
    package, = feed.glob('*.nupkg')
    assembly = read_file(library / 'bin/Release/net10.0' / (identity + '.dll'))
    with zipfile.ZipFile(package) as archive:
        require(archive.read('lib/net10.0/' + identity + '.dll') == assembly, 'dotnet-tcp-original-nuget-assembly')
    (native / (identity + '.dll')).write_bytes(assembly)
    (native / 'Program.cs').write_bytes(read_file(FIXTURE / 'Reference.cs'))
    (native / 'Reference.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>' + properties
        + '<OutputType>Exe</OutputType><UseAppHost>false</UseAppHost></PropertyGroup><ItemGroup><Reference Include="' + identity
        + '"><HintPath>' + identity + '.dll</HintPath></Reference></ItemGroup></Project>')
    compiler.run('stock-ordinary-tcp', compiler.dotnet, 'build', native / 'Reference.csproj', '-c', 'Release',
                 '-p:RestoreConfigFile=' + str(native / 'nuget.config'), '-nodeReuse:false')
    compiler.check_unchanged()
    dotnet_dependency_authoring.edit(project, 'add', identity=identity, version='1.0.0')
    candidate = work / 'tcp-nuget-candidate.json'
    lock = resolve(project, candidate, dotnet=compiler.dotnet, tools=tools,
        policy={'sources': [{'name': 'outside', 'path': str(feed), 'patterns': [identity]}]})
    selected = [row for row in lock['artifacts'] if row['metadata'].get('package') == identity.lower()]
    original = digest(read_file(package))
    require(len(selected) == 1 and selected[0]['original']['digest'] == original
            and dotnet_dependency_authoring.review(project, candidate, digest(read_file(candidate)))['status'] == 'reviewed'
            and dotnet_dependency_authoring.status(project)['status'] == 'verified', 'dotnet-tcp-original-nuget-capture')
    library.rename(work / 'captured-library')
    feed.rename(work / 'captured-feed')
    require(not library.exists() and not feed.exists(), 'dotnet-tcp-withdrawn-original-feed')
    return project, compiler.dotnet, native / 'bin/Release/net10.0/Reference.dll', {
        'identity': identity, 'assembly': digest(assembly), 'package': original,
        'source': digest(read_file(FIXTURE / 'Library.cs')), 'reviewedLock': digest(read_file(project / LOCK))}


def reference(dotnet, binary):
    result = []
    with socket.create_server(('127.0.0.1', 0)) as listener, ThreadPoolExecutor(max_workers=1) as peer:
        for mode in ('', '', '', 'numeric-connect:', 'address-list:', 'name-connect:'):
            done = Event()
            exchange = peer.submit(peer_reply, [listener], 'echo', done)
            try:
                reply = subprocess.check_output([dotnet, binary, mode + str(listener.getsockname()[1])],
                                                text=True, timeout=8).strip()
            finally:
                done.set()
            require(reply == 'pong', 'dotnet-standard-socket-stock-response')
            result.append({'case': mode.rstrip(':') or 'echo', 'result': reply, 'peer': exchange.result(timeout=8)})
        for mode in ('lookup-literal', 'lookup-localhost'):
            reply = subprocess.check_output([dotnet, binary, mode + ':0'], text=True, timeout=8).strip()
            require(reply == '127.0.0.1', 'dotnet-standard-stock-' + mode)
            result.append({'case': mode, 'result': reply})
        for mode, expected in (('bulk', 'copied 49189'), ('short', 'short frame: 3'), ('limit', 'sent 65537')):
            exchange = (peer.submit(limited_request, [listener], 65537) if mode == 'limit'
                        else peer.submit(transfer_reply, [listener], mode))
            reply = subprocess.check_output([dotnet, binary, mode + ':' + str(listener.getsockname()[1])],
                                            text=True, timeout=8).strip()
            require(reply == expected, 'dotnet-standard-transfer-stock-' + mode)
            result.append({'case': mode, 'result': reply, 'peer': exchange.result(timeout=8)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('tools', 'native', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-dotnet-tcp-package-') as tmp:
        app, dotnet, executable, library = prepare(Path(tmp), args.tools)
        stock = reference(dotnet, executable)
        artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
            'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools, offline=True)
        result = run(artifact, args.native, output)
    write_json(output / 'qualified.json', {**result, 'library': library, 'nativeReference': stock})
    print(f"Passed {len(result['cases'])} signed .NET TCP cases.")


if __name__ == '__main__':
    main()
