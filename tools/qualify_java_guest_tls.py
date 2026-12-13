"""Run the same JSSE and STARTTLS exchanges in a stock JVM and an admitted Java capsule."""
import argparse
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import guest_tls_socket_node as shared, java_capsule_build, java_capsule_project
from tools.guest_tls_socket_node import CASES, HOST
from tools.phase2_operator_process import require
from tools.run_oci_registry_tests import tls_certificates
from tools.rust_capsule_node import call
from tools.rust_capsule_project import ROOT, fresh

FIXTURE = ROOT / 'tools/fixtures/java-standard-tls'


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


def signed_case(client, target, i, mode, host, name, port, expected):
    arg = '|'.join((mode, host, name, str(port)))
    row = call(client, target, 'greeting', 'greet', [arg], 'java-jsse-' + str(i))
    decoded = row.get('decoded')
    if expected == 'TLS peer rejected':
        return row, decoded and 'SSLHandshakeException' in decoded[0].get('err', '')
    return row, row['exitCode'] == 0 and decoded == [{'ok': expected}]


def execute(artifact, native, jdk, pki, output, *, recovery_artifact=None):
    return shared.execute(artifact, native, pki, output, language='java', reference_name='stockJdk', hostname=True,
        reference=lambda work, port: stock_jvm(jdk, work, pki, port), invoke=signed_case,
        recovery_artifact=recovery_artifact)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('output', 'native', 'jdk', 'wasi-sdk', 'read-only-cache', 'guest-tls-source'):
        parser.add_argument('--' + argument, type=Path, required=True)
    parser.add_argument('--recovery-artifact', type=Path)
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
        execute(artifact, args.native, args.jdk, work, output / 'node', recovery_artifact=args.recovery_artifact)


if __name__ == '__main__':
    main()
