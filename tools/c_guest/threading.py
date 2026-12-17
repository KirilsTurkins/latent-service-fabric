"""Explicit compiler-owned synchronous cooperative C context profile."""
from pathlib import Path
import re

from tools.c_guest import standard_facilities
from tools.c_guest.bindings import digest
from tools.rust_capsule_project import read_file, read_json

PROFILE = 'c-context144-sync-cooperative-v1'
LARGE_LIBRARY_PROFILE = 'c-context144-sync-cooperative-large-library-v1'
SOURCE_CHECKPOINT_PROFILE = 'c-context144-sync-cooperative-source-checkpoints-v1'
SOURCE_CHECKPOINTS = 'clang-coverage-edge-cooperative-v1'
SOURCE_CHECKPOINT_FLAG = '-fsanitize-coverage=trace-pc,edge,no-prune'
PROFILES = (PROFILE, LARGE_LIBRARY_PROFILE, SOURCE_CHECKPOINT_PROFILE)
DEFAULT = 'single-threaded'
IMPORTS = ('latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0')
RECIPE = ('tools/c_guest/threading.py',)
EXPORTS = ('__stack_pointer', '__tls_base', '__data_end', '__heap_base', '__stack_low',
           '__wasm_call_ctors', '__indirect_function_table', '__lsf_c_thread_body',
           '__lsf_c_root_initialize', '__lsf_c_root_finish')
# Precompiled libc owns raw TCB key slots. The selected source PAL has its own
# generation-checked keys in the charged context. Compile every selected source
# and its ordinary declarations into that private namespace, without aliases or
# changes to the original libc archive. Static archives remain unsupported.
TLS_SYMBOLS = ('pthread_key_create', 'pthread_key_delete', 'pthread_getspecific',
               'pthread_setspecific', 'tss_create', 'tss_delete', 'tss_get', 'tss_set')
# The selected source synchronization implementation must likewise remain
# distinct from strong pthread/C11 symbols in the unchanged precompiled libc.
SYNC_SYMBOLS = ('pthread_mutex_init', 'pthread_mutex_lock', 'pthread_mutex_trylock',
    'pthread_mutex_unlock', 'pthread_mutex_destroy', 'pthread_mutex_timedlock',
    '__pthread_mutex_lock', '__pthread_mutex_trylock', '__pthread_mutex_unlock',
    'pthread_cond_init', 'pthread_cond_destroy', 'pthread_cond_wait',
    'pthread_cond_signal', 'pthread_cond_broadcast', 'pthread_cond_timedwait',
    'mtx_init', 'mtx_lock', 'mtx_trylock', 'mtx_unlock', 'mtx_destroy', 'mtx_timedlock',
    'cnd_init', 'cnd_destroy', 'cnd_wait', 'cnd_signal', 'cnd_broadcast', 'cnd_timedwait')
RWLOCK_SYMBOLS = ('pthread_rwlock_init', 'pthread_rwlock_destroy', 'pthread_rwlock_rdlock',
                  'pthread_rwlock_tryrdlock', 'pthread_rwlock_wrlock', 'pthread_rwlock_trywrlock',
                  'pthread_rwlock_unlock', 'pthread_rwlock_timedrdlock', 'pthread_rwlock_timedwrlock')
RWLOCK_PORT = 'c-cooperative-rwlock-v1'
SEMAPHORE_SYMBOLS = ('sem_init', 'sem_destroy', 'sem_getvalue', 'sem_trywait',
                     'sem_wait', 'sem_post', 'sem_timedwait')
SEMAPHORE_PORT = 'c-cooperative-semaphore-v1'
SPIN_SYMBOLS = ('pthread_spin_init', 'pthread_spin_destroy', 'pthread_spin_lock',
                'pthread_spin_trylock', 'pthread_spin_unlock')
