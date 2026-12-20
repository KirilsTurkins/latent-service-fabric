"""Prove a complete candidate before atomically replacing one reviewed project lock."""
from __future__ import annotations

from contextlib import ExitStack

from . import (compact_edit as edit, compact_model as model, compact_revisions as revisions,
               compact_session as session, compact_store as store, compact_watch as watch,
               compact_workspace, paths, state, toolkit_plan as plan, toolkit_versions as versions,
               web_session, workspace_model)
from .common import digest, encode, require

BACKUP = 'previous-lock.json'


def release(raw):
    doc = model.parse(raw, model.LOCK, workspace_model.MAX_LOCK)
    return doc['release'] if doc.get('kind') == 'workspace' else doc


def owners(pairs, old, new, create=False):
    for row in pairs:
        for root in {old, new}:
            yield store.project_home(root, row.directory, create=create)


def available(home):
    current = session.load(home)
    if (home / watch.WATCH).exists():
        require(not state.load(home, watch.WATCH).get('running'), 'stop the foreground preview before updating')
    require(not current.get('uncertain') and current.get('stage') not in ('deploy', 'invoke', 'test'),
            'recover outstanding work with the previous toolkit')
    require(not any((current.get(role) or {}).get('persistent') for role in ('active', 'pending', 'retiring')),
            'retained state requires its original toolkit, migrate that state separately')
    if (home / edit.JOURNAL).exists():
        require(not state.load(home, edit.JOURNAL).get('pending'), 'finish the previous project edit first')


def review(pairs, old, new, original, target, action):
    changes = [r.describe(old, new) for r in pairs]
    for item in changes:
        if action == 'update':
            require(versions.order(item['to']) > versions.order(item['from']),
                    'refusing downgrade or same-version replacement, keep the previous toolkit or use lsf rollback')
    choice = store.Decision(action,
        f"Test {len(changes)} application(s) with {changes[0]['to']} in isolation and replace lsf.lock only if they pass",
        {'before': digest(original), 'after': digest(target), 'members': [
            {k: item[k] for k in ('member', 'currentSource', 'candidate', 'profile', 'backend')} |
            {'changes': digest(encode(item['changes']))} for item in changes]})
    return changes, choice


def retire(root, home):
    with state.lock(home):
        data = session.load(home)
        for role in ('pending', 'retiring', 'active'):
            item = data.get(role)
            if not item:
                continue
            require(not item.get('persistent') and item['workspace'].startswith('test-'),
                    'inspect protected trial workspace')
            if item.get('installed'):
                revisions.remove(root, item)
            else:
                require(not (root / item['workspace']).exists() and not item.get('host'),
                        'resume interrupted candidate preparation with the same inputs')
            data[role] = None
            state.atomic(home, session.SESSION, data)
        state.atomic(home, session.SESSION, {})


def trials(pairs, root, terminal, check):
    """Reuse the ordinary signed execution paths, with no project session or implicit grants."""
    active = {}
    class Isolated:
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.original = self.home
            self.home = store.child(self.home, 'trial-' + self.view.identity[7:], create=True)
            active[self.home] = self.original

        def check_inputs(self):
            require(store.project_home(self.root, self.directory) == self.original and
                    store.lookup(self.root, self.view.spec, self.view.pins) == self.installation,
                    'candidate location or installation changed')
            check()

    class Single(Isolated, session.Session):
        pass

    class Member(Isolated, compact_workspace.MemberSession):
        pass

    class Website(Isolated, web_session.Owner):
        pass

    checks = []
    try:
        for row in pairs:
            check()
            if row.site:
                # A stable, private trial port keeps the exact website consent replayable.
                port = 31000 + int(row.after.identity[-6:], 16) % 15000
                owner = Website(root, row.directory, row.site, port, terminal)
                with state.lock(owner.home):
                    live = owner.start()
                    try:
                        require(owner.report['ready'], 'candidate website failed readiness')
                        checks.append('web route and ingress')
                    finally:
                        live.close()
                continue
            execute = row.after.spec.profile == 'standard'
            options = {'ask': terminal.ask, 'progress': terminal.progress, 'execute': execute}
            if row.member:
                owner = Member(root, row.directory, row.after, projects=row.projects, member=row.member, **options)
            else:
                owner = Single(root, row.directory, row.after, **options)
            command = 'test' if execute else 'build'
            result = owner.run(command, selection=[])
            require(result.get('passed') if execute else result.get('build'),
                    'candidate checks failed, previous toolkit retained')
            checks.append('node scenarios' if execute else 'transaction build, no existing state touched')
        return checks
    finally:
        for home in reversed(active):
            retire(root, home)


