"""Read-only local host and receipt inspection, plus guarded transfer reclamation."""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
import errno
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import sys
import time

from tools.dev_workflow.public_options import Parser
from tools.dev_workflow import bundle, paths, state
from tools.dev_workflow.common import DevError, digest, encode, require, sha


def free(path):
    return shutil.disk_usage(next(p for p in (path, *path.parents) if p.is_dir())).free


def local_slots(root):
    """Report frontend reservations only. A remote account can have its own limit."""
    if not os.path.lexists(root):
        return None
    try:
        paths.private_root(root)
        hosts = state.occupied(root)
        revisions = 0
        registry = root / 'revisions'
        if os.path.lexists(registry):
            paths.private_root(registry)
            revisions = state.occupied(registry)
    except (OSError, ValueError):
        return {'status': 'unavailable, check private workspace permissions'}
    result = {'hosts': hosts, 'revisions': revisions, 'limitPerRegistry': state.MAX_WORKSPACES}
    if max(hosts, revisions) >= state.MAX_WORKSPACES:
        result['next'] = state.CAPACITY_HELP
    return result


def host(root, backend, ssh=None):
    supported = {'linux': ('linux', 'ssh', 'devcontainer', 'client'),
                 'win32': ('wsl2', 'ssh', 'devcontainer')}.get(sys.platform, ())
    needs = []
    if backend not in supported:
        needs.append('choose a supported backend')
    remote = backend in ('ssh', 'devcontainer')
    from tools import lsf_host
    details = lsf_host.requirements(backend, ssh, needs)
    if not shutil.which('gh'):
        needs.append('install an independent GitHub CLI 2.96 or later for first use or import')
    name = 'lsf.exe' if os.name == 'nt' else 'lsf'
    expected = Path(sys.executable).parent / name
    on_path = shutil.which(name)
    if not on_path or Path(on_path).resolve() != expected.resolve():
        needs.append('check PATH or use the reported Python command from a fresh terminal')
    return {**details, 'platform': sys.platform, 'kernel': platform.release(), 'architecture': platform.machine(),
            'python': platform.python_version(), 'helper': None if backend == 'client' else 'Linux x86_64, Python 3.13.17',
            'backend': backend, 'supported': list(supported), 'freeBytes': free(root),
            'command': str(sys.executable) + ' -I -m latent_service_fabric', 'requirements': needs,
            'node': 'unused' if backend == 'client' else 'private loopback, free unprivileged port required',
            'remote': 'not contacted' if remote else None,
            'localWorkspaceSlots': None if backend == 'client' else local_slots(root),
            'managedImage': (root / 'wsl.json').is_file() if backend == 'wsl2' else None,
            'readyForPreparation': not needs}


@contextmanager
def writer(root, *, wait=900):
    """Serialize cold restores. Do not retry an exception from inside the lock."""
    deadline = time.monotonic() + wait
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(state.lock(root, 'install.lock', timeout=1))
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN) or time.monotonic() >= deadline:
                    raise
        yield


def sizes(root):
    """Count ordinary tree entries without opening credentials or following links."""
    files = 0
    logical = 0
    allocated = 0
    pending = [root]
    while pending:
        parent = pending.pop()
        with paths.directory(parent):
            with os.scandir(paths.filesystem_path(parent)) as entries:
                for entry in entries:
                    # On Windows the directory enumeration omits file identity and link count.
                    info = Path(entry.path).lstat() if os.name == 'nt' else entry.stat(follow_symlinks=False)
                    require(not getattr(info, 'st_file_attributes', 0) & 0x400, 'unexpected-installation-link')
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(parent / entry.name)
                    else:
                        paths.regular(info)
                        logical += info.st_size
                        allocated += getattr(info, 'st_blocks', 0) * 512
                        files += 1
                    require(files + len(pending) <= 150000, 'installation-inventory-limit')
    return {'files': files, 'bytes': logical, 'allocatedBytes': allocated if os.name == 'posix' else None}