SPIN_PORT = 'c-cooperative-private-spinlock-v1'
ATOMIC_PORT = 'c11-int-atomics'
INTEGER_ATOMIC_PORT = 'c11-integer-and-flag-atomics'
BARRIER_SYMBOLS = ('pthread_barrier_init', 'pthread_barrier_destroy', 'pthread_barrier_wait')
BARRIER_PORT = 'c-cooperative-barrier-v1'
YIELD_SYMBOLS = ('thrd_yield',)
ONCE_SYMBOLS = ('pthread_once', '__pthread_once', 'call_once')
LEGACY_TIME_SYMBOLS = ('nanosleep', 'thrd_sleep')
SELECT_TIME_SYMBOLS = (*LEGACY_TIME_SYMBOLS, 'select', 'pselect')
TIME_SYMBOLS = (*SELECT_TIME_SYMBOLS, 'clock_nanosleep')
SELECT_TIME_RESPONSE = ''.join('-D' + name + '=__lsf_c_' + name + '\n' for name in SELECT_TIME_SYMBOLS).encode('ascii')
TIME_RESPONSE = SELECT_TIME_RESPONSE + b'-Dclock_nanosleep=__lsf_c_clock_nanosleep\n'
LIBC = {
    'lib/libc/include/wasm-wasi-musl/pthread.h': '21b1fd90de05919d0718109f16fa1408a0750dcf65f63cc661c506f07e8e1ca1',
    'lib/libc/include/generic-musl/threads.h': '402b75ff71dd5051ebf8744fe7e09a9e43740b9798e6c02701929c852972a2fc',
    'lib/libc/musl/src/thread/pthread_setspecific.c': 'e588f3345a6c8d636fae1b0832827474c74c171fa3dd7861b2a3e5cbe87b5520',
    'lib/libc/musl/src/thread/pthread_getspecific.c': '5b0e9479040a4a891d021daf202dfab5def79233ec948558eaa3c36fd0203cf7',
    'lib/libc/musl/src/thread/tss_set.c': '2dbc898eadabcd478ce8028a0b450e47f02f454d5d66de220805dbd45adcce23',
    'lib/libc/musl/src/thread/call_once.c': '2ba2643224915d7d26bc5623076aa1117b9e52cabf376f09c586597bcd58990b',
    'lib/libc/wasi/thread-stub/pthread_once.c': '727368ff6c4f6ba8240080ac8786ac16efc7d2ed5db391108b9744901da8f520',
    'lib/libc/wasi/libc-top-half/musl/src/thread/pthread_key_create.c':
        '96b57e03ae683118bcb004b08b6d42db8990d4abf3731781ec3bfd65d0b0b4ba',
    'lib/libc/include/wasm-wasi-musl/errno.h': '844d1aa7a14734acde284e3109db63e29511540f6c9ccfefe46e455fd5b3ab40',
    'lib/libc/include/wasm-wasi-musl/__errno.h': 'b9ce417c2b172bf982d8ef0236adfe442f54e7d0d344e75104cbcede88a9d7e2',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/libc/errno/errno.c': 'eeecab4885f9dba3df77a2c81c1960f1f84779a2b16f0b2aceb1d83af1d47aa3',
    'lib/libc/wasi/libc-bottom-half/sources/__errno_location.c': 'fb6d59a8ca5b99dc0799db259a7b35e7403818469f6cbf6a6ec1178fec98f702',
}
# These names are part of already published compiler material receipts. Do not
# renumber them when adding another independently identified libc input.
LEGACY_LIBC_PATHS = (
    'lib/libc/include/generic-musl/threads.h',
    'lib/libc/include/wasm-wasi-musl/__errno.h',
    'lib/libc/include/wasm-wasi-musl/errno.h',
    'lib/libc/include/wasm-wasi-musl/pthread.h',
    'lib/libc/musl/src/thread/pthread_getspecific.c',
    'lib/libc/musl/src/thread/pthread_setspecific.c',
    'lib/libc/musl/src/thread/tss_set.c',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/libc/errno/errno.c',
    'lib/libc/wasi/libc-bottom-half/sources/__errno_location.c',
    'lib/libc/wasi/libc-top-half/musl/src/thread/pthread_key_create.c',
)
ONCE_LIBC_PATHS = ('lib/libc/musl/src/thread/call_once.c',
                   'lib/libc/wasi/thread-stub/pthread_once.c')
LIBC_MATERIAL_NAMES = {
    **{path: 'c-threading-libc-' + str(index) for index, path in enumerate(LEGACY_LIBC_PATHS)},
    **{path: 'c-threading-once-libc-' + str(index) for index, path in enumerate(ONCE_LIBC_PATHS)},
}
if (len(LIBC_MATERIAL_NAMES) != len(LEGACY_LIBC_PATHS) + len(ONCE_LIBC_PATHS)
        or set(LIBC_MATERIAL_NAMES) != set(LIBC)
        or len(set(LIBC_MATERIAL_NAMES.values())) != len(LIBC_MATERIAL_NAMES)):
    raise ValueError('c-threading-unique-libc-material-labels')
