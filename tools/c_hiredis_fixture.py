"""Capture the original hiredis CMake sources and an independently named application library."""
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

from tools import application_dependencies, c_capsule_project, c_dependency_authoring
from tools.sdk_resolution_cost import candidate_cost, timed_resolve
from tools.c_guest import closed_headers, standard_facilities, threading
from tools.phase2_operator_process import require
from tools.rust_capsule_project import ROOT, canonical, digest, read_file, read_json

RELEASE = 'v1.5.1'
COMMIT = '644e39907c7722a992a51e54f892f4d416a910bd'
ARCHIVE = 'sha256:1b8076f2a942b3e3e2ef68ce3d46a92f7d31cea10e6e61fece170ed367b1db3f'
FIXTURE = ROOT / 'tools/fixtures/c-hiredis'
PROFILE = standard_facilities.NONBLOCKING_STDIO_PROFILE
SOURCES = ('alloc.c', 'async.c', 'hiredis.c', 'net.c', 'read.c', 'sds.c', 'sockcompat.c')
HEADERS = ('alloc.h', 'async.h', 'async_private.h', 'dict.h', 'ffc.h', 'fmacros.h',
           'hiredis.h', 'net.h', 'read.h', 'sds.h', 'sdsalloc.h', 'sockcompat.h', 'win32.h')


def upstream(archive: Path, directory: Path) -> dict:
    import io

    raw = read_file(archive, 1024 * 1024)
    require(digest(raw) == ARCHIVE, 'hiredis-release-identity')
    directory.mkdir()
    prefix = 'hiredis-' + COMMIT + '/'
    names = (*SOURCES, *HEADERS, 'dict.c', 'COPYING', 'CMakeLists.txt')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as package:
        members = {member.name: member for member in package.getmembers()}
        for name in names:
            member = members.get(prefix + name)
            require(member is not None and member.isreg() and member.size <= 262144, 'hiredis-library-source')
            with package.extractfile(member) as content:
                data = content.read(member.size + 1)
            require(len(data) == member.size, 'hiredis-source-length')
            (directory / name).write_bytes(data)
    declaration = (directory / 'CMakeLists.txt').read_text(encoding='utf-8')
    selected = re.findall(r'(?im)^SET\(hiredis_sources\s+([^)$]+)\)', declaration)
    require(len(selected) == 1 and tuple(selected[0].split()) == SOURCES, 'hiredis-upstream-build-selection')
    return {'version': RELEASE, 'commit': COMMIT, 'archive': ARCHIVE, 'bytes': len(raw),
            'files': {name: digest(read_file(directory / name)) for name in names}}


def project(directory: Path) -> Path:
    app = c_capsule_project.create(directory, 'greeting', threading_profile=threading.PROFILE,
                                   header_profile=closed_headers.PROFILE, runtime_profile=PROFILE)
    cfg = read_json(app / 'capsule-project.json')
    cfg['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000,
                         cpuFuel=1_000_000_000, logBytes=4096, outboundRequests=2)
    (app / 'capsule-project.json').write_bytes(canonical(cfg) + b'\n')
    shutil.copyfile(FIXTURE / 'capsule.c', app / 'src/main.c')
    return app


def capture(app: Path, upstream_dir: Path, outside: Path, coordinate: str, tag: int,
            stock: Path) -> dict:
    outside.mkdir()
    shutil.copyfile(FIXTURE / 'workload.c', outside / 'workload.c')
    shutil.copyfile(FIXTURE / 'outside.h', outside / 'outside.h')
    (outside / 'message.h').write_text(f'#define MESSAGE_TAG {tag}\n', encoding='ascii')
    client = 'redis/hiredis/1.5.1'
    artifacts = [
        {'id': coordinate, 'role': 'application', 'format': 'directory', 'mount': 'dependencies/application',
         'source': {'path': str(outside)}, 'dependencies': [client],
         'metadata': {'cSources': ['workload.c'], 'includeDirectories': ['.'], 'license': 'Elastic-2.0'}},
        {'id': client, 'role': 'application', 'format': 'directory', 'mount': 'dependencies/hiredis',
         'source': {'path': str(upstream_dir)}, 'dependencies': [],
         'metadata': {'cSources': list(SOURCES), 'includeDirectories': ['.'], 'license': 'BSD-3-Clause',
                      'upstreamArchiveSha256': ARCHIVE, 'upstreamCommit': COMMIT}}]
    (app / application_dependencies.MANIFEST).write_bytes(canonical({
        'formatVersion': 1, 'language': 'c', 'selection': {'target': 'wasm32-wasi', 'runtimeProfile': PROFILE},
        'nativeLocks': [], 'artifacts': artifacts, 'transformations': []}) + b'\n')
    candidate = app / 'target/candidate.json'
    candidate.parent.mkdir(exist_ok=True)
    observed, elapsed = timed_resolve(c_dependency_authoring.resolve, app, candidate)
    reviewed = c_dependency_authoring.review(app, candidate, observed['candidateDigest'])
    subprocess.run(['cc', '-std=gnu11', '-O2', '-I' + str(upstream_dir), '-I' + str(outside),
                    FIXTURE / 'stock.c', outside / 'workload.c', *(upstream_dir / name for name in SOURCES),
                    '-lm', '-o', stock], check=True, capture_output=True, timeout=120)
    return {'coordinate': coordinate, 'messageTag': tag, 'lockDigest': reviewed['lockDigest'],
            'sourceResolution': candidate_cost(candidate, elapsed),
            'wrapper': digest(read_file(outside / 'workload.c')), 'message': digest(read_file(outside / 'message.h'))}
