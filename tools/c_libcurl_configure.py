"""Configure the authenticated upstream libcurl HTTP client with the captured WASI SDK."""
from __future__ import annotations

import io
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile

from tools import c_libcurl_fixture as fixture
from tools.build_process import run_bounded_result
from tools.c_feature_probe_controls import relocated_python
from tools.c_guest import feature_detection
from tools.phase2_operator_process import require
from tools.rust_capsule_project import ROOT, digest, read_file


def extract(archive: Path, output: Path, *, release=fixture.RELEASE, archive_digest=fixture.ARCHIVE,
            archive_bytes=4 * 1024 * 1024, source_bytes=32 * 1024 * 1024) -> Path:
    raw = read_file(archive, archive_bytes)
    if digest(raw) != archive_digest:
        raise ValueError('c-libcurl-release-changed')
    output.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:*') as source:
        members = source.getmembers()
        if len(members) > 5000 or sum(member.size for member in members) > source_bytes:
            raise ValueError('c-libcurl-release-extraction-limit')
        seen = set()
        for member in members:
            path = PurePosixPath(member.name)
            if (not path.parts or path.parts[0] != release or '..' in path.parts
                    or path in seen or not (member.isfile() or member.isdir())):
                raise ValueError('c-libcurl-unexpected-release-entry')
            seen.add(path)
        source.extractall(output, members=members, filter='data')
    return output / release


def configure(archive: Path, project: Path, work: Path, installed: dict[str, Path], *, smtp=False, tls_prefix: Path | None = None) -> Path:
    source = extract(archive, work / 'release')
    kit = feature_detection.prepare(project, work / 'feature-kit', installed=installed)
    expected = digest(read_file(kit / 'feature-probes.json', 65536))
    build = work / 'upstream-configure'
    build.mkdir(mode=0o700)
    sandbox, cmake = shutil.which('bwrap'), Path('/usr/bin/cmake')
    if sys.platform != 'linux' or not sandbox or not cmake.is_file():
        raise ValueError('c-libcurl-requires-linux-cmake-and-bubblewrap')
    python = Path(sys.executable).resolve(strict=True)
    interpreter, mounts = str(python), []
    if not python.is_relative_to('/usr'):
        interpreter, mounts = relocated_python(python, Path(sys.base_prefix).resolve(strict=True))
    zig = Path(installed['zig']).resolve(strict=True)
    validator = Path(installed['wasm-tools']).resolve(strict=True)
    command = [sandbox, '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
               '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--dir', '/home',
               '--setenv', 'HOME', '/home', '--setenv', 'PATH', '/usr/local/bin:/usr/bin:/bin',
               '--setenv', 'LC_ALL', 'C', '--setenv', 'TZ', 'UTC',
               '--setenv', 'ZIG_GLOBAL_CACHE_DIR', '/build/zig-global',
               '--setenv', 'ZIG_LOCAL_CACHE_DIR', '/build/zig-local', '--ro-bind', '/usr', '/usr']
    for system in ('/bin', '/lib', '/lib64'):
        if Path(system).exists():
            command.extend(('--ro-bind', str(Path(system).resolve()), system))
    if tls_prefix is not None:
        command.extend(('--ro-bind', str(tls_prefix.resolve(strict=True)), '/mbedtls'))
    command += [*mounts, '--ro-bind', str(source), '/curl', '--ro-bind', str(ROOT), '/repo',
                '--ro-bind', str(project), '/project', '--ro-bind', str(kit), '/kit',
                '--ro-bind', str(zig.parent), '/zig', '--ro-bind', str(validator), '/wasm-tools',
                '--bind', str(build), '/build', '--chdir', '/build', '--', str(cmake),
                '-G', 'Ninja', '-S', '/curl', '-B', '/build', '-DCMAKE_SYSTEM_NAME=WASI',
                '-DCMAKE_TOOLCHAIN_FILE=/repo/tools/c_guest/cooperative_toolchain.cmake',
                '-DLSF_C_FEATURE_WASM_TOOLS=/wasm-tools',
                '-DCMAKE_PROJECT_INCLUDE=/repo/tools/fixtures/c-libcurl/target-socket-checks.cmake',
                '-DCMAKE_C_COMPILER=/zig/' + zig.name, '-DCMAKE_C_COMPILER_ARG1=cc',
                '-DCMAKE_C_COMPILER_TARGET=wasm32-wasi', '-DCMAKE_EXPORT_COMPILE_COMMANDS=ON',
                '-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=/repo/tools/c_guest/feature_loader.cmake',
                '-DLSF_C_FEATURE_PROJECT=/project', '-DLSF_C_FEATURE_KIT=/kit',
                '-DLSF_C_FEATURE_EXPECT=' + expected, '-DLSF_C_FEATURE_PYTHON=' + interpreter,
                '-DBUILD_STATIC_LIBS=ON']
    disabled = ('BUILD_SHARED_LIBS', 'BUILD_CURL_EXE', 'BUILD_TESTING', 'BUILD_EXAMPLES',
                'BUILD_LIBCURL_DOCS', 'BUILD_MISC_DOCS', 'CURL_USE_LIBPSL',
                'CURL_USE_LIBSSH2', 'CURL_ZLIB', 'CURL_BROTLI', 'CURL_ZSTD',
                'ENABLE_THREADED_RESOLVER', 'ENABLE_ARES')
    if tls_prefix is None:
        disabled += ('CURL_ENABLE_SSL',)
    else:
        # The stream profile has no filesystem for canonicalizing a TLS session
        # cache's path. libcurl accepts in-memory CA data without realpath.
        disabled += ('HAVE_REALPATH',)
        command += mbedtls_options(Path('/mbedtls'))
    command.extend('-D' + option + '=OFF' for option in disabled)
    # The named-address qualification also uses upstream's SMTP upload path.
    omitted = ('ALTSVC', 'DICT', 'FILE', 'FORM_API', 'FTP', 'GOPHER', 'HSTS',
               'IMAP', 'LDAP', 'LDAPS', 'MIME', 'MQTT', 'NETRC', 'POP3', 'PROXY',
               'RTSP', 'SOCKETPAIR', 'TELNET', 'TFTP', 'WEBSOCKETS')
    if tls_prefix is None:
        omitted += ('COOKIES',)
    if not smtp:
        omitted += ('SMTP',)
    command.extend('-DCURL_DISABLE_' + option + '=ON' for option in omitted)
    result = run_bounded_result(command, build, {'PATH': os.defpath}, 1200, 12 * 1024 * 1024)
    (build / 'configure.stdout').write_bytes(result.stdout)
    (build / 'configure.stderr').write_bytes(result.stderr)
    if result.returncode:
        raise ValueError('c-libcurl-upstream-configure-failed')
    return build


