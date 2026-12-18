"""Configure and capture the released neon HTTP library for an ordinary C guest."""
import os
from pathlib import Path
import re
import shutil

from tools import application_dependencies, c_capsule_project, c_dependency_authoring, c_libcurl_configure
from tools.build_process import run_bounded_result
from tools.c_guest import closed_headers, feature_detection, standard_facilities, threading
from tools.phase2_operator_process import require
from tools.rust_capsule_project import ROOT, canonical, digest, read_file, read_json

RELEASE = 'neon-0.37.1'
ARCHIVE = 'sha256:a99b7262525a454d1065cf76dd17240fd808dfc4ef15636990ff83a5d0d9e740'
FIXTURE = ROOT / 'tools/fixtures/c-neon'
PROFILE = standard_facilities.NONBLOCKING_STDIO_PROFILE
OPTIONS = ('--disable-webdav', '--disable-shared', '--enable-static', '--disable-nls', '--without-ssl',
           '--without-zlib', '--without-pakchois', '--without-gssapi', '--without-libntlm', '--without-libproxy')


def project(directory):
    app = c_capsule_project.create(directory, 'greeting', threading_profile=threading.PROFILE,
                                   header_profile=closed_headers.PROFILE, runtime_profile=PROFILE)
    cfg = read_json(app / 'capsule-project.json')
    cfg['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000,
                         cpuFuel=1_000_000_000, outboundRequests=2, logBytes=4096)
    (app / 'capsule-project.json').write_bytes(canonical(cfg) + b'\n')
    shutil.copyfile(FIXTURE / 'capsule.c', app / 'src/main.c')
    return app


def configured(archive, app, directory, installed, diagnostics):
    source = c_libcurl_configure.extract(archive, directory / 'release', release=RELEASE,
                                        archive_digest=ARCHIVE, archive_bytes=1048576, source_bytes=8 * 1024 * 1024)
    kit = feature_detection.prepare(app, directory / 'kit', installed=installed)
    receipt = digest(read_file(kit / 'feature-probes.json', 65536))
    zig = Path(installed['zig']).resolve(strict=True)
    require(feature_detection.verify(app, kit, receipt, zig).startswith('sha256:'), 'neon-target-resolver')
    materials = read_json(kit / 'feature-probes.json')
    require(materials['profile'] == PROFILE and set(materials['socketProbe']['objects']) ==
            set(feature_detection.COMPANION_OBJECTS), 'neon-target-socket-objects')

    bwrap = shutil.which('bwrap')
    require(bwrap is not None, 'neon-linux-bubblewrap')
    isolation = [bwrap, '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
                 '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--dir', '/home',
                 '--setenv', 'HOME', '/home', '--setenv', 'PATH', '/usr/bin:/bin',
                 '--setenv', 'LC_ALL', 'C', '--setenv', 'TZ', 'UTC', '--ro-bind', '/usr', '/usr']
    for system in ('/bin', '/lib', '/lib64'):
        if Path(system).exists():
            isolation.extend(('--ro-bind', str(Path(system).resolve()), system))
    isolation.extend(('--ro-bind', str(source.resolve()), '/src'))
    stock, target = directory / 'stock-build', directory / 'target-build'
    stock.mkdir()
    target.mkdir()

    def run(stage, out, argv, *, environment=(), mounts=()):
        env_flags = [flag for key, value in environment for flag in ('--setenv', key, value)]
        command = [*isolation, *env_flags, *mounts, '--bind', str(out.resolve()), '/build',
                   '--chdir', '/build', '--', *argv]
        result = run_bounded_result(command, out, {'PATH': os.defpath}, 360, 4 * 1024 * 1024)
        (diagnostics / (stage + '.stdout')).write_bytes(result.stdout)
        (diagnostics / (stage + '.stderr')).write_bytes(result.stderr)
        require(result.returncode == 0, 'neon-' + stage)

    run('native-configure', stock, ['/src/configure', *OPTIONS])
    run('native-build', stock, ['/usr/bin/make', '-C', 'src', '-j2'])
    # Upstream performs a typed link test for socket(). Its C spelling maps to
    # the real guest implementation and the original Wasm import objects.
    compiler = '/zig/' + zig.name
    flags = ('-D_DEFAULT_SOURCE -D_POSIX_C_SOURCE=200809L -DLSF_C_STREAM_NETWORK=1 '
             '-DLSF_C_STREAM_NONBLOCKING=1 -I/kit/socket-bindings -I/sdk/include -include /kit/socket-probe.h')
    objects = ' '.join('/kit/' + name for name in ('numeric-resolver.o', *feature_detection.COMPANION_OBJECTS))
    run('guest-configure', target, ['/src/configure', '--build=x86_64-pc-linux-gnu',
        '--host=wasm32-unknown-wasi', *OPTIONS], environment=(
            ('CC', compiler + ' cc -target wasm32-wasi'), ('AR', compiler + ' ar'),
            ('RANLIB', compiler + ' ranlib'), ('CFLAGS', '-O1 -matomics -mbulk-memory -pthread -fno-lto'),
            ('CPPFLAGS', flags), ('LIBS', objects), ('PKG_CONFIG', 'false'),
            ('ZIG_GLOBAL_CACHE_DIR', '/build/zig-global'), ('ZIG_LOCAL_CACHE_DIR', '/build/zig-local')),
        mounts=('--ro-bind', str(kit.resolve()), '/kit', '--ro-bind', str(zig.parent), '/zig',
                '--ro-bind', str((app / 'vendor/lsf/sdk/c-guest').resolve()), '/sdk'))
    status = (diagnostics / 'guest-configure.stdout').read_text(encoding='utf-8')
    require('checking for library containing socket... none needed' in status, 'neon-original-socket-link')
    config = target / 'config.h'
    require('#define USE_GETADDRINFO 1' in config.read_text(encoding='utf-8'), 'neon-standard-address-path')
    makefile = (source / 'src/Makefile.in').read_text(encoding='utf-8')
    base = makefile.split('NEON_BASEOBJS =', 1)[1].split('\n\n', 1)[0]
    sources = [name + '.c' for name in re.findall(r'(\w+)\.@NEON_OBJEXT@', base)]
    # The unmodified plain-HTTP build selects the public upstream SSL refusal backend.
    make = (target / 'src/Makefile').read_text(encoding='utf-8')
    require(len(sources) == 17 and re.search(r'^OBJECTS =.*\$\(NEON_BASEOBJS\).*ne_stubssl\.lo', make, re.M),
            'neon-http-build-selection')
    sources.append('ne_stubssl.c')
    return source, stock, config, sources, {'release': RELEASE, 'archive': ARCHIVE, 'configureOptions': list(OPTIONS),
            'sourceMakefile': digest((source / 'src/Makefile.in').read_bytes()), 'featureReceipt': receipt,
            'targetConfig': digest(config.read_bytes()), 'sources': {n: digest((source / 'src' / n).read_bytes())
                                                                   for n in sources}}


