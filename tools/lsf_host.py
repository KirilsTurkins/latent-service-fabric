"""Report local prerequisites without allocating a workspace, connecting or changing the machine."""
from __future__ import annotations

import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys

from tools.dev_workflow import paths
from tools.dev_workflow.common import DevError, decode

HELPER = Path('/usr/local/bin/python3.13')
HELPER_VERSION = '3.13.17'
LINUX = 'Ubuntu 24.04 x86-64, Linux 6.8+, glibc 2.39+, ordinary user, private local storage'


def release_number(value):
    match = re.match(r'^(\d+)\.(\d+)', value or '')
    return tuple(map(int, match.groups())) if match else (0, 0)


def helper_version():
    try:
        # Never execute a PATH entry, application-supplied hook or untrusted interpreter.
        target = HELPER.resolve(strict=True)
        for part in (target, *target.parents):
            info = part.lstat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                return None
        if not stat.S_ISREG(target.lstat().st_mode):
            return None
        result = subprocess.run([target, '-I', '-S', '-B', '--version'], stdin=subprocess.DEVNULL,
                                cwd='/', env={'PATH': os.defpath}, capture_output=True, timeout=5)
        match = re.fullmatch(rb'Python (\d+\.\d+\.\d+)\s*', result.stdout)
        return match[1].decode() if not result.returncode and match else None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return None


def direct(needs, *, compiler):
    try:
        distro = platform.freedesktop_os_release()
    except OSError:
        distro = {}
    libc, version = platform.libc_ver()
    if distro.get('ID') != 'ubuntu' or distro.get('VERSION_ID') != '24.04':
        needs.append('use Ubuntu 24.04 on the Linux host')
    if release_number(platform.release()) < (6, 8):
        needs.append('use Linux kernel 6.8 or newer')
    if libc != 'glibc' or release_number(version) < (2, 39):
        needs.append('use glibc 2.39 or newer')
    if os.getuid() == 0:
        needs.append('run from an ordinary user account')
    installed = helper_version() if compiler else None
    if compiler and installed != HELPER_VERSION:
        needs.append(f'install CPython {HELPER_VERSION} at {HELPER} for the isolated helper')
    return {'distribution': distro.get('PRETTY_NAME'), 'libc': libc, 'libcVersion': version,
            'installedHelperPython': installed}


def remote_files(name, needs):
    if not name:
        needs.append('provide the explicit SSH configuration with --ssh-backend')
        return
    try:
        file = Path(os.path.abspath(name))
        data = decode(paths.read(file.parent, file.name, 65536), 65536)
        if data.get('kind') != 'ssh' or type(data.get('port')) is not int or not 1 <= data['port'] <= 65535:
            raise ValueError
        for key in ('ssh', 'identityFile', 'knownHosts'):
            path = paths.absolute(Path(data[key]))
            with paths.opened(path.parent, path.name) as fd:
                info = os.fstat(fd)
                if key == 'identityFile' and os.name == 'posix' and (info.st_uid != os.getuid() or info.st_mode & 0o077):
                    needs.append('use an SSH identity readable only by its owner')
                if key == 'ssh' and not os.access(path, os.X_OK):
                    needs.append('select an executable SSH client')
    except (DevError, OSError, TypeError, KeyError, ValueError, AttributeError):
        needs.append('check the SSH configuration, pinned known hosts, private identity file and client path')


def requirements(backend, ssh, needs):
    details = {}
    remote = backend in ('ssh', 'devcontainer')
    if remote:
        remote_files(ssh, needs)
    elif ssh:
        needs.append('choose the SSH or Linux devcontainer backend explicitly')
    if os.name == 'posix' and sys.platform == 'linux':
        if backend == 'linux':
            details = direct(needs, compiler=True)
        if backend == 'client':
            details = {'libc': ' '.join(platform.libc_ver())}
            if os.getuid() == 0:
                needs.append('run from an ordinary user account')
    if backend == 'wsl2' and os.name == 'nt':
        binary = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/wsl.exe'
        if not binary.is_file():
            needs.append('install WSL2 before accepting a managed Linux distribution')
        else:
            try:
                status = subprocess.run([binary, '--status'], cwd=binary.parent, stdin=subprocess.DEVNULL,
                                        capture_output=True, timeout=8)
                if status.returncode:
                    needs.append('check WSL2 availability with wsl.exe --status')
            except (OSError, subprocess.SubprocessError):
                needs.append('check the Windows WSL2 installation')
    if backend == 'devcontainer' and sys.platform != 'linux':
        needs.append('use the Linux frontend for the devcontainer SSH connection')
    return {**details, 'target': LINUX if backend != 'client' else 'Linux x86-64, native client tools',
            'execution': 'client only' if backend == 'client' else
                         'operator-provisioned remote helper' if remote else
                         'managed private WSL2 account' if backend == 'wsl2' else 'direct Linux helper',
            'optional': ['native language tools for an editor or local client', 'Git for sharing and history']}


def preparation(root, backend, profile, receipt, ssh, *, incoming=False):
    """Distinguish local preparation from the later authority to build and start a node."""
    client = backend == 'client'
    remote = backend in ('ssh', 'devcontainer')
    changes = []
    if not receipt:
        changes.append('stage verified tools and a recovery receipt in private user storage')
    if not client:
        if backend == 'wsl2':
            if not (root / 'wsl.json').is_file():
                changes.append('separately approve a private WSL2 distribution import before the first build')
            changes.append('approve a managed unprivileged workspace account when required')
        elif remote:
            changes.append('approve SSH contact and writes to the selected helper account at build time')
        changes.append('build a private revision with its own local node and operation journal')
        if profile == 'transaction':
            changes.append('review a separate namespace and durable state grant before any mutation')
    return {'transfer': 'installed receipt' if receipt else 'offline import' if incoming else 'approved GitHub download',
            'hostChanges': changes, 'backendContact': 'deferred until approval' if remote else 'local only',
            'nodeBind': None if client else '127.0.0.1, an unprivileged free port on the execution host',
            'credentials': 'operator-supplied application token outside the project' if client else
                           'private per-installation test credentials on the execution host',
            'sshSelected': bool(ssh), 'requiresElevation': False,
            'next': 'lsf client inspect --lang go' if client else 'lsf restore'}


def display(fields):
    """Keep normal output readable even when JSON exposes full nested details."""
    def value(label, data, indent=0):
        prefix = ' ' * indent
        if data is None or data == [] or data == {}:
            return
        if isinstance(data, (list, dict)):
            print(prefix + label)
            items = data.items() if isinstance(data, dict) else (('-', item) for item in data)
            for name, child in items:
                value(name, child, indent + 2)
        else:
            key = re.sub(r'([a-z])([A-Z])', r'\1 \2', label).replace('_', ' ')
            print(prefix + key[:1].upper() + key[1:], {True: 'yes', False: 'no'}[data] if type(data) is bool else data)
    for name, item in fields.items():
        if name not in ('ok', 'request'):
            value(name, item)
