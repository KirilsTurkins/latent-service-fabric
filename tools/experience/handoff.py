"""Transfer two tested C packages between independent accounts without sharing a runner home."""
from __future__ import annotations

import hashlib
import json
import tarfile

from tools.dev_workflow.common import digest, require
from . import journey, measure

REVISIONS = ('initial', 'upgrade')


def fingerprint(path):
    with path.open('rb') as raw:
        return {'sha256': hashlib.file_digest(raw, 'sha256').hexdigest(), 'bytes': path.stat().st_size}


def build(app, projects):
    directory = projects / 'market'
    app.call(projects, 'new', 'market', '--lang', 'c')
    history = measure.Project(directory, cases=3)
    workspace = projects.parent
    policy = workspace / 'production-build.json'
    app.call(directory, 'ci', 'review', '--out', str(policy), '--frozen', '--offline')
    protected = policy.read_bytes()
    receipts, packages = {}, {}
    archive = workspace / 'delivery.tar'
    with tarfile.open(archive, 'x:') as stream:
        for index, name in enumerate(REVISIONS):
            output = workspace / name
            args = ['ci', 'build', '--policy', str(policy), '--out', str(output), '--offline', '--frozen']
            if index:
                changes = {'src/main.c', 'tests/cases.toml'}
                for item in changes:
                    file = directory / item
                    file.write_bytes(file.read_bytes().replace(b'Hello, ', b'Welcome, '))
                history.commit('revision', changes)
            else:
                policy.write_bytes(protected + b'\n')
                app.call(directory, *args, expect=2)
                require(not output.exists(), 'unapproved policy produced a transfer')
                policy.write_bytes(protected)
            result = app.call(directory, *args, timeout=900)
            require(result['passed'] and result['stage'] == 'packaged' and result['package'] and
                    result['checks']['status'] == 'passed' and result['checks']['count'] == 3 and
                    result['cacheIdentity'] == result['checks']['selection']['build'] and
                    result['service'] == 'examples/market' and not result['signature'] and not result['publication'],
                    'transfer did not contain exactly the tested package')
            history.capture('ci-' + name)
            receipts[name] = json.loads((output / 'receipt.json').read_bytes())
            packages[name] = result['package']
            for file in sorted((output / 'artifact').rglob('*')):
                require(not file.is_symlink() and (file.is_file() or file.is_dir()), 'irregular CI output')
                if file.is_dir():
                    continue
                require(b'PRIVATE KEY-----' not in file.read_bytes() and
                        file.name not in ('node.json', 'client.json', 'lsf.toml', 'lsf.lock', 'session.json'),
                        'unexpected private or author input')
                stream.add(file, arcname=name + '/' + file.relative_to(output / 'artifact').as_posix(), recursive=False)
    require(len(set(packages.values())) == 2, 'independent revisions have identical packages')
    trusted = workspace / 'receipts.json'
    trusted.write_bytes(json.dumps(receipts).encode())
    journey.stop(app, directory)
    history.capture('ci-removed')
    return {'packages': packages, 'receipts': fingerprint(trusted), 'delivery': fingerprint(archive),
            'project': history.report()}


def unpack(app, projects, archive, trusted):
    received = projects.parent / 'incoming'
    received.mkdir(mode=0o700)
    receipts = json.loads(trusted.read_bytes())
    require(set(receipts) == set(REVISIONS) and archive.stat().st_size <= 96 * 1024**2, 'unexpected transfer')
    with tarfile.open(archive, 'r:') as stream:
        paths = set()
        for member in stream:
            prefix, _, relative = member.name.partition('/')
            require(member.isfile() and prefix in REVISIONS and relative and member.name not in paths
                    and len(paths) < 4096 and 0 <= member.size <= 32 * 1024**2, 'bad application handoff')
            paths.add(member.name)
            stream.extract(member, received, filter='data')
    unsigned = {}
    for name in REVISIONS:
        target = received / name
        receipt = received / (name + '.json')
        receipt.write_bytes(json.dumps(receipts[name]).encode())
        args = ['delivery', 'inspect', str(target), '--receipt']
        if name == 'upgrade':
            app.call(projects, *args, str(received / 'initial.json'), expect=2)
        result = app.call(projects, *args, str(receipt))
        require(result['stage'] == 'verified transfer' and not result['signature'] and
                result['service'] == 'examples/market' and result['checks']['status'] == 'passed' and
                result['package'] == receipts[name]['package']['packageDigest'], 'different transfer received')
        unsigned[name] = result
    return received, unsigned


def tools(app, runtime):
    """Use only the verified recipient selection, never an executable from a transfer."""
    candidates = []
    for path in app.store.glob('distribution-*/verified.json'):
        selected = json.loads(path.read_bytes())
        if (selected['backend'] == 'linux' and selected['sourceCommit'] == app.source
                and selected['releaseManifestSha256'] == runtime and 'c' in selected['bundles']):
            candidates.append((path.parent / 'inputs', selected))
    require(len(candidates) == 1, 'one independently selected C toolkit required')
    inputs, receipt = candidates[0]
    native = inputs / 'native'
    require(digest((native / 'release.json').read_bytes()) == runtime, 'native operator selection changed')
    meta = json.loads((native / 'release.json').read_bytes())
    entry = native / 'lsf-install.pyz'
    require(meta['bootstrap']['name'] == entry.name and digest(entry.read_bytes())[7:] == meta['bootstrap']['sha256']
            and meta['sourceCommit'] == app.source, 'native installer changed')
    manifest = json.loads((inputs / 'c/developer-bundle.json').read_bytes())
    identity = receipt['bundles']['c']
    require(manifest['archive']['sha256'] == identity and manifest['sourceCommit'] == app.source,
            'different application signer inventory')
    name = 'sdk/bin/capsule-test-signer'
    signer = app.store / 'bundles' / identity[7:] / name
    spec, = (f for f in manifest['files'] if f['path'] == name)
    require(spec['executable'] and digest(signer.read_bytes()) == spec['sha256'], 'changed application signer')
    return inputs, entry, signer, meta['version']
