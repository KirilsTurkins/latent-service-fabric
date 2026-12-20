"""Send just a Git bundle, or a Git bundle plus a reviewed offline export, to new accounts."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import socket
import tarfile

from tools.dev_workflow.common import require
from . import invocations, journey, measure


def archive(root, folder, name, transfer=None):
    """The host exports a single regular file from an otherwise private volume."""
    bundle = root / (name + '.bundle')
    measure.git(folder, 'bundle', 'create', str(bundle), 'HEAD', '--branches')
    path = root / (name + '.tar')
    with tarfile.open(path, 'x:') as stream:
        stream.add(bundle, arcname='git.bundle')
        if transfer:
            for file in sorted(transfer.rglob('*')):
                require(not file.is_symlink() and (file.is_file() or file.is_dir()), 'unexpected transfer entry')
                if file.is_file():
                    stream.add(file, arcname='inputs/' + file.relative_to(transfer).as_posix())
    with path.open('rb') as raw:
        return {'sha256': hashlib.file_digest(raw, 'sha256').hexdigest(), 'bytes': path.stat().st_size,
                'repositoryBytes': bundle.stat().st_size}


def prepare(app, folder, language):
    require(os.getuid() == 23001, 'donor requires a clean primary account')
    root = folder.parent
    source = folder / 'hello'
    online = archive(root, source, 'online')
    donor = folder / 'offline input'
    if language != 'c':
        before = measure.blobs(source)
        app.call(source, 'offline', 'pack', '--output', str(donor))
        app.call(source, 'offline', 'verify', '--from', str(donor))
        offline = archive(root, source, 'offline', donor)
        require(before == measure.blobs(source), 'transfer changed the source project')
        return {'online': online, 'offline': offline}
    app.call(folder, 'new', 'supply', '--lang', 'c')
    directory = folder / 'supply'
    history = measure.Project(directory, starter=False)
    include = directory / 'libraries/phrase/greeting.h'
    include.parent.mkdir(parents=True)
    include.write_bytes(b'// SPDX-License-Identifier: MIT\n#include "words.h"\n#define PREFIX WELCOME\n')
    words = include.with_name('words.h')
    words.write_bytes(b'// SPDX-License-Identifier: MIT\n#define WELCOME "Aboard, "\n')
    asset = directory / 'assets/message.txt'
    asset.parent.mkdir()
    asset.write_bytes(b'Local greeting fixture\n')
    manifest = directory / 'lsf.toml'
    manifest.write_bytes(manifest.read_bytes() + b'''
[[resource]]
source = "assets/message.txt"
path = "public/message.txt"
media = "text/plain"
''')
    path = directory / 'src/main.c'
    before = path.read_bytes()
    require(b'"Hello, "' in before, 'C greeting source changed')
    path.write_bytes(b'#include "greeting.h"\n' + before.replace(b'"Hello, "', b'PREFIX'))
    cases = directory / 'tests/cases.toml'
    cases.write_bytes(cases.read_bytes().replace(b'Hello, ', b'Aboard, '))
    history.commit('local-library-source', {'libraries/phrase/greeting.h', 'libraries/phrase/words.h',
                                             'src/main.c', 'tests/cases.toml', 'lsf.toml', 'assets/message.txt'})
    resolve = ['library', 'add', 'phrase', '--path', 'libraries/phrase', '--license', 'MIT']
    app.call(directory, *resolve, approve=(*journey.BUILD, 'resolve'))
    app.call(directory, 'library', 'review')
    words.write_bytes(words.read_bytes() + b'\n')
    app.call(directory, 'library', 'review', '--apply', expect=2)
    words.write_bytes(words.read_bytes()[:-1])
    app.call(directory, *resolve, approve=(*journey.BUILD, 'resolve'))
    app.call(directory, 'library', 'review')
    app.call(directory, 'library', 'review', '--apply')
    history.commit('dependency-selection', {'lsf.lock'})
    invocations.reply(app.call(directory, 'run', 'Sam', approve=journey.TEST), 'Aboard, Sam!')
    require(app.call(directory, 'test', approve=journey.TEST)['passed'], 'local dependency suite failed')
    app.call(directory, 'offline', 'pack', '--output', str(donor), expect=2)
    app.call(directory, 'offline', 'pack', '--output', str(donor), '--include-private')
    app.call(directory, 'offline', 'verify', '--from', str(donor))
    history.capture('packed')
    offline = archive(root, directory, 'offline', donor)
    journey.stop(app, directory)
    return {'online': online, 'offline': offline, 'library': history.report()}


def exercise_repair(app, directory, inputs, restored):
    """Disturb only the received, isolated copies. Leave the authenticated donor transfer intact."""
    command = ('restore', '--offline', '--frozen', '--repair', '--from', str(inputs))
    app.call(directory, 'cache', 'block', '--source', app.source, '--apply')
    app.call(directory, 'inspect', expect=2)
    app.call(directory, 'cache', 'unblock', '--source', app.source, '--apply')
    selected, = app.store.glob('distribution-*')
    binary = selected / 'inputs/frontend/bin/latent-dev'
    bundle = restored['pins']['bundle']
    tools = app.store / 'bundles' / bundle[7:] / 'guest-tools.json'
    for file in (binary, tools):
        require(file.is_file() and not file.is_symlink() and file.stat().st_nlink == 1, 'not a private test copy')
        file.write_bytes(b'damaged')
    app.call(directory, 'inspect', expect=2)
    recovered = app.call(directory, *command)
    require(recovered['identity'] == restored['identity'] and tools.stat().st_size > 7 and
            binary.read_bytes() == b'damaged', 'repair switched pins or overwrote the prior selection')
    status = app.call(directory, 'cache', 'list')
    require(status['retainedDistributions'] == 1 and status['retainedDamagedCopies'] == 1,
            'replacement did not retain the interrupted installation')


def receive(app, folder, mode, language):
    require(os.getuid() == 23002 and mode in ('online', 'offline'), 'separate recipient account required')
    source = Path('/transfer.tar')
    with tarfile.open(source, 'r:') as stream:
        for member in stream:
            require(member.isfile() and (member.name == 'git.bundle' or mode == 'offline'
                    and member.name.startswith('inputs/')), 'unexpected handoff')
            stream.extract(member, folder.parent, filter='data')
    directory = folder / 'received'
    measure.git(folder, 'clone', '--quiet', '--branch', 'main', str(folder.parent / 'git.bundle'), str(directory))
    inputs = folder.parent / 'inputs'
    before = measure.blobs(directory)
    app.call(directory, 'restore', '--offline', '--frozen', expect=2)
    require(not app.store.exists() and measure.blobs(directory) == before, 'failed restore left a workspace')
    if mode == 'online':
        require(not inputs.exists(), 'online receiver inherited donor products')
        restored = app.call(directory, 'restore', '--frozen', approve=('download',))
        require(app.rows[-1]['downloadBytes'] > 0, 'online clone did not fetch its inputs')
        prefix = 'Hello, '
    else:
        require('GH_TOKEN' not in app.env and {name for _, name in socket.if_nameindex()} == {'lo'},
                'offline test host must be disconnected')
        restored = app.call(directory, 'restore', '--offline', '--frozen', '--from', str(inputs))
        if language == 'c':
            require(restored['pins'].get('dependencies') and restored['libraries'] and
                    [r['path'] for r in restored['resources']] == ['public/message.txt'],
                    'missing local library or asset selection')
            exercise_repair(app, directory, inputs, restored)
        prefix = 'Aboard, ' if language == 'c' else 'Hello, '
    require(restored['pins']['language'] == language, 'recipient restored a different language')
    app.call(directory, 'run', '--offline', expect=4)
    result = app.call(directory, 'run', 'Morgan', '--offline', approve=journey.TEST)
    invocations.reply(result, prefix + 'Morgan!')
    require(app.call(directory, 'test', '--offline', approve=journey.TEST)['passed'], 'clone suite failed')
    require(measure.blobs(directory) == before, 'restoration changed the checkout')
    if mode == 'offline':
        require(not any(row['downloadBytes'] for row in app.rows), 'offline receiver fetched a product')
    journey.stop(app, directory)
    return {'mode': mode, 'user': os.getuid(), 'identity': restored['identity'],
            'files': len(before), 'bytes': measure.sizes(before), 'tested': True}
