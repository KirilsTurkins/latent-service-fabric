"""Captured standard clock/entropy lowering; no ambient WASI installation."""
from pathlib import Path
import re

from tools.c_guest.bindings import regular_tree
from tools.stage_runtime_wit import copy_wit_tree, dependencies

PROFILE = 'c-standard-clock-entropy-v1'
LOGGING_PROFILE = 'c-standard-stdio-v1'
COMBINED_PROFILE = 'c-standard-facilities-v1'
FETCH_PROFILE = 'c-libfetch-http-v1'
FETCH_STANDARD_PROFILE = 'c-libfetch-clock-entropy-v1'
FETCH_REDIRECT_PROFILE = 'c-libfetch-relative-redirect-v1'
STREAM_PROFILE = 'c-stream-clock-entropy-v1'
STREAM_STDIO_PROFILE = 'c-stream-clock-entropy-stdio-v1'
NONBLOCKING_PROFILE = 'c-stream-nonblocking-v2'
NONBLOCKING_STDIO_PROFILE = 'c-stream-nonblocking-stdio-v2'
NAMED_IPV4_PROFILE = 'c-stream-named-ipv4-stdio-v1'
NAMED_IPV4_HEADER = 'include/lsf/named-ipv4.h'
NAMED_IPV4_IMPORT = 'latent:network-named-ipv4/addresses@0.1.0'
NONBLOCKING_PROFILES = (NONBLOCKING_PROFILE, NONBLOCKING_STDIO_PROFILE, NAMED_IPV4_PROFILE)
STREAM_STDIO_PROFILES = (STREAM_STDIO_PROFILE, NONBLOCKING_STDIO_PROFILE, NAMED_IPV4_PROFILE)
FETCH_PROFILES = (FETCH_PROFILE, FETCH_STANDARD_PROFILE, FETCH_REDIRECT_PROFILE)
STREAM_PROFILES = (STREAM_PROFILE, STREAM_STDIO_PROFILE, *NONBLOCKING_PROFILES)
STDIO_PROFILES = (LOGGING_PROFILE, COMBINED_PROFILE, *STREAM_STDIO_PROFILES)
STDIO_ADAPTER_PROFILES = (LOGGING_PROFILE, COMBINED_PROFILE)
DEFAULT = 'closed-synchronous-v1'
IMPORTS = ('latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0', 'latent:random/random@0.1.0')
SUPPORTED = frozenset((DEFAULT, PROFILE, LOGGING_PROFILE, COMBINED_PROFILE, *FETCH_PROFILES, *STREAM_PROFILES))
PROFILE_IMPORTS = {PROFILE: IMPORTS, LOGGING_PROFILE: ('latent:log/log@0.1.0',),
                   COMBINED_PROFILE: (*IMPORTS, 'latent:log/log@0.1.0'),
                   FETCH_PROFILE: ('latent:http/streaming@0.3.0',)}
PROFILE_IMPORTS[FETCH_REDIRECT_PROFILE] = PROFILE_IMPORTS[FETCH_PROFILE]
PROFILE_IMPORTS[FETCH_STANDARD_PROFILE] = (*PROFILE_IMPORTS[FETCH_PROFILE], *IMPORTS)
PROFILE_IMPORTS[STREAM_PROFILE] = ('latent:network/streams@0.1.0', *IMPORTS)
PROFILE_IMPORTS[STREAM_STDIO_PROFILE] = (*PROFILE_IMPORTS[STREAM_PROFILE], 'latent:log/log@0.1.0')
PROFILE_IMPORTS[NONBLOCKING_PROFILE] = (*PROFILE_IMPORTS[STREAM_PROFILE], 'latent:network-nonblocking/streams@0.2.0')
PROFILE_IMPORTS[NONBLOCKING_STDIO_PROFILE] = (*PROFILE_IMPORTS[NONBLOCKING_PROFILE], 'latent:log/log@0.1.0')
PROFILE_IMPORTS[NAMED_IPV4_PROFILE] = (*PROFILE_IMPORTS[NONBLOCKING_STDIO_PROFILE], NAMED_IPV4_IMPORT)
PROFILE_SOURCES = {PROFILE: ('standard-clock-entropy.c',), LOGGING_PROFILE: ('standard-stdio.c',),
                   COMBINED_PROFILE: ('standard-clock-entropy.c', 'standard-stdio.c'),
                   FETCH_PROFILE: ('libfetch/fetch.c', 'libfetch/http.c', 'closed-file-abi.c')}