CLOCK_LIBC = {
    'lib/libc/include/wasm-wasi-musl/time.h': '2ea91196e2b6268feabec85041a9bda6381800b470451a6bcff9445510c93546',
    'lib/libc/include/wasm-wasi-musl/__header_time.h': '03fe8f66a5ffa0b448a96e9a0f19bde5e8cd5923c024d4e927b16f6d8d9c14c9',
    'lib/libc/include/wasm-wasi-musl/__typedef_clockid_t.h': '8c5015e345a26d625eae38b7239c01f8f10897d1ed4759f402adfec76ca3373a',
    'lib/libc/include/wasm-wasi-musl/__struct_timespec.h': 'b19b09edfe60735c5dd38da0416e722409473ec94885e465aab7c4fd98202840',
    'lib/libc/include/wasm-wasi-musl/__typedef_time_t.h': 'b1ad083733361f8b5077ff9dc3412bd7d7a5f455fdd1eef5fb66d188fada1e98',
    'lib/libc/wasi/libc-top-half/musl/src/thread/pthread_condattr_setclock.c': '2e59c0481c5f6055ff42553ec5c41aa2515fa850d364a709b0f6135cc7c58824',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/libc/time/clock_gettime.c': '085da1cd574b0e1ad04a59b8537f8bc6bd88c8c267b9339296bcb3602059e171',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/common/clock.h': '2d5729e49eb4b2a63740f77503e551a7bfbf7f2273ddf19c07909972af70e22d',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/common/time.h': 'f741eaba88d013e87a1284d7a270338d45ead8d347b64aac702de4e4fb50ab95',
}


# Pinned libc path underlying the clock-only select/poll bridge. Its labels are
# separate, so existing thread/clock material identities remain stable.
POLL_LIBC = {
    # Public Zig libc source digest, not an API credential.
    'lib/libc/include/wasm-wasi-musl/wasi/api.h': (
        '8cf2859277ea2fc984780a00048686955805fd8a00c7be1d8f916105becf0174'
    ),
    'lib/libc/include/wasm-wasi-musl/poll.h': '66229496e3f0e33a22af24e5a67cb0b8fe9982b840ccb4ac2d33f15823d1ffb7',
    'lib/libc/include/wasm-wasi-musl/sys/select.h': 'd9790464bc8f5541dc3ce8355fb54bd6562c3c0f9f0eb82961dc9658188bc1fa',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/libc/sys/select/select.c': '4ed4bcf6b13f12e6fbf9964d4e72dc2681cd3545a5e2b1ab54b4877aac89164b',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/libc/sys/select/pselect.c': '549e8f8b0a671690080e69f02175d48e5654adbf522a929588a2d46a8da66334',
    'lib/libc/wasi/libc-bottom-half/cloudlibc/src/libc/poll/poll.c': '54bc546fb972fc852fdd48d768a5b4d1da5d85e810ab0f567a76672c19fd9eb5',
    'lib/libc/wasi/libc-bottom-half/sources/__wasilibc_real.c': '4ec78ec7f15dc9bd4bd18a6ac142170746ecb57bcd312c4827aaac79734b8f6e',
}
# Keep the existing poll material labels stable while separately binding the
# fd_set representation used by the timed select override.
POLL_FD_LIBC = {
    'lib/libc/include/wasm-wasi-musl/__fd_set.h': '35c4ae8b4daf451890d11b135e4fe904c55830724ff5bf2f618584ee77639769',
    'lib/libc/include/wasm-wasi-musl/__typedef_fd_set.h': 'ae46d12d8e20156af29f84ca7a34a13a46eebb96aae9e3c3017389e62b342d20',
    'lib/libc/include/wasm-wasi-musl/__macro_FD_SETSIZE.h': 'd2ac9784db69fe83aa2fb6e0275767e54e195fc758297c22533ed5a438d6ae1f',
}
POLL_LIBC_MAX_BYTES = 65536
SEMAPHORE_LIBC = {
    'lib/libc/include/generic-musl/semaphore.h': '75b08ab57e6dc8d1fd6745404375d3caef99dec66f4bcbd423c77a9078c52912',
    'lib/libc/include/wasm-wasi-musl/limits.h': '1254342638cdb1a152ec700d47d566893fa81427ef151c1d9a69544e007e7733',
}
BARRIER_LIBC = {
    'lib/libc/include/wasm-wasi-musl/bits/alltypes.h': '64fc420ff336e0b2e67f5b0ed78d108aa419d5d1ad093acb1e25b38a6d9eb038',
}


