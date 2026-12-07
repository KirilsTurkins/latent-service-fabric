"""Run the same JSSE and STARTTLS exchanges in a stock JVM and an admitted Java capsule."""
from contextlib import ExitStack, contextmanager
import argparse
from pathlib import Path
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import java_capsule_build, java_capsule_project, qualify_java_standard_socket as sockets
from tools import resource_tenant_node as tenants
from tools.build_process_signals import owned_cancellation
from tools.java_checkpoint_gc_fixture import ACTIVATION, CLOCKS
from tools.java_http_release_preparation import prepare
from tools.java_resource_runtime_node import OPERATIONS, _grant
from tools.phase2_operator_process import read_json, require, stopped_record, write_json
from tools.phase2_operator_scenario import connect, stop
from tools.run_oci_registry_tests import tls_certificates
from tools.rust_capsule_node import AuditPageRecordingClient, call, delete_all, deploy
from tools.rust_capsule_project import ROOT, fresh

HOST = 'mail.capsule.test'
RANDOM = 'latent:random/random@0.1.0'
FIXTURE = ROOT / 'tools/fixtures/java-standard-tls'
CASES = (('direct', HOST, 'TLSv1.3:pong'), ('starttls', HOST, 'TLSv1.2:pong'),
         ('starttls', 'other.capsule.test', 'TLS peer rejected'))


@contextmanager
def peer(pki):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pki / 'server.pem', pki / 'server.key')

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(8)
            try:
                if self.request.recv(1, socket.MSG_PEEK) != b'\x16':
                    plain = self.request.makefile('rb', buffering=0)
                    with plain:
                        if plain.readline(32) != b'STARTTLS\n': return
                    self.request.sendall(b'OK\n')
                with context.wrap_socket(self.request, server_side=True) as channel:
                    with channel.makefile('rb') as incoming:
                        if incoming.readline(32) == b'ping\n':
                            channel.sendall(b'pong\n')
                            self.server.exchanges.append(channel.version())
                    channel.unwrap().close()
            except (ssl.SSLError, ConnectionError):
                pass  # The wrong-name control terminates before application data.

    with socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler) as server:
        server.daemon_threads = True
        server.exchanges = []
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_address[1], server.exchanges
        finally:
            server.shutdown()
            worker.join(5)


def stock_jvm(jdk, work, pki, port):
    classes = work / 'java-classes'
    classes.mkdir()
    subprocess.run([jdk / 'bin/javac', '-d', classes, FIXTURE / 'ClientExchange.java',
                    FIXTURE / 'Reference.java'], check=True, timeout=60, capture_output=True)
    # This is a public test CA. The stock JVM uses the same trust anchor and a
    # process-local hosts file for the endpoint that the node resolves by grant.
    store = work / 'public-trust.p12'
    subprocess.run([jdk / 'bin/keytool', '-importcert', '-noprompt', '-alias', 'test-ca', '-file', pki / 'ca.pem',
                    '-keystore', store, '-storetype', 'PKCS12', '-storepass', 'changeit'],
                   check=True, timeout=30, capture_output=True)
    hosts = work / 'hosts'
    hosts.write_text('127.0.0.1 ' + HOST + '\n')
    results = []
    for mode, name, expected in CASES:
        command = [jdk / 'bin/java', '-Djdk.net.hosts.file=' + str(hosts),
                   '-Djavax.net.ssl.trustStore=' + str(store), '-Djavax.net.ssl.trustStorePassword=changeit',
                   '-cp', classes, 'example.tls.Reference', mode, HOST, name, str(port)]
        result = subprocess.run(command, check=True, capture_output=True, timeout=25, text=True)
        require(result.stdout.strip() == expected, 'java-tls-reference-' + mode)
        results.append(result.stdout.strip())
    return results


