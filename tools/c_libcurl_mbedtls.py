"""Build the released Mbed TLS backend and capture its ordinary C sources and public headers."""
import io
import os
from pathlib import Path
import shlex
import shutil
import tarfile

from tools import c_libcurl_configure
from tools.build_process import run_bounded_result
from tools.rust_capsule_project import ROOT, digest, read_file, read_json

RELEASE = 'mbedtls-3.6.8'
ARCHIVE = 'sha256:bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b'
PORT = ROOT / 'sdk/c-guest/ports/mbedtls'
SOURCE_ID = 'mbedtls/library/3.6.8'
PLATFORM_ID = 'mbedtls/platform/3.6.8'
LIBRARIES = ('mbedtls', 'mbedx509', 'mbedcrypto', 'everest', 'p256m')


def extract(archive, output):
    return c_libcurl_configure.extract(archive, output, release=RELEASE, archive_digest=ARCHIVE,
                                        archive_bytes=6 * 1024 * 1024, source_bytes=50 * 1024 * 1024)


def build(source, work, zig=None):
    """Run upstream CMake with no network. Use the same configuration for Linux and WASI."""
    work.mkdir(mode=0o700)
    build_dir, prefix, helpers = (work / name for name in ('build', 'prefix', 'tools'))
    for directory in (build_dir, prefix, helpers):
        directory.mkdir(mode=0o700)
    sandbox = shutil.which('bwrap')
    if not sandbox:
        raise ValueError('c-libcurl-tls-requires-bubblewrap')
    box = [sandbox, '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
           '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--dir', '/home',
           '--setenv', 'HOME', '/home', '--setenv', 'PATH', '/usr/local/bin:/usr/bin:/bin',
           '--setenv', 'LC_ALL', 'C', '--setenv', 'TZ', 'UTC', '--ro-bind', '/usr', '/usr']
    for system in ('/bin', '/lib', '/lib64'):
        if Path(system).exists():
            box.extend(('--ro-bind', str(Path(system).resolve()), system))
    box += ['--ro-bind', str(source.resolve()), '/source', '--ro-bind', str(PORT), '/port',
            '--bind', str(build_dir), '/build', '--bind', str(prefix), '/prefix']
    configure = ['cmake', '-GNinja', '-S', '/source', '-B', '/build', '-C', '/port/configure.cmake',
                 '-DCMAKE_BUILD_TYPE=Release', '-DENABLE_PROGRAMS=OFF', '-DENABLE_TESTING=OFF',
                 '-DGEN_FILES=OFF', '-DMBEDTLS_FATAL_WARNINGS=OFF', '-DUSE_SHARED_MBEDTLS_LIBRARY=OFF',
                 '-DUSE_STATIC_MBEDTLS_LIBRARY=ON', '-DCMAKE_INSTALL_PREFIX=/prefix', '-DCMAKE_INSTALL_LIBDIR=lib',
                 '-DCMAKE_EXPORT_COMPILE_COMMANDS=ON']
    if zig is not None:
        zig = zig.resolve(strict=True)
        for tool in ('ar', 'ranlib'):
            script = helpers / tool
            script.write_text('#!/bin/sh\nexec /zig/zig ' + tool + ' "$@"\n', encoding='ascii')
            script.chmod(0o755)
        box += ['--ro-bind', str(zig.parent), '/zig', '--ro-bind', str(helpers), '/tools',
                '--setenv', 'ZIG_GLOBAL_CACHE_DIR', '/build/zig-global',
                '--setenv', 'ZIG_LOCAL_CACHE_DIR', '/build/zig-local']
        configure += ['-DCMAKE_SYSTEM_NAME=WASI', '-DCMAKE_C_COMPILER=/zig/zig', '-DCMAKE_C_COMPILER_ARG1=cc',
                      '-DCMAKE_C_FLAGS=--target=wasm32-wasi -matomics -mbulk-memory -pthread -fno-lto',
                      '-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY', '-DCMAKE_AR=/tools/ar',
                      '-DCMAKE_RANLIB=/tools/ranlib']
    box += ['--chdir', '/build', '--']
    for label, command in (('configure', configure), ('build', ['cmake', '--build', '/build', '--parallel', '2']),
                           ('install', ['cmake', '--install', '/build'])):
        result = run_bounded_result([*box, *command], work, {'PATH': os.defpath}, 600, 4 * 1024 * 1024)
        (work / (label + '.stdout')).write_bytes(result.stdout)
        (work / (label + '.stderr')).write_bytes(result.stderr)
        if result.returncode:
            raise ValueError('c-libcurl-mbedtls-' + label)
    if not all((prefix / 'lib' / ('lib' + name + '.a')).is_file() for name in LIBRARIES):
        raise ValueError('c-libcurl-mbedtls-static-libraries')
    return prefix