def mbedtls_options(prefix):
    return ['-DCURL_ENABLE_SSL=ON', '-DCURL_USE_MBEDTLS=ON', '-DCURL_USE_OPENSSL=OFF',
            '-DMBEDTLS_INCLUDE_DIR=' + str(prefix / 'include'),
            '-DMBEDTLS_LIBRARY=' + str(prefix / 'lib/libmbedtls.a'),
            '-DMBEDX509_LIBRARY=' + str(prefix / 'lib/libmbedx509.a'),
            '-DMBEDCRYPTO_LIBRARY=' + str(prefix / 'lib/libmbedcrypto.a'),
            '-DCURL_CA_BUNDLE=none', '-DCURL_CA_PATH=none', '-DCURL_CA_FALLBACK=OFF']


def build_reference(source, work, program, *, tls_prefix=None):
    """Link one ordinary client against the native build of the captured libcurl release."""
    work.mkdir(mode=0o700)
    build = work / 'build'
    fixture = ROOT / 'tools/fixtures/c-libcurl'
    disabled = ('BUILD_SHARED_LIBS', 'BUILD_CURL_EXE', 'BUILD_TESTING', 'BUILD_EXAMPLES',
                'BUILD_LIBCURL_DOCS', 'BUILD_MISC_DOCS', 'CURL_ENABLE_SSL', 'CURL_USE_LIBPSL',
                'CURL_USE_LIBSSH2', 'CURL_ZLIB', 'CURL_BROTLI', 'CURL_ZSTD', 'ENABLE_THREADED_RESOLVER',
                'ENABLE_ARES', 'USE_LIBIDN2', 'CURL_USE_LIBIDN2')
    environment = {'PATH': os.defpath, 'LC_ALL': 'C', 'TZ': 'UTC'}

    def invoke(label, argv, seconds):
        result = run_bounded_result([str(arg) for arg in argv], work, environment, seconds, 4 * 1024 * 1024)
        (work / (label + '.stderr')).write_bytes(result.stderr)
        require(result.returncode == 0, 'libcurl-stock-' + label)
        return result.stdout

    tls_options, tls_link = [], []
    if tls_prefix is not None:
        disabled = tuple(option for option in disabled if option != 'CURL_ENABLE_SSL')
        tls_options = mbedtls_options(tls_prefix)
        tls_link = ['-I', tls_prefix / 'include', ROOT / 'sdk/c-guest/ports/mbedtls/platform.c',
                    '-L', tls_prefix / 'lib', '-lmbedtls', '-lmbedx509', '-lmbedcrypto', '-leverest', '-lp256m']
    invoke('configure', ['cmake', '-G', 'Ninja', '-S', source, '-B', build, '-DBUILD_STATIC_LIBS=ON',
                         '-DCMAKE_BUILD_TYPE=Release', *['-D' + option + '=OFF' for option in disabled],
                         '-DCURL_DISABLE_LDAP=ON', '-DCURL_DISABLE_LDAPS=ON', *tls_options], 240)
    invoke('build', ['cmake', '--build', build, '--parallel', '3', '--target', 'libcurl_static'], 600)
    library = build / 'lib/libcurl.a'
    reference = work / program
    invoke('link', ['cc', '-I', source / 'include', fixture / (program + '.c'), library, *tls_link,
                    '-lpthread', '-o', reference], 60)
    return reference, library, invoke
