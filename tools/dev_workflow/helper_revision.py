"""Disposable application runtimes sharing one verified tool installation.

The outer RPC is always addressed to its registered controller. An inner
revision has a separate owner, port, runtime, signing authority and journal.
Its only shared inputs are the selected compiler and original release assets.
"""
from __future__ import annotations

import os
from pathlib import Path
import re

from . import assets, paths, state
from .common import digest, encode, members, require, sha

DIRECTORY = 'r'
CONTEXT = 'developmentRevision'
OWNER = 'revision-owner.json'
ALLOWED = frozenset(('status', 'logs', 'up', 'down', 'recover', 'purge', 'doctor', 'snapshot',
                     'build', 'build-status', 'cancel-build', 'deploy', 'invoke', 'test', 'prepare-test',
                     'executable-approval-request', 'capture-begin', 'capture-chunk', 'capture-finish',
                     'preflight', 'install', 'web', 'handoff', 'editor'))


def validate(value):
    members(value, {'workspace', 'claim', 'hostClaim', 'host', 'assets', 'manifest', 'runtime', 'port'})
    for name in ('claim', 'hostClaim', 'assets', 'manifest', 'runtime'):
        sha(value[name])
    require(type(value['port']) is int and 1024 <= value['port'] <= 65535, 'revision-port-range')
    for key in ('workspace', 'host'):
        require(re.fullmatch('test-[a-f0-9]{24}', value[key]), 'invalid-revision-identity')
    require(value['workspace'] != value['host'], 'distinct-revision-required')
    return value


def compiler_root(root: Path) -> Path:
    if root.parent.name != DIRECTORY or not (root / OWNER).exists():
        return root
    context = validate(state.load(root, OWNER))
    require(context['workspace'] == root.name and state.load(root, 'owner.json').get('candidateClaim') ==
            digest(encode(context)), 'revision-identity-changed')
    host = state.workspace(root.parent.parent, context['host'])
    require(state.load(host, 'owner.json').get('candidateClaim') == context['hostClaim']
            and not state.purge_pending(host) and not state.helper_purged(host), 'unavailable-revision-host')
    return host


def protect(host):
    """Called under the host controller lock before its first destructive step."""
    registry = host.parent / DIRECTORY
    if not os.path.lexists(registry) or host.parent.name == DIRECTORY:
        return
    paths.private_root(registry)
    for entry in registry.iterdir():
        if entry.name == 'registry.lock':
            continue
        require(re.fullmatch('test-[a-f0-9]{24}', entry.name), 'unknown-revision-directory')
        if not state.helper_purged(entry):
            require(validate(state.load(entry, OWNER))['host'] != host.name, 'retire-application-revisions-first')


def install(host, registry, context, *, expected_host=None):
    from . import candidate_workspace, helper
    from tools.native_runtime.layout import Layout
    with state.lock(host, create=False):
        current = candidate_workspace.observe_locked(host, context['hostClaim'])
        if expected_host is not None:
            require(digest(encode(current)) == expected_host, 'workspace installation changed')
        tools = current['tools']
        require(current['compilerManifestSha256'] == context['manifest'], 'revision-tools-changed')
        require(current['releaseManifestSha256'] == context['runtime'], 'revision-runtime-changed')
        source = assets.directory(host, context['assets'])
        verified = assets.receive(host, 'asset-finish', {'identity': context['assets']})
        require(verified['directory'] == str(source) and verified['complete'], 'incomplete-revision-assets')
        if not registry.exists():
            paths.new_directory(registry)
        root = state.reserve(registry, context['workspace'], digest(encode(context)), resume=True, confirmed=False)
        with state.lock(root):
            require(not state.helper_purged(root) and not state.purge_pending(root)
                    and not (root / 'project.json').exists(), 'revision-has-already-started')
            if not (root / OWNER).exists():
                state.atomic(root, OWNER, context)
            require(state.load(root, OWNER) == context and compiler_root(root) == host, 'revision-owner-changed')
            state.atomic(root, 'tool-selection.json', tools)
            native = Layout.local(root / 'runtime')
            if not native.state.exists() or native.transaction.exists():
                result = helper.install(root, {'version': tools['version'], 'profile': 'local-experimental-v1',
                    'allowCandidate': True, 'consent': True, 'port': context['port'],
                    'resume': native.transaction.exists(), 'releaseDirectory': str(source / 'release'),
                    'publisherPolicy': str(source / 'trust/publisher-policy.json'),
                    'trustedRoot': str(source / 'trust/trusted_root.jsonl'), 'verifier': str(source / 'trust/gh')})
                require(result['releaseManifestSha256'] == context['runtime'], 'revision-runtime-mismatch')
            return {'workspace': root.name, 'tools': tools, 'claim': digest(encode(context))}


def prior_tools(registry, context, selected):
    """Offer the previous local SDK copy as untrusted bytes, never as an executable path."""
    from . import build_cache
    members(selected, {'workspace', 'attempt', 'buildKey'})
    name = selected['workspace']
    require(re.fullmatch('test-[a-f0-9]{24}', name) and name != context['workspace']
            and re.fullmatch('[a-f0-9]{32}', selected['attempt']), 'invalid-prior-revision')
    previous = state.workspace(registry, name)
    owner = validate(state.load(previous, OWNER))
    require(owner['workspace'] == name and compiler_root(previous).name == context['host']
            and all(owner[k] == context[k] for k in ('host', 'hostClaim', 'manifest', 'runtime', 'assets')),
            'prior-revision-host-mismatch')
    last = state.load(previous, 'last-deployment.json')
    require(last['attempt'] == selected['attempt'] and last['buildKey'] == sha(selected['buildKey']),
            'prior-revision-selection-changed')
    attempt = previous / 'builds' / last['attempt']
    entry = build_cache.owner(attempt)
    require(entry['state'] == 'complete' and entry['key'] == last['buildKey'], 'prior-build-incomplete')
    return attempt / 'source/build-cache'


def route(request, controller):
    from . import helper
    arguments = dict(request['arguments'])
    context = validate(arguments.pop(CONTEXT))
    require(request['operation'] in ALLOWED and request['workspace'] == context['host'], 'revision-host-required')
    host = state.workspace(controller, context['host'])
    require(state.load(host, 'owner.json').get('candidateClaim') == context['hostClaim'],
            'revision-host-claim-changed')
    registry = controller / DIRECTORY
    prepare_state = request['operation'] == 'install' and 'prepareStateRoots' in arguments
    if prepare_state:
        members(arguments, {'prepareStateRoots'})
        require(arguments['prepareStateRoots'] is True, 'explicit-state-root-preparation-required')
    elif request['operation'] == 'install':
        members(arguments, {'createRevision'}, {'expectedHost'})
        require(arguments['createRevision'] is True, 'explicit-revision-installation-required')
        expected = sha(arguments['expectedHost']) if 'expectedHost' in arguments else None
        return install(host, registry, context, expected_host=expected)
    root = state.workspace(registry, context['workspace'])
    require(state.load(root, OWNER) == context and compiler_root(root) == host, 'different-revision-owner')
    if request['operation'] == 'status' and 'candidateSetup' in arguments:
        from . import candidate_workspace
        return candidate_workspace.observe(root, arguments)
    options = {}
    if request['operation'] == 'build' and 'priorTools' in arguments:
        options['prior_tools'] = prior_tools(registry, context, arguments.pop('priorTools'))
    return helper.operate({**request, 'workspace': root.name, 'arguments': arguments}, root, prepare_state,
                          request['operation'] == 'status' and 'transaction' in arguments, **options)
