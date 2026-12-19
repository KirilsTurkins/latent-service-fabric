"""Portable build permission for one project on a prepared, isolated Linux runner."""
from __future__ import annotations

import os
from pathlib import Path
import sys

from . import compact_package, compact_session as session, compact_store as store, paths
from .common import digest, encode, require


def register(commands):
    ci = commands.add_parser('ci', help='prepare a build policy or test and package in a fresh clone')
    actions = ci.add_subparsers(dest='action', required=True)
    for name in ('review', 'build'):
        item = actions.add_parser(name, allow_abbrev=False)
        item.add_argument('--out', type=Path, required=True)
        if name == 'build':
            item.add_argument('--policy', type=Path, required=True)
        item.add_argument('--frozen', action='store_true')
        item.add_argument('--offline', action='store_true')


def selection(view, installation):
    require(installation['backend'] == 'linux' and view.spec.profile == 'standard',
            'use a prepared Linux runner and standard application for this CI job')
    choices = session.decisions(view, installation, execute=True, provision=False)
    require(all(d.scope in ('workspace', 'build', 'fixture', 'access') for d in choices),
            'separate workspace or network setup required')
    return {'schemaVersion': 'latent.application.ci.v1', 'service': view.spec.service,
            'lock': digest(view.pins.render()), 'permissions': {d.scope: d.inputs for d in choices}}


def dispatch(args, terminal, root, directory, view, installation):
    policy = selection(view, installation)
    output = Path(os.path.abspath(args.out))
    require(not output.is_relative_to(directory) and not output.is_relative_to(root) and not os.path.lexists(output),
            'choose a new CI output outside the checkout and installation')
    if args.action == 'review':
        paths.write_new(output, encode(policy))
        return {'stage': 'review', 'service': view.spec.service, 'profile': view.spec.profile,
                'files': [str(output)], 'scopes': sorted(policy['permissions']),
                'next': 'Review and protect this policy independently of the application checkout.'}
    selected = Path(os.path.abspath(args.policy))
    require(not selected.is_relative_to(directory), 'CI permission must come from outside the application')
    require(sys.platform == 'linux', 'use the selected Linux runner')

    def check():
        require(paths.read(selected.parent, selected.name, 262144) == encode(policy), 'CI permissions changed')

    check()
    home = store.project_home(root, directory, create=True)
    approvals = [d.request(home) for d in session.decisions(view, installation, execute=True, provision=False)]

    def authorize(request):
        check()
        # In particular, never infer permission for a build hook from a project file.
        return request in approvals

    controller = session.Session(root, directory, view, ask=authorize, progress=terminal.progress)
    controller.unchanged = lambda: (check() is None)
    tests = controller.run('test', selection=[])
    if not tests['passed']:
        return {'stage': 'tests failed', 'passed': False, 'tests': tests['tests'], 'next': 'lsf test'}
    check()
    args.unchecked = False
    report = compact_package.dispatch(args, root, directory, view, installation, terminal, check=controller.check_inputs)
    return {**report, 'cacheIdentity': tests['build']['buildKey'], 'timingsMillis': tests['timingsMillis']}
