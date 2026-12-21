"""Public lsf command boundaries. Never include a rejected value in an error."""
from __future__ import annotations

import argparse
import re


class Usage(SystemExit):
    """Match argparse's invalid-input exit code with a safe, structured explanation."""
    def __init__(self, path='lsf', message='Check the command and its options'):
        super().__init__(2)
        self.message = message
        self.path = path if re.fullmatch(r'lsf(?: [a-z][a-z0-9-]*){0,3}', path) else 'lsf'
        self.command = self.path.split()[1] if ' ' in self.path else None

    def result(self):
        return {'ok': False, 'code': 'invalid-command-line', 'error': self.message, 'next': self.path + ' --help'}


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        # Subparsers otherwise accept shortened flags, including --app for --apply.
        kwargs['allow_abbrev'] = False
        super().__init__(*args, **kwargs)

    def error(self, message):
        # argparse embeds raw values (including paths and credential URLs) in
        # its default messages. Use only declared parser metadata in replies.
        for option, action in self._option_string_actions.items():
            if message.startswith('argument ' + option + ':'):
                if action.choices and all(isinstance(s, str) and re.fullmatch(r'[a-z0-9-]+', s)
                                          for s in action.choices):
                    raise Usage(self.prog, 'Choose ' + option + ' from ' + ', '.join(action.choices))
                raise Usage(self.prog, 'Check the value for ' + option)
        if message.startswith('the following arguments are required:'):
            raise Usage(self.prog, 'A required argument is missing')
        raise Usage(self.prog)


def split(argv):
    """Values after -- are never launcher options or approvals."""
    if '--' not in argv:
        return list(argv), []
    index = argv.index('--')
    return list(argv[:index]), list(argv[index:])


# Permit the public global options on either side of the command. Keep
# project and installation selection identical in both processes.
GLOBAL_VALUES = {'--backend', '--ssh-backend', '--state-root', '--project', '--approve', '--member'}
GLOBAL_FLAGS = {'--no-prompt', '--json', '--affected', '--all', '--offline'}


def route(argv):
    head, literal = split(argv)
    tokens = []
    for token in head:
        name, sep, value = token.partition('=')
        if sep and name in GLOBAL_VALUES | {'--lang', '--template', '--from', '--provider', '--libraries', '--registry'}:
            if not value or value.startswith('--'):
                raise Usage(message='Check the value for ' + name)
            tokens.extend([name, value])
        else:
            tokens.append(token)
    index = 0
    while index < len(tokens) and tokens[index] in GLOBAL_FLAGS | GLOBAL_VALUES:
        if tokens[index] in GLOBAL_VALUES:
            if index + 1 == len(tokens) or not tokens[index + 1] or tokens[index + 1].startswith('--'):
                raise Usage(message='Check the value for ' + tokens[index])
            index += 2
        else:
            index += 1
    if index and index == len(tokens):
        raise Usage(message='Choose a command')
    if literal and (index == len(tokens) or tokens[index] not in ('run', 'invoke', 'watch', 'test')):
        raise Usage(message='Use -- to pass literal call arguments or test names')
    return tokens[index:] + tokens[:index], literal
