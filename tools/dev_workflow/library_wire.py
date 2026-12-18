"""Non-executing stream verification shared by the installer and compiler."""
from __future__ import annotations

import hashlib
import os

from . import paths
from .common import decode, digest, encode, members, require, sha

MAGIC = b'LSF libraries v1\n'
INDEX_MAX = 12 * 1024**2
MAX_BYTES = 576 * 1024**2
CHUNK = 2 * 1024**2
TRANSFER = 'libraries.lsf'


def read_exact(stream, size):
    raw = stream.read(size)
    require(len(raw) == size, 'library-transfer-incomplete')
    return raw


def filename(identity):
    return 'graph-' + sha(identity)[7:] + '.lsf'


def header(stream, expected):
    size = os.fstat(stream.fileno()).st_size
    require(0 < size <= MAX_BYTES and read_exact(stream, len(MAGIC)) == MAGIC, 'library-transfer-format')
    length = int.from_bytes(read_exact(stream, 4), 'big')
    require(0 < length <= INDEX_MAX, 'library-index-length')
    raw = read_exact(stream, length)
    require(digest(raw) == sha(expected), 'library-selection-differs-from-lock')
    index = members(decode(raw, INDEX_MAX, maximum_items=500000), {
        'version', 'language', 'manifest', 'preset', 'files', 'objects', 'local', 'direct', 'origin'})
    require(encode(index) == raw and type(index['version']) is int and index['version'] == 1, 'library-index-format')
    return size, index


def verify(source, lock):
    """The independently supplied project pin determines membership, never a sender receipt."""
    require(isinstance(lock, dict) and lock.get('dependencies'), 'library-project-lock-required')
    with paths.opened(source.parent, source.name) as fd, os.fdopen(os.dup(fd), 'rb') as stream:
        size, index = header(stream, lock['dependencies'])
        require(all(index[k] == lock[k] for k in ('language', 'manifest', 'preset'))
                and str(size) == lock.get('library_bytes') and index['origin'] == lock.get('library_origin'),
                'library-toolkit-mismatch')
        require(isinstance(index['files'], list) and 2 <= len(index['files']) <= 24
                and isinstance(index['objects'], list) and len(index['objects']) <= 120000, 'library-index-count')
        seen = set()
        for row in index['files']:
            members(row, {'size', 'path', 'digest'})
            alias = paths.alias(paths.relative(row['path']))
            require(alias not in seen and not paths.excluded(row['path']), 'library-duplicate-or-excluded-name')
            seen.add(alias)
        previous = ''
        for row in index['objects']:
            members(row, {'size', 'digest'})
            require(previous < sha(row['digest']), 'library-duplicate-object')
            previous = row['digest']
        for row in index['files'] + index['objects']:
            count = row['size']
            require(type(count) is int and 0 <= count <= 64 * 1024**2, 'library-object-size')
            checksum = hashlib.sha256()
            while count:
                data = read_exact(stream, min(count, CHUNK))
                checksum.update(data)
                count -= len(data)
            require('sha256:' + checksum.hexdigest() == sha(row['digest']), 'library-transfer-bytes-changed')
        require(stream.tell() == size and not stream.read(1), 'library-transfer-membership')
