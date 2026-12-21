"""Offline help and transfer options in the verified launcher."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import zipfile

from tools.dev_workflow.public_options import Parser


def offline_parser():
    command = Parser(prog='lsf offline')
    actions = command.add_subparsers(dest='action', required=True)
    pack = actions.add_parser('pack', allow_abbrev=False, help='export a verified toolkit for a second machine')
    pack.add_argument('--output', type=Path, required=True, help='new directory outside the project and installation')
    pack.add_argument('--include-private', action='store_true', help='also transfer local or private libraries')
    for name in ('inspect', 'verify'):
        item = actions.add_parser(name, allow_abbrev=False, help='check files' if name == 'inspect'
                                  else 'verify signatures and compare the project lock')
        item.add_argument('--from', dest='source', type=Path, required=True, help='offline toolkit directory')
    for item in actions.choices.values():
        item.add_argument('--project', type=Path)
        item.add_argument('--member')
        item.add_argument('--json', action='store_true')
        item.add_argument('--no-prompt', action='store_true')
        item.add_argument('--offline', action='store_true')
    return command


def requested(argv):
    before = argv[:argv.index('--')] if '--' in argv else argv
    return not argv or argv[0] == 'help' or any(a in before for a in ('-h', '--help'))


def show(argv, report):
    from tools.dev_workflow.common import require

    # Load only static data from the same authenticated archive as this module.
    # No project discovery, executable lookup or frontend provisioning is needed.
    archive = getattr(sys.modules[__name__].__loader__, 'archive', None)
    if archive:
        with zipfile.ZipFile(archive) as source:
            index = json.loads(source.read('tools/lsf-help.json'))
    else:
        from tools.build_lsf_commands import catalogue
        index = catalogue()
    key = ''
    for token in argv[1:] if argv[:1] == ['help'] else argv:
        if token.startswith('-'):
            break
        name = (key + ' ' + token).lstrip()
        if name not in index:
            require(key and not index[key]['subcommands'], 'unknown command, try lsf help')
            break
        key = name
    page = index[key]
    if '--json' in argv:
        report(True, ok=True, command=key, **page)
    else:
        print(page['help'])
    return 0
