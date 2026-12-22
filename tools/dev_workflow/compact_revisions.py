"""Frontend ownership for reusable development hosts and isolated node revisions."""
from __future__ import annotations

import io
import os
from pathlib import Path
import zipfile

from . import candidate_setup, candidate_workspace, cli, compact_store as store, paths, state, tool_install
from .common import REVISION_BINDING, DevError, digest, encode, identifier, require
from .helper_revision import CONTEXT, validate


class Revision:
    """Keep the original WSL account, SSH identity and foreground lease intact."""

    def __init__(self, backend, value):
        self.backend = backend
        self.config, self.workspace, self.cwd = backend.config, backend.workspace, backend.cwd
        self.context = validate(value)
        self.prior_tools = None
        require(backend.workspace == value['host'], 'different development host')

    def call(self, operation, arguments, **options):
        require(CONTEXT not in arguments and operation != 'hello', 'invalid revision operation')
        if operation == 'build' and self.prior_tools:
            arguments = {**arguments, 'priorTools': self.prior_tools}
        return self.backend.call(operation, {**arguments, CONTEXT: self.context}, **options)


def index(installation):
    return 'host-' + store.key({k: installation.get(k) for k in (
        'backend', 'helper', 'receipt', 'bundle', 'manifest', 'sshDigest')}) + '.json'


def unallocated(root, item, *, refused=False):
    """Only forget an unused name after an explicit refusal, never on a lost response."""
    if item.get('installed') or item.get('host') or item.get('persistent') or item.get('original'):
        return False
    registry = store.child(root, 'revisions') if item.get('revision') else root
    name = identifier(item['workspace'])
    if not os.path.lexists(registry / name):
        return refused
    return state.unallocated(state.workspace(registry, name))


def reserve_host(root, installation, *, provision, check, allocate_port):
    """Cold parents are reserved before guest transfer. An interrupted reservation can resume."""
    name = index(installation)
    selected = state.load(root, name) if os.path.lexists(root / name) else None
    if selected is not None:
        require(selected['selection'] == installation['receipt'], 'host selection changed')
    if selected is None or unallocated(root, selected):
        selected = {'workspace': store.allocate(), 'port': allocate_port(), 'selection': installation['receipt']}
        state.atomic(root, name, selected)
    if not selected.get('installed'):
        workspace = root / selected['workspace']
        complete = workspace.exists() and state.setup_stage(state.workspace(root, workspace.name)) == 'complete'
        if not complete:
            args = store.options(installation, workspace=workspace.name, port=selected['port'],
                                 provision=provision and not (root / 'wsl.json').exists(), resume=workspace.exists())
            args.revision_host = True
            plan = candidate_setup.preflight(args)
            require(digest(encode(plan.compiler)) == installation['manifest']
                    and (not installation.get('sshDigest') or installation['sshDigest'] == digest(encode(plan.config))),
                    'host changed since review')
            check()
            candidate_setup.install(root, args, plan)
        selected['installed'] = True
        state.atomic(root, name, selected)
    return selected


def obtain(root, installation, *, provision, check, allocate_port):
    from .compact_session import verify_workspace
    selected = reserve_host(root, installation, provision=provision, check=check, allocate_port=allocate_port)
    return verify_workspace(root, selected, installation)


def supports_binding(installation):
    """Use only the selected helper's authenticated advertisement, never a project flag."""
    if installation['backend'] not in ('linux', 'wsl2'):
        return False
    raw = paths.read(Path(installation['directory']) / 'frontend', 'helper.pyz')
    require(digest(raw) == installation['helper'], 'selected helper changed')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        return archive.comment == REVISION_BINDING


