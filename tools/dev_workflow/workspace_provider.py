"""Move one independently compiled C member between two isolated, approved debug workspaces."""
from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path

from . import handoff_files, paths, snapshot, state
from .common import decode, digest, encode, require, sha


def export(source, connection, expected, check):
    from . import compact_package, compact_scratch
    # This directory exists only in the private caller projection. Input roots
    # of the C application itself exclude this additional, immutable output.
    folder = source / 'provider' / 'handoff'
    meta = compact_package.receive(folder, connection, {'build': expected['buildKey'], 'site': None, 'provider': True},
                                   check, reserve=lambda index: compact_scratch.reserve_handoff(source, index))
    require(all(meta['receipt'][key] == expected[key] for key in ('attempt', 'buildKey', 'source', 'recipe', 'artifacts'))
            and meta['package']['componentDigest'] == expected['artifacts']['component'], 'different-provider-output')
    handoff_files.verify_package(folder, meta['files'], 'application/', meta['package'])
    paths.write_new(folder / 'inventory.json', encode(meta))
    return digest(encode(meta))


def transfer(caller, source):
    from . import compact_session as session, foreground
    member = caller.projects.members[caller.member]
    if not member.target or caller.projects.members[member.target].language != 'c':
        return
    other = caller.projects.members[member.target]
    target = type(caller)(caller.root, caller.projects.workspace / other.path, caller.projects.view(other.name),
                          ask=caller.ask, progress=caller.progress, execute=False, projects=caller.projects, member=other.name)
    require(target.installation['backend'] == caller.installation['backend'] and
            target.installation.get('sshDigest') == caller.installation.get('sshDigest'),
            'select the same approved backend for both members')
    target.unchanged = caller.unchanged
    expected = target.run('build')['build']
    with state.lock(target.home):
        data = session.load(target.home)
        require(not data.get('uncertain') and target.item in (data.get('active'), data.get('pending')),
                'provider-replaced-during-review')
        with state.lock(target.ws), foreground.lease(target.connection) as alive:
            def check():
                alive()
                target.check()
                caller.check()
            caller.item['provider'] = export(source, target.connection, expected, check)


def receive(child, source, saved, record, fixture, cli):
    """Check both identities and assemble a local-service attempt without running C in the JS toolkit."""
    from . import build, build_artifacts, build_cache
    descriptor = saved['descriptor']
    folder = source / 'handoff'
    raw = paths.read(folder, 'inventory.json', handoff_files.MAX_INDEX)
    require(fixture.get('providerReceipt') == digest(raw) and descriptor['language'] == 'c'
            and descriptor['inputRoots'] == ['app', 'tests'] and not descriptor.get('dependencyInputs')
            and descriptor['artifacts']['packageRoot'] == 'output/package', 'different-provider-receipt')
    meta = decode(raw)
    receipt = meta['receipt']
    attempt = receipt['attempt']
    require(re.fullmatch('[a-f0-9]{32}', attempt) and receipt['authority'] == 'observed-local-build'
            and receipt['source'] == record['identity'] and receipt['recipe'] == saved['trust']
            and receipt['template'] == descriptor['template'] and receipt['hostAbi'] == descriptor['hostAbi']
            and receipt['target'] == descriptor['build']['target']
            and receipt['packager'] == paths.digest_file(cli.parent, cli.name, 256 * 1024 * 1024)[0]
            and receipt['buildKey'] == build_cache.identity(record, descriptor, saved['trust'],
                                                          receipt['host'], receipt['packager']),
            'provider-source-toolkit-or-recipe-changed')
    if (child / 'last-build.json').exists():
        _, previous = build.accepted(child, saved)
        require(previous == receipt, 'provider-already-selected')
        return receipt
    handoff_files.validate(meta['files'])
    handoff_files.verify_package(folder, meta['files'], 'application/', meta['package'])
    builds = child / 'builds'
    if not builds.exists():
        paths.new_directory(builds)
    target = builds / attempt
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=child) as temporary:
            stage = Path(temporary) / attempt
            paths.new_directory(stage)
            working = stage / 'source'
            paths.new_directory(working)
            for name, row in meta['files'].items():
                require(name.startswith('application/'), 'provider-output-boundary')
                data = paths.read(folder, name)
                require(handoff_files.entry(data) == row, 'provider-output-changed')
                handoff_files.write(working, 'output/' + name[len('application/'):], data)
            build_artifacts.verify_receipt(working, descriptor, receipt)
            packaged = build_artifacts.package(cli, working, descriptor['artifacts'], time.monotonic() + 45,
                                               lambda: None, cached=True)
            require(packaged == receipt['package'], 'different-provider-package')
            state.atomic(working, 'build-receipt.json', receipt)
            state.atomic(stage, 'attempt.json', dict(id=attempt, key=sha(receipt['buildKey']), state='complete',
                                                   source=record['identity'], recipe=saved['trust']))
            paths.publish_directory(stage, target, 'provider-build-changed')
    state.atomic(child, 'last-build.json', {'sourceDirectory': str(target / 'source'), 'receipt': receipt})
    return build.accepted(child, saved)[1]
