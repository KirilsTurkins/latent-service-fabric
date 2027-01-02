"""Bounded normal SpiderMonkey build of exact intrinsic Promise-hook sources.

This produces a source-bound library candidate, never a qualified JS runtime.
"""
from __future__ import annotations

from contextlib import contextmanager
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import platform
import shlex
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

from tools.build_observation import build_environment
from tools.build_process import BuildProcessError, run_bounded_result
from tools.rust_capsule_project import ROOT, fresh, read_file, write_json
from tools.phase3_resource_identity import file_identity
from tools.typescript_guest.activation_engine import FIREFOX_COMMIT
from tools.typescript_guest.promise_engine import PREIMAGES, derive_promise_lifecycle

SOURCES = {
    'firefox': {'url': 'https://codeload.github.com/bytecodealliance/firefox/tar.gz/'+FIREFOX_COMMIT,
        'bytes': 945770760, 'sha256': '3e5bfc91042263a68910c92148d9d8c8b296fcd46a487f33d94b9822042c4307'},
    'wasi-sdk': {'url': 'https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-30/wasi-sdk-30.0-x86_64-linux.tar.gz',
        'bytes': 119449290, 'sha256': '0507679dff16814b74516cd969a9b16d2ced1347388024bc7966264648c78bfb'},
    'cbindgen': {'url': 'https://github.com/mozilla/cbindgen/releases/download/0.29.2/cbindgen-ubuntu22.04',
        'bytes': 5652752, 'sha256': 'a513332aff361143077ac3680c424fa9569c4310d3098fe3a1308c201d2ea23b'},
}
MAX_EXTRACTED = 8*1024**3
MAX_MEMBERS = 750000


def transient_source_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in {408, 429, 500, 502, 503, 504}
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return isinstance(error, (TimeoutError, ConnectionError, http.client.IncompleteRead))


def retry_delay(error, attempt):
    """Keep transient retries short but respect a source server's throttle window."""
    minimum = 2 ** attempt
    if not isinstance(error, urllib.error.HTTPError):
        return minimum
    hint = (error.headers or {}).get('Retry-After', '').strip()
    if hint.isascii() and hint.isdecimal():
        return max(minimum, int(hint)) if len(hint) <= 10 else float('inf')
    if hint and len(hint) <= 128:
        try:
            when = parsedate_to_datetime(hint)
            if when.tzinfo is not None:
                return max(minimum, when.timestamp() - time.time())
        except (OverflowError, OSError, TypeError, ValueError):
            pass
    return 60 * minimum if error.code == 429 else minimum


def export_firefox(directory: Path, expires: float) -> Path:
    """Recreate codeload's exact carrier from a shallow, checkout-free Git fetch."""
    revision = FIREFOX_COMMIT
    # Firefox's .git_archival.txt expands export-subst with the tag name.
    # Include the parent so Git does not mark the exported tip as grafted.
    tag = 'refs/tags/FIREFOX_147_0_4_RELEASE_STARLING'
    environment = build_environment(directory)
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_TERMINAL_PROMPT='0',
                       GIT_ALLOW_PROTOCOL='https', HOME=str(directory))
    archive = directory / 'firefox.tar.gz'

    def git(stage, args, limit):
        remaining = expires - time.monotonic()
        if remaining <= 0:
            raise ValueError('promise-library-acquisition-deadline')
        result = run_bounded_result(['prlimit', f'--fsize={limit}:{limit}', '--', 'git', *args],
            directory, environment, timeout_seconds=remaining, max_output_bytes=65536)
        if result.returncode:
            raise ValueError('promise-library-firefox-git-' + stage)
        return result.stdout.strip()

    pack_limit = 2 * SOURCES['firefox']['bytes']
    git('init', ['init', '--quiet', '--bare', '--template=', '.'], pack_limit)
    git('fetch', ['-c', 'fetch.fsckObjects=true', '-c', 'http.followRedirects=false',
        'fetch', '--depth=2', '--no-tags', '--no-recurse-submodules', '--no-auto-maintenance',
        'https://github.com/bytecodealliance/firefox.git', tag + ':' + tag], pack_limit)
    if git('identity', ['rev-parse', '--verify', tag + '^{commit}'], pack_limit) != revision.encode():
        raise ValueError('promise-library-firefox-git-revision')
    git('archive', ['-c', 'tar.tgz.command=gzip -n -6', 'archive', '--format=tgz',
        '--prefix=firefox-' + revision + '/', '--output=' + str(archive), revision], SOURCES['firefox']['bytes'])
    return archive


