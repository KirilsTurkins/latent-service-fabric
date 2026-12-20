"""Choose an already verified local release without following paths from an application."""
from __future__ import annotations

import errno
import os
import re
import time
from contextlib import contextmanager, ExitStack
from secrets import token_hex

from . import paths, state
from .common import DevError, digest, encode, require

SOURCE = re.compile(r'[0-9a-f]{40}')
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)\.(0|[1-9]\d*))?')
READER = re.compile(r'using-[0-9a-f]{32}\.lock')


def order(value):
    match = VERSION.fullmatch(value)
    require(match, 'use a matching launcher for that toolkit version')
    major, minor, patch, stage, revision = match.groups()
    return int(major), int(minor), int(patch), ('alpha', 'beta', 'rc', None).index(stage), int(revision or '0')


def key(selection):
    return 'installed-' + digest(encode(selection))[7:] + '.json'


def folder(root, source):
    require(isinstance(source, str) and SOURCE.fullmatch(source), 'invalid toolkit source in lock')
    if re.fullmatch('lsf-[0-9a-f]{16}', root.name):
        return root.with_name('lsf-' + source[:16])
    # Explicit stores are never searched outside the supplied root.
    return root


def installed(root, meta, lock, *, backend, language, profile):
    """Previous frontends must already be installed with a matching protected receipt."""
    source = lock['source']
    previous = folder(root, source)
    require(meta['mode'] == 'release' and
            order('0.1.0-beta.1') <= order(lock['version']) < order(meta['version']),
            'use the original toolkit or review an explicit update for this lock')
    selected = dict(version=lock['version'], sourceCommit=source, channel='release',
                    language=language, backend=backend, profile=profile)
    require(previous.is_dir(), 'use the original launcher to install this earlier pinned release')
    paths.private_root(previous)
    require((previous / key(selected)).is_file(), 'restore this pin with its original launcher first')
    return previous, selected


def blocked(root, source):
    require(SOURCE.fullmatch(source), 'invalid toolkit source')
    name = 'blocked-' + source + '.json'
    if os.path.lexists(root / name):
        require(state.load(root, name) == {'sourceCommit': source}, 'damaged local toolkit block record')
        return True
    return False


def check(root, source):
    require(not blocked(root, source), 'this toolkit is blocked locally, review an alternative with the operator')


def ensure_store(root):
    # Concurrent launches may see an absent directory at the same time.
    # A caller that loses creation must still validate ownership and every path component.
    if not os.path.lexists(root):
        try:
            paths.new_directory(root)
        except FileExistsError:
            pass
    paths.private_root(root)
    return root


@contextmanager
def writer(root, name='install.lock', *, wait=900):
    """Wait for a cold installer. Never retry anything inside the lock."""
    deadline = time.monotonic() + wait
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(state.lock(root, name, timeout=min(1, max(0, deadline - time.monotonic()))))
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise DevError('toolkit-busy') from exc
                time.sleep(min(remaining, 0.05))
        yield


@contextmanager
def reader(root):
    """Announce use under a short barrier. Independent builds need not serialize."""
    if not root.is_dir():
        yield
        return
    name = 'using-' + token_hex(16) + '.lock'
    with ExitStack() as stack:
        with state.lock(root, 'readers.lock', timeout=1):
            stack.enter_context(state.lock(root, name))
        try:
            yield
        finally:
            stack.close()
            # A concurrent prune can have removed the abandoned marker.
            with state.lock(root, 'readers.lock', timeout=1):
                (root / name).unlink(missing_ok=True)


@contextmanager
def exclusive(root):
    """Keep long-running jobs, editor tasks and interrupted transfers out of reclamation."""
    with state.lock(root, 'readers.lock', timeout=1):
        for marker in root.iterdir():
            if READER.fullmatch(marker.name):
                try:
                    with state.lock(root, marker.name, create=False):
                        pass
                except OSError as error:
                    if error.errno in (errno.EACCES, errno.EAGAIN):
                        raise DevError('toolkit in use, finish active commands before pruning') from error
                    raise
                marker.unlink()
        yield
