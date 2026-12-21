"""Lease private source projections. A later process can retire an interrupted copy."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
import errno
import os
from pathlib import Path
import re
import secrets

from . import dependencies, paths, state
from .common import MAX_WORKSPACES, decode, digest, encode, require

MAX_INDEX = 16 * 1024**2
DIRECTORY = r'prepare-([0-9]+)-[a-f0-9]{32}'


def names(view):
    selected = {'latent.project.json', 'snapshot.json', *view.files}
    if view.libraries:
        for record in view.libraries.index['objects']:
            key = record['digest'][7:]
            selected.add(f'{dependencies.OBJECTS}/{key[:2]}/{key[2:]}')
    return selected


def reserve_handoff(project, index):
    """Declare the provider files while the caller still owns its preparation slot."""
    from .compact_store import file_identity
    scratch = project.parent
    root = scratch.parent
    match = re.fullmatch(DIRECTORY, scratch.name)
    require(match and project.name == 'project', 'provider requires a private caller projection')
    receipt = 'preparation-' + match[1] + '.json'
    record = state.load(root, receipt)
    require(record.get('kind') == 'latent.app.projection.v1' and record.get('directory') == scratch.name
            and file_identity(root, scratch.name) == record['owner'] and 'handoff' not in record,
            'provider preparation directory replaced')
    raw = encode(sorted(index))
    require(len(raw) <= MAX_INDEX, 'private provider index too large')
    paths.write_new(scratch / 'handoff.json', raw)
    state.atomic(root, receipt, {**record, 'handoff': digest(raw)})
    paths.new_directory(project / 'provider' / 'handoff')


def retire(root, receipt):
    """Call only with the corresponding slot locked. Ignore files outside the recorded tree."""
    from .compact_store import file_identity
    record = state.load(root, receipt)
    name = record.get('directory', '')
    require(record.get('kind') == 'latent.app.projection.v1' and re.fullmatch(DIRECTORY, name)
            and receipt == 'preparation-' + name.split('-')[1] + '.json',
            'unknown private preparation record')
    scratch = root / name
    if os.path.lexists(scratch):
        paths.private_root(scratch)
        require(file_identity(root, name) == record['owner'], 'private preparation directory replaced')
        # The allowlist is durable before the first source byte is written.
        # An interrupted retirement may have already removed any subset of it.
        index = scratch / 'inputs.json'
        project = scratch / 'project'
        if os.path.lexists(project):
            raw = paths.read(scratch, index.name, MAX_INDEX)
            require(digest(raw) == record['index'], 'private preparation list changed')
            allowed = decode(raw, MAX_INDEX, maximum_items=500000)
            require(type(allowed) is list, 'private preparation list invalid')
            if 'handoff' in record:
                extra = paths.read(scratch, 'handoff.json', MAX_INDEX)
                require(digest(extra) == record['handoff'], 'private provider list changed')
                allowed.append('provider/handoff/inventory.json')
                allowed.extend('provider/handoff/' + paths.relative(name) for name in decode(extra, MAX_INDEX))
            pending = {project: []}
            if record.get('library'):
                objects = project / dependencies.OBJECTS
                pending.update({objects: [], objects.parent: []})
            for entry in allowed:
                path = project / paths.relative(entry)
                pending.setdefault(path.parent, []).append(path)
                while path.parent != project:
                    path = path.parent
                    pending.setdefault(path, [])
            # Remove individual known items with their ancestors held. A link,
            # unexpected entry or replaced directory prevents retirement.
            for folder in sorted(pending, key=lambda p: len(p.parts), reverse=True):
                if not os.path.lexists(paths.filesystem_path(folder)):
                    continue
                with paths.directory(folder) as anchor:
                    for file in pending[folder]:
                        try:
                            if os.name == 'nt':
                                target = paths.filesystem_path(file)
                                paths.regular(target.lstat())
                                target.unlink()
                            else:
                                paths.regular(os.stat(file.name, dir_fd=anchor, follow_symlinks=False))
                                os.unlink(file.name, dir_fd=anchor)
                        except FileNotFoundError:
                            pass
                with paths.directory(folder.parent) as anchor:
                    if os.name == 'nt':
                        paths.filesystem_path(folder).rmdir()
                    else:
                        os.rmdir(folder.name, dir_fd=anchor)
        handoff = scratch / 'handoff.json'
        if os.path.lexists(handoff):
            paths.regular(handoff.lstat())
            handoff.unlink()
        if os.path.lexists(index):
            require(paths.digest_file(scratch, index.name, MAX_INDEX)[0] == record['index'],
                    'private preparation list changed')
            index.unlink()
        require(file_identity(root, name) == record['owner'], 'private preparation directory replaced')
        scratch.rmdir()
    (root / receipt).unlink()


@contextmanager
def private(root: Path, view):
    from .compact_store import file_identity
    paths.private_root(root)
    with ExitStack() as held:
        selected = None
        for number in range(MAX_WORKSPACES):
            label = 'preparation-' + str(number)
            receipt = label + '.json'
            if selected and not os.path.lexists(root / receipt):
                continue
            with ExitStack() as attempt:
                try:
                    attempt.enter_context(state.lock(root, label + '.lock'))
                except OSError as exc:
                    if exc.errno not in (errno.EAGAIN, errno.EACCES):
                        raise
                    continue
                if os.path.lexists(root / receipt):
                    retire(root, receipt)
                if selected is None:
                    held.enter_context(attempt.pop_all())
                    selected = receipt
                    slot = number
        require(selected, 'all private build slots busy, wait for an active build')
        raw = encode(sorted(names(view)))
        require(len(raw) <= MAX_INDEX, 'private preparation index too large')
        scratch = root / ('prepare-' + str(slot) + '-' + secrets.token_hex(16))
        paths.new_directory(scratch)
        try:
            paths.write_new(scratch / 'inputs.json', raw)
            state.atomic(root, selected, {'kind': 'latent.app.projection.v1', 'directory': scratch.name,
                'owner': file_identity(root, scratch.name), 'index': digest(raw), 'library': bool(view.libraries)})
            yield scratch / 'project'
        finally:
            if (root / selected).exists():
                retire(root, selected)
            else:
                (scratch / 'inputs.json').unlink(missing_ok=True)
                scratch.rmdir()
