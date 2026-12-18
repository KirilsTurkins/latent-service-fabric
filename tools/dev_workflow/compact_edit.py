"""Previewable application edits, with a private recovery journal."""
from __future__ import annotations

from pathlib import Path
import os
import secrets

from . import compact_model as model, compact_project as project, compact_store as store, paths, state
from .common import digest, require

JOURNAL = 'changes.json'


def inspect_path(directory, name):
    current = directory
    for part in paths.relative(name).split('/'):
        with paths.directory(current):
            matching = [p for p in current.iterdir() if paths.alias(p.name) == paths.alias(part)]
            if not matching:
                return None
            require(len(matching) == 1 and matching[0].name == part, f'{name}: spelling or case conflict')
            current /= part
    return paths.read(directory, name)


def replace(directory, name, previous, raw):
    """The caller holds the project lock. Never follow a user redirect."""
    require(inspect_path(directory, name) == previous, f'{name}: changed since preview')
    if previous == raw:
        return
    path = directory / name
    current = directory
    for part in name.split('/')[:-1]:
        current /= part
        if not current.exists():
            paths.new_directory(current)
    if previous is None:
        paths.write_new(path, raw)
    else:
        with paths.directory(path.parent) as anchor:
            local = path.parent / ('.lsf-edit-' + secrets.token_hex(12))
            paths.write_new(local, raw)
            try:
                require(paths.read(directory, name) == previous, f'{name}: concurrent change, inspect before retrying')
                if os.name == 'nt':
                    os.replace(local, path)
                else:
                    os.replace(local.name, path.name, src_dir_fd=anchor, dst_dir_fd=anchor)
                    os.fsync(anchor)
            finally:
                local.unlink(missing_ok=True)


def apply(directory: Path, home: Path, changes: dict[str, tuple[bytes | None, bytes]], *, action: str,
          reviewed: dict | None = None, recoverable=False):
    """Finish an interrupted identical edit, never silently change its selection."""
    if not changes:
        return
    intent = {name: {'before': digest(old) if old is not None else None, 'after': digest(new)}
              for name, (old, new) in changes.items()}
    if reviewed is not None:
        for name, entry in intent.items():
            require(entry['before'] in (reviewed.get(name), entry['after']), 'project changed since review')
            entry['before'] = reviewed.get(name)
    with state.lock(home):
        record = state.load(home, JOURNAL) if (home / JOURNAL).exists() else {}
        if record.get('pending'):
            require(record['action'] == action and record['files'] == intent,
                    'unfinished project edit, repeat the previous command after reviewing lsf status')
        for name, (old, raw) in changes.items():
            current = inspect_path(directory, name)
            observed = digest(current) if current is not None else None
            require(observed == intent[name]['before'] or (record.get('pending') and current == raw), f'{name}: changed since review')
        record = {'action': action, 'pending': True, 'files': intent}
        pending = {**record, 'targets': {name: raw.decode() for name, (_, raw) in changes.items()}} if recoverable else record
        state.atomic(home, JOURNAL, pending)
        for name, (old, raw) in changes.items():
            if inspect_path(directory, name) != raw:
                replace(directory, name, old, raw)
        require(all(inspect_path(directory, name) == raw for name, (_, raw) in changes.items()),
                'project changed during update, inspect lsf status')
        state.atomic(home, JOURNAL, {**record, 'pending': False})


