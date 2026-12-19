"""Select one logical application, reusing the normal project and session paths."""
from __future__ import annotations

from functools import partial

from . import (compact_edit as edit, compact_model as model, compact_project as project, compact_session as session,
               compact_store as store, compact_watch, paths, state, workspace_model as structure)
from .common import digest, encode, require
from .workspace_projects import Projects, example


def options(parser):
    parser.add_argument('--member', help='workspace member name or exact relative path')
    parser.add_argument('--affected', action='store_true', help='include consumers of this member')
    parser.add_argument('--all', dest='all_members', action='store_true', help='select all workspace members')


def register(sub, languages):
    items = sub.add_parser('workspace', help='create or manage a group of applications')
    actions = items.add_subparsers(dest='action', required=True)
    create = actions.add_parser('new', help='create a small checkout and pricing example')
    create.add_argument('name')
    create.add_argument('--provider', choices=('typescript', 'c'), default='typescript')
    for action in ('list', 'plan', 'lock', 'add', 'recover'):
        command = actions.add_parser(action)
        if action == 'add':
            command.add_argument('name')
            command.add_argument('--lang', choices=languages, required=True)
            command.add_argument('--path')
        if action in ('add', 'lock', 'recover'):
            command.add_argument('--apply', action='store_true')


def detect(directory):
    raw = paths.read(directory, model.MANIFEST, model.MAX_MANIFEST)
    return 'workspace' in model.parse(raw, model.MANIFEST)


def new(args, root):
    parent = paths.absolute(args.project.absolute())
    directory = parent / model.label(args.name)
    require(not root.is_relative_to(directory), 'choose a private store outside the workspace')
    for p in (parent, *parent.parents):
        require(not (p / model.MANIFEST).exists(), 'choose a directory outside an application')
        if (p / '.git').exists():
            break
    return example(root, parent, args.name, args.provider)


class MemberSession(session.Session):
    def __init__(self, *args, projects, member, **kwargs):
        self.projects, self.member = projects, member
        super().__init__(*args, **kwargs)

    def run_compiler(self, source, shared):
        from . import workspace_provider
        workspace_provider.transfer(self, source)
        return super().run_compiler(source, shared)

    def check_inputs(self):
        require(store.project_home(self.root, self.directory) == self.home and
                store.lookup(self.root, self.view.spec, self.view.pins) == self.installation,
                'member location or toolkit changed during review')
        self.projects.check(self.member)


class WorkspaceWatch(compact_watch.Watch):
    def __init__(self, selected, name, terminal, args):
        self.workspace = selected.workspace
        self.member = selected.members[name]
        super().__init__(selected.root, self.workspace / self.member.path, terminal, args)

    def current(self):
        projects = Projects.load(self.workspace, self.root)
        require(self.member.name in projects.members and projects.members[self.member.name].path == self.member.path,
                'selected member moved, restart watch')
        return projects

    def capture(self):
        current = self.current()
        selection = structure.order(current.members, [self.member.name])
        return digest(encode({n: project.snapshot_of(current.inputs(n))['identity'] for n in selection}))

    def resolve(self, observed):
        self.projects = self.current()
        view = self.projects.view(self.member.name)
        inputs = {n: v.authored for n, v in self.projects.views.items()}
        require(digest(encode(inputs)) == observed, 'guest-build-superseded')
        return view

    def controller(self, view, **kwargs):
        return MemberSession(self.root, self.directory, view, projects=self.projects, member=self.member.name, **kwargs)