def linked_defines(defines, *, timed_clock=False, time_response=False, time_symbols=TIME_SYMBOLS):
    if (type(timed_clock) is not bool or type(time_response) is not bool or (time_response and not timed_clock)
            or time_symbols not in (SELECT_TIME_SYMBOLS, TIME_SYMBOLS)):
        raise ValueError('c-threading-timed-clock-selection')
    base = (*TLS_SYMBOLS, *YIELD_SYMBOLS, *ONCE_SYMBOLS, *SYNC_SYMBOLS)
    selected_time = time_symbols if time_response else LEGACY_TIME_SYMBOLS if timed_clock else ()
    reserved_symbols = (*base, *selected_time)
    reserved = {'LSF_C_LINKED_LIBC', 'LSF_C_TIMED_CLOCK', *reserved_symbols,
                *('__lsf_c_' + name for name in reserved_symbols)}
    if timed_clock:
        reserved.add('__imported_wasi_snapshot_preview1_poll_oneoff')
    if any(value.split('=', 1)[0] in reserved for value in defines):
        raise ValueError('c-threading-compiler-owned-tls-symbol')
    emitted = base if time_response else (*base, *selected_time)
    return (*defines, 'LSF_C_LINKED_LIBC=1',
            *(('LSF_C_TIMED_CLOCK=1',) if timed_clock else ()),
            *(name + '=__lsf_c_' + name for name in emitted))


def captured_optional_ports(runtime):
    """Read exact captured selections, preserving older SDK snapshots."""
    document = read_json(runtime / 'thread-abi.json', 32768)
    if type(document) is not dict:
        raise ValueError('c-threading-invalid-abi')
    ports = document.get('optionalPorts')
    if ports is None:
        return {}
    if type(ports) is not dict or ports not in (
            {'rwlock': RWLOCK_PORT}, {'rwlock': RWLOCK_PORT, 'semaphore': SEMAPHORE_PORT},
            {'rwlock': RWLOCK_PORT, 'semaphore': SEMAPHORE_PORT, 'barrier': BARRIER_PORT},
            {'rwlock': RWLOCK_PORT, 'semaphore': SEMAPHORE_PORT, 'barrier': BARRIER_PORT, 'spinlock': SPIN_PORT},
            {'rwlock': RWLOCK_PORT, 'semaphore': SEMAPHORE_PORT, 'barrier': BARRIER_PORT,
             'spinlock': SPIN_PORT, 'intAtomics': ATOMIC_PORT},
            {'rwlock': RWLOCK_PORT, 'semaphore': SEMAPHORE_PORT, 'barrier': BARRIER_PORT,
             'spinlock': SPIN_PORT, 'intAtomics': INTEGER_ATOMIC_PORT},
            {'rwlock': RWLOCK_PORT, 'semaphore': SEMAPHORE_PORT, 'barrier': BARRIER_PORT,
             'spinlock': SPIN_PORT, 'intAtomics': INTEGER_ATOMIC_PORT, 'sourceCheckpoints': SOURCE_CHECKPOINTS}):
        raise ValueError('c-threading-invalid-optional-ports')
    return ports


def captured_rwlock_port(runtime):
    return 'rwlock' in captured_optional_ports(runtime)


def captured_semaphore_port(runtime):
    return 'semaphore' in captured_optional_ports(runtime)


def captured_barrier_port(runtime):
    return 'barrier' in captured_optional_ports(runtime)


def spin_defines(defines):
    reserved = {'LSF_C_SPINLOCKS', *SPIN_SYMBOLS, *('__lsf_c_' + name for name in SPIN_SYMBOLS)}
    if any(value.split('=', 1)[0] in reserved for value in defines):
        raise ValueError('c-threading-compiler-owned-spinlock-symbol')
    return (*defines, 'LSF_C_SPINLOCKS=1', *(name + '=__lsf_c_' + name for name in SPIN_SYMBOLS))


