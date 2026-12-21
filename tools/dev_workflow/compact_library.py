"""Review a proposed native graph before changing any application files."""
from __future__ import annotations

import base64
from dataclasses import replace
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from tools import application_dependencies as capture

from . import (compact_edit, compact_graph as graph, compact_languages, compact_model as model, compact_project as project,
               compact_revisions, compact_session, compact_store as store, paths, snapshot, state)
from .common import DevError, decode, digest, encode, members, require, sha

PROPOSAL = 'library-candidate.json'


def register(sub):
    command = sub.add_parser('library', help='resolve and review native libraries without running the application')
    actions = command.add_subparsers(dest='operation', required=True)
    for name in ('add', 'update', 'remove', 'resolve'):
        action = actions.add_parser(name)
        if name != 'resolve':
            action.add_argument('identity', help='package name, module path, Maven group:name or C artifact ID')
        if name in ('add', 'update'):
            action.add_argument('--version', help='exact package version')
            action.add_argument('--path', help='application-owned input under libraries/')
            action.add_argument('--license', help='SPDX identifier for local C sources')
        action.add_argument('--feature', action='append', default=[])
        action.add_argument('--tag', action='append', default=[])
        group = action.add_mutually_exclusive_group()
        group.add_argument('--online', action='store_true', help='allow package registry access in the resolver only')
        group.add_argument('--offline', action='store_true')
    for name in ('list', 'review', 'pack', 'verify', 'restore', 'inspect'):
        action = actions.add_parser(name)
        if name == 'review':
            action.add_argument('--apply', action='store_true')
        if name == 'pack':
            action.add_argument('--out', type=Path, required=True)
            action.add_argument('--include-private', action='store_true')
        if name in ('restore', 'inspect', 'verify'):
            group = action.add_mutually_exclusive_group(required=True)
            group.add_argument('--from', dest='source', type=Path)
            if name == 'restore':
                group.add_argument('--registry', type=Path, help='independently selected HTTPS mirror configuration')
        action.add_argument('--offline', action='store_true')


def observe(directory, spec, pins, root=None):
    _, files = project.observe(directory, spec, pins, root)
    if not pins.dependencies and os.path.lexists(directory / 'libraries'):
        _, local = snapshot.observe(directory, ['libraries'], editor_noise=True)
        files.update(local)
    return files


def inputs(files):
    return {name: digest(raw) for name, raw in sorted(files.items())}


def display(previous, current):
    def details(selected):
        if not selected:
            return set()
        return {r['id'] for r in selected.summary()['packages']}
    before, after = details(previous), details(current)
    result = current.summary()
    result.update(added=sorted(after - before), removed=sorted(before - after))
    return result


def base_view(spec, kit, files):
    blank = replace(kit.pins, dependencies='', library_bytes='', library_origin='')
    source = {k: v for k, v in files.items() if k not in compact_languages.NATIVE.get(spec.language, ())}
    source.update(compact_languages.native_files(spec, kit.files))
    source[model.LOCK] = blank.render()
    return project.expand(spec, replace(kit, pins=blank, libraries=None), source)


def proposal(args, root, directory, spec, pins, installation, terminal):
    home = store.project_home(root, directory, create=True)
    kit = project.Template.cached(root, spec, pins)
    files = observe(directory, spec, pins, root)
    def check():
        require(observe(directory, spec, pins, root) == files and store.project_home(root, directory) == home,
                'inputs changed while resolving, previous lock retained')
        require(store.lookup(root, spec, pins) == installation, 'toolkit changed while resolving')

    candidate, request, parent = resolve_native(args, root, spec, kit, files, installation, home,
                                                 terminal, check, kit.libraries)
    pending = {'identity': candidate.identity, 'before': inputs(files), 'previous': pins.dependencies,
               'request': request, 'host': parent.name}
    with state.lock(home):
        check()
        state.atomic(home, PROPOSAL, pending)
    return {'libraries': display(kit.libraries, candidate), 'stage': 'candidate', 'changed': False,
            'next': 'lsf library review'}


