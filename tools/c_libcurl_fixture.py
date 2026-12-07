"""Capture the ordinary libcurl 8.23.0 HTTP build selected by upstream CMake."""
from pathlib import Path
import shlex

from tools import application_dependencies, c_capsule_project, c_dependency_authoring
from tools.build_snapshot import canonical, digest
from tools.c_guest import closed_headers, standard_facilities, threading
from tools.rust_capsule_project import ROOT, read_file, read_json

RELEASE = 'curl-8.23.0'
ARCHIVE = 'sha256:8dadd7d2536a314f982ad05a651b713f426bf7d02cc2c76cffb9796f2218e6c5'


def compile_inputs(configured, *, named_ipv4=False, guest_tls=False):
    commands = read_json(configured / 'compile_commands.json')
    sources = []
    flags = {'-DBUILDING_LIBCURL', '-DCURL_HIDDEN_SYMBOLS', '-DHAVE_CONFIG_H',
             '-I/curl/include', '-I/build/lib', '-I/curl/lib'}
    for row in commands:
        source = Path(row['file'])
        if (row['directory'] != '/build' or not source.is_relative_to('/curl/lib')
                or '..' in source.parts or source.suffix != '.c'
                or not row['output'].startswith('lib/CMakeFiles/libcurl_static.dir/')):
            raise ValueError('c-libcurl-unexpected-translation-unit')
        command = shlex.split(row['command'])
        if command[:3] != ['/zig/zig', 'cc', '--target=wasm32-wasi'] or {
                flag for flag in command if flag.startswith(('-D', '-I'))} != flags:
            raise ValueError('c-libcurl-upstream-compile-selection')
        systems = [command[i + 1] for i, flag in enumerate(command[:-1]) if flag == '-isystem']
        if systems != (['/mbedtls/include'] if guest_tls else []):
            raise ValueError('c-libcurl-upstream-system-headers')
        forced = [command[i + 1] for i, flag in enumerate(command[:-1]) if flag == '-include']
        expected = ['/project/vendor/lsf/sdk/c-guest/' + standard_facilities.NAMED_IPV4_HEADER] if named_ipv4 else []
        if forced != expected:
            raise ValueError('c-libcurl-upstream-address-abi')
        sources.append(RELEASE + '/' + source.relative_to('/curl').as_posix())
    if len(sources) != 195 or len(set(sources)) != len(sources):
        raise ValueError('c-libcurl-upstream-source-count')
    return sources


def create(project: Path, *, named_ipv4=False, guest_tls=False) -> Path:
    runtime = (standard_facilities.NAMED_IPV4_PROFILE if named_ipv4 else standard_facilities.NONBLOCKING_STDIO_PROFILE)
    profile = threading.LARGE_LIBRARY_PROFILE if guest_tls else threading.PROFILE
    project = c_capsule_project.create(project, 'greeting', threading_profile=profile,
                                       header_profile=closed_headers.PROFILE, runtime_profile=runtime)
    cfg = read_json(project / 'capsule-project.json')
    cfg['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=15000 if guest_tls else 5000,
                         cpuFuel=1_000_000_000, logBytes=4096, outboundRequests=4 if named_ipv4 else 2)
    (project / 'capsule-project.json').write_bytes(canonical(cfg) + b'\n')
    (project / 'src/main.c').write_bytes(read_file(ROOT / 'tools/fixtures/c-libcurl/main.c', 262144))
    headers = ('named-ipv4-cases.h', 'smtp-transfer.h') if named_ipv4 else ('http-upload.h', 'http-receive.h', 'http-allocation.h', 'socket-select.h', 'multi-http.h', 'threaded-http.h')
    if guest_tls:
        headers += ('tls-peer.h', 'tls-transfer.h', 'tls-pair.h')
    for header in headers:
        (project / 'src' / header).write_bytes(read_file(ROOT / 'tools/fixtures/c-libcurl' / header))
    return project