def rwlock_defines(defines):
    reserved = {'LSF_C_RWLOCKS', *RWLOCK_SYMBOLS, *('__lsf_c_' + name for name in RWLOCK_SYMBOLS)}
    if any(value.split('=', 1)[0] in reserved for value in defines):
        raise ValueError('c-threading-compiler-owned-rwlock-symbol')
    return (*defines, 'LSF_C_RWLOCKS=1', *(name + '=__lsf_c_' + name for name in RWLOCK_SYMBOLS))


def semaphore_defines(defines):
    reserved = {'LSF_C_SEMAPHORES', *SEMAPHORE_SYMBOLS, *('__lsf_c_' + name for name in SEMAPHORE_SYMBOLS)}
    if any(value.split('=', 1)[0] in reserved for value in defines):
        raise ValueError('c-threading-compiler-owned-semaphore-symbol')
    return (*defines, 'LSF_C_SEMAPHORES=1', *(name + '=__lsf_c_' + name for name in SEMAPHORE_SYMBOLS))


def barrier_defines(defines):
    reserved = {'LSF_C_BARRIERS', *BARRIER_SYMBOLS, *('__lsf_c_' + name for name in BARRIER_SYMBOLS)}
    if any(value.split('=', 1)[0] in reserved for value in defines):
        raise ValueError('c-threading-compiler-owned-barrier-symbol')
    return (*defines, 'LSF_C_BARRIERS=1', *(name + '=__lsf_c_' + name for name in BARRIER_SYMBOLS))


def timed_alias_response(sdk):
    """Recognize each published timed symbol mapping. Older SDKs carry the select mapping or no file."""
    path = sdk / 'runtime/timed-symbols.rsp'
    if not path.exists() and not path.is_symlink():
        return None
    if read_file(path, 256) not in (SELECT_TIME_RESPONSE, TIME_RESPONSE):
        raise ValueError('c-threading-timed-symbol-response-preimage')
    return path


def selected(project):
    profile = project.get('threadingProfile', DEFAULT)
    if type(profile) is not str or profile not in (DEFAULT, *PROFILES):
        raise ValueError('unsupported-c-threading-profile')
    return profile in PROFILES


def bind_command(profile):
    if profile in (PROFILE, SOURCE_CHECKPOINT_PROFILE):
        return '--c-thread-bind-v1'
    if profile == LARGE_LIBRARY_PROFILE:
        return '--c-thread-bind-large-library-v1'
    raise ValueError('unsupported-c-threading-profile')


def libc_inputs(zig):
    paths = {name: zig.parent / name for name in LIBC}
    if any(digest(read_file(path, 32768)) != 'sha256:' + LIBC[name] for name, path in paths.items()):
        raise ValueError('c-threading-original-libc-tls-preimage')
    return paths


def libc_material_name(path):
    if path not in LIBC or path not in LIBC_MATERIAL_NAMES:
        raise ValueError('c-threading-original-libc-material-path')
    return LIBC_MATERIAL_NAMES[path]


def semaphore_libc_inputs(zig):
    paths = {name: zig.parent / name for name in SEMAPHORE_LIBC}
    if any(digest(read_file(path, 32768)) != 'sha256:' + SEMAPHORE_LIBC[name] for name, path in paths.items()):
        raise ValueError('c-threading-original-libc-semaphore-preimage')
    return paths


def semaphore_libc_material_name(path):
    if path not in SEMAPHORE_LIBC:
        raise ValueError('c-threading-original-libc-semaphore-material-path')
    return 'c-threading-semaphore-' + str(sorted(SEMAPHORE_LIBC).index(path))


def barrier_libc_inputs(zig):
    paths = {name: zig.parent / name for name in BARRIER_LIBC}
    if any(digest(read_file(path, 32768)) != 'sha256:' + BARRIER_LIBC[name] for name, path in paths.items()):
        raise ValueError('c-threading-original-libc-barrier-preimage')
    return paths


def barrier_libc_material_name(path):
    if path not in BARRIER_LIBC:
        raise ValueError('c-threading-original-libc-barrier-material-path')
    return 'c-threading-barrier-' + str(sorted(BARRIER_LIBC).index(path))


