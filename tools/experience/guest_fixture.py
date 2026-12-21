"""Read a stopped disposable Linux workspace. Launch only private, short-lived test nodes."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile

from tools.dev_workflow import build, state, tool_inventory
from tools.dev_workflow.common import encode, require


def private(path, *, folder=False):
    mode = path.lstat()
    kind = stat.S_ISDIR if folder else stat.S_ISREG
    require(kind(mode.st_mode) and mode.st_uid == os.geteuid() and not mode.st_mode & 0o077,
            'private test fixture required')
    return path


def save(path, doc):
    with open(path, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(encode(doc))
    return path


def installed(reply):
    name = reply['workspace']
    require(re.fullmatch(r'test-[a-f0-9]{24}', name), 'disposable workspace required')
    directory = Path.home() / '.lsf-dev/r' / name
    require(directory.resolve() == directory, 'workspace link rejected')
    return private(directory, folder=True)


def binaries(workspace):
    runtime = private(workspace / 'runtime', folder=True)
    release = (runtime / 'current').resolve(strict=True)
    require(release.parent == runtime / 'releases', 'unselected test node')
    for binary in ('latent', 'latentd'):
        path = release / 'bin' / binary
        require(path.resolve() == path and path.is_file() and os.access(path, os.X_OK), 'test binary unavailable')
    return release / 'bin'


def copy_data(origin, target):
    total = 0
    private(origin, folder=True)
    for path in origin.rglob('*'):
        require(not path.is_symlink() and (path.is_file() or path.is_dir()), 'unexpected fixture entry')
        total += path.stat().st_size
        require(total <= 256 * 1024**2, 'oversized guest fixture')
    require(shutil.disk_usage(target.parent).free > total + 128 * 1024**2, 'insufficient guest scratch')
    shutil.copytree(origin, target)


def signed_release(workspace, folder, config, descriptor, source, digest):
    if config['supplyChain']['mode'] == 'enforced':
        # The existing publication owns its grant policies, including clock
        # and entropy bindings. Reuse an identical stopped snapshot for both nodes.
        copy_data(workspace / 'runtime/data', folder / 'snapshot')
        return None
    require(config['supplyChain'] == {'mode': 'trusted-local'} and not config.get('providers')
            and descriptor['tenant'] == 'examples', 'unsupported guest signing profile')
    selection = state.load(workspace, 'tool-selection.json')
    payload = Path(selection['directory'])
    require(payload.is_absolute() and selection['publisherAuthenticated'] is True and
            descriptor['build']['inventory']['sha256'] == selection['inventorySha256'] and
            tool_inventory.check(payload, descriptor, 'linux-x86_64') is not None,
            'test signer identity changed')
    signer, = [tool['path'] for tool in descriptor['build']['tools'] if tool['name'] == 'test-signer']
    signed = folder / 'signed'
    subprocess.run([payload / signer, 'demo-sign', signed, source / descriptor['build']['outputRoot']],
                   check=True, timeout=90, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    release = state.load(signed, 'release-set.json')
    selected, = release['releases']
    require(release['trust'] == 'isolated-short-lived-demo-only' and release['tenant'] == 'examples'
            and selected['componentDigest'] == digest and re.fullmatch('[a-zA-Z0-9._-]+', selected['name'])
            and selected['name'] not in ('.', '..'), 'test publication did not match build')
    config['supplyChain'] = {'mode': 'enforced', 'policyFile': str(signed / 'policy.json')}
    return signed / selected['name']


@contextlib.contextmanager
def prepare(workspace, component):
    import fcntl
    runtime = private(workspace / 'runtime', folder=True)
    with private(runtime / 'run.lock').open('rb') as lock, tempfile.TemporaryDirectory() as parent:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = private(Path(parent), folder=True)
        config = state.load(runtime, 'config/node.json')
        require(config['dataDirectory'] == str(runtime / 'data') and 'state' not in config
                and re.fullmatch(r'127\.0\.0\.1:[1-9][0-9]{0,4}', config['bind'])
                and config['budgetProfile']['mode'] == 'phase3', 'unexpected installed guest fixture')
        saved = state.load(workspace, 'project.json')
        source, receipt = build.accepted(workspace, saved)
        descriptor = saved['descriptor']
        require(receipt['artifacts']['component'] == component and
                state.load(workspace, 'last-deployment.json')['componentDigest'] == component,
                'different guest component')
        bundle = signed_release(workspace, folder, config, descriptor, source, component)
        client = state.load(runtime, 'config/client/client.json')
        require(len(client['profiles']) == 1 and
                client['profiles'][0]['endpoint'] == 'http://' + config['bind'], 'unexpected operator endpoint')
        save(folder / 'client.json', client)
        yield folder, config, bundle, source, descriptor


def request(control, client, *args, data=None, expect='success'):
    result = subprocess.run([control, '--config', client, '--output', 'json', *args], input=data or b'',
                            timeout=130, capture_output=True)
    require(0 < len(result.stdout) <= 1024**2, 'missing or excessive test response')
    doc = json.loads(result.stdout)
    code = {'success': 0, 'not-found': 6, 'declared-error': 3, 'platform-failure': 4}[expect]
    require(doc['category'] == expect and result.returncode == code and doc['outcomeKnown'] is True,
            f'unexpected test {args[0]} outcome {doc["category"]}')
    return doc


def admit(call, bundle, deployment, component):
    published = call('release', 'publish-package', bundle / 'package', '--evidence',
                     bundle / 'evidence/index.json', '--operation-id', 'guest-publish', '--expected-generation', '0')
    publication = published['data']['release']['publication']['id']
    require(deployment['spec']['release'] == component and not deployment['spec']['grants'], 'wrong guest package')
    deployment['spec']['publication'] = publication
    name = deployment['metadata']['name']
    state_version = call('deployment', 'get', name, '--operation-snapshot', expect='not-found')['data']
    require(state_version['deployment'] is None, 'expected a new guest store')
    call('deployment', 'apply', '-', '--expected-generation', '0', '--operation-id', 'guest-apply',
         '--expected-state-version', state_version['stateVersion'], data=encode(deployment))
    return publication


@contextlib.contextmanager
def node(executable, folder, config):
    path = save(folder / 'node.json', dict(config, dataDirectory=str(folder / 'data')))
    with subprocess.Popen([executable, 'serve', '--config', path], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL) as owner:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(owner.stdout, selectors.EVENT_READ)
                require(selector.select(timeout=60), 'guest test node startup timed out')
                first = json.loads(owner.stdout.readline(65536))
                require(first['event'] == 'ready' and first['endpoint'].removeprefix('http://') == config['bind']
                        and first['nodeId'] == config['nodeId'], 'guest test endpoint mismatch')
            yield owner.pid
            require(owner.poll() is None, 'guest node stopped during comparison')
        finally:
            if owner.poll() is None:
                owner.send_signal(signal.SIGTERM)
                try:
                    owner.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    owner.kill()
                    owner.wait()
                    raise
        require(owner.returncode == 0, 'guest test node did not shut down cleanly')
