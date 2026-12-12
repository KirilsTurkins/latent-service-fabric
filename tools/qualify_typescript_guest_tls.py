"""Compare stock Node and the signed TypeScript capsule on the same TLS peer."""
from pathlib import Path
import argparse
import os
import shutil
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


def stock_node(node, work, pki, port, app):
    # Execute the same captured library and application source in stock Node.
    closure = prepare(app, work, work, 'typescript')
    require(closure is not None, 'typescript-tls-stock-mail-package')
    work = work / 'dependencies/npm'
    program = work / 'exchange.mts'
    shutil.copyfile(FIXTURE / 'exchange.ts', program)
    launcher = work / 'reference.mjs'
    launcher.write_text("import {exchange} from './exchange.mts';\n"
                        "console.log(await exchange(...process.argv.slice(2, 5), Number(process.argv[5])));\n")
    result = []
    for mode, name, expected in shared.CASES:
        reply = subprocess.run([node, launcher, mode, '127.0.0.1', name, str(port)], capture_output=True,
            text=True, timeout=25, check=True, env={**os.environ, 'NODE_EXTRA_CA_CERTS': str(pki / 'ca.pem')})
        require(reply.stdout.strip() == expected, 'typescript-stock-tls-' + mode)
        result.append(reply.stdout.strip())
    return result


def signed_case(client, target, i, mode, host, name, port, expected):
    row = call(client, target, 'tcp-client', 'exchange', [mode, host, name, port], 'node-tls-' + str(i))
    return row, row.get('exitCode') == 0 and row.get('decoded') == [expected]


def execute(artifact, native, node, pki, output, app, *, volatile_installations=False):
    return shared.execute(artifact, native, pki, output, language='typescript', reference_name='stockNode', hostname=False,
        reference=lambda work, port: stock_node(node, work, pki, port, app), invoke=signed_case,
        volatile_installations=volatile_installations)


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
        app = project.create(work / 'application', 'tcp-client', tls_ca=work / 'ca.der')
        capture_nodemailer(app)
        shutil.copyfile(FIXTURE / 'world.wit', app / 'wit/world.wit')
        for name in ('main.ts', 'exchange.ts'):
            shutil.copyfile(FIXTURE / name, app / 'src' / name)
        artifact = build.build(app, output / 'authoring', args.native / 'capsule_contracts', args.native / 'package',
            'https://github.com/KirilsTurkins/latent-service-fabric', tools=args.tools,
            runtime_engine=args.runtime_engine, runtime_engine_receipt=args.runtime_engine_receipt,
            runtime_splicer=args.runtime_splicer, runtime_splicer_receipt=args.runtime_splicer_receipt,
            guest_tls_tools=tls_tools)
        execute(artifact, args.native, args.node, work, output / 'node', app,
                volatile_installations=args.volatile_installations)


if __name__ == '__main__':
    main()