def resolve_native(args, root, spec, kit, files, installation, home, terminal, check, previous):
    from . import helper_library
    pins = kit.pins
    view = base_view(spec, kit, files)
    request = {'action': args.operation, 'name': getattr(args, 'identity', None),
               'version': getattr(args, 'version', None), 'path': getattr(args, 'path', None),
               'license': getattr(args, 'license', None), 'online': args.online, 'features': args.feature, 'tags': args.tag}
    helper_library.check(request, spec.language)
    if request['path']:
        require(any(k == request['path'] or k.startswith(request['path'] + '/') for k in files),
                'local library not found under libraries/')
    local = [k for k in files if k.startswith('libraries/')]
    provision = installation['backend'] == 'wsl2' and not (root / 'wsl.json').exists()
    require(not args.offline or installation['backend'] in ('linux', 'wsl2'), 'offline mode refuses remote backends')
    decisions = [d for d in compact_session.decisions(view, installation, execute=False, provision=provision)
                 if d.scope != 'build']
    purpose = 'Resolve with the authenticated ' + spec.language + ' package tools'
    purpose += ' using configured registries' if args.online else ' with Internet sockets blocked'
    choices = {'manifest': pins.manifest, 'inputs': project.snapshot_of(files)['identity'],
               'remote': installation.get('sshDigest'), 'request': request}
    decisions.append(store.Decision('resolve', purpose + f' and {len(local)} local library files', choices))

    for decision in decisions:
        decision.confirm(home, ask=terminal.ask, check=check, duration=3600)
    check()
    label = compact_revisions.index(installation)
    def encoded(values):
        return {k: base64.b64encode(v).decode() for k, v in values.items()}
    prior = {k: v for k, v in previous.files.items() if k in
             ({'c': {capture.MANIFEST}, 'java': {'app/java-dependencies.json'},
               'rust': {'app/Cargo.lock'}}.get(spec.language, set()))} if previous else {}
    args_ = {'files': encoded(files), 'request': request, 'previous': encoded(prior),
             'direct': previous.index['direct'] if previous else []}
    with state.lock(root, label + '.lock', timeout=1):
        parent, connection = compact_revisions.obtain(root, installation, provision=provision, check=check,
                                                       allocate_port=compact_session.port)
        terminal.progress('resolving native inputs into a private candidate')
        check()
        reply = members(connection.call('library', args_, timeout=1800), {'size', 'key', 'transfer'})
        size, key, transfer = reply['size'], sha(reply['key']), sha(reply['transfer'])
        require(type(size) is int and 0 < size <= graph.MAX_BYTES, 'library-transfer-limit')
        def parts():
            offset = 0
            while offset < size:
                data = connection.call('library', {'part': offset, 'transfer': transfer})
                raw = base64.b64decode(data['data'], validate=True)
                require(data['part'] == offset and len(raw) == min(graph.CHUNK, size - offset), 'library-transfer-incomplete')
                offset += len(raw)
                yield raw
        try:
            candidate = graph.receive(root, spec, pins, key, parts())
        finally:
            connection.call('library', {'discard': transfer})
    check()
    return candidate, request, parent


def review(root, directory, spec, pins, apply):
    home = store.project_home(root, directory)
    require((home / PROPOSAL).is_file(), 'no pending library selection')
    pending = state.load(home, PROPOSAL)
    candidate = graph.Graph.open(root / graph.filename(pending['identity']), spec, pins, pending['identity'])
    previous = graph.Graph.open(root / graph.filename(pending['previous']), spec, pins, pending['previous']) \
        if pending['previous'] else None
    target = replace(pins, dependencies=candidate.identity, library_bytes=str(candidate.size),
                     library_origin=candidate.index['origin'])
    current = observe(directory, spec, pins, root)
    original = pending['before']
    after = {**candidate.native, model.LOCK: target.render()}
    identity = digest(encode([pending['identity'], original, pending['request']]))
    journal = state.load(home, compact_edit.JOURNAL) if (home / compact_edit.JOURNAL).exists() else {}
    interrupted = journal.get('action') == 'libraries-' + identity
    actions = {}
    observed = inputs(current)
    for name, value in after.items():
        before = original.get(name)
        if before == digest(value):
            continue
        if interrupted and current.get(name) == value:
            require(journal['files'].get(name) == {'before': before, 'after': digest(value)},
                    'library recovery conflicts with a later edit')
            if before is None:
                observed.pop(name)
            else:
                observed[name] = before
        actions[name] = (current.get(name), value)
    require(observed == original, 'stale library preview, resolve again')
    kit = project.Template.cached(root, spec, replace(target, dependencies='', library_origin='', library_bytes=''))
    candidate_view = project.expand(spec, replace(kit, pins=target, libraries=candidate), {**current, **after})
    # receive() already replayed the full closure before publishing it.
    # Graph.open checked these exact bytes again before projection.
    changes = display(previous, candidate)
    if apply:
        require(pending.get('reviewed') == identity, 'read lsf library review before applying this exact selection')
        require(state.load(home, PROPOSAL) == pending and current == observe(directory, spec, pins, root),
                'a newer library proposal or edit exists')
        if not interrupted or journal.get('pending'):
            compact_edit.apply(directory, home, actions, action='libraries-' + identity,
                               reviewed=original)
        require(project.resolve(directory, root).identity == candidate_view.identity, 'library activation interrupted')
        with state.lock(home):
            if state.load(home, PROPOSAL) == pending:
                (home / PROPOSAL).unlink()
    else:
        with state.lock(home):
            require(state.load(home, PROPOSAL) == pending, 'a newer proposal exists')
            state.atomic(home, PROPOSAL, {**pending, 'reviewed': identity})
    return {'libraries': changes, 'stage': 'accepted' if apply else 'review', 'files': list(actions),
            'next': 'lsf review' if apply else 'lsf library review --apply'}


