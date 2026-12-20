"""Derive the public launcher reference from the actual parsers at package time."""
from __future__ import annotations

import argparse
import json

from tools import lsf_commands, lsf_delivery, lsf_inventory, lsf_native
from tools.dev_workflow import compact_cli


def group(parser):
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def public_parser():
    parser = compact_cli.parser()
    commands = group(parser)
    for name, make, description in (
        ('cache', lsf_inventory.cache_parser, 'inspect and maintain installed tools'),
        ('delivery', lsf_delivery.parser, 'inspect, verify, deliver or recover a package'),
        ('offline', lsf_commands.offline_parser, 'transfer a toolkit without a network connection'),
        ('server', lsf_native.parser, 'evaluate a local node or manage a persistent service'),
    ):
        commands.add_parser(name, help=description)
        commands.choices[name] = make()

    # Receipts and tool identities travel between the launcher and frontend.
    # Users of the installed command never fill these arguments in.
    for name, private in (('client', {'inputs', 'selection_sha256'}),
                          ('restore', {'inputs', 'receipt', 'verifier', 'frontend_manifest', 'ssh_backend'})):
        item = commands.choices[name]
        for action in list(item._actions):
            if action.dest in private:
                item._remove_action(action)
                for flag in action.option_strings:
                    del item._option_string_actions[flag]
    for name in ('doctor', 'restore'):
        item = commands.choices[name]
        for flag in ('--lang', '--template'):
            selection = commands.choices['new']._option_string_actions[flag]
            item.add_argument(flag, choices=selection.choices, help='select a toolkit without an existing project')
    for name in ('new', 'init', 'restore', 'update'):
        commands.choices[name].add_argument('--plan', action='store_true',
                                           help='show download and preparation requirements without installing')
    commands.choices['restore'].add_argument('--repair', action='store_true',
        help='recheck the publisher or --from transfer and replace damaged tools without changing the lock')
    for name in ('restore', 'update'):
        commands.choices[name].add_argument('--from', metavar='PATH', help='read an offline transfer'
                                           + (' with --stage' if name == 'update' else ''))
    for name in ('new', 'init'):
        commands.choices[name].add_argument('--offline', action='store_true', help='require local tools')
    parser.add_argument('--backend', choices=('linux', 'wsl2', 'ssh', 'devcontainer', 'client'),
                        help='select the project backend')
    parser.add_argument('--ssh-backend', metavar='PATH', help='approved SSH or devcontainer configuration')
    for action in commands.choices['delivery']._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name in ('inspect', 'verify'):
                action.choices[name].add_argument('--offline', action='store_true')
    return parser


def normalize(argv):
    """Match the backend selection consumed before handing off to the frontend."""
    launcher, frontend = [], []
    args = iter(argv)
    for token in args:
        if token == '--':
            frontend.extend([token, *args])
            break
        if token in ('--backend', '--ssh-backend'):
            launcher.extend([token, next(args, '')])
        else:
            frontend.append(token)
    return launcher + compact_cli.normalize(frontend)


def describe(action):
    label = ', '.join(action.option_strings)
    if action.nargs != 0:
        value = action.metavar or action.dest.upper()
        if action.choices:
            value = '{' + ','.join(map(str, action.choices)) + '}'
        if action.nargs in ('+', '*') or isinstance(action, argparse._AppendAction):
            value += ' ...'
        label = (label + ' ' + value).lstrip()
    if action.required:
        label += ' (required)'
    return '  ' + label + ('  ' + action.help if action.help else '')


def catalogue():
    parser = public_parser()
    index = {}
    common = [a for a in parser._actions if a.option_strings and a.dest != 'help']

    def visit(path, node, purpose):
        children = group(node)
        names = sorted(children.choices) if children else []
        if children:
            descriptions = {a.dest: a.help for a in children._choices_actions}
            for name in names:
                visit((path + ' ' + name).strip(), children.choices[name], descriptions.get(name))
        lines = ['lsf ' + path + (' COMMAND' if names else '')] if path else [
            'lsf new hello --lang rust', 'cd hello', 'lsf run', '', 'Use lsf help COMMAND for details.']
        if purpose:
            lines += [purpose]
        if names:
            lines += ['', 'Commands']
            lines += [('  ' + name.ljust(13) + (descriptions.get(name) or '')).rstrip() for name in names]
        actions = [a for a in node._actions if a is not children and a.dest != 'help' and a.help != argparse.SUPPRESS]
        if actions:
            lines += ['', 'Arguments and options', *map(describe, actions)]
        if path:
            standalone = path.split()[0] in ('server', 'delivery', 'cache', 'version')
            shared = [a for a in common if a.dest not in {b.dest for b in actions}
                      and (not standalone or a.dest in ('json', 'state_root'))]
            if shared:
                lines += ['', 'Launcher options', *map(describe, shared)]
        index[path] = {'help': '\n'.join(lines), 'subcommands': names}

    visit('', parser, None)
    return index


def build():
    return json.dumps(catalogue(), ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('ascii')
