"""Reclaim only reproducible expansions backed by a verified local archive."""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile

from tools.dev_workflow import bundle, candidate_inputs, paths, state, toolkit_versions as versions
from tools.dev_workflow.common import DevError, decode, digest, encode, require, sha


def references(root):
    """Anything outside the compact installer, or in doubt, retains its bytes."""
    uses, known, defaults = defaultdict(set), {}, set()
    for path in root.iterdir():
        name = path.name
        if name.startswith('kit-'):
            require(re.fullmatch(r'kit-[0-9a-f]{64}\.json', name), 'damaged kit record')
            record = state.load(root, name)
            key = sha(record['bundle'])
            if key in known:
                require(record['manifest'] == known[key]['manifest'], 'conflicting bundle records')
            known[key] = record
        elif name.startswith('current-') and name.endswith('.json'):
            link = paths.relative(state.load(root, name)['selection'])
            require(re.fullmatch(r'kit-[0-9a-f]{64}\.json', link), 'unexpected toolkit link')
            defaults.add(sha(state.load(root, link)['bundle']))
        elif name.startswith('keep-'):
            item = state.load(root, name)
            key = sha(item['bundle'])
            require(name == 'keep-' + key[7:] + '.json', 'damaged offline pin')
            uses[key].add('offline pin')
        elif name.startswith('app-'):
            paths.private_root(path)
            if (path / 'pin.json').exists():
                key = sha(state.load(path, 'pin.json')['bundle'])
                uses[key].add('project ' + name[4:16])
            elif any(p.name.startswith(('approve-', 'trial-', 'session.', 'previous-lock.')) for p in path.iterdir()):
                uses['*'].add('pending approval or retained checkout')
        elif path.is_dir() and (path / 'tool-selection.json').exists():
            tools = state.load(path, 'tool-selection.json')
            uses[sha('sha256:' + tools['bundle'])].add('local workspace')
        elif path.is_dir() and (path / 'candidate-setup.json').exists():
            uses['*'].add('interrupted setup')
    return uses, known, defaults


def archive(root, record, *, verify):
    """An arbitrary path saved in a project cannot become a recovery source."""
    folder = Path(record['directory'])
    require(folder.name == 'inputs' and folder.parent.parent == root and
            re.fullmatch('distribution-[a-f0-9]{64}', folder.parent.name), 'external selection retained')
    policy = state.load(folder.parent, 'verified.json')
    role = candidate_inputs.PROFILES[record['profile']].directory(record['language'])
    require(policy['bundles'][role] == record['bundle'] and policy['selectionSha256'] == record['receipt'],
            'different recovery receipt')
    directory = folder / role
    value = decode(paths.read(directory, 'developer-bundle.json', bundle.MAX_MANIFEST), bundle.MAX_MANIFEST)
    inventory = bundle.manifest(value, target='linux-x86_64', version=record['version'], commit=record['source'])
    resource = inventory['archive']
    require(digest(encode(inventory)) == record['manifest'] and resource['sha256'] == record['bundle'],
            'different archive inventory')
    if verify:
        require(paths.digest_file(directory, resource['name'], bundle.MAX_BUNDLE)
                == (resource['sha256'], resource['size']), 'local recovery archive damaged')
    return directory, inventory


def catalog(root, *, explicit=None, verify=False):
    uses, known, defaults = references(root)
    result = []
    remaining = set(known)
    cache = root / 'bundles'
    if cache.exists():
        paths.private_root(cache)
        for slot in sorted(cache.iterdir()):
            if not re.fullmatch('[a-f0-9]{64}', slot.name):
                result.append({'temporary': True, 'retainedBy': ['unrecognized or interrupted extraction']})
                continue
            key = 'sha256:' + slot.name
            remaining.discard(key)
            reasons = uses[key] | uses['*']
            if key in defaults and key != explicit:
                reasons.add('default toolkit')
            row = {'bundle': key, 'retainedBy': sorted(reasons), 'recoverable': False}
            result.append(row)
            if key not in known:
                row['retainedBy'].append('external or unregistered cache')
                continue
            try:
                _, inventory = archive(root, known[key], verify=verify and not reasons)
                row['recoverable'] = True
                require(bundle.cached(slot) == inventory, 'different expansion')
                row['bytes'] = sum(f['size'] for f in inventory['files']) + len(encode(inventory))
                if verify and not reasons:
                    bundle.executable_tree(slot, inventory)
                    bundle.verify_cache(slot, inventory)
            except (OSError, KeyError, ValueError, TypeError, DevError):
                row['retainedBy'].append('missing proof or damaged expansion')
    for key in remaining:
        result.append({'bundle': key, 'missing': True, 'retainedBy': ['restore to expand this toolkit']})
    return result


@contextmanager
def maintenance(root):
    from tools.lsf_inventory import writer
    with writer(root, wait=0), state.lock(root, 'catalog.lock'), state.lock(root, 'bundle.lock'), versions.exclusive(root):
        yield


