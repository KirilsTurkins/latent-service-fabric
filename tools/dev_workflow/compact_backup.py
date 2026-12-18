"""Reversible file moves for an explicit, reviewed in-place beta migration."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import stat

from . import compact_project as project, compact_store as store, paths, state
from .common import digest, encode, require

JOURNAL = 'migration.json'
OUTER = 'latent.project.json'
INNER = 'lsf.toml'


def inventory(directory: Path, name: str):
    """Include empty directories. Excluded files cannot hitch a ride in a backup."""
    top = directory / paths.relative(name)
    if not os.path.lexists(top):
        return None
    pending, rows = [name], []
    while pending:
        path = pending.pop()
        require(not paths.excluded(path) and len(rows) + len(pending) < 16384, 'unexpected contents in migration tree')
        child = directory / paths.relative(path)
        info = paths.filesystem_path(child).lstat()
        if stat.S_ISDIR(info.st_mode):
            with paths.directory(child), os.scandir(paths.filesystem_path(child)) as entries:
                pending.extend(path + '/' + p.name for p in entries)
            rows.append((path, 'directory'))
        else:
            paths.regular(info)
            rows.append((path, digest(paths.read(directory, path))))
    return digest(encode(sorted(rows)))


def execute(directory, home, journal, *, undo, apply):
    archive = home / paths.relative(journal['backup'])
    paths.private_root(archive)
    backup, compact = archive / 'original', archive / 'compact'
    for folder in (backup, compact):
        paths.private_root(folder)
    target = 'legacy' if undo else 'compact'
    current = journal['state']
    require(current in ('legacy', 'compact', 'converting', 'restoring'), 'invalid migration history')
    if current in ('restoring', 'converting'):
        require(undo == (current == 'restoring'), 'resume the interrupted operation before reversing it')
    if current == target:
        return {'files': [], 'stage': target, 'backup': str(archive), 'next': 'lsf review' if not undo else 'lsf migrate'}
    before = journal['compact'] if undo else journal['legacy']
    after = journal['legacy'] if undo else journal['compact']
    outbox, inbox = (compact, backup) if undo else (backup, compact)
    old_marker, new_marker = (INNER, OUTER) if undo else (OUTER, INNER)
    # Leave an identifiable project at every point, including partial handoffs.
    names = sorted((set(before) | set(after)) - {old_marker, new_marker})
    actions = []
    for name in [*names, new_marker, old_marker]:
        local = inventory(directory, name)
        sent = inventory(outbox, name)
        waiting = inventory(inbox, name)
        old, new = before.get(name), after.get(name)
        if current in ('legacy', 'compact'):
            require((local, sent, waiting) == (old, None, new),
                    f'{name}: changed after migration review, preserve your edits first')
        if old is not None and sent is None:
            require(local == old, f'{name}: keep the changed local file and inspect the backup')
            actions.append((directory, outbox, name, old))
            local = None
        else:
            require(sent == old, f'{name}: original backup changed')
        if new is not None and waiting is not None:
            require(waiting == new and local is None, f'{name}: backup or destination conflict')
            actions.append((inbox, directory, name, new))
        else:
            require(waiting is None and local == new, f'{name}: unexpected local change')
    if apply:
        state.atomic(home, JOURNAL, dict(journal, state='restoring' if undo else 'converting'))
        for source, destination, name, expected in actions:
            require(inventory(source, name) == expected, f'{name}: source changed during migration')
            paths.rename_new(source / name, destination / name, f'{name}: migration destination appeared')
            require(inventory(destination, name) == expected, f'{name}: inspect the interrupted migration')
        state.atomic(home, JOURNAL, dict(journal, state=target))
    return {'files': sorted({name for _, _, name, _ in actions}), 'backup': str(archive),
            'preview': not apply, 'stage': target if apply else current,
            'next': 'repeat with --apply' if not apply else 'lsf migrate' if undo else 'lsf review'}


def reopen(directory, root, *, undo, apply):
    home = store.project_home(root, directory)
    if not os.path.lexists(home / JOURNAL):
        require(not undo, 'no private backup belongs to this project')
        return None
    with state.lock(home) if apply else paths.directory(home):
        return execute(directory, home, state.load(home, JOURNAL), undo=undo, apply=apply)


def begin(directory, root, report, files):
    home = store.project_home(root, directory, create=True)
    require(home.stat().st_dev == directory.stat().st_dev, 'choose a sibling migration across filesystem boundaries')
    with state.lock(home):
        require(not os.path.lexists(home / JOURNAL), 'migration already started, preview again')
        archive = store.child(home, 'backup-' + secrets.token_hex(12), create=True)
        paths.new_directory(archive / 'original')
        project.create(archive / 'compact', files)
        names = {path.split('/')[0] for path in files}
        incoming = {name: inventory(archive / 'compact', name) for name in names}
        original = {name: inventory(directory, name) for name in ('app', 'tests', OUTER, '.gitignore', 'snapshot.json')
                    if os.path.lexists(directory / name)}
        from . import snapshot
        require(snapshot.observe(directory, ['app', 'tests'])[0]['identity'] == report['inputs'],
                'beta inputs changed during migration')
        journal = {'backup': archive.name, 'legacy': original, 'compact': incoming, 'state': 'legacy'}
        return {**report, **execute(directory, home, journal, undo=False, apply=True)}
