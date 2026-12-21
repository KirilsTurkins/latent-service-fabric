"""Small data-only member selection shared by the installer and the project frontend."""
from __future__ import annotations

from types import SimpleNamespace

from . import paths
from .common import require, sha


def choose(doc, lock, root, here, requested, *, affected, all_members, command, action):
    """Select public SDK pins only. The authenticated frontend validates and opens application inputs."""
    require(isinstance(doc.get('workspace'), dict) and isinstance(doc.get('member'), list)
            and 1 <= len(doc['member']) <= 32, 'invalid-workspace-members')
    members = {}
    locations = []
    for row in doc['member']:
        require(isinstance(row, dict) and isinstance(row.get('name'), str) and isinstance(row.get('language'), str)
                and isinstance(row.get('calls', ''), str), 'invalid-workspace-member')
        name = paths.relative(row['name'])
        directory = paths.relative(row.get('path', name))
        alias = paths.alias(directory)
        require(name not in members and '/' not in name and not paths.excluded(directory)
                and all(not p.startswith('.') for p in directory.split('/')), 'invalid-workspace-member')
        require(not any(alias == other or alias.startswith(other + '/') or other.startswith(alias + '/')
                        for other in locations), 'overlapping-workspace-members')
        locations.append(alias)
        members[name] = SimpleNamespace(name=name, path=directory, target=row.get('calls', '').partition('.')[0],
                                        language=row['language'], template=row.get('template', 'greeting'))
    all_members |= (not requested and not affected and
                    (command in ('workspace', 'update', 'rollback') or command in ('restore', 'lock') and root == here))
    names = selection(members, doc['workspace'].get('entry'), root, here, requested,
                      affected=affected, all_members=all_members)
    names = list(names)
    for name in tuple(names):
        target = members[name].target
        if target and target not in names:
            require(target in members, 'unknown-workspace-provider')
            names.append(target)
    result = []
    for name in names:
        member = members[name]
        language = member.language
        if not lock:
            require(command == 'workspace' and action in ('lock', 'recover') or command == 'lock',
                    'missing-workspace-lock')
            result.append((root, language, member.template, None))
            break
        require(lock.get('kind') == 'workspace' and isinstance(lock.get('members'), dict)
                and isinstance(lock.get('sdk'), dict), 'invalid-workspace-lock')
        if command in ('workspace', 'lock') and language not in lock['sdk'] and action in ('lock', 'recover', None):
            continue
        if command not in ('workspace', 'lock'):
            require(member.template in ('greeting', 'shipping', 'word-count')
                    and lock['members'].get(name) == language + '-' + member.template,
                    'workspace-member-pin-changed')
        sdk = lock['sdk'][language]
        require(isinstance(sdk, dict) and set(sdk) == {'bundle', 'manifest'} and isinstance(lock['release'], dict),
                'invalid-workspace-sdk')
        item = {**lock['release'], 'bundle': sha(sdk['bundle']), 'manifest': sha(sdk['manifest']), 'language': language}
        if not any(existing[1] == language for existing in result):
            result.append((root, language, member.template, item))
    require(result, 'install-the-new-member-toolkit-before-locking')
    if command == 'offline':
        require(len(result) == 1, 'pack-one-workspace-language-at-a-time-using-member')
    return result


def selection(members, entry, root, here, requested, *, affected=False, all_members=False):
    require(not (all_members and (requested or affected)), 'choose one selection or --all')
    if all_members:
        return order(members, members)
    inside = next((name for name, row in members.items() if here.is_relative_to(root / row.path)), None)
    if requested:
        found = [n for n, row in members.items() if requested in (n, row.path)]
        require(len(found) == 1 and (not inside or found[0] == inside), 'unknown, ambiguous or mismatched workspace member')
        inside = found[0]
    selected = inside or entry or (next(iter(members)) if len(members) == 1 else None)
    require(isinstance(selected, str) and selected in members, 'choose --member NAME or --all')
    result = [selected]
    if affected:
        result.extend(n for n, member in members.items() if member.target == selected)
    return result


def order(members, names):
    result, visiting = [], set()

    def visit(name):
        require(name in members and name not in visiting, 'missing or cyclic local provider')
        if name in result:
            return
        visiting.add(name)
        child = members[name].target
        if child:
            visit(child)
        result.append(name)
        visiting.remove(name)

    for name in names:
        visit(name)
    return result