def adoption(store_root: Path, directory: Path, kit: project.Template, spec: model.Spec, *, commit: bool, adopt=False):
    """Add missing files in place only after preview. Leave native files untouched."""
    desired = kit.scaffold(spec)
    home = store.project_home(store_root, directory, create=commit)
    journal = state.load(home, JOURNAL) if (home / JOURNAL).exists() else {}
    names = {paths.alias(p.name) for p in directory.iterdir()}
    require(len(names) == len(list(directory.iterdir())), 'case or normalization collision in this directory')
    require(not names.intersection(model.LEGACY), 'beta descriptor detected, use lsf migrate')
    require(not names.intersection(('pom.xml', 'build.gradle', 'build.gradle.kts', 'cmakelists.txt',
                                    'makefile', 'directory.build.targets', 'directory.build.props')),
            'existing build system, add a separate member with lsf new')
    native = project.compact_languages.NATIVE.get(spec.language, ())
    existing = [name for name in native if inspect_path(directory, name) is not None]
    require(not any(paths.alias(p) in names for allowed in project.compact_languages.NATIVE.values()
                    for p in allowed if p not in native), 'another package is present, add a separate member')
    require(not any(n.endswith(('.csproj', '.fsproj', '.sln', '.slnx')) and n != 'capsule.csproj' for n in names),
            'existing solution, add a separate capsule directory')
    require(all(name in desired and inspect_path(directory, name) == desired[name] for name in existing),
            'custom native files, preserve them by creating a separate capsule with lsf new')
    if '.gitattributes' in names:
        desired.pop('.gitattributes')
    if '.gitignore' in names:
        rules = paths.read(directory, '.gitignore', 65536).decode().splitlines()
        from fnmatch import fnmatchcase
        for rule in rules:
            pattern = rule.strip().strip('/')
            if pattern and not pattern.startswith(('#', '!')):
                require(not any(fnmatchcase(n, pattern) or any(fnmatchcase(p, pattern) for p in n.split('/'))
                                for n in desired), 'ignore rule may hide application files, use a separate directory')
    for name in existing:
        desired.pop(name)
    adoption = None
    if adopt and model.MANIFEST not in names and not journal.get('pending'):
        from . import snapshot
        require(os.path.lexists(directory / spec.source), 'no existing handler, omit --adopt to create one')
        selected = [spec.source]
        if inspect_path(directory, model.CASES) is not None:
            selected.append(model.CASES)
        if os.path.lexists(directory / 'tests/data'):
            selected.append('tests/data')
        record, original = snapshot.observe(directory, selected, editor_noise=True)
        for name in list(desired):
            if name.startswith(spec.source + '/') or name in original:
                del desired[name]
        require(any(name.startswith(spec.source + '/') for name in original), 'no application sources to adopt')
        proposed = {**desired, **original, **{n: paths.read(directory, n) for n in existing}}
        project.expand(spec, kit, proposed)
        adoption = (record, selected)
        existing.extend(sorted(original))
    if journal.get('action') == 'init' and journal.get('pending'):
        full = kit.scaffold(spec)
        desired = {name: full[name] for name in journal['files']}
    elif model.MANIFEST in names or model.LOCK in names:
        require(project.manifest(directory) == (spec, kit.pins), 'existing project, use lsf inspect')
        project.resolve(directory, store_root)
        return {'files': [], 'service': spec.service, 'next': 'lsf run'}
    else:
        for name in desired:
            require(inspect_path(directory, name) is None, f'{name}: already exists, create a separate member')
        if not adopt and os.path.lexists(directory / spec.source):
            with paths.directory(directory / spec.source):
                require(not any((directory / spec.source).iterdir()),
                        'existing sources, choose --source for a dedicated capsule directory')
    changes = {name: (None, raw) for name, raw in desired.items() if name != model.MANIFEST}
    changes[model.MANIFEST] = (None, desired[model.MANIFEST])
    if commit:
        if adoption:
            require(snapshot.observe(directory, adoption[1], editor_noise=True)[0] == adoption[0],
                    'handler changed during adoption, preview again')
        apply(directory, home, changes, action='init')
    return {'files': sorted(desired), 'preserved': sorted(existing), 'service': spec.service,
            'preview': not commit, 'next': 'lsf run' if commit else 'repeat with --apply to add these files'}


def update_lock(root, directory, *, action, commit):
    spec = model.Spec.load(paths.read(directory, model.MANIFEST, model.MAX_MANIFEST))
    old = inspect_path(directory, model.LOCK)
    home = store.project_home(root, directory, create=commit)
    if action == 'rollback':
        require(home.exists() and (home / 'previous-lock.json').exists(), 'no previous lock for this project')
        backup = state.load(home, 'previous-lock.json')
        require(old and digest(old) == backup['after'], 'the lock changed since that update')
        target = backup['before'].encode()
        kit = store.select(root, spec, model.Pins.load(target, spec))
    else:
        kit = store.select(root, spec)
        target = kit.pins.render()
    before = model.Pins.load(old, spec) if old is not None else None
    require(not before or before.dependencies == kit.pins.dependencies, 'review dependencies before this toolkit change')
    if before == kit.pins:
        return {'service': spec.service, 'changes': {}, 'next': 'lsf run'}
    diff = {k: {'from': getattr(before, k, ''), 'to': v} for k, v in vars(kit.pins).items()
            if v != getattr(before, k, '')}
    if old:
        _, files = project.observe(directory, spec, before)
        files[model.LOCK] = target
        project.expand(spec, kit, files)
    if commit:
        if old is not None:
            state.atomic(home, 'previous-lock.json', {'before': old.decode(), 'after': digest(target)})
        apply(directory, home, {model.LOCK: (old, target)}, action=action)
    return {'service': spec.service, 'changes': diff, 'preview': not commit,
            'next': 'lsf review' if commit else 'repeat with --apply after reviewing the selection'}
