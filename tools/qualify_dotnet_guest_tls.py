"""Compare stock .NET and a signed NativeAOT SslStream on direct TLS and STARTTLS."""
import argparse
import hashlib
import ssl
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import guest_tls_socket_node as shared
from tools.dotnet_guest import project
from tools.dotnet_guest.build import build
from tools.dotnet_guest.runtime import SOCKET_PROFILE
from tools.phase2_operator_process import require
from tools.run_oci_registry_tests import tls_certificates
from tools.rust_capsule_node import call
from tools.rust_capsule_project import ROOT, fresh

FIXTURE = ROOT / 'tools/fixtures/dotnet-standard-tls'


def peer_pin(directory, pki):
    der = ssl.PEM_cert_to_DER_cert((pki / 'server.pem').read_text(encoding='ascii'))
    pin = hashlib.sha256(der).hexdigest().upper()
    (directory / 'PeerPin.cs').write_text('namespace StandardNetworking;\ninternal static class PeerPin { '
        'internal const string Sha256 = "' + pin + '"; }\n', encoding='ascii')


def stock(dotnet, work, pki, port):
    path = fresh(work / 'stock')
    peer_pin(path, pki)
    shutil.copyfile(ROOT / 'sdk/dotnet-guest/global.json', path / 'global.json')
    for name in ('Stock.cs', 'Exchange.cs'):
        shutil.copyfile(FIXTURE / name, path / name)
    csproj = path / 'Reference.csproj'
    csproj.write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                      '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType>'
                      '<Nullable>enable</Nullable></PropertyGroup></Project>', encoding='utf-8')
    config = path / 'NuGet.Config'
    config.write_text('<configuration><packageSources><clear/></packageSources></configuration>', encoding='utf-8')
    subprocess.run([dotnet, 'build', csproj, '-c', 'Release', '--configfile', config, '-nodeReuse:false'],
                   cwd=path, check=True, timeout=90)
    program = path / 'bin/Release/net10.0/Reference.dll'
    results = []
    for mode, name, expected in shared.CASES:
        reply = subprocess.run([dotnet, program, mode, '127.0.0.1', name, str(port), pki / 'ca.der'],
                               cwd=path, capture_output=True, text=True, timeout=25, check=True)
        require(reply.stdout.strip() == expected, 'dotnet-stock-tls-' + mode)
        results.append(reply.stdout.strip())
    return results


def signed_case(client, target, i, mode, host, name, port, expected):
    argument = '|'.join((mode, host, name, str(port)))
    row = call(client, target, 'greeting', 'greet', [argument], 'sslstream-' + str(i))
    return row, row.get('exitCode') == 0 and row.get('decoded') == [{'ok': expected}]


def execute(artifact, native, dotnet, pki, output, *, recovery_artifact=None):
    return shared.execute(artifact, native, pki, output, language='dotnet', reference_name='stockDotnet',
                          hostname=False, connect_host='127.0.0.1', recovery_artifact=recovery_artifact,
                          reference=lambda work, port: stock(dotnet, work, pki, port), invoke=signed_case)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery-artifact', type=Path)
    for name in ('output', 'tools', 'dotnet', 'native', 'guest-tls-source'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-standard-sslstream-') as name:
        work = Path(name)
        tls_certificates(work, dns_names=(shared.HOST,))
        app = project.create(work / 'application', 'greeting', name='dotnet-tls-client',
                             runtime_profile=SOCKET_PROFILE, tls_ca=work / 'ca.der')
        peer_pin(app / 'src', work)
        for name in ('Main.cs', 'Exchange.cs'):
            shutil.copyfile(FIXTURE / name, app / 'src' / name)
        artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                         'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools,
                         offline=True, guest_tls_source=args.guest_tls_source)
        execute(artifact, args.native, args.dotnet, work, output / 'node', recovery_artifact=args.recovery_artifact)


if __name__ == '__main__':
    main()