def capture(project: Path, archive: Path, configured: Path, *, tls_dependencies=None) -> dict:
    header = configured / 'lib/curl_config.h'
    configuration = read_file(header, 256 * 1024)
    for symbol in ('HAVE_SOCKET', 'HAVE_FCNTL_O_NONBLOCK', 'HAVE_GETADDRINFO', 'HAVE_POLL', 'HAVE_THREADS_POSIX'):
        if ('#define ' + symbol + ' 1').encode() not in configuration.splitlines():
            raise ValueError('c-libcurl-upstream-feature-missing')
    if b'#define HAVE_ATOMIC 1' in configuration.splitlines():
        raise ValueError('c-libcurl-cooperative-target-atomics')
    if digest(read_file(archive, 4 * 1024 * 1024)) != ARCHIVE:
        raise ValueError('c-libcurl-release-changed')
    runtime = standard_facilities.selected_profile(read_json(project / 'capsule-project.json'))
    if runtime not in (standard_facilities.NAMED_IPV4_PROFILE, standard_facilities.NONBLOCKING_STDIO_PROFILE):
        raise ValueError('c-libcurl-stream-profile')
    with_tls = tls_dependencies is not None
    if with_tls == (b'#define CURL_DISABLE_COOKIES 1' in configuration.splitlines()):
        raise ValueError('c-libcurl-in-memory-cookie-configuration')
    if with_tls != (b'#define USE_MBEDTLS 1' in configuration.splitlines()):
        raise ValueError('c-libcurl-guest-tls-configuration')
    sources = compile_inputs(configured, named_ipv4=runtime == standard_facilities.NAMED_IPV4_PROFILE,
                             guest_tls=with_tls)
    declarations = [
        {'id': 'curl/libcurl/8.23.0', 'role': 'application', 'format': 'tar', 'mount': 'dependencies/curl',
         'source': {'path': str(archive)}, 'dependencies': ['curl/config/8.23.0'],
         'metadata': {'cArchiveSelection': {'formatVersion': 1, 'include': [RELEASE + '/lib', RELEASE + '/include']},
                      'cSources': sources, 'includeDirectories': [RELEASE + '/include', RELEASE + '/lib'],
                      'defines': {'BUILDING_LIBCURL': '1', 'CURL_HIDDEN_SYMBOLS': '1', 'HAVE_CONFIG_H': '1'},
                      'license': 'curl'}},
        {'id': 'curl/config/8.23.0', 'role': 'resource', 'format': 'file',
         'mount': 'dependencies/config/curl_config.h', 'source': {'path': str(header)}, 'dependencies': [],
         'metadata': {'includeDirectories': ['.'], 'license': 'curl'}}]
    if with_tls:
        declarations[0]['dependencies'].append(tls_dependencies[0]['id'])
        declarations += tls_dependencies
    (project / application_dependencies.MANIFEST).write_bytes(canonical({
        'formatVersion': 1, 'language': 'c', 'selection': {'target': 'wasm32-wasi', 'runtimeProfile': runtime},
        'nativeLocks': [], 'artifacts': declarations, 'transformations': []}) + b'\n')
    candidate = project / 'target/curl-candidate.json'
    candidate.parent.mkdir(exist_ok=True)
    capture = c_dependency_authoring.resolve(project, candidate)
    review = c_dependency_authoring.review(project, candidate, capture['candidateDigest'])
    inputs = ('tools/c_libcurl_configure.py', 'tools/sdk_source_archive.py', 'tools/c_guest/cooperative_toolchain.cmake',
              'tools/c_guest/cooperative_feature_compile.cmake', 'tools/fixtures/c-libcurl/target-socket-checks.cmake')
    return {'releaseDigest': ARCHIVE, 'generatedConfigurationDigest': digest(configuration),
            'configurationInputs': {name: digest(read_file(ROOT / name, 262144)) for name in inputs},
            'featureKitDigest': digest(read_file(configured.parent / 'feature-kit/feature-probes.json', 65536)),
            'compileCommandsDigest': digest(read_file(configured / 'compile_commands.json', 2 * 1024 * 1024)),
            'translationUnits': len(sources), 'lockDigest': review['lockDigest']}
