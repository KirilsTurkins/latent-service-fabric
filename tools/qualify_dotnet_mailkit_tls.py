"""Send an unchanged MailKit MIME message through stock and signed guest TLS."""
import argparse
from contextlib import contextmanager
import itertools
from pathlib import Path
import shutil
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
from xml.sax.saxutils import quoteattr

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dotnet_mailkit_message_peer as smtp, guest_tls_socket_node as shared
from tools import qualify_dotnet_mailkit_host as mail
from tools.dotnet_guest import project
from tools.dotnet_guest.build import build
from tools.dotnet_guest.runtime import MANAGED_SOCKET_PROFILE
from tools.phase2_operator_process import require, write_json
from tools.qualify_dotnet_guest_tls import signed_case
from tools.run_oci_registry_tests import tls_certificates
from tools.rust_capsule_project import ROOT, fresh

FIXTURE = ROOT / 'tools/fixtures/dotnet-mailkit-tls'
CASES = (('direct', '127.0.0.1', 'accepted queued sdk-1'),
         ('starttls', shared.HOST, 'accepted queued sdk-1'),
         ('starttls', 'other.capsule.test', 'TLS peer rejected'),
         ('direct', '127.0.0.1', 'TLS peer rejected'),
         ('direct', '127.0.0.1', 'accepted queued sdk-1'))


@contextmanager
def peer(pki):
    context, replacement, trusted, alternate = shared.issuer_contexts(pki)
    presented = []

    class Server(socketserver.TCPServer):
        def get_request(self):
            request = super().get_request()
            self.exchanges.accepted += 1
            return request

        def handle_error(self, request, client_address):
            self.errors.append(sys.exc_info()[1])

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            mode, _name, expected = next(self.server.cases)
            connection = self.request
            connection.settimeout(8)
            if mode == 'starttls':
                connection.sendall(b'220 mx.example.test ESMTP\r\n')
                with connection.makefile('rb', buffering=0) as wire:
                    require(wire.readline(512) == ('EHLO ' + mail.NAME + '\r\n').encode('ascii'),
                            'mailkit-starttls-ehlo')
                    connection.sendall(b'250-mx.example.test\r\n250 STARTTLS\r\n')
                    require(wire.readline(512) == b'STARTTLS\r\n', 'mailkit-starttls-command')
                    connection.sendall(b'220 Ready to start TLS\r\n')
            changed = len(presented) % len(CASES) == shared.REPLACEMENT
            selected = replacement if changed else context
            presented.append((alternate if changed else trusted)['leaf'])
            try:
                channel = selected.wrap_socket(connection, server_side=True)
            except (ssl.SSLError, ConnectionError):
                if expected == 'TLS peer rejected':
                    self.server.refused += 1
                    return
                raise
            with channel:
                if expected == 'TLS peer rejected':
                    # A TLS stack can finish its wire handshake before its validation
                    # callback closes the connection. Require zero SMTP application bytes.
                    try:
                        received = channel.recv(1)
                    except (ssl.SSLError, ConnectionResetError, BrokenPipeError):
                        received = b''
                    require(received == b'', 'mailkit-data-after-peer-rejection')
                    self.server.refused += 1
                    return
                version = channel.version()
                outcome = smtp.message_session(channel, 'message-accepted', mail.NAME, greeting=mode == 'direct')
                require(expected == 'accepted queued sdk-1' and outcome['acceptedMessages'] == 1,
                        'mailkit-only-authenticated-delivery')
                self.server.exchanges.append(version)

    with Server(('127.0.0.1', 0), Handler) as server:
        server.cases = itertools.chain(CASES, CASES)
        server.exchanges, server.errors = shared.Exchanges(server.socket), []
        server.exchanges.trust = {'trusted': trusted, 'alternate': alternate, 'presented': presented}
        server.refused = 0
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_address[1], server.exchanges
        finally:
            server.shutdown()
            worker.join(5)
        if server.errors:
            raise server.errors[0]
        require(server.refused == 4, 'mailkit-signed-and-stock-rejected-peer')


def stock(dotnet, work, pki, feed, port):
    path = fresh(work / 'stock')
    shutil.copyfile(ROOT / 'sdk/dotnet-guest/global.json', path / 'global.json')
    for src in (FIXTURE / 'Stock.cs', FIXTURE / 'Delivery.cs', mail.FIXTURE / 'MessageDelivery.cs'):
        shutil.copyfile(src, path / src.name)
    config = path / 'NuGet.Config'
    config.write_text('<configuration><packageSources><clear/><add key="reviewed" value=' +
                      quoteattr(str(feed)) + '/></packageSources></configuration>', encoding='utf-8')
    csproj = path / 'Reference.csproj'
    csproj.write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                      '<TargetFramework>net10.0</TargetFramework><OutputType>Exe</OutputType>'
                      '<Nullable>enable</Nullable></PropertyGroup><ItemGroup>'
                      '<PackageReference Include="MailKit" Version="[5.0.0]"/></ItemGroup></Project>', encoding='utf-8')
    subprocess.run([dotnet, 'build', csproj, '-c', 'Release', '--configfile', config,
                    '-p:RestorePackagesPath=' + str(path / 'packages'), '-p:NuGetAudit=false', '-nodeReuse:false'],
                   cwd=path, check=True, timeout=100)
    program = path / 'bin/Release/net10.0/Reference.dll'
    results = []
    for mode, name, expected in CASES:
        reply = subprocess.run([dotnet, program, mode, '127.0.0.1', name, str(port), pki / 'ca.der'],
                               cwd=path, capture_output=True, text=True, timeout=25, check=True)
        require(reply.stdout.strip() == expected, 'mailkit-stock-secure-smtp-' + mode)
        results.append(reply.stdout.strip())
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery-artifact', type=Path)
    for name in ('output', 'tools', 'dotnet', 'native', 'guest-tls-source'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--packages', type=Path, help='Use previously acquired pinned NuGet packages')
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-standard-mailkit-tls-') as name:
        work = Path(name)
        tls_certificates(work, dns_names=(shared.HOST,))
        app = project.create(work / 'application', 'greeting', name='dotnet-mailkit-tls',
                             runtime_profile=MANAGED_SOCKET_PROFILE, guest_host_name=mail.NAME, tls_ca=work / 'ca.der')
        for src in (FIXTURE / 'Main.cs', FIXTURE / 'Delivery.cs', mail.FIXTURE / 'MessageDelivery.cs'):
            shutil.copyfile(src, app / 'src' / src.name)
        feed = fresh(work / 'feed')
        mail.acquire(feed, args.packages)
        packages = mail.capture_mailkit(app, feed, args.tools, args.dotnet, work / 'mailkit-candidate.json')
        write_json(output / 'verified-nuget.json', packages)
        artifact = build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
                         'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools,
                         offline=True, guest_tls_source=args.guest_tls_source)
        shared.execute(artifact, args.native, work, output / 'node', language='dotnet', reference_name='stockMailKit',
                       hostname=False, connect_host='127.0.0.1', cases=CASES, peer_factory=peer,
                       recovery_artifact=args.recovery_artifact,
                       reference=lambda folder, port: stock(args.dotnet, folder, work, feed, port), invoke=signed_case)


if __name__ == '__main__':
    main()