@contextmanager
def source_stream(source: dict, directory: Path, expires: float):
    try:
        response = urllib.request.urlopen(source['url'], timeout=min(60, expires - time.monotonic()))
    except urllib.error.HTTPError as error:
        if error.code != 429 or source != SOURCES['firefox']:
            raise
        # Stop requesting the throttled archive endpoint. Git supplies only a
        # candidate: the same compressed length and SHA-256 must still match.
        error.close()
        print('Firefox archive throttled, reconstructing the pinned export via Git', file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(dir=directory, prefix='firefox-git-') as name:
            with export_firefox(Path(name).resolve(), expires).open('rb') as archive:
                yield archive
        return
    with response:
        if not response.geturl().startswith('https://'):
            raise ValueError('promise-library-source-requires-https')
        yield response


def acquire(target: Path, source: dict, deadline: float) -> dict:
    """Authenticate one complete response within the shared acquisition deadline."""
    expires = min(deadline, time.monotonic() + 600)
    if time.monotonic() >= expires:
        raise ValueError('promise-library-acquisition-deadline')
    with target.open('xb') as output:
        for attempt in range(3):
            remaining = expires - time.monotonic()
            if remaining <= 0:
                raise ValueError('promise-library-acquisition-deadline')
            digest = hashlib.sha256()
            count = 0
            output.seek(0)
            output.truncate()
            try:
                with source_stream(source, target.parent, expires) as response:
                    while chunk := response.read(1024 * 1024):
                        count += len(chunk)
                        if count > source['bytes'] or time.monotonic() >= expires:
                            raise ValueError('promise-library-acquisition-bound')
                        digest.update(chunk)
                        output.write(chunk)
            except (OSError, http.client.IncompleteRead) as error:
                if isinstance(error, urllib.error.HTTPError):
                    error.close()
                if attempt == 2 or not transient_source_error(error):
                    raise
                delay = retry_delay(error, attempt)
                if delay >= expires - time.monotonic():
                    raise
                reason = f'HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else type(error).__name__
                print(f'{target.name}: retrying in {delay:.1f}s after {reason} at {count} bytes',
                      file=sys.stderr, flush=True)
                time.sleep(delay)
                continue
            actual = {'bytes': count, 'sha256': digest.hexdigest()}
            if actual != {key: source[key] for key in actual}:
                raise ValueError('promise-library-upstream-pin-differs')
            return actual


def extract(archive: Path, target: Path, prefix: str, *, deadline: float) -> Path:
    """Validate the entire bounded carrier before extracting its regular data."""
    if not prefix or PurePosixPath(prefix).name != prefix:
        raise ValueError('promise-library-source-prefix')
    target.mkdir()
    total, count, names = 0, 0, set()

    def bounded_filter(member, destination):
        if time.monotonic() >= deadline:
            raise ValueError('promise-library-extraction-deadline')
        return tarfile.data_filter(member, destination)

    with tarfile.open(archive) as carrier:
        for member in carrier:
            path = PurePosixPath(member.name)
            if (time.monotonic() >= deadline or not path.parts or path.is_absolute() or '..' in path.parts
                    or '\\' in member.name or path.as_posix() != member.name.rstrip('/')
                    or path.parts[0] != prefix or member.name.rstrip('/') in names
                    or not (member.isdir() or member.isfile() or member.issym() or member.islnk())):
                raise ValueError('promise-library-invalid-archive-member')
            names.add(member.name.rstrip('/')); count += 1; total += member.size
            if count > MAX_MEMBERS or total > MAX_EXTRACTED or not 0 <= member.size <= 256*1024**2:
                raise ValueError('promise-library-archive-bound')
            # The standard data filter additionally rejects devices, absolute
            # link targets and links outside this owned extraction root.
            tarfile.data_filter(member, str(target))
        carrier.extractall(target, filter=bounded_filter)
    return target/prefix


def mozconfig(output: Path, wasi: Path) -> str:
    flags = ('--enable-project=js', '--disable-js-shell', '--target=wasm32-unknown-wasi',
        '--without-system-zlib', '--without-intl-api', '--disable-jit', '--disable-shared-js',
        '--disable-shared-memory', '--disable-tests', '--disable-clang-plugin', '--enable-jitspew',
        '--enable-optimize=-O3', '--enable-js-streams', '--enable-portable-baseline-interp',
        '--disable-stdcxx-compat', '--disable-debug', '--enable-lto=thin',
        '--with-sysroot='+str(wasi/'share/wasi-sysroot'), '--prefix='+str(output/'obj/dist'))
    return ''.join('ac_add_options '+shlex.quote(flag)+'\n' for flag in flags)+(
        'mk_add_options MOZ_OBJDIR='+shlex.quote(str(output/'obj'))+'\n'
        'mk_add_options MOZ_MAKE_FLAGS=-j1\nmk_add_options AUTOCLOBBER=1\n')


def recheck_archives(output: Path, sources: dict, identities: dict) -> None:
    # Acquisition verifies upstream bare hex pins. The shared identity owner
    # serializes the same digest with an explicit algorithm prefix.
    expected = {name: {'bytes': value['bytes'], 'sha256': 'sha256:'+value['sha256']}
                for name, value in identities.items()}
    actual = {name: file_identity(output/(name+'.archive'), source['bytes'])
              for name, source in sources.items()}
    if actual != expected:
        raise ValueError('promise-library-original-archive-changed')


def installed_header_identity(output: Path, exported: Path, expected: bytes) -> dict:
    # Normal mozbuild installs public headers as links into its owned source
    # tree. Authenticate their exact resolved bytes without accepting a link
    # outside this build or weakening the common regular-file reader.
    resolved = exported.resolve(strict=True)
    if not resolved.is_relative_to(output.resolve(strict=True)):
        raise ValueError('promise-library-header-target-escaped-build')
    if read_file(resolved) != expected:
        raise ValueError('promise-library-normal-header-export-differs')
    return {'path': exported.relative_to(output).as_posix(),
            'resolvedPath': resolved.relative_to(output).as_posix(), **file_identity(resolved)}


def build(output: Path) -> dict:
    if sys.platform != 'linux' or platform.machine() not in {'x86_64', 'AMD64'}:
        raise ValueError('promise-library-linux-x86-64-builder-required')
    output = output.resolve()
    if output == ROOT or ROOT in output.parents:
        raise ValueError('promise-library-output-must-be-outside-checkout')
    output = fresh(output)
    deadline = time.monotonic()+3000
    record = {'schemaVersion': 'latent.typescript.promise-library-source-build.v1', 'status': 'in-progress',
        'qualification': 'unknown', 'apiSupport': 'not-evaluated',
        'scope': 'intrinsic-hook-library-compile-only', 'applicationCompilerDeadlineSeconds': 600,
        'limits': {'overallSeconds': 3000, 'perAcquisitionSeconds': 600, 'machBuildSeconds': 1800, 'jobs': 1},
        'sources': SOURCES}
    recipe_paths = ('tools/build_typescript_promise_library.py', 'tools/typescript_guest/promise_library.py',
                    'tools/typescript_guest/promise_engine.py', 'tools/typescript_guest/activation_engine.py',
                    'sdk/typescript-guest/activation/promise_hooks.h')
    record['recipe'] = {name: file_identity(ROOT/name) for name in recipe_paths}
    stage = 'acquisition'
    try:
        identities = {}
        for name, source in SOURCES.items():
            identities[name] = acquire(output/(name+'.archive'), source, deadline)
            write_json(output/(name+'-acquisition.json'), identities[name])
        stage = 'source-extraction'
        firefox = extract(output/'firefox.archive', output/'firefox-source', 'firefox-'+FIREFOX_COMMIT, deadline=deadline)
        wasi = extract(output/'wasi-sdk.archive', output/'wasi-source', 'wasi-sdk-30.0-x86_64-linux', deadline=deadline)
        cbindgen = output/'cbindgen'
        shutil.copyfile(output/'cbindgen.archive', cbindgen); cbindgen.chmod(0o700)
        original = {name: read_file(firefox/name) for name in PREIMAGES}
        header_path = ROOT/'sdk/typescript-guest/activation/promise_hooks.h'
        header = read_file(header_path)
        derived, derivation = derive_promise_lifecycle(original, header)
        for name, body in derived.items():
            (firefox/name).write_bytes(body)
        write_json(output/'source-derivation.json', derivation)
        licenses = output/'licenses'; licenses.mkdir()
        (licenses/'Firefox-LICENSE.txt').write_bytes(read_file(firefox/'LICENSE'))
        before = {name: file_identity(firefox/name) for name in derived}
        config = output/'mozconfig'; config.write_text(mozconfig(output, wasi), encoding='utf-8')
        environment = build_environment(output)
        environment.update(CC=str(wasi/'bin/clang'), CXX=str(wasi/'bin/clang++'), AR=str(wasi/'bin/llvm-ar'),
            HOST_CC='/usr/bin/clang-18', HOST_CXX='/usr/bin/clang++-18', CBINDGEN=str(cbindgen),
            MOZCONFIG=str(config), MOZBUILD_STATE_PATH=str(output/'mozbuild-state'),
            MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE='system', RUSTUP_TOOLCHAIN='1.97.1', CARGO_BUILD_JOBS='1')
        environment['PATH'] = str(wasi/'bin')+':'+environment['PATH']
        record['buildTools'] = {}
        for tool, expected in (('rustc', b'rustc 1.97.1'), ('cargo', b'cargo 1.97.1'),
                               (str(cbindgen), b'cbindgen 0.29.2'), ('node', b'v24.22.3')):
            probe = run_bounded_result([tool, '--version'], output, environment,
                timeout_seconds=min(10, deadline-time.monotonic()), max_output_bytes=16384)
            if probe.returncode or not probe.stdout.strip().startswith(expected):
                raise ValueError('promise-library-build-tool-version-differs')
            record['buildTools'][Path(tool).name] = probe.stdout.decode('utf-8').strip()
        command = [sys.executable, str(firefox/'mach'), '--no-interactive', 'build']
        write_json(output/'build-command.json', {'command': command, 'maximumSeconds': 1800,
            'configurationIdentity': file_identity(config), 'sdkHeaderIdentity': file_identity(header_path)})
        stage = 'normal-mach-build'
        result = run_bounded_result(command, firefox, environment,
            timeout_seconds=min(1800, deadline-time.monotonic()), max_output_bytes=4*1024*1024)
        for name in ('stdout', 'stderr'):
            (output/('mach.'+name+'.log')).write_bytes(getattr(result, name))
        # The engine binds the complete library receipt. Elapsed time is
        # run-specific and would give byte-identical builds different inputs.
        record['machReturnCode'] = result.returncode
        if result.returncode:
            raise ValueError('promise-library-normal-mach-build-failed')
        stage = 'emitted-product-integrity'
        product = output/'obj/js/src/build/libjs_static.a'
        exported = output/'obj/dist/include/js/ActivationPromiseHooks.h'
        exported_identity = installed_header_identity(output, exported, header)
        if before != {name: file_identity(firefox/name) for name in derived} or read_file(header_path) != header:
            raise ValueError('promise-library-derived-source-changed')
        if record['recipe'] != {name: file_identity(ROOT/name) for name in recipe_paths}:
            raise ValueError('promise-library-recipe-changed')
        recheck_archives(output, SOURCES, identities)
        record.update(status='passed', library={'path': product.relative_to(output).as_posix(),
            **file_identity(product, 512*1024**2)}, derivation=derivation,
            exportedHeader=exported_identity, selectedSources=before,
            limitations=['Library compile only; ComponentizeJS engine, splicer and signed runtime cases remain required.',
                        'No API/default-client qualification or physical allocation bound follows from this build.'])
        write_json(output/'library-build.json', record)
        return record
    except BaseException as error:
        record.update(status='failed', stage=stage,
            reason=str(error)[:4096] if isinstance(error, (BuildProcessError, ValueError)) else type(error).__name__)
        write_json(output/'FAILED.json', record)
        raise