def dependencies(archive, work, output):
    prefix = work / 'prefix'
    if digest(read_file(archive, 6 * 1024 * 1024)) != ARCHIVE:
        raise ValueError('c-libcurl-mbedtls-release-changed')
    commands = read_json(work / 'build/compile_commands.json')
    sources, includes = [], set()
    for row in commands:
        source = Path(row['file'])
        command = shlex.split(row['command'])
        expected_config = '-DMBEDTLS_CONFIG_FILE="/build/generated/include/mbedtls/mbedtls_config.h"'
        if ({flag for flag in command if flag.startswith('-D')} != {expected_config}
                or any(flag.startswith(('-include', '-isystem', '-imacros')) for flag in command)):
            raise ValueError('c-libcurl-mbedtls-compile-configuration')
        if (not source.is_relative_to('/source') or '..' in source.parts or source.suffix != '.c'
                or source.parts[2] not in ('library', '3rdparty') or command[:2] != ['/zig/zig', 'cc']
                or '--target=wasm32-wasi' not in command):
            raise ValueError('c-libcurl-mbedtls-source-selection')
        sources.append(RELEASE + '/' + source.relative_to('/source').as_posix())
        for flag in command:
            if not flag.startswith('-I'):
                continue
            if flag in ('-I/build/generated/include', '-I/build/library', '-I/source/include'):
                continue
            directory = Path(flag[2:])
            if (not directory.is_relative_to('/source') or '..' in directory.parts
                    or directory.parts[2] not in ('library', '3rdparty')):
                raise ValueError('c-libcurl-mbedtls-include-selection')
            includes.add(RELEASE + '/' + directory.relative_to('/source').as_posix())
    if len(set(sources)) != len(sources) or len(sources) != 113:
        raise ValueError('c-libcurl-mbedtls-source-count')
    header = read_file(prefix / 'include/mbedtls/mbedtls_config.h', 256 * 1024)
    enabled = set(line.split()[1] for line in header.splitlines() if line.startswith(b'#define ') and len(line.split()) >= 2)
    if (not {b'MBEDTLS_ENTROPY_HARDWARE_ALT', b'MBEDTLS_NO_PLATFORM_ENTROPY', b'MBEDTLS_PLATFORM_MS_TIME_ALT',
             b'MBEDTLS_SSL_PROTO_TLS1_2', b'MBEDTLS_SSL_PROTO_TLS1_3'} <= enabled
            or {b'MBEDTLS_FS_IO', b'MBEDTLS_NET_C', b'MBEDTLS_PSA_CRYPTO_STORAGE_C'} & enabled):
        raise ValueError('c-libcurl-mbedtls-platform-configuration')
    # The installed headers contain upstream's generated configuration. The source
    # archive contributes library sources and private headers, with one public include tree.
    headers = sorted((prefix / 'include').rglob('*.h'))
    if not 1 <= len(headers) <= 512 or any(path.is_symlink() for path in headers):
        raise ValueError('c-libcurl-mbedtls-installed-headers')
    package = output / 'mbedtls-platform.tar'
    with tarfile.open(package, 'x:') as tar:
        for name, path in [('platform.c', PORT / 'platform.c'), *[
                (path.relative_to(prefix).as_posix(), path) for path in headers]]:
            raw = read_file(path, 1024 * 1024)
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(raw), 0o644
            tar.addfile(member, io.BytesIO(raw))
    result = [
        {'id': SOURCE_ID, 'role': 'application', 'format': 'tar', 'mount': 'dependencies/mbedtls',
         'source': {'path': str(archive)}, 'dependencies': [PLATFORM_ID],
         'metadata': {'cArchiveSelection': {'formatVersion': 1, 'include': [RELEASE + '/library', RELEASE + '/3rdparty']},
                      'cSources': sources, 'includeDirectories': sorted(includes), 'license': 'Apache-2.0'}},
        {'id': PLATFORM_ID, 'role': 'application', 'format': 'tar', 'mount': 'dependencies/mbedtls-platform',
         'source': {'path': str(package)}, 'dependencies': [],
         'metadata': {'cSources': ['platform.c'], 'includeDirectories': ['include'],
                      'defines': {'LSF_C_GUEST_TLS': '1'}, 'license': 'Apache-2.0'}}]
    return result, {'release': RELEASE, 'releaseDigest': ARCHIVE, 'translationUnits': len(sources),
                    'platformSource': digest(read_file(PORT / 'platform.c')), 'configurationRecipe': digest(read_file(PORT / 'configure.cmake')),
                    'generatedConfiguration': digest(header), 'publicHeaders': len(headers),
                    'platformArchive': digest(read_file(package, 6 * 1024 * 1024))}
