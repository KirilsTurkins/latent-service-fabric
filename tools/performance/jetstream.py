"""Run a release integration harness against a private, pinned TLS JetStream peer."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile

from tools.dev_packaged_transaction_peer import install
from tools.nats_test_support import Client, event_configuration
from tools.run_oci_registry_tests import tls_certificates

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def peer(archive, directory):
    with archive.open('rb') as source:
        install(directory, source.read(16 * 1024**2 + 1))
    tls_certificates(directory)
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    config = event_configuration(port, directory, str(directory / 'storage'))
    config['host'] = '127.0.0.1'
    path = directory / 'nats.conf'
    path.write_text(json.dumps(config), encoding='ascii')
    with subprocess.Popen([directory / 'nats-server', '-c', path], cwd=directory,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            Client(port, directory / 'ca.pem', token_auth=False).prepare()
            if process.poll() is not None:
                raise RuntimeError('private JetStream process exited')
            yield dict(os.environ, LSF_NATS_TEST_PORT=str(port), LSF_NATS_TEST_TOKEN_AUTH='0',
                       LSF_NATS_TEST_CA=str(directory / 'ca.der'), LSF_NATS_TEST_PEM=str(directory / 'ca.pem'),
                       LSF_NATS_TEST_CONTROL=str(ROOT / 'tools/nats_test_support.py'))
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def run(binary, env, suite):
    pattern = 'benchmark_nats_dispatch' if suite == 'timing' else 'real_nats_'
    command = [binary, pattern, '--ignored', '--nocapture', '--test-threads=1']
    completed = subprocess.run(command, cwd=ROOT, env=env, timeout=300,
                               stdout=subprocess.PIPE, text=True)
    print(completed.stdout, end='')
    completed.check_returncode()
    if 'running 0 tests' in completed.stdout or 'test result: ok.' not in completed.stdout:
        raise RuntimeError('missing trigger integration test')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--suite', choices=('timing', 'recovery'), default='timing')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='lsf-jetstream-') as name:
        with peer(args.archive, Path(name).resolve()) as env:
            print(f"clock_ticks_per_second={os.sysconf('SC_CLK_TCK')}", flush=True)
            run(args.binary.resolve(strict=True), env, args.suite)


if __name__ == '__main__':
    main()
