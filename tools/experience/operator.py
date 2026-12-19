"""Verify, authorize and roll back real case-study packages on a dedicated loopback installation."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time

from tools.dev_workflow.common import require
from . import handoff

ENV = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}


def execute(arguments, *, timeout=120, expect=0):
    result = subprocess.run(arguments, cwd='/', env=ENV, capture_output=True, timeout=timeout)
    if expect is not None:
        require(result.returncode == expect, 'controlled operator step failed ' + str(arguments[0]).split('/')[-1])
    return result


@contextmanager
def ready(installer, where):
    child = subprocess.Popen([*installer, 'run-local', *where], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd='/', env=ENV,
                             start_new_session=True)
    try:
        until = time.monotonic() + 70
        while child.poll() is None and time.monotonic() < until:
            check = execute([*installer, 'readiness', *where], expect=None, timeout=45)
            if not check.returncode:
                status = json.loads(check.stdout)
                if status['authenticated'] and status['activationReady']:
                    yield
                    return
            time.sleep(.2)
        raise ValueError('controlled operator node did not become ready')
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGTERM)
        try:
            child.wait(timeout=45)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise


def invoke(cli, config, expected):
    identity = 'transfer-' + secrets.token_hex(12)
    result = subprocess.run([cli, '--config', config, '--output', 'json', 'invoke',
        '--service', 'examples/market', '--contract', 'examples:greeting/api@1.0.0', '--function', 'greet',
        '--media-type', 'application/vnd.latent.wit-values.v1+json', '--input', '-', '--activation-id', identity],
        cwd='/', env=ENV, input=b'["Sim"]', capture_output=True, timeout=60, check=True)
    response = json.loads(result.stdout)
    require(response['category'] == 'success' and response['data']['activationId'] == identity,
            'operator invocation failed')
    payload = base64.b64decode(response['data']['payload']['data'], validate=True)
    require(json.loads(payload) == [{'ok': expected + ', Sim!'}], 'wrong live revision')


def deploy(app, projects, chosen, incoming, proofs):
    runtime = chosen / 'runtime'
    cli = (runtime / 'current/bin/latent').resolve(strict=True)
    config = runtime / 'config/client/client.json'

    def command(*args, expect=0):
        return app.call(projects, 'delivery', *map(str, args), expect=expect)

    def inputs(name):
        directory = proofs / 'update' if name == 'upgrade' else proofs
        return [incoming / name, '--receipt', incoming / (name + '.json'), '--cli', cli,
                '--policy', proofs / 'policy.json', '--evidence', directory / 'market/evidence']

    def plan(name, revision, *extra):
        command('plan', name, *inputs(revision), '--config', config, '--test-node', chosen, *extra)

    command('verify', *inputs('initial'), expect=2)
    command('plan', 'outside', *inputs('initial'), '--config', config, expect=2)
    target = chosen / 'reviewed.json'
    target.write_bytes((incoming / 'initial/application/deployment.json').read_bytes())
    plan('permissions', 'initial', '--deployment', target)
    different = json.loads(target.read_bytes())
    different['spec']['grants'] = [{'capability': 'invalid'}]
    target.write_bytes(json.dumps(different).encode())
    command('apply', 'permissions', '--apply', expect=5)
    plan('initial', 'initial')
    plan('stale', 'initial')
    initial = command('apply', 'initial', '--apply')
    invoke(cli, config, 'Hello')
    command('apply', 'stale', '--apply', expect=5)
    plan('upgrade', 'upgrade')
    newer = command('apply', 'upgrade', '--apply')
    recovered = command('recover', 'upgrade')
    require(newer['operation'] == recovered['operation'], 'recovery lost the deployment identity')
    invoke(cli, config, 'Welcome')
    command('rollback', 'upgrade', '--to', 'initial', '--as', 'restore')
    restored = command('apply', 'restore', '--apply')
    invoke(cli, config, 'Hello')
    versions = [item['generation'] for item in (initial, newer, restored)]
    require(versions == ['1', '2', '3'] and restored['publication'] == initial['publication']
            and initial['publication'] != newer['publication'], 'rollback did not restore the original publication')
    return {'generations': versions, 'replies': ['Hello', 'Welcome', 'Hello'], 'stalePlan': 'refused',
            'changedGrants': 'refused', 'productionDemo': 'refused'}


def operate(app, projects, incoming, inputs, bootstrap, signer, version):
    chosen = projects.parent / ('test-' + secrets.token_hex(12))
    chosen.mkdir(mode=0o700)
    installer = [sys.executable, '-I', '-B', bootstrap]
    where = ['--directory', chosen / 'runtime']
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    command = [*installer, 'install', *where, '--release-directory', inputs / 'native', '--version', version,
        '--publisher-policy', inputs / 'native-policy.json', '--trusted-root', inputs / 'trusted_root.jsonl',
        '--verifier', inputs / 'gh-linux', '--allow-candidate', '--profile', 'local-experimental-v1',
        '--acknowledge-experimental', '--port', str(port)]
    receipt = json.loads(execute(command, timeout=300).stdout)
    config = chosen / 'runtime/config/node.json'
    client = chosen / 'runtime/config/client/client.json'
    original = (config.read_bytes(), client.read_bytes())
    reopened = json.loads(execute(command).stdout)
    require(reopened['installationId'] == receipt['installationId'] and
            original == (config.read_bytes(), client.read_bytes()), 'installer replaced an existing node')
    proofs = chosen / 'test-signing'
    execute([signer, 'demo-sign-update', proofs, incoming / 'initial/application', incoming / 'upgrade/application'])
    node = json.loads(config.read_bytes())
    require(node['bind'] == '127.0.0.1:' + str(port), 'unexpected listener')
    node['supplyChain'] = {'mode': 'enforced', 'policyFile': str(proofs / 'policy.json')}
    config.write_bytes(json.dumps(node).encode())
    with ready(installer, where):
        result = deploy(app, projects, chosen, incoming, proofs)
    execute([*installer, 'remove', *where])
    execute([*installer, 'purge', *where, '--confirm-installation', receipt['installationId']])
    return result


def run(app, projects):
    received, revisions = handoff.unpack(app, projects, Path('/delivery.tar'), Path('/receipts.json'))
    runtime, = {item['runtime']['manifest'] for item in revisions.values()}
    outcome = operate(app, projects, received, *handoff.tools(app, runtime))
    return {**outcome, 'packages': {key: item['package'] for key, item in revisions.items()}}
