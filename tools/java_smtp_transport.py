"""Stock and signed public SMTPTransport connection through the guest socket profile."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socketserver
import ssl
import tempfile

from tools import guest_tls_socket_node as shared, java_capsule_build, java_capsule_project
from tools.build_observation import build_environment
from tools.phase2_operator_process import read_json, require, write_json
from tools.qualify_java_angus_reader import captured_jars
from tools.java_standard_http_library import compiler_cache
from tools.run_oci_registry_tests import tls_certificates
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import call
from tools.rust_capsule_project import ROOT, fresh
from tools.sdk_resolution_cost import installed_cost

FIXTURE = ROOT / 'tools/fixtures/java-angus-socket'
DIALOGUE = ('EHLO client.example.test', 'NOOP', 'MAIL FROM:<sender@example.test>',
            'RCPT TO:<receiver@example.test>', 'DATA', 'message-accepted', 'QUIT')
MESSAGE = (b'From: sender@example.test\r\nTo: receiver@example.test\r\n'
           b'Subject: Guest mail\r\nMessage-ID: <guest@example.test>\r\n'
           b'Content-Type: text/plain; charset=us-ascii\r\n\r\nHello\r\n..dot\r\n.\r\n')


class GreetingPeer(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(8)
        self.wfile.write(b'220 mx.test ESMTP\r\n')
        for command in DIALOGUE:
            if command == 'message-accepted':
                actual = self.rfile.read(len(MESSAGE))
                expected = MESSAGE
            else:
                actual = self.rfile.readline(512)
                expected = command.encode('ascii') + b'\r\n'
            if actual != expected:
                self.server.exchanges.append('unexpected-command')
                return
            self.server.exchanges.append(command)
            response = {'EHLO client.example.test': b'250 mx.test', 'DATA': b'354 body',
                        'QUIT': b'221 Bye'}.get(command, b'250 OK')
            self.wfile.write(response + b'\r\n')


def run(args, work: Path, cert: Path, output: Path):
    output = fresh(output)
    project = java_capsule_project.create(work / 'mail', 'greeting', tls_ca=cert)
    descriptor = project / 'capsule-project.json'
    options = {**read_json(descriptor), 'libraryInitialization': 'managed-services-v1'}
    descriptor.write_text(json.dumps(options, indent=2) + '\n', encoding='utf-8')
    root = project / 'src/dev/latent/app'
    shutil.copyfile(FIXTURE / 'MailCapsule.java', root / 'Capsule.java')
    source = root / 'OutsideMail.java'
    shutil.copyfile(FIXTURE / source.name, source)
    commands = Commands(output, fresh(output / 'commands'), build_environment(output),
                        deadline_seconds=450, command_seconds=60)
    jars, classes, cp = captured_jars(project, output, commands, resolution_output=output / 'source-resolution.json')
    commands.run('stock-compile', args.jdk / 'bin/javac', '--release', '25', '-proc:none', '-cp', cp,
                 '-d', classes, source)
    artifact = java_capsule_build.build(project, output / 'authoring', args.native / 'capsule_contracts',
        args.native / 'package', 'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
        read_only_cache=args.read_only_cache, guest_tls_source=args.guest_tls_source)
    cost = installed_cost(artifact, read_json(output / 'source-resolution.json'))
    component_bytes = (artifact / 'component.wasm').stat().st_size

    @contextmanager
    def peer(_):
        with shared.loopback(GreetingPeer) as (port, exchanges):
            yield port, exchanges
            require(exchanges.accepted == 2, 'stock-and-guest-one-smtp-connection-each')

    def stock(directory, port):
        runner = Commands(directory, fresh(directory / 'stock'), build_environment(directory),
                          deadline_seconds=40, command_seconds=30)
        value = runner.run('stock-smtp', args.jdk / 'bin/java', '-cp', str(classes) + os.pathsep + cp,
                           'dev.latent.app.OutsideMail', str(port)).decode().strip()
        require(value == 'delivered', 'java-stock-smtp')
        return {'result': value, 'jars': {key: value['digest'] for key, value in jars.items()}}

    with shared.loopback(GreetingPeer) as (alternate, denied):
        def signed(client, target, i, mode, host, name, port, expected):
            rejected = mode == 'smtp-denied'
            selected = alternate if rejected else port
            row = call(client, target, 'greeting', 'greet', [str(selected)], 'java-mail-' + str(i))
            if rejected:
                return row, row.get('decoded') == [{'err': expected}] and denied.accepted == 0
            return row, row['exitCode'] == 0 and row.get('decoded') == [{'ok': expected}]

        result = shared.execute(artifact, args.native, work, output / 'node', language='java',
            reference_name='jdk25', reference=stock, invoke=signed, hostname=True, connect_host='127.0.0.1',
            cases=(('smtp-denied', 'mx.test', 'permission-denied'), ('smtp-send', 'mx.test', 'delivered')),
            peer_factory=peer, expected_exchanges=DIALOGUE)
    require(denied.accepted == 0 and not denied, 'java-smtp-contact-before-authorization')
    write_json(output / 'result.json', {**result, 'protocol': 'SMTP over TCP', 'dialogue': list(DIALOGUE),
                                      'sourceResolution': cost, 'componentBytes': component_bytes,
                                      'deniedContacts': denied.accepted,
                                      'transport': 'org.eclipse.angus.mail.smtp.SMTPTransport'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('output', 'native', 'jdk', 'wasi-sdk', 'guest-tls-source'):
        parser.add_argument('--' + argument, type=Path, required=True)
    parser.add_argument('--read-only-cache', type=Path)
    args = parser.parse_args()
    output = fresh(args.output)
    commands = Commands(ROOT, fresh(output / 'compiler-commands'), build_environment(output), deadline_seconds=900)
    args.read_only_cache = compiler_cache(commands, args.wasi_sdk, output, args.read_only_cache)
    with tempfile.TemporaryDirectory(prefix='lsf-smtp-source-') as name:
        work = Path(name)
        tls_certificates(work, dns_names=(shared.HOST,))
        cert = work / 'ca.der'
        cert.write_bytes(ssl.PEM_cert_to_DER_cert((work / 'ca.pem').read_text()))
        run(args, work, cert, output / 'transport')


if __name__ == '__main__':
    main()