def scan(root, *, explicit=None, verify=False):
    from tools import lsf_cache
    from tools.dev_workflow import toolkit_versions as versions
    records, packages, partial, references = [], {}, {}, []
    dependencies, pending, quarantined = 0, [], 0
    expansions = []
    distributions = set()
    if root.exists():
        paths.private_root(root)
        for file in sorted(root.iterdir()):
            if re.fullmatch('kit-[0-9a-f]{64}.json', file.name):
                kit = state.load(root, file.name)
                result = {k: kit[k] for k in ('language', 'source', 'profile', 'backend', 'bundle', 'version')}
                slot = root / 'bundles' / sha(kit['bundle'])[7:]
                result['blocked'] = versions.blocked(root, kit['source'])
                result['update'] = 'lsf update --plan, then lsf update --stage using a newer release'
                if slot.exists():
                    try:
                        inventory = bundle.cached(slot)
                        require(digest(encode(inventory)) == kit['manifest'], 'damaged-toolkit-inventory')
                        result['unpackedBytes'] = sum(r['size'] for r in inventory['files'])
                        packages[slot] = sizes(slot)
                    except (OSError, KeyError, ValueError, TypeError, DevError):
                        result['damaged'] = 'review lsf cache repair --bundle ' + kit['bundle']
                else:
                    result['missing'] = 'restore pinned tools'
                records.append(result)
            elif re.fullmatch('distribution-[0-9a-f]{64}', file.name):
                distributions.add(file)
            elif re.fullmatch('installed-[0-9a-f]{64}.json', file.name):
                installation = state.load(root, file.name)
                require(re.fullmatch('distribution-[0-9a-f]{64}', installation['folder']),
                        'unexpected-installation-receipt')
                folder = root / installation['folder']
                packages[folder] = sizes(folder)
                references.append(installation['selection'])
            elif re.fullmatch('app-[0-9a-f]{64}', file.name) and (file / 'pin.json').is_file():
                item = state.load(file, 'pin.json')
                references.append({'project': file.name[4:16], **{k: item[k] for k in (
                    'language', 'profile', 'bundle', 'version', 'backend')}})
            elif re.fullmatch(r'graph-[a-f0-9]{64}\.lsf', file.name):
                info = file.lstat()
                paths.regular(info)
                dependencies += info.st_size
            elif re.fullmatch(r'pruning-[a-f0-9]{64}\.json', file.name):
                pending.append('sha256:' + file.name[8:-5])
            elif re.fullmatch(r'retained-[a-f0-9]{64}-[a-f0-9]{16}', file.name):
                quarantined += 1
            elif file.name == 'pending-assets':
                paths.private_root(file)
                for item in file.iterdir():
                    require(re.fullmatch('[a-f0-9]{64}', item.name), 'unknown-pending-asset')
                    paths.regular(item.lstat())
                    partial[item.name] = item.stat().st_size
        expansions = lsf_cache.catalog(root, explicit=explicit, verify=verify)
    reclaim = {row['bundle']: row['bytes'] for row in expansions if not row['retainedBy'] and row.get('recoverable')}
    return {'kits': records, 'pins': references, 'objects': len(packages), 'expansions': expansions,
            'cachedBundles': sum(not v.get('missing') for v in expansions), 'reclaim': reclaim,
            'unfinishedRemovals': pending, 'retainedDamagedCopies': quarantined,
            'retainedDistributions': len(distributions - packages.keys()),
            'protectedLibraryBytes': dependencies,
            'trust': 'local block records only, publisher revocation status unavailable offline',
            'bundleQuota': bundle.MAX_CACHED_BUNDLES, 'freeBytes': free(root),
            'sharedBytes': sum(r['bytes'] for r in packages.values()),
            'allocatedBytes': sum(r['allocatedBytes'] for r in packages.values()) if os.name == 'posix' else None,
            'logicalProjectBytes': sum(r.get('unpackedBytes', 0) for r in records for pin in references
                                       if pin.get('bundle') == r['bundle']),
            'reclaimableBytes': sum(partial.values()) + sum(reclaim.values()), 'partial': partial,
            'retained': 'installed selections, private inputs, workspace state and credentials',
            'scope': 'local desktop only, excludes backend and native server storage'}


def cache_parser():
    parser = Parser(prog='lsf cache')
    parser.add_argument('action', nargs='?', default='list',
                        choices=('list', 'prune', 'pin', 'unpin', 'repair', 'block', 'unblock'))
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--bundle')
    parser.add_argument('--source')
    return parser


def cache(argv, root, report, *, default=False):
    from tools import lsf_cache
    from tools.dev_workflow import toolkit_versions as versions
    args = cache_parser().parse_args(argv)
    require(not args.apply or args.action != 'list', 'choose-what-to-prune')
    require(not args.source or versions.SOURCE.fullmatch(args.source), 'provide an exact --source commit')
    if args.source and default:
        root = versions.folder(root, args.source)
    if args.action == 'list':
        result = scan(root)
        if default and not args.source and root.parent.is_dir():
            paths.private_root(root.parent)
            result['otherVersions'] = []
            for item in sorted(root.parent.iterdir()):
                if item != root and re.fullmatch('lsf-[0-9a-f]{16}', item.name):
                    other = scan(item)
                    result['otherVersions'].append({k: other[k] for k in (
                        'kits', 'pins', 'logicalProjectBytes', 'sharedBytes', 'reclaimableBytes')})
        return report(args.json, **result)
    if args.action != 'prune':
        paths.private_root(root)
        if args.apply:
            with lsf_cache.maintenance(root):
                return lsf_cache.action(root, args, report)
        return lsf_cache.action(root, args, report)
    explicit = sha(args.bundle) if args.bundle else None
    def plan():
        result = scan(root, explicit=explicit, verify=True)
        if explicit:
            require(explicit in result['reclaim'] or explicit in result['unfinishedRemovals'],
                    'keep this bundle, used or not backed by a verified local archive')
            result['partial'] = {}
            result['reclaim'] = {k: v for k, v in result['reclaim'].items() if k == explicit}
            result['reclaimableBytes'] = sum(result['reclaim'].values())
            result['unfinishedRemovals'] = [k for k in result['unfinishedRemovals'] if k == explicit]
        return result
    before = plan()
    if not args.apply or not (before['partial'] or before['reclaim'] or before['unfinishedRemovals']):
        return report(args.json, **before, preview=not args.apply,
                      next='lsf cache prune --apply discards interrupted downloads and verified unused expansions')
    # A reader publishes a lease before loading a toolkit or starting an executable.
    with lsf_cache.maintenance(root):
        current = plan()
        require(all(current[k] == before[k] for k in ('partial', 'reclaim', 'unfinishedRemovals')),
                'transfers or pins changed, review prune again')
        _, known, _ = lsf_cache.references(root)
        for key in sorted(set(current['reclaim']) | set(current['unfinishedRemovals'])):
            lsf_cache.reclaim(root, known[key])
        folder = root / 'pending-assets'
        if current['partial']:
            with paths.directory(folder):
                for name, size in current['partial'].items():
                    info = (folder / name).lstat()
                    paths.regular(info)
                    require(info.st_size == size, 'interrupted transfer changed')
                    (folder / name).unlink()
        report(args.json, reclaimedBytes=before['reclaimableBytes'],
               next='lsf restore re-expands local archives offline. Only interrupted downloads need network access.')
