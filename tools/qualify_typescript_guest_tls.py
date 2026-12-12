"""Compare stock Node and the signed TypeScript capsule on the same TLS peer."""
from pathlib import Path
import argparse
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import guest_tls_socket_node as shared
from tools.application_dependencies import prepare
from tools.qualify_typescript_nodemailer_streams import capture_nodemailer
from tools.phase2_operator_process import require
from tools.run_oci_registry_tests import tls_certificates
from tools.rust_capsule_node import call
from tools.rust_capsule_project import ROOT, fresh
from tools.typescript_guest import build, project

FIXTURE = ROOT / 'tools/fixtures/typescript-standard-tls'


SMTP_REPLY = '250 2.0.0 accepted'
SMTP_CASES = (('smtp', 'mx.test', SMTP_REPLY),)


class MailPeer(socketserver.StreamRequestHandler):
    """A fixed loopback envelope with no authentication, relay or external delivery."""

    timeout = 8

    def handle(self):
        self.server.exchanges.append('smtp-connected')
        self.wfile.write(b'220 mx.test ESMTP\r\n')
        for line in (b'EHLO sender.test', b'MAIL FROM:<a@sender.test>', b'RCPT TO:<b@mx.test>', b'DATA'):
            if self.rfile.readline(128) != line + b'\r\n':
                return
            self.wfile.write(b'354 body\r\n' if line == b'DATA' else b'250 mx.test\r\n')
        message = bytearray()
        while len(message) < 8192:
            line = self.rfile.readline(1001)
            if len(line) > 1000 or not line.endswith(b'\r\n'):
                return
            if line == b'.\r\n':
                headers, _, body = message.partition(b'\r\n\r\n')
                if b'Subject: SDK' not in headers.split(b'\r\n') or body != b'runtime-message\r\n':
                    return
                self.server.exchanges.append('smtp-delivered')
                self.wfile.write(SMTP_REPLY.encode('ascii') + b'\r\n')
                return
            message.extend(line)


def stock_node(node, work, pki, port, app, cases):
    # Execute the same captured library and application source in stock Node.
    closure = prepare(app, work, work, 'typescript')
    require(closure is not None, 'typescript-tls-stock-mail-package')
    work = work / 'dependencies/npm'
    program = work / 'exchange.mts'
    shutil.copyfile(app / 'src/exchange.ts', program)
    launcher = work / 'reference.mjs'
    launcher.write_text("import {exchange} from './exchange.mts';\n"
                        "console.log(await exchange(...process.argv.slice(2, 5), Number(process.argv[5])));\n")
    result = []
    for mode, name, expected in cases:
        reply = subprocess.run([node, launcher, mode, '127.0.0.1', name, str(port)], capture_output=True,
            text=True, timeout=25, check=True, env={**os.environ, 'NODE_EXTRA_CA_CERTS': str(pki / 'ca.pem')})
        require(reply.stdout.strip() == expected, 'typescript-stock-tls-' + mode)
        result.append(reply.stdout.strip())
    return result


def signed_case(client, target, i, mode, host, name, port, expected):
    row = call(client, target, 'tcp-client', 'exchange', [mode, host, name, port], 'node-tls-' + str(i))
    return row, row.get('exitCode') == 0 and row.get('decoded') == [expected]


def execute(artifact, native, node, pki, output, app, *, volatile_installations=False, mail=False,
            recovery_artifact=None):
    cases = SMTP_CASES if mail else shared.CASES
    # Use the same numeric socket target as stock Node. The SMTP library
    # otherwise performs a separate public DNS lookup before opening TCP.
    options = dict(connect_host='127.0.0.1', peer_factory=lambda _: shared.loopback(MailPeer),
                   expected_exchanges=('smtp-connected', 'smtp-delivered')) if mail else {}
    return shared.execute(artifact, native, pki, output, language='typescript', reference_name='stockNode',
        hostname=False, reference=lambda work, port: stock_node(node, work, pki, port, app, cases),
        invoke=signed_case, cases=cases, volatile_installations=volatile_installations,
        recovery_artifact=recovery_artifact, **options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--volatile-installations', action='store_true',
                        help='Use private /dev/shm node directories for protocol checks only. No durability claim.')
    for name in ('output', 'native', 'node', 'tools', 'runtime-engine', 'runtime-engine-receipt',
                 'runtime-splicer', 'runtime-splicer-receipt'):
        parser.add_argument('--' + name, type=Path, required=True)
    tls = parser.add_mutually_exclusive_group(required=True)
    tls.add_argument('--guest-tls-tools', type=Path)
    tls.add_argument('--prepare-with-bindgen', type=Path,
                     help='Acquire the same pinned TLS inputs as the installed SDK, using this wit-bindgen')
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-standard-node-tls-') as name:
        work = Path(name)
        tls_tools = args.guest_tls_tools
        if args.prepare_with_bindgen is not None:
            from tools import dev_typescript_distribution, guest_tls_library
            from tools.build_dev_guest_tools import download
            archive = work / (guest_tls_library.RELEASE + '.tar.bz2')
            download(archive, {'url': guest_tls_library.URL, 'sha256': guest_tls_library.ARCHIVE,
                               'maximum': 6 * 1024 * 1024})
            tls_tools, _pins = dev_typescript_distribution.tls_toolchain(
                work, args.prepare_with_bindgen, download, archive)
        tls_certificates(work, dns_names=(shared.HOST,))
        from tools.typescript_socket_tenant_recovery import build_resource
        recovery = build_resource(output / 'foreign-authoring', work, FIXTURE, args)
        # The published SMTP transport loads the entire mailer. Keep the
        # smaller TLS client and its original execution ceiling independent.
        for source, directory, destination in (
                ('exchange.ts', 'authoring', output / 'node'),
                ('mail.ts', 'mail-authoring', output / 'node/smtp')):
            mail = source == 'mail.ts'
            app = project.create(work / directory, 'tcp-client', tls_ca=work / 'ca.der')
            capture_nodemailer(app)
            shutil.copyfile(FIXTURE / 'world.wit', app / 'wit/world.wit')
            shutil.copyfile(FIXTURE / 'main.ts', app / 'src/main.ts')
            shutil.copyfile(FIXTURE / source, app / 'src/exchange.ts')
            if mail:
                manifest = app / 'capsule-project.json'
                document = json.loads(manifest.read_bytes())
                document['limits']['cpuFuel'] = 10_000_000_000
                manifest.write_text(json.dumps(document, indent=2) + '\n')
            artifact = build.build(app, output / directory, args.native / 'capsule_contracts', args.native / 'package',
                'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools,
                runtime_engine=args.runtime_engine, runtime_engine_receipt=args.runtime_engine_receipt,
                runtime_splicer=args.runtime_splicer, runtime_splicer_receipt=args.runtime_splicer_receipt,
                guest_tls_tools=tls_tools)
            execute(artifact, args.native, args.node, work, destination, app,
                    volatile_installations=args.volatile_installations, mail=mail,
                    recovery_artifact=None if mail else recovery)


if __name__ == '__main__':
    main()