def clock_libc_inputs(zig):
    paths = {name: zig.parent / name for name in CLOCK_LIBC}
    if any(digest(read_file(path, 32768)) != 'sha256:' + CLOCK_LIBC[name] for name, path in paths.items()):
        raise ValueError('c-threading-original-libc-clock-preimage')
    return paths


def clock_libc_material_name(path):
    if path not in CLOCK_LIBC:
        raise ValueError('c-threading-original-libc-clock-material-path')
    return 'c-threading-clock-' + str(sorted(CLOCK_LIBC).index(path))


def poll_libc_inputs(zig):
    selected = {**POLL_LIBC, **POLL_FD_LIBC}
    paths = {name: zig.parent / name for name in selected}
    if any(digest(read_file(path, POLL_LIBC_MAX_BYTES)) != 'sha256:' + selected[name]
           for name, path in paths.items()):
        raise ValueError('c-threading-original-libc-poll-preimage')
    return paths


def poll_libc_material_name(path):
    if path in POLL_LIBC:
        return 'c-threading-poll-' + str(sorted(POLL_LIBC).index(path))
    if path in POLL_FD_LIBC:
        return 'c-threading-select-fd-' + str(sorted(POLL_FD_LIBC).index(path))
    raise ValueError('c-threading-original-libc-poll-material-path')


def stage(source: Path, world: str, destination: Path, platform: Path) -> Path:
    return standard_facilities.stage_imports(source, world, destination, platform, IMPORTS)


def public_export(graph, selected_world=None):
    """Read the real generated graph; the selected public async effect uses a synchronous Core ABI."""
    def require(value):
        if not value:
            raise ValueError('c-threading-finite-public-contract-required')
    require(type(graph) is dict and set(graph) == {'worlds', 'interfaces', 'types', 'packages'})
    require(type(graph['worlds']) is list and 1 <= len(graph['worlds']) <= 32
            and type(graph['packages']) is list)
    if selected_world is None:
        require(len(graph['worlds']) == 1)
        selected = graph['worlds'][0]
    else:
        require(type(selected_world) is str)
        qualified = re.fullmatch(r'([a-z][a-z0-9-]*:[a-z][a-z0-9-]*)/([a-z][a-z0-9-]*)@([0-9]+\.[0-9]+\.[0-9]+)', selected_world)
        if qualified:
            package, leaf = qualified.group(1) + '@' + qualified.group(3), qualified.group(2)
        else:
            require(re.fullmatch(r'[a-z][a-z0-9-]*', selected_world) is not None)
            package, leaf = None, selected_world
        matches = []
        for candidate in graph['worlds']:
            require(type(candidate) is dict and type(candidate.get('package')) is int
                    and 0 <= candidate['package'] < len(graph['packages'])
                    and type(graph['packages'][candidate['package']]) is dict)
            if (candidate.get('name') == leaf and (package is None
                    or graph['packages'][candidate['package']].get('name') == package)):
                matches.append(candidate)
        require(len(matches) == 1)
        selected = matches[0]
    exports = selected['exports']
    require(type(exports) is dict and len(exports) == 1)
    key, value = next(iter(exports.items()))
    index = value.get('interface', {}).get('id')
    require(type(index) is int and 0 <= index < len(graph['interfaces']))
    require(key == 'interface-' + str(index))
    interface = graph['interfaces'][index]
    require(interface['types'] == {} and len(interface['functions']) == 1)
    name, function = next(iter(interface['functions'].items()))
    result = function['result']
    require(function['kind'] == 'async-freestanding' and function['name'] == name
            and len(function['params']) == 1 and function['params'][0]['type'] == 'string'
            and type(result) is int and 0 <= result < len(graph['types'])
            and graph['types'][result]['kind'] == {'result': {'ok': 'string', 'err': 'string'}})
    package = graph['packages'][interface['package']]['name']
    require(type(package) is str and re.fullmatch(r'[a-z][a-z0-9-]*:[a-z][a-z0-9-]*@[0-9]+\.[0-9]+\.[0-9]+', package)
            and re.fullmatch(r'[a-z][a-z0-9-]*', interface['name']) and re.fullmatch(r'[a-z][a-z0-9-]*', name))
    return package.replace('@', '/' + interface['name'] + '@') + '#' + name