def dispatch(args, root, directory, terminal):
    from . import compact_cli as cli
    action = args.action if args.command == 'workspace' else None
    home = store.project_home(root, directory)
    if action == 'recover':
        from .workspace_projects import recover
        return recover(directory, home, args.apply)
    if (home / edit.JOURNAL).exists():
        require(not state.load(home, edit.JOURNAL)['pending'], 'interrupted edit, review lsf workspace recover')
    command = 'build' if getattr(args, 'build_only', False) else args.command
    if command == 'lock' and not args.check:
        action = 'lock'
    raw = paths.read(directory, model.MANIFEST, model.MAX_MANIFEST)
    settings, members = structure.parse(raw)
    if action in ('add', 'lock'):
        require(not (args.member or args.affected or args.all_members), 'edit the whole workspace')
        selected = Projects.load(directory, root, update=action == 'lock')
        return selected.add(args) if action == 'add' else selected.update(args.apply)
    all_members = args.all_members or (not args.member and not args.affected and
        (action in ('list', 'plan') or command in ('lock', 'restore') and args.project.absolute() == directory))
    names = structure.selection(members, settings.get('entry'), directory, paths.absolute(args.project.absolute()),
                                args.member, affected=args.affected, all_members=all_members)
    if command in ('status', 'logs', 'recover', 'stop', 'clean'):
        # The private receipts control cleanup even after a lock or source is damaged.
        results = []
        for name in names:
            result = cli.status(args, root, directory / members[name].path, terminal)
            results.append({'name': name, 'result': result})
        previous = state.load(home, 'group.json') if (home / 'group.json').exists() else None
        return {'workspace': settings['name'], 'members': results, 'group': previous}
    selected = Projects.load(directory, root)
    require(selected.manifest == raw, 'workspace changed, repeat the selection')
    if command == 'api':
        from . import compact_api
        require(args.api_action in ('inspect', 'diff') and len(names) == 1,
                'select one member to inspect or compare, edit shared contracts at their declared path')
        name = names[0]
        view = selected.view(name)
        installation = store.lookup(root, view.spec, view.pins)
        result = compact_api.compare(args, view, installation, root)
        selected.check(name)
        if selected.members[name].contract:
            result['origin'] = selected.members[name].contract
        result['dependentMembers'] = sorted(m.name for m in members.values() if m.target == name)
        return result
    if action in ('list', 'plan'):
        return selected.describe(names, details=action == 'plan')
    require(command in ('build', 'test', 'run', 'watch', 'invoke', 'restore', 'inspect', 'review', 'validate', 'lock', 'package', 'editor'),
            'this operation needs a standalone project, edit the member in lsf.toml')
    require(not getattr(args, 'libraries', None) and not getattr(args, 'registry', None),
            'library transfers require a standalone project')
    watch = command == 'watch' or getattr(args, 'watch', False)
    if watch or command in ('run', 'invoke', 'package') or getattr(args, 'export', None):
        require(len(names) == 1, 'select one application entry, its local dependencies are included')
    if watch:
        return WorkspaceWatch(selected, names[0], terminal, args).run()
    for name in names:
        view = selected.view(name)
        installation = store.lookup(root, view.spec, view.pins)
        if getattr(args, 'offline', False):
            require(installation['backend'] in ('linux', 'wsl2'), 'offline mode refuses remote backends')
    if len(names) == 1:
        return perform(args, terminal, selected, command, names[0])
    if command in ('build', 'test') and not getattr(args, 'list', False):
        home = store.project_home(root, directory, create=True)
        with state.lock(home):
            return group(args, terminal, selected, command, names, home)
    return group(args, terminal, selected, command, names, None)


def perform(args, terminal, selected, command, name):
    from .compact_cli import application
    view = selected.view(name)
    selected.check(name)
    path = selected.workspace / selected.members[name].path
    installation = store.lookup(selected.root, view.spec, view.pins)
    return application(args, terminal, selected.root, path, view, installation, command,
                       controller_class=partial(MemberSession, projects=selected, member=name),
                       boundary=selected.workspace, check_inputs=lambda: selected.check(name))


def group(args, terminal, selected, command, names, home):
    record = {'command': command, 'plan': {n: selected.view(n).identity for n in names}, 'completed': []}
    results = []
    for name in names:
        if home:
            state.atomic(home, 'group.json', {**record, 'current': name})
        result = perform(args, terminal, selected, command, name)
        results.append({'name': name, 'result': result})
        if not result.get('passed', True):
            break
        record['completed'].append(name)
    passed = len(record['completed']) == len(names)
    if home:
        state.atomic(home, 'group.json', {**record, 'passed': passed})
    return {'workspace': selected.settings['name'], 'members': results, 'passed': passed}


def show(result):
    from .compact_cli import human
    print('Workspace', result['workspace'])
    for row in result['members']:
        print(' ', row['name'], row.get('language', ''), row.get('path', ''))
        if row.get('calls'):
            print('   Calls', row['calls'])
        if row.get('contract'):
            print('   Provides', row['contract'])
        if 'build' in row:
            print('   Rebuild' if row['build'] else '   Current')
            human({'decisions': row['decisions']})
        if 'result' in row:
            human(row['result'])
    if result.get('group'):
        group = result['group']
        print('Last group', group['command'], 'completed', ', '.join(group['completed']) or 'none')
        if group.get('current'):
            print('Inspect the interrupted member with lsf recover --member', group['current'])