def install(root, installation, item, *, provision, check, allocate_port):
    label = index(installation)
    with state.lock(root, label + '.lock', timeout=1):
        registry = store.child(root, 'revisions', create=True)
        name = item['workspace']
        from .compact_session import expected_workspace
        fresh = not os.path.lexists(registry / name)
        if fresh:
            state.require_capacity(registry)
        options = dict(provision=provision, check=check, allocate_port=allocate_port)
        creation = {'createRevision': True}
        if fresh and supports_binding(installation):
            # Installation checks this exact status under the host lock before
            # reserving the child. Never retry a failed create without its bound status.
            selected = reserve_host(root, installation, **options)
            parent, connection, claim, expected = expected_workspace(root, selected, installation)
            creation['expectedHost'] = digest(encode(expected))
        else:
            parent, connection = obtain(root, installation, **options)
            claim = state.load(parent, state.CANDIDATE_SETUP)['claim']
        if fresh:
            state.new_workspace(registry, name)
        workspace = state.workspace(registry, name)
        with state.lock(workspace):
            require(not (workspace / 'purged.json').exists(), 'retired application revision')
            options = store.options(installation, workspace=name, port=item['port'], reopen=True)
            intent = candidate_workspace.intent(workspace, connection.config, options)
            context = {'host': parent.name, 'hostClaim': claim,
                       'claim': intent['claim'], 'workspace': name, 'port': item['port'],
                       'manifest': installation['manifest'], 'runtime': installation['origin']['runtime'],
                       'assets': state.load(parent, 'revision-assets.json')['identity']}
            revision = Revision(connection, context)
            if (workspace / 'revision.json').exists():
                require(state.load(workspace, 'revision.json') == context, 'interrupted revision changed')
            else:
                state.atomic(workspace, 'revision.json', context)
            if state.setup_stage(workspace) != 'complete':
                check()
                try:
                    result = revision.call('install', creation, timeout=180)
                except DevError as error:
                    if not error.uncertain and error.code == state.WORKSPACE_LIMIT:
                        state.atomic(workspace, state.CANDIDATE_SETUP, {**intent, 'stage': 'conflict'})
                    raise
                tools = tool_install.selection(result['tools'])
                require(result['workspace'] == name and result['claim'] == digest(encode(context))
                        and tools == state.load(parent, 'tool-selection.json'), 'different installed revision')
                state.atomic(workspace, 'tool-selection.json', tools)
                state.atomic(workspace, state.CANDIDATE_SETUP, {**intent, 'stage': 'complete'})
            item.update(installed=True, host=parent.name, hostIndex=label)


def open_workspace(root, item):
    if not item.get('host'):
        return cli._backend(root, item['workspace'])
    parent, backend = cli._backend(root, item['host'])
    registry = store.child(root, 'revisions')
    workspace = state.workspace(registry, item['workspace'])
    context = state.load(workspace, 'revision.json')
    require(context['workspace'] == workspace.name and context['host'] == parent.name
            and context['hostClaim'] == state.load(parent, state.CANDIDATE_SETUP)['claim']
            and context['claim'] == state.load(workspace, state.CANDIDATE_SETUP)['claim']
            and context['port'] == item['port'], 'application revision changed')
    return workspace, Revision(backend, context)


def remove(root, item, *, reap_host=False):
    from .compact_session import purge
    if unallocated(root, item):
        return
    if not item.get('host'):
        require(not item.get('revision'), 'resume the interrupted revision before cleanup')
        return purge(root, item['workspace'])
    label = item['hostIndex']
    require(label.startswith('host-') and label.endswith('.json') and '/' not in paths.relative(label),
            'invalid host record')
    with state.lock(root, label + '.lock', timeout=1):
        workspace, revision = open_workspace(root, item)
        with state.lock(workspace, 'foreground.lock'), state.lock(workspace):
            if not (workspace / 'purged.json').exists():
                result = revision.call('purge', {'confirmWorkspace': workspace.name}, timeout=600)
                require(result['workspace'] == workspace.name and result['state'] == 'purged',
                        'revision retirement unconfirmed')
                state.atomic(workspace, 'purged.json', result)
        if reap_host:
            for other in workspace.parent.iterdir():
                if other.name == 'registry.lock' or state.unallocated(other):
                    continue
                if not (other / 'purged.json').exists():
                    if state.load(other, 'revision.json')['host'] == item['host']:
                        return
            require(state.load(root, label)['workspace'] == item['host'], 'host selection changed')
            purge(root, item['host'])
            (root / label).unlink()