def reclaim(root, record):
    """Resume a detached removal by exact inventory. Unknown files are never removed."""
    _, manifest = archive(root, record, verify=True)
    identity = sha(record['bundle'])[7:]
    slot = root / 'bundles' / identity
    retired = root / ('pruning-' + identity)
    journal = retired.name + '.json'
    receipt = {'bundle': record['bundle'], 'manifest': record['manifest']}
    if (root / journal).exists():
        require(state.load(root, journal) == receipt, 'unfinished removal identity changed')
    else:
        require(not os.path.lexists(retired), 'uncertain previous removal, keep the files')
        bundle.executable_tree(slot, manifest)
        bundle.verify_cache(slot, manifest)
        state.atomic(root, journal, receipt)
    if not os.path.lexists(retired) and slot.exists():
        bundle.executable_tree(slot, manifest)
        bundle.verify_cache(slot, manifest)
        os.rename(slot, retired)
    if os.path.lexists(retired):
        paths.private_root(retired)
        pending = set()
        for row in [*manifest['files'], {'path': 'verified-bundle.json',
                'size': len(encode(manifest)), 'sha256': digest(encode(manifest))}]:
            path = retired / paths.relative(row['path'])
            if os.path.lexists(paths.filesystem_path(path)):
                require(paths.digest_file(retired, row['path'], bundle.MAX_BUNDLE)
                        == (row['sha256'], row['size']), 'cache changed during removal')
                os.unlink(paths.filesystem_path(path))
            while path.parent != retired:
                pending.add(path.parent)
                path = path.parent
        for parent in sorted(pending, key=lambda p: len(p.parts), reverse=True):
            if os.path.lexists(paths.filesystem_path(parent)):
                with paths.directory(parent):
                    pass
                os.rmdir(paths.filesystem_path(parent))
        retired.rmdir()
    (root / journal).unlink()


def repair(root, record):
    """Verify a fresh private extraction first, preserving any damaged or unknown files."""
    source, inventory = archive(root, record, verify=True)
    needed = sum(r['size'] for r in inventory['files'])
    require(shutil.disk_usage(root).free > needed, 'insufficient free space for a separate verified copy')
    cache = root / 'bundles'
    if not cache.exists():
        paths.new_directory(cache)
    paths.private_root(cache)
    slot = cache / sha(record['bundle'])[7:]
    retained = None
    with tempfile.TemporaryDirectory(prefix='.repair-', dir=root) as scratch:
        replacement = Path(scratch) / 'verified'
        bundle.extract(source, inventory, replacement)
        bundle.executable_tree(replacement, inventory)
        bundle.verify_cache(replacement, inventory)
        if os.path.lexists(slot):
            paths.private_root(slot)
            retained = root / ('retained-' + slot.name + '-' + secrets.token_hex(8))
            os.rename(slot, retained)
        try:
            os.rename(replacement, slot)
        except OSError:
            if retained and not os.path.lexists(slot):
                os.rename(retained, slot)
            raise
    return {'verified': True, 'retained': retained.name if retained else None, 'network': False}


def installed_source(root, source):
    if any(row['source'] == source for row in references(root)[1].values()):
        return True
    # A client-only selection has a launcher receipt but never a compiler kit.
    for file in root.glob('installed-*.json'):
        selected = state.load(root, file.name)['selection']
        require(file.name == versions.key(selected), 'damaged installation selector')
        if selected['sourceCommit'] == source:
            return True
    return False


def action(root, args, report):
    applied = args.apply
    if args.action in ('block', 'unblock'):
        source = args.source
        require(source and versions.SOURCE.fullmatch(source), 'select a full --source commit')
        name = 'blocked-' + source + '.json'
        selected = {'sourceCommit': source}
        require(versions.blocked(root, source) or installed_source(root, source), 'choose an installed source')
        if applied:
            if args.action == 'block':
                state.atomic(root, name, selected)
            else:
                require(versions.blocked(root, source), 'source was not blocked')
                (root / name).unlink()
        return report(args.json, action=args.action, source=source, changed=applied, scope='local user only')
    key = sha(args.bundle or '')
    use, known, _ = references(root)
    require(key in known, 'select one installed --bundle digest')
    name = 'keep-' + key[7:] + '.json'
    if args.action == 'repair':
        if not applied:
            archive(root, known[key], verify=True)
            return report(args.json, bundle=key, preview=True, network=False,
                          next='lsf cache repair --bundle ' + key + ' --apply retains the damaged copy')
        return report(args.json, bundle=key, **repair(root, known[key]))
    if applied:
        if args.action == 'pin':
            state.atomic(root, name, {'bundle': key})
        else:
            require('offline pin' in use[key], 'no explicit offline pin')
            (root / name).unlink()
    return report(args.json, action=args.action, bundle=key, changed=applied, otherReferences=sorted(use[key] - {'offline pin'}))