def dispatch(args, root, directory, terminal):
    require(not (args.member or args.affected), 'toolkit changes must cover the entire project')
    staging = getattr(args, 'stage', False)
    require(not (staging and args.apply), 'stage first, then review and apply the exact candidate')
    require(not getattr(args, 'online', False) or staging and not args.offline,
            'enable registry access only during staging')
    original = paths.read(directory, model.LOCK, workspace_model.MAX_LOCK)
    old = versions.folder(root, release(original)['source'])
    rollback = None
    if args.command == 'rollback':
        home = store.project_home(old, directory)
        require((home / BACKUP).is_file(), 'no previous toolkit for this checkout')
        prior = state.load(home, BACKUP)
        require(prior['after'] == digest(original), 'the lock changed since that update')
        rollback = prior['before'].encode()
        root = versions.folder(root, release(rollback)['source'])
    require(all(p.is_dir() and not p.is_relative_to(directory) for p in (old, root)),
            'keep the prior launcher and restore both exact toolkits outside this project')
    with ExitStack() as stack:
        for folder in sorted({old, root}):
            stack.enter_context(versions.reader(folder))
        doc = model.parse(paths.read(directory, model.MANIFEST, model.MAX_MANIFEST), model.MANIFEST)
        if 'workspace' in doc:
            target, pairs = plan.workspace(directory, old, root, rollback)
        elif 'site' in doc:
            target, pairs = plan.website(directory, old, root, rollback)
        else:
            target, pairs = plan.application(directory, old, root, rollback, args, terminal)
        if release(original) == release(target) and all(p.before.pins == p.after.pins for p in pairs):
            return {'stage': 'already selected', 'changed': False, 'next': 'lsf test'}
        changes, choice = review(pairs, old, root, original, target, args.command)
        home = store.project_home(root, directory, create=args.apply)
        before = store.project_home(old, directory, create=args.apply)
        def check():
            require(store.project_home(root, directory) == home and store.project_home(old, directory) == before,
                    'project moved during review')
            require(paths.read(directory, model.LOCK, workspace_model.MAX_LOCK) == original,
                    'project lock changed during review')
            for path in set(owners(pairs, old, root)) | {home, before}:
                available(path)
            for pair in pairs:
                pair.check()
                for version, view, expected in ((old, pair.before, pair.installation), (root, pair.after, pair.target)):
                    require(store.lookup(version, view.spec, view.pins) == expected, 'toolkit changed during review')
        check()
        result = {'stage': 'staged' if staging else 'review', 'toolkitChanges': changes, 'changed': False,
                  'decisions': [choice.request(home)], 'next': 'lsf ' + args.command + ' --apply'}
        if not args.apply:
            return result
        if args.offline:
            require(all(r.target['backend'] in ('linux', 'wsl2') for r in pairs), 'offline mode refuses remote backends')
        choice.confirm(home, ask=terminal.ask, check=check, duration=3600)
        checks = trials(pairs, root, terminal, check)
        # One file makes the cutover indivisible. A crash before replace leaves
        # the previous lock active. A crash after it always leaves a valid undo.
        with ExitStack() as writing:
            for path in sorted(set(owners(pairs, old, root, True)) | {home, before}):
                writing.enter_context(state.lock(path, 'watch.lock'))
                writing.enter_context(state.lock(path))
            check()
            require(choice.granted(home), 'toolkit review expired, repeat the check')
            for row in pairs:
                for folder, record in ((old, row.installation), (root, row.target)):
                    pin = {k: record[k] for k in ('language', 'profile', 'bundle', 'version', 'backend')}
                    state.atomic(store.project_home(folder, row.directory), 'pin.json', pin)
            if not rollback:
                state.atomic(home, BACKUP, {'before': original.decode(), 'after': digest(target)})
            edit.replace(directory, model.LOCK, original, target)
        return {**result, 'stage': 'restored' if rollback else 'updated', 'changed': True,
                'checks': checks, 'next': 'lsf review'}