PROFILE_SOURCES[FETCH_REDIRECT_PROFILE] = PROFILE_SOURCES[FETCH_PROFILE]
PROFILE_SOURCES[FETCH_STANDARD_PROFILE] = (*PROFILE_SOURCES[FETCH_PROFILE], 'standard-clock-entropy.c')
PROFILE_SOURCES[STREAM_PROFILE] = ('standard-clock-entropy.c', 'standard-streams.c', 'standard-resolver.c')
PROFILE_SOURCES[STREAM_STDIO_PROFILE] = (*PROFILE_SOURCES[STREAM_PROFILE], 'standard-stdio.c')
PROFILE_SOURCES[NONBLOCKING_PROFILE] = PROFILE_SOURCES[STREAM_PROFILE]
PROFILE_SOURCES[NONBLOCKING_STDIO_PROFILE] = PROFILE_SOURCES[STREAM_STDIO_PROFILE]
PROFILE_SOURCES[NAMED_IPV4_PROFILE] = PROFILE_SOURCES[NONBLOCKING_STDIO_PROFILE]
RECIPE = ('tools/c_guest/standard_facilities.py',)
# The precompiled libc may extract other strong definitions from a member
# needed by an unchanged dependency. Bind ordinary selected-source calls and
# SDK definitions together, as for the existing thread/TLS source ABI.
FETCH_CLOSED_SYMBOLS = ('open', 'close', 'fstat', 'mmap', 'munmap', 'realpath',
                        'getcwd', 'glob', 'globfree', 'abort', 'exit')
STREAM_SYMBOLS = ('socket', 'connect', 'bind', 'send', 'recv', 'read', 'write', 'shutdown', 'close', 'poll',
                  'fcntl', 'getsockopt', 'setsockopt', 'getpeername', 'dup', 'dup2')
STREAM_HEADER = 'include/lsf/standard-streams.h'
RESOLVER_SOURCE = 'standard-resolver.c'
SDK_SOURCE_PREFIX = 'vendor/lsf/sdk/c-guest/src/'


def captured_sources(profile, files):
    """Select only sources present in the already-verified SDK snapshot."""
    sources = PROFILE_SOURCES[profile]
    if profile == FETCH_REDIRECT_PROFILE and SDK_SOURCE_PREFIX + 'libfetch/relative-redirect.h' not in files:
        raise ValueError('c-libfetch-relative-redirect-sdk-input-missing')
    if profile in STREAM_PROFILES and SDK_SOURCE_PREFIX + RESOLVER_SOURCE not in files:
        return tuple(name for name in sources if name != RESOLVER_SOURCE)
    return sources


def selected_profile(project, graph=None):
    profile = project.get('runtimeProfile', DEFAULT)
    if type(profile) is not str or profile not in SUPPORTED:
        raise ValueError('unsupported-c-standard-runtime-profile')
    declared = graph.get('selection', {}).get('runtimeProfile') if graph is not None else None
    if declared is not None and declared != profile:
        raise ValueError('c-runtime-profile-dependency-selection-mismatch')
    return profile


def compiler_defines(profile, defines, *, numeric_resolver=False, linked_trap=False):
    """The selected GNU-cookie port owns its declaration feature selection."""
    if linked_trap and profile not in STREAM_PROFILES and profile not in FETCH_PROFILES:
        # Keep separately compiled application objects and the freestanding
        # termination function together when the target libc also supplies abort.
        if any(value.split('=', 1)[0] in ('abort', '__lsf_c_abort') for value in defines):
            raise ValueError('c-threading-compiler-owned-termination-symbol')
        defines = (*defines, 'abort=__lsf_c_abort')
    if profile in STREAM_PROFILES:
        reserved = {'LSF_C_STREAM_NETWORK', 'LSF_C_STREAM_STDIO', 'LSF_C_STREAM_NONBLOCKING', 'LSF_C_NAMED_IPV4', 'LSF_C_NAMED_IPV4_H', '__lsf_c_resolve_named_ipv4', 'LSF_C_STANDARD_STREAMS_H', 'MSG_NOSIGNAL', 'POLLPRI', 'POLLRDBAND',
                    'POLLWRBAND', 'SO_KEEPALIVE', 'SOL_IP', 'abort', '__lsf_c_abort', 'net_stdio_write',
                    '__lsf_c_stdio_initialize', 'F_DUPFD', 'F_DUPFD_CLOEXEC', *STREAM_SYMBOLS,
                    *('__imported_wasi_snapshot_preview1_' + name for name in
                      ('fd_write', 'fd_fdstat_get', 'fd_seek', 'fd_close')),
                    *('__lsf_c_net_' + name for name in STREAM_SYMBOLS)}
        if profile == NAMED_IPV4_PROFILE:
            reserved.update(('rename', 'unlink', '__lsf_c_closed_rename', '__lsf_c_closed_unlink'))
            reserved.update('__imported_wasi_snapshot_preview1_' + name
                            for name in ('environ_sizes_get', 'environ_get', 'proc_exit'))
        if profile in NONBLOCKING_PROFILES:
            reserved.update(('SO_ERROR', 'SOCK_NONBLOCK', 'O_NONBLOCK', 'MSG_DONTWAIT'))
        if numeric_resolver:
            reserved.update(('getaddrinfo', 'freeaddrinfo'))
        if any(value.split('=', 1)[0] in reserved for value in defines):
            raise ValueError('c-stream-compiler-owned-symbol')
        # The selected WASI libc may pull its own abort together with another
        # needed symbol. Keep the SDK's source-level trap distinct, as in the
        # existing HTTP source profile; both paths remain non-returning traps.
        selected = (*defines, 'LSF_C_STREAM_NETWORK=1', 'abort=__lsf_c_abort')
        if profile in NONBLOCKING_PROFILES:
            selected = (*selected, 'LSF_C_STREAM_NONBLOCKING=1')
        if profile == NAMED_IPV4_PROFILE:
            selected = (*selected, 'LSF_C_NAMED_IPV4=1')
        return (*selected, 'LSF_C_STREAM_STDIO=1') if profile in STREAM_STDIO_PROFILES else selected
    if profile in FETCH_PROFILES:
        reserved = {'LSF_C_LIBFETCH_RELATIVE_REDIRECT', *FETCH_CLOSED_SYMBOLS, *('__lsf_c_' + name for name in FETCH_CLOSED_SYMBOLS)}
        if any(value.split('=', 1)[0] in reserved for value in defines):
            raise ValueError('c-http-compiler-owned-closed-file-symbol')
        for selected in ('_GNU_SOURCE=1', '_WASI_EMULATED_MMAN=1'):
            if not any(value.split('=', 1)[0] == selected.split('=', 1)[0] for value in defines):
                defines = (*defines, selected)
        defines = (*defines, *(name + '=__lsf_c_' + name for name in FETCH_CLOSED_SYMBOLS))
        if profile == FETCH_REDIRECT_PROFILE:
            defines = (*defines, 'LSF_C_LIBFETCH_RELATIVE_REDIRECT=1')
    return defines


