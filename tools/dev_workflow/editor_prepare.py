"""Opt-in language-service preparation. Never use a project path as an executable."""
from __future__ import annotations

import base64

from . import (build_client, compact_graph, compact_revisions, compact_session as session,
               compact_store as store, editor_wire, project, snapshot, state)
from .common import digest, encode, members, require, sha


def identity(view):
    # A private copy is necessary only when declarations or the tooling change.
    return digest(encode([view.recipe, vars(view.pins), view.spec.source, view.spec.api,
        {k: digest(v) for k, v in view.files.items() if k.endswith(('.wit', '/capsule-project.json', '/lsf-local.ts'))}]))


def choices(view, installation, root):
    confirm = session.decisions(view, installation, execute=False, provision=installation['backend'] == 'wsl2'
                                and not (root / 'wsl.json').exists())
    choices = [d for d in confirm if d.scope != 'build']
    choices.append(store.Decision('editor',
        'Use the authenticated ' + view.spec.language + ' binding tools in an offline staging process on ' +
        installation['backend'] + ' and copy only language service inputs',
        {'toolkit': view.pins.manifest, 'inputs': identity(view), 'helper': installation['helper'],
         'backend': installation['backend'], 'remote': installation.get('sshDigest')}))
    return choices


def receive(connection, source, view, check):
    descriptor, raw_id = project.load(source)
    recipe = project.trust_identity(descriptor)
    require(recipe == view.recipe, 'editor-recipe-changed')
    record, content = snapshot.observe_project(source, descriptor, raw_id, None)
    sync, _ = build_client.synchronize(connection, source, descriptor, recipe, record, content, None)
    require(sync['snapshot'] == record['identity'], 'editor-source-changed')
    check()
    reply = members(connection.call('editor', {'source': record['identity'], 'recipe': recipe,
                    'manifest': view.pins.manifest}, timeout=600), {'size', 'key', 'transfer'})
    transfer = sha(reply['transfer'])
    size = reply['size']
    require(type(size) is int and 0 < size <= editor_wire.MAX_BYTES, 'editor-transfer-too-large')
    try:
        data = bytearray()
        while len(data) < size:
            offset = len(data)
            part = connection.call('editor', {'transfer': transfer, 'part': offset})
            value = base64.b64decode(part['data'], validate=True)
            require(part['part'] == offset and len(value) == min(compact_graph.CHUNK, size - offset),
                    'editor-transfer-incomplete')
            data.extend(value)
        check()
        return editor_wire.verify(view.spec.language, bytes(data), sha(reply['key']))
    finally:
        connection.call('editor', {'discard': transfer})


def run(root, directory, view, terminal, check):
    class Stage(session.Session):
        def check_inputs(self):
            require(store.project_home(root, directory) == self.project and
                    store.lookup(root, view.spec, view.pins) == self.installation, 'editor-source-or-backend-changed')
            check()

    owner = Stage(root, directory, view, ask=terminal.ask, progress=terminal.progress, execute=False)
    owner.project = owner.home
    owner.home = store.child(owner.project, 'editor-stage', create=True)
    owner.decisions = choices(view, owner.installation, root)
    with state.lock(owner.home):
        owner.data = session.load(owner.home)
        for decision in owner.decisions:
            decision.confirm(owner.home, ask=terminal.ask, check=owner.check_inputs)
        owner.check()
        owner.prepare()
        store.pin(root, directory, owner.installation)
        try:
            with view.private(root) as source, state.lock(owner.ws):
                owner.check()
                terminal.progress('preparing language service inputs')
                return receive(owner.connection, source, view, owner.check)
        finally:
            compact_revisions.remove(root, owner.item)
            owner.save('finished', pending=None, active=None)