def execute(artifact, native, jdk, pki, output):
    output = fresh(output)
    component = sockets.identity(artifact / 'component.wasm')
    cli, binary, signer = (native / name for name in ('latent', 'latentd', 'capsule_authoring'))
    with tempfile.TemporaryDirectory(prefix='lsf-admitted-jsse-') as name, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(name)
        port, exchanges = owners.enter_context(peer(pki))
        reference = stock_jvm(jdk, work, pki, port)
        signed = work / 'signed'
        subprocess.run([signer, 'demo-sign-neutral-resources', signed, artifact], check=True,
                       capture_output=True, timeout=90)
        package = signed / 'my-greeting'
        deployment = tenants.scoped_deployment(read_json(package / 'deployment.json'), 'examples')
        manifest = work / 'deployment.json'
        write_json(manifest, deployment)
        service = deployment['spec']['service']
        directory = work / 'node'
        config, endpoint = sockets.installed(directory, signed, binary, port, read_json(artifact / 'capsule.json'),
                                            service, hostname=True, transfer_bytes=16384, tls_peer=HOST)
        client = AuditPageRecordingClient(cli, work, cancel, time.monotonic() + 400,
            evidence=work / 'controls', invocation_timeout_millis=120000, control_timeout_millis=15000)
        node = connect(client, binary, directory, config, 'examples', 0)
        owners.callback(node.close)
        release = client.call('release', 'publish-package', package / 'package', '--evidence', package / 'evidence/index.json',
                              '--operation-id', 'java-jsse-publish', '--expected-generation', '0')
        require(release['data']['release']['digest'] == component, 'java-tls-signed-package')
        publication = release['data']['operation']['publication']['id']
        prepare(client, publication, 'examples', component, output)
        target = deploy(client, manifest, publication)
        target = tenants.install_grants(client, node, manifest, publication, target, list(CLOCKS), 'java', 'examples')
        target = _grant(client, node, manifest, publication, target, 'examples', capability=RANDOM, name='random',
                        profile='system-random-v1', kind='random', operations=('bytes',), service='runtime-host')
        target = _grant(client, node, manifest, publication, target, 'examples', capability=ACTIVATION,
                        name='activation', profile='activation-owned-v1', kind='clock', operations=OPERATIONS,
                        service='activation-host')
        grant_args = sockets.operator_arguments(client, work, node, {**endpoint, 'host': HOST}, publication, service, hostname=True)
        grant = sockets.operator('grant', grant_args)
        target = deploy(client, manifest, publication, grants=[*target['grants'], grant], generation=str(target['generation']))
        rows = []
        for i, (mode, name, expected) in enumerate(CASES):
            arg = '|'.join((mode, HOST, name, str(port)))
            row = call(client, target, 'greeting', 'greet', [arg], 'java-jsse-' + str(i))
            decoded = row.get('decoded')
            write_json(output / ('case-' + str(i) + '.json'), row)
            if expected == 'TLS peer rejected':
                require(decoded and 'SSLHandshakeException' in decoded[0].get('err', ''), 'java-tls-wrong-peer')
            else:
                require(row['exitCode'] == 0 and decoded == [{'ok': expected}], 'java-tls-exchange-' + mode)
            rows.append(expected)
        require(exchanges == ['TLSv1.3', 'TLSv1.2'] * 2, 'java-tls-authenticated-application-records')
        tenants.provider_idle(client, target)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'java-tls-node-shutdown')
    result = {'component': component, 'stockJdk': reference, 'signedComponent': rows}
    write_json(output / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('output', 'native', 'jdk', 'wasi-sdk', 'read-only-cache', 'guest-tls-source'):
        parser.add_argument('--' + argument, type=Path, required=True)
    args = parser.parse_args()
    output = fresh(args.output)
    with tempfile.TemporaryDirectory(prefix='lsf-jsse-source-') as name:
        work = Path(name)
        tls_certificates(work, dns_names=(HOST,))
        cert = work / 'ca.der'
        cert.write_bytes(ssl.PEM_cert_to_DER_cert((work / 'ca.pem').read_text()))
        project = java_capsule_project.create(work / 'project', 'greeting', tls_ca=cert)
        shutil.copyfile(FIXTURE / 'Capsule.java', project / 'src/dev/latent/app/Capsule.java')
        source = project / 'src/example/tls/ClientExchange.java'
        source.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURE / 'ClientExchange.java', source)
        artifact = java_capsule_build.build(project, output / 'authoring', args.native / 'capsule_contracts',
            args.native / 'package', 'https://github.com/KirilsTurkins/latent-service-fabric', args.wasi_sdk,
            read_only_cache=args.read_only_cache, guest_tls_source=args.guest_tls_source)
        execute(artifact, args.native, args.jdk, work, output / 'node')


if __name__ == '__main__':
    main()