def remote(policy, pins, directory):
    source = paths.absolute(policy.absolute())
    require(not source.is_relative_to(directory), 'choose a registry policy outside the application')
    config = members(decode(paths.read(source.parent, source.name, 8192)), {'url'}, {'authorizationEnv'})
    url = urlsplit(config['url'])
    require(url.scheme == 'https' and url.hostname and not (url.username or url.password or url.query or url.fragment)
            and not any(c in config['url'] for c in '\r\n\\'), 'invalid-library-registry')
    headers = {}
    if 'authorizationEnv' in config:
        variable = config['authorizationEnv']
        require(re.fullmatch(r'[A-Z][A-Z_0-9]{0,80}', variable), 'invalid-library-credential-setting')
        token = os.environ.get(variable, '')
        require(0 < len(token) <= 8192 and '\r' not in token and '\n' not in token, 'registry-credential-unavailable')
        headers['Authorization'] = 'Bearer ' + token
    request = Request(config['url'].rstrip('/') + '/' + graph.filename(pins.dependencies), headers=headers)
    try:
        with build_opener(ProxyHandler({}), capture.NoRedirect()).open(request, timeout=60) as response:
            require(response.status == 200 and not response.headers.get('Content-Encoding'), 'library-registry-format')
            while block := response.read(graph.CHUNK):
                yield block
    except OSError:
        raise DevError('library-registry-unavailable-or-unauthorized') from None


def restore(root, directory, spec, pins, *, source=None, registry=None, offline=False):
    require(pins.dependencies and bool(source) != bool(registry), 'choose a pinned library transfer or mirror')
    require(not (registry and offline), 'offline restore requires --from PACK')
    if registry and (root / graph.filename(pins.dependencies)).exists():
        return {'libraries': project.resolve(directory, root).libraries.summary(), 'stage': 'verified',
                'next': 'lsf review'}
    stream = graph.chunks(source.absolute()) if source else remote(registry, pins, directory)
    candidate = graph.receive(root, spec, pins, pins.dependencies, stream)
    project.resolve(directory, root)
    return {'libraries': candidate.summary(), 'stage': 'verified', 'next': 'lsf review'}


def dispatch(args, root, directory, spec, pins, installation, terminal):
    action = args.operation
    if action in ('add', 'update', 'remove', 'resolve'):
        return proposal(args, root, directory, spec, pins, installation, terminal)
    if action == 'review':
        return review(root, directory, spec, pins, args.apply)
    if action == 'restore':
        return restore(root, directory, spec, pins, source=args.source, registry=args.registry, offline=args.offline)
    if action == 'list' and not pins.dependencies:
        return {'stage': 'no libraries', 'next': 'lsf library add --help'}
    require(pins.dependencies, 'no library selection')
    if action in ('verify', 'inspect'):
        candidate = graph.Graph.open(args.source.absolute(), spec, pins, pins.dependencies)
        if action == 'verify':
            with tempfile.TemporaryDirectory(dir=root, prefix='verify-') as name:
                project.write_tree(Path(name), candidate.files)
                candidate.materialize(Path(name))
        return {'libraries': candidate.summary(), 'stage': 'verified' if action == 'verify' else 'inspected'}
    selected = project.resolve(directory, root).libraries
    if action == 'pack':
        target = paths.absolute(args.out.absolute())
        require(not target.is_relative_to(directory) and not target.is_relative_to(root),
                'export outside the project and installation')
        require(selected.index['origin'] == 'public' or args.include_private,
                'use --include-private to export local or private inputs to a trusted recipient')
        with tempfile.TemporaryDirectory(dir=target.parent) as name:
            path = Path(name) / 'transfer'
            with path.open('xb') as output:
                for block in graph.chunks(selected.path):
                    output.write(block)
            graph.Graph.open(path, spec, pins, pins.dependencies)
            paths.rename_new(path, target, 'export destination exists')
    return {'libraries': selected.summary(), 'stage': 'exported' if action == 'pack' else 'current'}