def code_view(text: str) -> str:
    """Mask comments/literals at equal offsets; the WIT parser remains authoritative."""
    visible, position = list(text), 0
    while position < len(text):
        if text.startswith('//', position):
            end = text.find('\n', position + 2)
            if end == -1:
                end = len(text)
        elif text.startswith('/*', position):
            end, depth = position + 2, 1
            while end < len(text) and depth:
                if text.startswith('/*', end):
                    depth += 1
                    end += 2
                elif text.startswith('*/', end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            if depth:
                raise ValueError('c-runtime-profile-unterminated-wit-comment')
        elif text[position] == '"':
            end = position + 1
            while end < len(text):
                if text[end] == '\\':
                    end += 2
                elif text[end] == '"':
                    end += 1
                    break
                else:
                    end += 1
            else:
                raise ValueError('c-runtime-profile-unterminated-wit-string')
        else:
            position += 1
            continue
        for offset in range(position, end):
            if text[offset] not in '\r\n':
                visible[offset] = ' '
        position = end
    return ''.join(visible)


def stage(source: Path, world: str, destination: Path, platform: Path, *, profile=PROFILE) -> Path:
    selected_profile({'runtimeProfile': profile})
    if profile not in PROFILE_IMPORTS:
        raise ValueError('c-runtime-profile-has-no-derived-contracts')
    imports = PROFILE_IMPORTS[profile]
    return stage_imports(source, world, destination, platform, imports)


def stage_imports(source: Path, world: str, destination: Path, platform: Path, imports) -> Path:
    source, destination, platform = source.resolve(), destination.resolve(), platform.resolve()
    if any(destination == root or destination in root.parents or root in destination.parents
           for root in (source, platform)):
        raise ValueError('c-runtime-profile-derived-wit-must-not-overlap-inputs')
    regular_tree(source, '.wit')
    leaf = world.rsplit('/', 1)[-1].split('@', 1)[0]
    if not re.fullmatch('[a-z][a-z0-9-]*', leaf):
        raise ValueError('c-runtime-profile-world-name-unsupported')
    pattern = re.compile(r'\bworld\s+' + re.escape(leaf) + r'\s*\{')
    texts = {path: path.read_text(encoding='utf-8') for path in sorted(source.glob('*.wit'))}
    visible = {path: code_view(text) for path, text in texts.items()}
    matches = [(path, match) for path, text in visible.items() for match in pattern.finditer(text)]
    if len(matches) != 1:
        raise ValueError('c-runtime-profile-requires-one-selected-world-declaration')
    path, match = matches[0]
    text = texts[path]
    if any(re.search(r'\bimport\s+' + re.escape(name) + r'\s*;', visible[path]) for name in imports):
        raise ValueError('c-runtime-profile-imports-must-be-owned-by-profile')
    if destination.exists():
        raise ValueError('c-runtime-profile-requires-fresh-derived-wit')
    copy_wit_tree(source, destination)
    additions = ''.join('\n    import ' + name + ';' for name in imports) + '\n'
    (destination / path.name).write_text(text[:match.end()] + additions + text[match.end():], encoding='utf-8')
    for package in dependencies(destination, platform):
        regular_tree(package, '.wit')
        copy_wit_tree(package, destination / 'deps' / package.name)
    return destination