def capture(app, source, config, sources, outside, coordinate, tag):
    library, wrapper = outside / 'neon', outside / 'request'
    library.mkdir()
    wrapper.mkdir()
    for name in sources:
        shutil.copyfile(source / 'src' / name, library / name)
    for header in sorted((source / 'src').glob('*.h')):
        shutil.copyfile(header, library / header.name)
    shutil.copyfile(source / 'src/COPYING.LIB', library / 'COPYING.LIB')
    shutil.copyfile(config, library / 'config.h')
    for name in ('request.h', 'request.c'):
        shutil.copyfile(FIXTURE / name, wrapper / name)
    (wrapper / 'message.h').write_text(f'#define MESSAGE_TAG {tag}\n', encoding='ascii')
    upstream = 'http/neon/0.37.1'
    artifacts = [
        {'id': coordinate, 'role': 'application', 'format': 'directory', 'mount': 'dependencies/application',
         'source': {'path': str(wrapper)}, 'dependencies': [upstream],
         'metadata': {'cSources': ['request.c'], 'includeDirectories': ['.'], 'license': 'Elastic-2.0'}},
        {'id': upstream, 'role': 'application', 'format': 'directory', 'mount': 'dependencies/neon',
         'source': {'path': str(library)}, 'dependencies': [],
         'metadata': {'cSources': sources, 'includeDirectories': ['.'], 'license': 'LGPL-2.0-or-later',
                      'upstreamArchiveSha256': ARCHIVE}},
    ]
    (app / application_dependencies.MANIFEST).write_bytes(canonical({
        'formatVersion': 1, 'language': 'c', 'selection': {'target': 'wasm32-wasi', 'runtimeProfile': PROFILE},
        'nativeLocks': [], 'artifacts': artifacts, 'transformations': []}) + b'\n')
    candidate = app / 'target/candidate.json'
    candidate.parent.mkdir(exist_ok=True)
    resolved = c_dependency_authoring.resolve(app, candidate)
    reviewed = c_dependency_authoring.review(app, candidate, resolved['candidateDigest'])
    return wrapper, {'coordinate': coordinate, 'messageTag': tag, 'lockDigest': reviewed['lockDigest'],
                     'source': digest((wrapper / 'request.c').read_bytes()),
                     'message': digest((wrapper / 'message.h').read_bytes())}
