"""An operator can share a service selection. Credentials stay with the caller."""
from __future__ import annotations

import os
from pathlib import Path
import re
import tomllib

from . import compact_store as store, paths, state
from .common import DevError, identifier, members, require, sha


def read_selection(args, directory, contract):
    if not args.connection_file:
        return
    require(args.action == 'connect' and not any((args.endpoint, args.route, args.publication, args.incarnation,
                                                 args.runtime_sha256)), 'choose-one-client-connection-source')
    file = paths.absolute(Path(os.path.abspath(args.connection_file)))
    require(not file.is_relative_to(directory), 'choose-a-connection-file-outside-the-application')
    try:
        data = tomllib.loads(paths.read(file.parent, file.name, 8192).decode())
    except (ValueError, UnicodeError):
        raise DevError('invalid-operator-connection-file') from None
    members(data, {'format', 'service', 'contract', 'endpoint', 'incarnation', 'publication', 'runtime'})
    require(type(data['format']) is int and data['format'] == 1 and data['contract'] == contract and
            all(isinstance(value, str) for name, value in data.items() if name != 'format'),
            'different-order-draft-service-description')
    require(data['service'].startswith('examples/'), 'different-order-draft-service-tenant')
    args.route = identifier(data['service'].removeprefix('examples/'))
    args.endpoint = data['endpoint']
    args.incarnation = data['incarnation']
    args.publication = data['publication']
    args.runtime_sha256 = sha(data['runtime'])


def validate(args):
    require(isinstance(args.incarnation, str) and re.fullmatch('[1-9][0-9]{0,19}', args.incarnation)
            and int(args.incarnation) < 2 ** 64
            and isinstance(args.publication, str) and re.fullmatch('publication:sha256:[0-9a-f]{64}', args.publication),
            'invalid-service-identity')


def owner(root, directory, *, create=False):
    key = store.key([str(directory), store.file_identity(directory.parent, directory.name)])
    return store.child(root, 'client-project-' + key, create=create)


def created(root, directory, files):
    home = owner(root, directory, create=True)
    with state.lock(home):
        state.atomic(home, 'generated.json', {'files': {name: store.file_identity(directory, name) for name in files}})


def repin(root, directory, lock, old):
    """Update an owned pin only if the previous pin was ours as well."""
    home = owner(root, directory)
    if not (home / 'generated.json').exists():
        return
    with state.lock(home):
        record = state.load(home, 'generated.json')
        if not record.get('pending') and record['files'].get(lock) == old:
            record['files'][lock] = store.file_identity(directory, lock)
            state.atomic(home, 'generated.json', record)


def remove(root, directory, source, lock, apply):
    home = owner(root, directory)
    require((home / 'generated.json').exists(), 'no-generated-client-ownership-at-this-path')
    with state.lock(home):
        record = state.load(home, 'generated.json')
        entries = members(record['files'], {source, lock})
        names = [name for name in (source, lock) if os.path.lexists(directory / name)]
        for name in names:
            require(entries[name] == store.file_identity(directory, name), f'{name}: keep the changed client project')
        if apply:
            require(os.name == 'posix', 'client-cleanup-requires-linux')
            state.atomic(home, 'generated.json', {**record, 'pending': True})
            with paths.directory(directory) as anchor:
                for name in names:
                    require(entries[name] == store.file_identity(directory, name), 'client-changed-during-cleanup')
                    os.unlink(name, dir_fd=anchor)
                os.fsync(anchor)
            (home / 'generated.json').unlink()
    return {'preview': not apply, 'files': names, 'next': 'Existing project files, connections and recovery records remain.'
            if apply else 'Repeat with --apply to remove only these unchanged generated files.'}
