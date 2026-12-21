"""Copy from an accepted immutable build without compiling, signing or deploying."""
from __future__ import annotations

import base64
import os
from pathlib import Path
import tempfile

from . import (bundle, compact_model as model, compact_session as session, compact_store as store, foreground,
               handoff_files as files, paths, state)
from .common import digest, encode, require, sha


def chunks(index):
    current, room = [], files.CHUNK
    for name, row in sorted(index.items()):
        offset = 0
        while True:
            if not room or len(current) == 128:
                yield current
                current, room = [], files.CHUNK
            length = min(room, row['size'] - offset)
            current.append({'file': name, 'offset': offset, 'size': length})
            offset += length
            room -= length
            if offset == row['size']:
                break
    if current:
        yield current


def receive(directory, connection, selection, check, *, reserve=None):
    def call(**extra):
        check()
        return connection.call('handoff', {'selection': selection, **extra}, timeout=180)

    meta = call()
    index = meta['files']
    files.validate(index)
    if reserve:
        reserve(index)
    data = bytearray()
    for parts in chunks(index):
        result = call(part={'chunks': parts})
        for item, reply in zip(parts, result['chunks'], strict=True):
            raw = base64.b64decode(reply['data'], validate=True)
            require(len(raw) == item['size'] and digest(raw) == reply['sha256'] and
                    item['offset'] == len(data), 'corrupt-handoff-chunk')
            data.extend(raw)
            name = item['file']
            require(name.startswith(('application/', 'site/')), 'unexpected-artifact-root')
            if index[name]['size'] == len(data):
                require(digest(data) == index[name]['sha256'], 'different-handoff-bytes')
                files.write(directory, name, bytes(data))
                data.clear()
    require(not data and call() == meta, 'build-changed-during-copy')
    return meta


def licenses(root, pins, directory):
    slot = root / 'bundles' / sha(pins.bundle)[7:]
    index = bundle.cached(slot)
    require(digest(encode(index)) == pins.manifest, 'different-sdk-manifest')
    by_path = {row['path']: row for row in index['files']}
    entries = {}
    for name in [index['sbom'], *index['licenses']]:
        require(name.startswith('licenses/') or name == 'sbom.spdx.json', 'unexpected-sdk-license-path')
        raw = paths.read(slot, name, files.MAX_ONE)
        info = files.entry(raw)
        require(all(by_path[name][key] == value for key, value in info.items()), 'different-sdk-notices')
        target = 'toolkit/' + name
        entries[target] = info
        files.write(directory, target, raw)
    return entries


def publish(output: Path, root: Path, view, lock, item, connection, check, *, unchecked):
    build = item.get('build') or {}
    selection = {'build': build.get('buildKey'), 'site': item.get('package')}
    tests = item.get('tests') or {'status': 'unverified'}
    if tests.get('revision') != view.identity or tests.get('selection') != selection:
        tests = {'status': 'unverified'}
    require(unchecked or tests.get('status') == 'passed', 'run the full lsf test on this revision first')
    with paths.directory(output.parent), tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staging = Path(temp) / 'transfer'
        paths.new_directory(staging)
        destination = staging / 'artifact'
        paths.new_directory(destination)
        meta = receive(destination, connection, selection, check)
        if selection['build']:
            require(meta['package']['componentDigest'] == build['artifacts']['component'], 'different-compiled-component')
        if selection['site']:
            require(meta['sitePackage']['packageDigest'] == selection['site'], 'different-web-publication')
        index = {**meta['files'], **licenses(root, view.pins, destination)}
        data = {'schemaVersion': files.PROFILE, 'service': view.spec.service, 'language': view.spec.language,
                'authored': view.authored, 'lock': sha(lock), 'revision': view.identity,
                'source': build.get('source'), 'build': selection['build'], 'recipe': view.recipe,
                'toolkit': view.pins.manifest, 'dependencies': view.pins.dependencies,
                'interface': (index.get('application/wit-lock.json') or {}).get('sha256'),
                'runtime': {'version': view.pins.version, 'hostAbi': view.pins.abi, 'manifest': view.pins.runtime,
                            'profile': view.spec.profile, 'selection': view.pins.selection},
                'requested': [need.name for need in view.spec.access], 'tests': tests,
                'files': index, 'package': meta['package'], 'sitePackage': meta['sitePackage']}
        files.write(destination, files.INDEX, encode(data))
        receipt = files.receipt(data)
        files.write(staging, 'receipt.json', encode(receipt))
        files.verify(destination, receipt)
        check()
        paths.publish_directory(staging, output, 'choose-a-new-handoff-directory')
    return {**files.summary(data), 'transfer': str(output), 'stage': 'packaged', 'passed': True,
            'next': 'Pass receipt.json separately through a trusted channel. Review the unsigned artifact with lsf delivery inspect.'}


def dispatch(args, root, directory, view, installation, terminal, *, boundary=None, check=None):
    output = Path(os.path.abspath(args.out))
    parent = boundary or directory
    paths.absolute(output.parent)
    require(not output.is_relative_to(parent) and not output.is_relative_to(root) and not os.path.lexists(output),
            'choose a new transfer directory outside the project and installation')
    require(not args.offline or installation['backend'] in ('linux', 'wsl2'), 'offline mode refuses remote backends')
    home = store.project_home(root, directory)
    lock = digest(paths.read(parent, model.LOCK, 65536))
    if check is None:
        controller = session.Session(root, directory, view, ask=terminal.ask, progress=terminal.progress, execute=False)
        check = controller.check_inputs

    def unchanged():
        check()
        require(lock == digest(paths.read(parent, model.LOCK, 65536)), 'project lock changed during transfer')
        require(store.lookup(root, view.spec, view.pins) == installation, 'toolkit changed during transfer')

    with state.lock(home):
        data = session.load(home)
        require(not data.get('uncertain'), 'inspect previous operation before packaging')
        item = next((owned for owned in (data.get('active'), data.get('pending'))
                     if owned and owned.get('identity') == view.identity and owned.get('installed')
                     and (owned.get('build') or owned.get('package'))), None)
        require(item, 'no accepted build for these inputs, run lsf test')
        unchanged()
        for decision in session.decisions(view, installation, execute=False, provision=False):
            if decision.scope == 'remote':
                decision.confirm(home, ask=terminal.ask, check=unchanged)
        ws, connection = session.verify_workspace(root, item, installation)
        with state.lock(ws, 'foreground.lock'), state.lock(ws), foreground.lease(connection) as alive:
            return publish(output, root, view, lock, item, connection,
                           lambda: (alive(), unchanged()), unchecked=args.unchecked)
