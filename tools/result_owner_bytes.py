"""Authenticate the one host-only bytes owner-retirement source fork."""
from __future__ import annotations

from pathlib import Path
import stat
import tomllib

from tools.security_common import SecurityError, decode_json, digest, read_file, require

PROVIDER = 'crates/vendor/bytes'
MANIFEST = PROVIDER + '/Cargo.toml'
VERSION = '1.12.2'
ARCHIVE_SHA256 = '776dfebd015e2d8732c684a2c71003674ccb49457b539b9e82151ba38e96dd7c'
RECORD_SHA256 = 'fad24586cff18be663159a894c2cb7ac5cd43ab85456d08942298888740298e0'
HOST_PATCH = {'bytes': {'path': PROVIDER}}
REGISTRY_PACKAGE = {'name': 'bytes', 'version': VERSION,
    'source': 'registry+https://github.com/rust-lang/crates.io-index',
    'checksum': ARCHIVE_SHA256}
POSTIMAGES = {
    'Cargo.toml': {'bytes': 2662, 'sha256': '3475e801049faf00b3603898d12cae5dc79dd65218fb30449a8ae5feeb32f02e'},
    'src/bytes.rs': {'bytes': 53123, 'sha256': 'db1e98020ffe4b79257640c2590d9d9ca9127199336b9f3d08f6eed94f897354'},
    'PHYSICAL-RETIREMENT.md': {'bytes': 2072, 'sha256': '0e5ff511fc6b8a63f420918a296a2a90e1667ae4b438cd28535888e5521bee60'},
    'tests/test_owner_retirement.rs': {'bytes': 6913, 'sha256': '12f0d01f0963eb72c1c1f8ae74a8ffcfac2c6d9b7dbae149af04c3806ead26f9'},
}


def verify(repo: Path) -> dict:
    try:
        return _verify(repo)
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise SecurityError('unreviewed-result-bytes-source') from error


def _verify(repo: Path) -> dict:
    repo = repo.resolve(strict=True)
    raw = read_file(repo, PROVIDER + '/UPSTREAM.json', 16384).replace(b'\r\n', b'\n')
    require(digest(raw) == RECORD_SHA256, 'unreviewed-result-bytes-origin-record')
    origin = decode_json(raw)
    require(set(origin) == {'name', 'version', 'crateSha256', 'source', 'originalFiles'}
            and origin['name'] == 'bytes' and origin['version'] == VERSION
            and origin['crateSha256'] == ARCHIVE_SHA256
            and origin['source'] == 'https://static.crates.io/crates/bytes/bytes-1.12.2.crate'
            and len(origin['originalFiles']) == 39, 'unreviewed-result-bytes-origin')
    files = {**origin['originalFiles'], **POSTIMAGES,
             'UPSTREAM.json': {'bytes': len(raw), 'sha256': RECORD_SHA256}}
    require(len(files) == 42, 'unreviewed-result-bytes-membership')
    expected_directories = {PROVIDER}
    for name in files:
        expected_directories.update(PROVIDER + '/' + parent.as_posix()
            for parent in Path(name).parents if parent != Path('.'))
    pending, directories, observed = [repo / PROVIDER], set(), set()
    while pending:
        directory = pending.pop()
        directories.add(directory.relative_to(repo).as_posix())
        require(len(directories) <= 32, 'unreviewed-result-bytes-membership')
        for path in directory.iterdir():
            metadata = path.lstat()
            require(not stat.S_ISLNK(metadata.st_mode)
                    and not getattr(metadata, 'st_file_attributes', 0) & 0x400,
                    'linked-result-bytes-source')
            if stat.S_ISDIR(metadata.st_mode):
                pending.append(path)
            else:
                require(stat.S_ISREG(metadata.st_mode), 'nonregular-result-bytes-source')
                observed.add(path.relative_to(repo).as_posix())
            require(len(pending) <= 32 and len(observed) <= 64,
                    'unreviewed-result-bytes-membership')
    require(directories == expected_directories
            and observed == {PROVIDER + '/' + name for name in files},
            'unreviewed-result-bytes-membership')
    for name, expected in files.items():
        payload = read_file(repo, PROVIDER + '/' + name, 1024 * 1024)
        if name == 'UPSTREAM.json':
            payload = payload.replace(b'\r\n', b'\n')
        require({'bytes': len(payload), 'sha256': digest(payload)} == expected,
                'unreviewed-result-bytes-source')
    manifest = tomllib.loads(read_file(repo, MANIFEST).decode())
    require((manifest['package']['name'], manifest['package']['version']) == ('bytes', VERSION),
            'unreviewed-result-bytes-package')
    workspace = tomllib.loads(read_file(repo, 'Cargo.toml').decode())
    require(workspace.get('patch') == {'crates-io': HOST_PATCH}
            and workspace['workspace']['dependencies']['bytes'] == '=' + VERSION
            and PROVIDER in workspace['workspace']['exclude'], 'unreviewed-result-bytes-host-patch')
    rows = [row for row in tomllib.loads(read_file(repo, 'Cargo.lock').decode())['package']
            if row['name'] == 'bytes']
    require(rows == [{'name': 'bytes', 'version': VERSION}], 'unreviewed-result-bytes-build-lock')
    return {'name': 'bytes', 'version': VERSION, 'checksum': ARCHIVE_SHA256,
            'recordSha256': RECORD_SHA256, 'manifestSha256': files['Cargo.toml']['sha256'],
            'files': files, 'buildLock': 'Cargo.lock'}
