"""Read-only local host and receipt inspection, plus guarded transfer reclamation."""
from __future__ import annotations

import argparse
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

from tools.dev_workflow import bundle, paths, state
from tools.dev_workflow.common import DevError, digest, encode, require, sha


def free(path):
    return shutil.disk_usage(next(p for p in (path, *path.parents) if p.is_dir())).free


def host(root, backend, ssh=None):
    supported = {'linux': ('linux', 'ssh', 'devcontainer', 'client'),
                 'win32': ('wsl2', 'ssh', 'devcontainer')}.get(sys.platform, ())
    needs = []
    if backend not in supported:
        needs.append('choose a supported backend')
    remote = backend in ('ssh', 'devcontainer')
    if remote:
        if not (ssh and Path(ssh).is_file()):
            needs.append('select the provisioned SSH backend and pinned host key with --ssh-backend')
        if not shutil.which('ssh'):
            needs.append('install OpenSSH')
    if backend == 'wsl2' and not shutil.which('wsl.exe'):
        needs.append('enable WSL2 before provisioning')
    if backend == 'linux' and sys.platform == 'linux':
        if os.getuid() == 0:
            needs.append('run guest development as an ordinary Linux user')
        if not os.access('/usr/local/bin/python3.13', os.X_OK):
            needs.append('install the dedicated Linux helper interpreter at /usr/local/bin/python3.13')
    if not shutil.which('gh'):
        needs.append('install an independent GitHub CLI 2.96 or later for first use or import')
    name = 'lsf.exe' if os.name == 'nt' else 'lsf'
    expected = Path(sys.executable).parent / name
    on_path = shutil.which(name)
    if not on_path or Path(on_path).resolve() != expected.resolve():
        needs.append('check PATH or use the reported Python command from a fresh terminal')
    return {'platform': sys.platform, 'kernel': platform.release(), 'architecture': platform.machine(),
            'python': platform.python_version(), 'helper': None if backend == 'client' else 'Linux x86_64, Python 3.13.17',
            'backend': backend, 'supported': list(supported), 'freeBytes': free(root),
            'command': str(sys.executable) + ' -I -m latent_service_fabric', 'requirements': needs,
            'node': 'unused' if backend == 'client' else 'private loopback, free unprivileged port required',
            'remote': 'not contacted' if remote else None,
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
                    info = entry.stat(follow_symlinks=False)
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


def scan(root):
    records, packages, partial, references = [], {}, {}, []
    if root.exists():
        paths.private_root(root)
        for file in sorted(root.iterdir()):
            if re.fullmatch('kit-[0-9a-f]{64}.json', file.name):
                kit = state.load(root, file.name)
                result = {k: kit[k] for k in ('language', 'source', 'profile', 'backend', 'bundle', 'version')}
                slot = root / 'bundles' / sha(kit['bundle'])[7:]
                if slot.exists():
                    inventory = bundle.cached(slot)
                    require(digest(encode(inventory)) == kit['manifest'], 'damaged-toolkit-inventory')
                    result['unpackedBytes'] = sum(r['size'] for r in inventory['files'])
                    packages[slot] = sizes(slot)
                else:
                    result['missing'] = 'restore pinned tools'
                records.append(result)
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
            elif file.name == 'pending-assets':
                paths.private_root(file)
                for item in file.iterdir():
                    require(re.fullmatch('[a-f0-9]{64}', item.name), 'unknown-pending-asset')
                    paths.regular(item.lstat())
                    partial[item.name] = item.stat().st_size
    return {'kits': records, 'pins': references, 'objects': len(packages),
            'bundleQuota': bundle.MAX_CACHED_BUNDLES, 'freeBytes': free(root),
            'sharedBytes': sum(r['bytes'] for r in packages.values()),
            'allocatedBytes': sum(r['allocatedBytes'] for r in packages.values()) if os.name == 'posix' else None,
            'logicalProjectBytes': sum(r.get('unpackedBytes', 0) for r in records for pin in references
                                       if pin.get('bundle') == r['bundle']),
            'reclaimableBytes': sum(partial.values()), 'partial': partial,
            'retained': 'installed selections, private inputs, workspace state and credentials',
            'scope': 'local desktop only, excludes backend and native server storage'}


def cache(argv, root, report):
    parser = argparse.ArgumentParser(prog='lsf cache', allow_abbrev=False)
    parser.add_argument('action', nargs='?', default='list', choices=('list', 'prune'))
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    require(not args.apply or args.action == 'prune', 'choose-what-to-prune')
    before = scan(root)
    if not args.apply or not before['partial']:
        return report(args.json, **before, preview=args.action == 'prune',
                      next='lsf cache prune --apply discards only incomplete downloads')
    with writer(root, wait=0):
        current = scan(root)
        require(current['partial'] == before['partial'], 'transfers-changed-review-prune-again')
        folder = root / 'pending-assets'
        with paths.directory(folder):
            for name in current['partial']:
                paths.regular((folder / name).lstat())
                (folder / name).unlink()
        report(args.json, reclaimedBytes=before['reclaimableBytes'],
               next='only interrupted transfers need to be downloaded again')
