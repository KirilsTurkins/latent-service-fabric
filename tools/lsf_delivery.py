"""Independent operator and CI commands in the small installer, without guest compilers."""
from __future__ import annotations

import os
from pathlib import Path

from tools.dev_workflow.public_options import Parser
from tools.dev_workflow import delivery_operator as operator, delivery_policy as policy, handoff_files as files, paths
from tools.dev_workflow.common import DevError, require


def parser():
    command = Parser(prog='lsf delivery')
    actions = command.add_subparsers(dest='action', required=True)
    for name in ('inspect', 'verify', 'plan', 'apply', 'recover', 'rollback'):
        item = actions.add_parser(name, allow_abbrev=False)
        if name in ('plan', 'apply', 'recover', 'rollback'):
            item.add_argument('name')
        if name in ('inspect', 'verify', 'plan'):
            item.add_argument('artifact', type=Path)
            item.add_argument('--receipt', type=Path, required=True, help='trusted receipt from a separate channel')
        if name == 'inspect':
            item.add_argument('--compare', type=Path, help='another trusted receipt')
        if name in ('verify', 'plan'):
            item.add_argument('--cli', type=Path, required=True, help='independently verified native latent binary')
            item.add_argument('--policy', type=Path, required=True)
            item.add_argument('--evidence', type=Path, required=True, help='detached evidence directory')
        if name == 'plan':
            item.add_argument('--config', type=Path, required=True, help='protected native operator client file')
            item.add_argument('--deployment', type=Path, help='environment-specific validated deployment')
            item.add_argument('--incarnation', type=int, help='existing state namespace incarnation')
            item.add_argument('--test-node', type=Path, help='explicitly isolated, disposable local test installation')
        if name == 'apply':
            item.add_argument('--apply', action='store_true', help='publish once and switch a reviewed deployment')
        if name == 'rollback':
            item.add_argument('--to', required=True, help='plan for the previous deployment')
            item.add_argument('--as', required=True, dest='new', help='new rollback plan name')
    return command


def dispatch(args, root):
    if args.action == 'inspect':
        artifact, receipt, data = policy.read_inputs(args)
        result = {'stage': 'verified transfer', **files.summary(data)}
        if args.compare:
            seen = policy.location(args.compare, artifact)
            other = files.read(seen.parent, seen.name)
            require(other['schemaVersion'] == files.RECEIPT, 'unsupported-comparison')
            result['changed'] = sorted(k for k in receipt if k != 'schemaVersion' and receipt[k] != other[k])
        return result
    if not os.path.lexists(root):
        if not root.parent.exists():
            paths.new_directory(root.parent)
        paths.new_directory(root)
    paths.private_root(root)
    if args.action == 'verify':
        artifact, _, data = policy.read_inputs(args)
        proof = policy.signed(policy.location(args.cli.resolve(strict=True), artifact), root, artifact, data,
                              policy.location(args.policy, artifact), policy.location(args.evidence, artifact))
        return {'stage': 'verified signature', **files.summary(data), 'signature': proof}
    if args.action == 'plan':
        return operator.prepare(root, args.name, args)
    if args.action == 'rollback':
        return operator.rollback(root, args.name, args.to, args.new)
    return operator.perform(root, args.name, recover=args.action == 'recover', apply=getattr(args, 'apply', False))


def run(argv, root, report):
    machine = '--json' in argv
    args = parser().parse_args([arg for arg in argv if arg not in ('--json', '--no-prompt', '--offline')])
    try:
        require('--offline' not in argv or args.action in ('inspect', 'verify'), 'operation-needs-node-connectivity')
        result = dispatch(args, root)
    except (OSError, ValueError, KeyError, TypeError, DevError) as error:
        mutation = args.action in ('apply', 'recover')
        report(machine, ok=False, error=getattr(error, 'code', 'invalid-or-unavailable-delivery-input'),
               next='lsf delivery recover ' + args.name if mutation else 'Check the artifact, receipt and target.')
        return 5 if mutation else 2
    if not machine and 'package' in result and result['stage'] in ('verified transfer', 'verified signature'):
        result = {k: v for k, v in result.items() if k in (
            'stage', 'service', 'checks', 'fileCount', 'bytes', 'signature', 'changed')}
    report(machine, ok=True, **result)
    return 0
