"""Source/contract controls only; no C compiler or guest is executed."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import c_capsule_project
from tools import c_capsule_build
from tools.c_guest import threading
from tools.rust_capsule_project import snapshot


def graph():
    return {'worlds': [{'name': 'service', 'package': 0, 'exports': {'interface-0': {'interface': {'id': 0}}}}],
            'interfaces': [{'name': 'api', 'package': 0, 'types': {}, 'functions': {
                'greet': {'name': 'greet', 'kind': 'async-freestanding',
                          'params': [{'name': 'name', 'type': 'string'}], 'result': 0}}}],
            'packages': [{'name': 'examples:ordinary@1.0.0'}],
            'types': [{'kind': {'result': {'ok': 'string', 'err': 'string'}}}]}


class CThreadingProfile(unittest.TestCase):
    def test_selection_requires_one_explicit_closed_string(self):
        self.assertFalse(threading.selected({}))
        self.assertFalse(threading.selected({'threadingProfile': 'single-threaded'}))
        self.assertTrue(threading.selected({'threadingProfile': threading.PROFILE}))
        for bad in (True, None, 1, [], {}, 'cooperative', 'rust-context40-sole-consumer-one-task-start-v1'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'unsupported-c-threading-profile'):
                threading.selected({'threadingProfile': bad})

    def test_default_project_and_sdk_bytes_have_no_threading_additions(self):
        self.assertTrue(set(threading.RECIPE).isdisjoint(c_capsule_build.RECIPE))
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            c_capsule_project.create(directory / 'default', 'greeting')
            c_capsule_project.create(directory / 'explicit-default', 'greeting', threading_profile='single-threaded')
            self.assertEqual(snapshot(directory / 'default'), snapshot(directory / 'explicit-default'))
            files = snapshot(directory / 'default')
            self.assertNotIn('threadingProfile', json.loads(files['capsule-project.json']))
            self.assertFalse(any(path.startswith('vendor/lsf/sdk/c-guest/runtime/') for path in files))

    def test_selected_runtime_is_captured_and_lock_checked_before_compilation(self):
        with tempfile.TemporaryDirectory() as root:
            project = c_capsule_project.create(Path(root) / 'selected', 'greeting', threading_profile=threading.PROFILE)
            files = snapshot(project)
            actual, _, _ = c_capsule_project.validate(files)
            self.assertTrue(threading.selected(actual))
            self.assertTrue(threading.captured_rwlock_port(project / 'vendor/lsf/sdk/c-guest/runtime'))
            self.assertTrue(threading.captured_semaphore_port(project / 'vendor/lsf/sdk/c-guest/runtime'))
            self.assertTrue(threading.captured_barrier_port(project / 'vendor/lsf/sdk/c-guest/runtime'))
            selected = {name for name in files if name.startswith('vendor/lsf/sdk/c-guest/runtime/')}
            self.assertEqual(selected, {'vendor/lsf/sdk/c-guest/runtime/' + name for name in
                                       ('thread-abi.h', 'thread-abi.json', 'threads.c', 'tls-keys.c', 'template-copy.c', 'synchronization.c', 'spinlocks.c', 'timed-symbols.rsp',
                                        'atomics.c', 'atomics/stdatomic.h', 'atomics/profile-types.h')})
            # A previously captured SDK without the new optional response
            # remains a valid legacy input when its lock matches those bytes.
            from tools.rust_capsule_project import inventory
            legacy = dict(files)
            legacy.pop('vendor/lsf/sdk/c-guest/runtime/timed-symbols.rsp')
            legacy_lock = json.loads(legacy['sdk-lock.json'])
            vendor = {name.removeprefix('vendor/lsf/'): value for name, value in legacy.items()
                      if name.startswith('vendor/lsf/')}
            legacy_lock['sdk'] = json.loads(inventory(vendor))
            legacy['sdk-lock.json'] = json.dumps(legacy_lock).encode()
            c_capsule_project.validate(legacy)
            # This normal greeting never creates a child, but still captures
            # the selected PAL's original creation/import/entry-address owner.
            self.assertNotIn(b'pthread_create', files['src/main.c'])
            runtime = files['vendor/lsf/sdk/c-guest/runtime/threads.c']
            self.assertEqual(runtime.count(b'__attribute__((used))\n'
                b'static int (*const lsf_c_owned_creation_address)(struct lsf_c_thread **,\n'
                b'    void *(*)(void *),int (*)(void *),void *,unsigned) = create;'), 1)
            self.assertNotIn(b'__attribute__((used))\nstatic int create(', runtime)
            self.assertEqual(runtime.count(b'void __lsf_c_owned_thread_entry(struct lsf_c_thread *thread) {\n'
                b'    (void)thread;__builtin_trap();\n}'), 1)
            self.assertNotIn(b'lsf_c_owned_entry_address', runtime)
            for path in selected:
                changed = dict(files, **{path: files[path] + b'\n'})
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'vendored SDK changed'):
                    c_capsule_project.validate(changed)

    def test_linked_tls_symbols_keep_libc_keys_and_encoded_source_keys_separate(self):
        expected = ('pthread_key_create', 'pthread_key_delete', 'pthread_getspecific',
                    'pthread_setspecific', 'tss_create', 'tss_delete', 'tss_get', 'tss_set')
        self.assertEqual(threading.TLS_SYMBOLS, expected)
        self.assertEqual(threading.linked_defines(('OWNED=7',)),
                         ('OWNED=7', 'LSF_C_LINKED_LIBC=1',
                          *(name + '=__lsf_c_' + name for name in (*expected, *threading.YIELD_SYMBOLS, *threading.ONCE_SYMBOLS, *threading.SYNC_SYMBOLS))))
        self.assertEqual(threading.YIELD_SYMBOLS, ('thrd_yield',))
        for name in ('LSF_C_LINKED_LIBC', *expected, *threading.YIELD_SYMBOLS,
                     *('__lsf_c_' + item for item in (*expected, *threading.YIELD_SYMBOLS))):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned-tls-symbol'):
                threading.linked_defines((name + '=foreign',))
        self.assertNotIn('errno', expected)
        from tools.c_guest.compiler import Compiler, source_options, thread_options
        import inspect
        selected = inspect.getsource(Compiler.compile)
        self.assertIn('include_directories, defines, ports = thread_options(', selected)
        self.assertIn('preprocessor.extend(source_options(', selected)
        self.assertIn('command.extend(source_options(', selected)
        runtime = c_capsule_project.ROOT / 'sdk/c-guest/runtime'
        includes, defines, _ = thread_options(runtime, threading.PROFILE, (), ('OWNED=7',),
                                               timed=False, time_alias_digest=None)
        flags = source_options(includes, (), defines)
        for define in threading.linked_defines(('OWNED=7',)):
            self.assertEqual(flags.count('-D' + define), 1)
        self.assertIn('or static_libraries', selected)
        self.assertNotIn('--allow-multiple-definition', selected)
        self.assertIn('"-Wl,-z,stack-size=65536"', selected)
        self.assertIn("= '-Wl,-z,stack-size=135168'", selected)

    def test_once_aliases_are_closed_and_keep_one_private_owner(self):
        expected = ('pthread_once', '__pthread_once', 'call_once')
        self.assertEqual(threading.ONCE_SYMBOLS, expected)
        for name in (*expected, *('__lsf_c_' + item for item in expected)):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned'):
                threading.linked_defines((name + '=foreign',))

    def test_selected_sync_symbols_are_closed_and_cannot_override_original_libc(self):
        expected = ('pthread_mutex_init', 'pthread_mutex_lock', 'pthread_mutex_trylock',
            'pthread_mutex_unlock', 'pthread_mutex_destroy', 'pthread_mutex_timedlock',
            '__pthread_mutex_lock', '__pthread_mutex_trylock', '__pthread_mutex_unlock',
            'pthread_cond_init', 'pthread_cond_destroy', 'pthread_cond_wait',
            'pthread_cond_signal', 'pthread_cond_broadcast', 'pthread_cond_timedwait',
            'mtx_init', 'mtx_lock', 'mtx_trylock', 'mtx_unlock', 'mtx_destroy', 'mtx_timedlock',
            'cnd_init', 'cnd_destroy', 'cnd_wait', 'cnd_signal', 'cnd_broadcast', 'cnd_timedwait')
        self.assertEqual(threading.SYNC_SYMBOLS, expected)
        self.assertEqual(len(set(expected)), 27)
        self.assertEqual(threading.linked_defines(())[-len(expected):],
            tuple(name + '=__lsf_c_' + name for name in expected))
        for name in (*expected, *('__lsf_c_' + item for item in expected)):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned-tls-symbol'):
                threading.linked_defines((name + '=foreign',))

    def test_rwlock_port_is_capture_selected_and_its_symbols_are_compiler_owned(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            abi = runtime / 'thread-abi.json'
            abi.write_text('{}')
            self.assertFalse(threading.captured_rwlock_port(runtime))
            abi.write_text('[]')
            with self.assertRaisesRegex(ValueError, 'invalid-abi'):
                threading.captured_rwlock_port(runtime)
            abi.write_text('{"optionalPorts":{},"optionalPorts":{"rwlock":"c-cooperative-rwlock-v1"}}')
            with self.assertRaises(ValueError):
                threading.captured_rwlock_port(runtime)
            abi.write_text(json.dumps({'optionalPorts': {'rwlock': threading.RWLOCK_PORT}}))
            self.assertTrue(threading.captured_rwlock_port(runtime))
            self.assertFalse(threading.captured_semaphore_port(runtime))
            for bad in ({}, {'rwlock': 'foreign'}, {'rwlock': threading.RWLOCK_PORT, 'extra': True}, []):
                abi.write_text(json.dumps({'optionalPorts': bad}))
                with self.subTest(ports=bad), self.assertRaisesRegex(ValueError, 'invalid-optional-ports'):
                    threading.captured_rwlock_port(runtime)
        expected = ('pthread_rwlock_init', 'pthread_rwlock_destroy', 'pthread_rwlock_rdlock',
                    'pthread_rwlock_tryrdlock', 'pthread_rwlock_wrlock', 'pthread_rwlock_trywrlock',
                    'pthread_rwlock_unlock', 'pthread_rwlock_timedrdlock', 'pthread_rwlock_timedwrlock')
        self.assertEqual(threading.RWLOCK_SYMBOLS, expected)
        self.assertEqual(threading.rwlock_defines(('OWNED=7',)),
            ('OWNED=7', 'LSF_C_RWLOCKS=1', *(name + '=__lsf_c_' + name for name in expected)))
        for name in ('LSF_C_RWLOCKS', *expected, *('__lsf_c_' + item for item in expected)):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned-rwlock-symbol'):
                threading.rwlock_defines((name + '=foreign',))

    def test_semaphore_port_is_captured_private_and_rechecks_original_header(self):
        from types import SimpleNamespace
        from tools.c_guest.compiler import Compiler
        from tools.build_observation import file_identity
        expected = ('sem_init', 'sem_destroy', 'sem_getvalue', 'sem_trywait',
                    'sem_wait', 'sem_post', 'sem_timedwait')
        self.assertEqual(threading.SEMAPHORE_SYMBOLS, expected)
        self.assertEqual(threading.semaphore_defines(('OWNED=7',)),
            ('OWNED=7', 'LSF_C_SEMAPHORES=1', *(name + '=__lsf_c_' + name for name in expected)))
        for name in ('LSF_C_SEMAPHORES', *expected, *('__lsf_c_' + item for item in expected)):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned-semaphore-symbol'):
                threading.semaphore_defines((name + '=foreign',))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); abi = root / 'thread-abi.json'
            abi.write_text(json.dumps({'optionalPorts': {'rwlock': threading.RWLOCK_PORT,
                                                       'semaphore': threading.SEMAPHORE_PORT}}))
            self.assertTrue(threading.captured_rwlock_port(root))
            self.assertTrue(threading.captured_semaphore_port(root))
            self.assertFalse(threading.captured_barrier_port(root))
            for invalid in ({'semaphore': threading.SEMAPHORE_PORT},
                            {'rwlock': threading.RWLOCK_PORT, 'semaphore': 'foreign'},
                            {'rwlock': threading.RWLOCK_PORT, 'semaphore': threading.SEMAPHORE_PORT, 'extra': True}):
                abi.write_text(json.dumps({'optionalPorts': invalid}))
                with self.subTest(ports=invalid), self.assertRaisesRegex(ValueError, 'invalid-optional-ports'):
                    threading.captured_semaphore_port(root)
            zig = root / 'zig'; zig.write_bytes(b'compiler')
            header = root / 'semaphore.h'; original = b'authenticated semaphore header\n'; header.write_bytes(original)
            compiler = Compiler.__new__(Compiler)
            compiler.paths = {'zig': zig};compiler.materials = {'zig': file_identity(zig, 'zig')}
            compiler.threading_inputs = {};compiler.threading_semaphore_inputs = {}
            compiler.closed_filesystem = SimpleNamespace(check_unchanged=lambda: None);compiler.isolation = None
            with patch.object(threading, 'SEMAPHORE_LIBC', {'semaphore.h': hashlib.sha256(original).hexdigest()}):
                compiler.select_threading_semaphore_inputs()
                self.assertEqual(compiler.threading_semaphore_inputs, {'semaphore.h': header})
                self.assertEqual(compiler.materials['semaphore.h']['name'], 'c-threading-semaphore-0')
                compiler.check_unchanged()
                header.write_bytes(original + b'changed')
                with self.assertRaisesRegex(ValueError, 'semaphore-preimage'):
                    compiler.check_unchanged()
                with self.assertRaisesRegex(ValueError, 'semaphore-material-path'):
                    threading.semaphore_libc_material_name('foreign.h')

    def test_barrier_port_is_captured_private_and_rechecks_original_layout(self):
        from types import SimpleNamespace
        from tools.c_guest.compiler import Compiler
        from tools.build_observation import file_identity
        expected = ('pthread_barrier_init', 'pthread_barrier_destroy', 'pthread_barrier_wait')
        self.assertEqual(threading.BARRIER_SYMBOLS, expected)
        self.assertEqual(threading.barrier_defines(('OWNED=7',)),
            ('OWNED=7', 'LSF_C_BARRIERS=1', *(name + '=__lsf_c_' + name for name in expected)))
        for name in ('LSF_C_BARRIERS', *expected, *('__lsf_c_' + item for item in expected)):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned-barrier-symbol'):
                threading.barrier_defines((name + '=foreign',))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); abi = root / 'thread-abi.json'
            abi.write_text(json.dumps({'optionalPorts': {'rwlock': threading.RWLOCK_PORT,
                'semaphore': threading.SEMAPHORE_PORT, 'barrier': threading.BARRIER_PORT}}))
            self.assertTrue(threading.captured_rwlock_port(root))
            self.assertTrue(threading.captured_semaphore_port(root))
            self.assertTrue(threading.captured_barrier_port(root))
            for invalid in ({'barrier': threading.BARRIER_PORT},
                            {'rwlock': threading.RWLOCK_PORT, 'barrier': threading.BARRIER_PORT},
                            {'rwlock': threading.RWLOCK_PORT, 'semaphore': threading.SEMAPHORE_PORT,
                             'barrier': 'foreign'}):
                abi.write_text(json.dumps({'optionalPorts': invalid}))
                with self.subTest(ports=invalid), self.assertRaisesRegex(ValueError, 'invalid-optional-ports'):
                    threading.captured_barrier_port(root)
            zig = root / 'zig';zig.write_bytes(b'compiler')
            header = root / 'alltypes.h';original = b'authenticated barrier layout\n';header.write_bytes(original)
            compiler = Compiler.__new__(Compiler)
            compiler.paths = {'zig': zig};compiler.materials = {'zig': file_identity(zig, 'zig')}
            compiler.threading_inputs = {};compiler.threading_barrier_inputs = {}
            compiler.closed_filesystem = SimpleNamespace(check_unchanged=lambda: None);compiler.isolation = None
            with patch.object(threading, 'BARRIER_LIBC', {'alltypes.h': hashlib.sha256(original).hexdigest()}):
                compiler.select_threading_barrier_inputs()
                self.assertEqual(compiler.threading_barrier_inputs, {'alltypes.h': header})
                self.assertEqual(compiler.materials['alltypes.h']['name'], 'c-threading-barrier-0')
                compiler.check_unchanged()
                header.write_bytes(original+b'changed')
                with self.assertRaisesRegex(ValueError, 'barrier-preimage'):
                    compiler.check_unchanged()
                with self.assertRaisesRegex(ValueError, 'barrier-material-path'):
                    threading.barrier_libc_material_name('foreign.h')

    def test_optional_port_materials_are_selected_before_the_build_snapshot(self):
        import ast
        import inspect
        from tools.c_guest.compiler import Compiler
        # The production build must freeze the helper's returned rows before
        # compilation; a detached pre-compile list used to omit later pins.
        tree=ast.parse(inspect.getsource(c_capsule_build.build))
        snapshots=[node for node in ast.walk(tree) if isinstance(node,ast.Assign)
                   and any(isinstance(target,ast.Name) and target.id=='materials' for target in node.targets)
                   and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name)
                   and node.value.func.id=='observed_compiler_materials']
        compiles=[node for node in ast.walk(tree) if isinstance(node,ast.Call)
                  and isinstance(node.func,ast.Attribute) and node.func.attr=='compile'
                  and isinstance(node.func.value,ast.Name) and node.func.value.id=='compiler']
        self.assertEqual((len(snapshots),len(compiles)),(1,1))
        self.assertLess(snapshots[0].lineno,compiles[0].lineno)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary);zig=root/'zig';zig.write_bytes(b'compiler')
            sdk=root/'sdk';runtime=sdk/'runtime';runtime.mkdir(parents=True)
            abi=runtime/'thread-abi.json'
            abi.write_text(json.dumps({'optionalPorts': {'rwlock': threading.RWLOCK_PORT,
                'semaphore': threading.SEMAPHORE_PORT, 'barrier': threading.BARRIER_PORT}}))
            sem=root/'sem.h';limits=root/'limits.h';layout=root/'alltypes.h'
            sem.write_bytes(b'sem');limits.write_bytes(b'limits');layout.write_bytes(b'layout')
            sem_pins={name: hashlib.sha256(data).hexdigest() for name,data in
                      (('sem.h',b'sem'),('limits.h',b'limits'))}
            barrier_pins={'alltypes.h': hashlib.sha256(b'layout').hexdigest()}
            compiler=Compiler.__new__(Compiler);compiler.sdk=sdk;compiler.paths={'zig':zig}
            compiler.materials={};compiler.threading_semaphore_inputs={};compiler.threading_barrier_inputs={}
            with patch.object(threading,'SEMAPHORE_LIBC',sem_pins), patch.object(threading,'BARRIER_LIBC',barrier_pins):
                observed=c_capsule_build.observed_compiler_materials(compiler,threaded=True)
                self.assertEqual({row['name'] for row in observed},
                                 {'c-threading-semaphore-0','c-threading-semaphore-1','c-threading-barrier-0'})
                self.assertEqual(len(observed),3)
                compiler.materials['later']={'name':'later'}
                self.assertEqual(len(observed),3)
                sem.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'semaphore-preimage'):
                    compiler.select_threading_semaphore_inputs()
            abi.write_text(json.dumps({'optionalPorts': {'rwlock': threading.RWLOCK_PORT}}))
            legacy=Compiler.__new__(Compiler);legacy.sdk=sdk;legacy.materials={}
            self.assertEqual(c_capsule_build.observed_compiler_materials(legacy,threaded=True),[])
            abi.unlink()
            self.assertEqual(c_capsule_build.observed_compiler_materials(legacy,threaded=False),[])

    def test_composed_profile_material_budget_preserves_existing_limit(self):
        from tools import guest_runtime_receipts
        from tools.c_guest import closed_filesystem,closed_headers
        # Largest combination: signed package, cooperative threading, timed
        # clock/poll, optional ports, closed headers, dependency capture and a
        # generated-input receipt. This checks names/counts, not a guest run.
        names=['zig','wit-bindgen','wasm-tools','c-threading-transformer']
        names += [threading.libc_material_name(name) for name in threading.LIBC]
        names += ['c-closed-filesystem-libc-'+str(i) for i in range(len(closed_filesystem.SOURCES))]
        names += [closed_filesystem.PROFILE,'contracts-tool','packager','c-threading-compatibility',
                  'c-compiler-sysroot-and-isolation','c-threading-derivation','source-snapshot',
                  'build-recipe','package-inputs','toolchain-config','compiler-call-edges']
        names += [threading.semaphore_libc_material_name(name) for name in threading.SEMAPHORE_LIBC]
        names += [threading.barrier_libc_material_name(name) for name in threading.BARRIER_LIBC]
        names += [threading.clock_libc_material_name(name) for name in threading.CLOCK_LIBC]
        names += [threading.poll_libc_material_name(name) for name in (*threading.POLL_LIBC,*threading.POLL_FD_LIBC)]
        names += ['c-threading-time-alias-response']
        names += ['c-closed-headers-libc-'+str(i) for i in range(len(closed_headers.LIBC))]
        names += ['c-closed-signal-guard-source','application-dependencies','c-libraries','c-resources',
                  'c-generator-inputs']
        self.assertEqual(len(names),62)
        self.assertEqual(len(set(names)),62)
        materials=[{'name':name,'digest':'sha256:'+'0'*64,'size':1} for name in names]
        self.assertEqual(len(guest_runtime_receipts.material_inputs(materials)),62)
        # Emitting the runtime-selection receipt adds exactly one row; the
        # pre-existing signed observation and context limit remains 64.
        self.assertEqual(len(materials)+1,63)
        self.assertLessEqual(len(materials)+1,64)

    def test_timed_clock_namespace_is_explicit_and_preserves_untimed_defines(self):
        previous = threading.linked_defines(('clock_nanosleep=custom',), timed_clock=True,
                                            time_response=True, time_symbols=threading.SELECT_TIME_SYMBOLS)
        self.assertIn('clock_nanosleep=custom', previous)
        plain = threading.linked_defines(())
        self.assertNotIn('LSF_C_TIMED_CLOCK=1', plain)
        self.assertEqual(threading.linked_defines((), timed_clock=False), plain)
        actual = threading.linked_defines((), timed_clock=True)
        self.assertEqual(actual, (plain[0], 'LSF_C_TIMED_CLOCK=1', *plain[1:],
            'nanosleep=__lsf_c_nanosleep', 'thrd_sleep=__lsf_c_thrd_sleep'))
        packed = threading.linked_defines((), timed_clock=True, time_response=True)
        self.assertEqual(packed, (plain[0], 'LSF_C_TIMED_CLOCK=1', *plain[1:]))
        # One fixed @response replaces the two legacy sleep arguments; the
        # outer captured compiler invocation therefore loses one argument.
        self.assertEqual(len(packed) + 1, len(actual) - 1)
        self.assertIn('select=custom', threading.linked_defines(('select=custom',), timed_clock=True))
        for selected in (False, True):
            with self.subTest(selected=selected), self.assertRaisesRegex(ValueError, 'compiler-owned'):
                threading.linked_defines(('LSF_C_TIMED_CLOCK=1',), timed_clock=selected)
        for name in ('nanosleep', 'thrd_sleep', 'select', 'pselect',
                     '__lsf_c_nanosleep', '__lsf_c_thrd_sleep', '__lsf_c_select', '__lsf_c_pselect',
                     'clock_nanosleep', '__lsf_c_clock_nanosleep',
                     '__imported_wasi_snapshot_preview1_poll_oneoff'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'compiler-owned'):
                threading.linked_defines((name + '=foreign',), timed_clock=True, time_response=True)
        with self.assertRaisesRegex(ValueError, 'selection'):
            threading.linked_defines((), timed_clock=False, time_response=True)
        with tempfile.TemporaryDirectory() as directory:
            sdk = Path(directory) / 'sdk'; (sdk / 'runtime').mkdir(parents=True)
            self.assertIsNone(threading.timed_alias_response(sdk))
            response = sdk / 'runtime/timed-symbols.rsp'
            for content in (threading.SELECT_TIME_RESPONSE, threading.TIME_RESPONSE):
                response.write_bytes(content)
                self.assertEqual(threading.timed_alias_response(sdk), response)
            response.write_bytes(threading.TIME_RESPONSE + b'-Wl,--allow-undefined\n')
            with self.assertRaisesRegex(ValueError, 'response-preimage'):
                threading.timed_alias_response(sdk)
        for selected in (1, None, 'true'):
            with self.subTest(selected=selected), self.assertRaisesRegex(ValueError, 'selection'):
                threading.linked_defines((), timed_clock=selected)

    def test_clock_input_revalidation_is_separate_from_original_tls_material_labels(self):
        import hashlib
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'clock.h'
            original = b'original-closed-clock-header\n'
            path.write_bytes(original)
            with patch.object(threading, 'CLOCK_LIBC', {'clock.h': hashlib.sha256(original).hexdigest()}):
                self.assertEqual(threading.clock_libc_inputs(root / 'zig'), {'clock.h': path})
                self.assertEqual(threading.clock_libc_material_name('clock.h'), 'c-threading-clock-0')
                path.write_bytes(original + b'changed')
                with self.assertRaisesRegex(ValueError, 'clock-preimage'):
                    threading.clock_libc_inputs(root / 'zig')
                with self.assertRaisesRegex(ValueError, 'clock-material-path'):
                    threading.clock_libc_material_name('foreign.h')
        self.assertEqual({threading.libc_material_name(name) for name in threading.LIBC},
                         {'c-threading-libc-' + str(index) for index in range(10)} |
                         {'c-threading-once-libc-' + str(index) for index in range(2)})

    def test_poll_input_preimages_have_separate_stable_labels(self):
        import hashlib
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = b'original-poll-header\n'
            path = root / 'poll.h'
            path.write_bytes(original)
            fd_path = root / 'fd.h'
            fd_path.write_bytes(original)
            with patch.object(threading, 'POLL_LIBC', {'poll.h': hashlib.sha256(original).hexdigest()}), \
                    patch.object(threading, 'POLL_FD_LIBC', {'fd.h': hashlib.sha256(original).hexdigest()}):
                self.assertEqual(threading.poll_libc_inputs(root / 'zig'), {'poll.h': path, 'fd.h': fd_path})
                self.assertEqual(threading.poll_libc_material_name('poll.h'), 'c-threading-poll-0')
                self.assertEqual(threading.poll_libc_material_name('fd.h'), 'c-threading-select-fd-0')
                path.write_bytes(original + b'changed')
                with self.assertRaisesRegex(ValueError, 'poll-preimage'):
                    threading.poll_libc_inputs(root / 'zig')
                path.write_bytes(original)
                fd_path.write_bytes(original + b'changed')
                with self.assertRaisesRegex(ValueError, 'poll-preimage'):
                    threading.poll_libc_inputs(root / 'zig')
                with self.assertRaisesRegex(ValueError, 'poll-material-path'):
                    threading.poll_libc_material_name('foreign.h')
        self.assertEqual(len(threading.POLL_LIBC), 7)
        self.assertEqual(len(threading.POLL_FD_LIBC), 3)
        names = (*threading.POLL_LIBC, *threading.POLL_FD_LIBC)
        self.assertEqual(len({threading.poll_libc_material_name(name) for name in names}), len(names))

    def test_installed_recipe_ships_optional_helper_and_exact_runtime_without_default_selection(self):
        from tools import dev_tool_distribution
        from tools.c_guest import threading_compatibility
        with tempfile.TemporaryDirectory() as root:
            payload = Path(root) / 'payload'
            dev_tool_distribution.recipe(payload, 'c')
            recipe = payload / 'recipe'
            for name in (*threading.RECIPE, *threading_compatibility.RECIPE, *('sdk/c-guest/runtime/' + name for name in
                         ('thread-abi.h', 'thread-abi.json', 'threads.c', 'tls-keys.c', 'template-copy.c', 'synchronization.c', 'timed-symbols.rsp'))):
                self.assertEqual((recipe / name).read_bytes(), (c_capsule_project.ROOT / name).read_bytes())
            with patch.object(c_capsule_project, 'ROOT', recipe):
                c_capsule_project.create(Path(root) / 'ordinary', 'greeting')
                selected = c_capsule_project.create(Path(root) / 'selected', 'greeting', threading_profile=threading.PROFILE)
                files = snapshot(selected)
                project, _, _ = c_capsule_project.validate(files)
                self.assertTrue(threading.selected(project))
            ordinary = snapshot(Path(root) / 'ordinary')
            self.assertNotIn('threadingProfile', json.loads(ordinary['capsule-project.json']))
            self.assertFalse(any(name.startswith('vendor/lsf/sdk/c-guest/runtime/') for name in ordinary))

    def test_public_export_comes_from_actual_identity_and_sync_value_graph(self):
        original = graph()
        self.assertEqual(threading.public_export(original), 'examples:ordinary/api@1.0.0#greet')
        mutations = [
            lambda g: g['worlds'].append(g['worlds'][0]),
            lambda g: g['worlds'][0]['exports'].update(other={'interface': {'id': 0}}),
            lambda g: g['interfaces'][0]['functions']['greet'].update(kind='freestanding'),
            lambda g: g['types'][0].update(kind={'resource': {}}),
            lambda g: g['interfaces'][0]['types'].update(opaque=0),
            lambda g: g['packages'][0].update(name='foreign@name@1.0.0'),
        ]
        for mutation in mutations:
            changed = copy.deepcopy(original)
            mutation(changed)
            with self.assertRaisesRegex(ValueError, 'finite-public-contract'):
                threading.public_export(changed)

    def test_public_export_selects_only_the_requested_world_in_a_dependency_graph(self):
        original = graph()
        original['packages'].append({'name': 'latent:network@0.1.0'})
        original['worlds'].insert(0, {'name': 'contract-probe', 'package': 1, 'exports': {}})
        expected = 'examples:ordinary/api@1.0.0#greet'
        self.assertEqual(threading.public_export(original, 'service'), expected)
        self.assertEqual(threading.public_export(original, 'examples:ordinary/service@1.0.0'), expected)
        with self.assertRaisesRegex(ValueError, 'finite-public-contract'):
            threading.public_export(original)
        with self.assertRaisesRegex(ValueError, 'finite-public-contract'):
            threading.public_export(original, 'latent:network/service@0.1.0')
        ambiguous = copy.deepcopy(original)
        ambiguous['worlds'].append({'name': 'service', 'package': 1, 'exports': {}})
        with self.assertRaisesRegex(ValueError, 'finite-public-contract'):
            threading.public_export(ambiguous, 'service')
        self.assertEqual(threading.public_export(ambiguous, 'examples:ordinary/service@1.0.0'), expected)

    def test_sync_core_binding_selection_is_explicit_and_default_arguments_remain_unchanged(self):
        from tools.c_guest.bindings import generate
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            source.mkdir()
            (source / 'world.wit').write_text('package examples:ordinary@1.0.0; world service {}')
            commands = []
            def run(*args):
                commands.append(args)
                if args[1] == '--version':
                    return 'wit-bindgen-cli 0.62.0\n'
                output = Path(args[args.index('--out-dir') + 1])
                for name in ('probe.c', 'probe.h', 'probe_component_type.o'):
                    (output / name).write_bytes(b'controlled generator output')
                return ''
            _, original = generate(run, source, 'service', root / 'ordinary', None)
            self.assertFalse(any(str(arg).startswith('--async') for arg in commands[0]))
            _, selected = generate(run, source, 'service', root / 'selected', None, sync_core_abi=True)
            self.assertEqual(commands[2], ('wit-bindgen', 'c', str(root / 'selected/wit'), '--world',
                                           'service', '--rename-world', 'probe', '--out-dir',
                                           str(root / 'selected/bindings'), '--async=-all'))
            self.assertEqual(selected['bindingAbi'], 'sync-core-explicit-async-wit-v1')
            self.assertEqual(selected['asyncFilter'], '-all')
            self.assertEqual(original, {key: value for key, value in selected.items()
                                        if key not in ('bindingAbi', 'asyncFilter')})
            for bad in (1, 'true', None, [], {}):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'ABI selection'):
                    generate(run, source, 'service', root / 'refused', None, sync_core_abi=bad)
                self.assertFalse((root / 'refused').exists())

    def test_owned_import_projection_preserves_original_sync_export_and_refuses_duplicates(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = root / 'source'
            source.mkdir()
            text = 'package examples:ordinary@1.0.0;\nworld service { export run: func(); }\n'
            (source / 'world.wit').write_text(text, encoding='utf-8')
            destination = threading.stage(source, 'examples:ordinary/service@1.0.0', root / 'derived',
                                          c_capsule_project.ROOT / 'wit/platform')
            derived = (destination / 'world.wit').read_text(encoding='utf-8')
            self.assertIn('export run: func();', derived)
            self.assertNotIn('async', derived)
            for imported in threading.IMPORTS:
                self.assertEqual(derived.count('import ' + imported + ';'), 1)
            self.assertEqual((source / 'world.wit').read_text(encoding='utf-8'), text)
            with self.assertRaisesRegex(ValueError, 'must-be-owned-by-profile'):
                threading.stage(destination, 'examples:ordinary/service@1.0.0', root / 'again',
                                c_capsule_project.ROOT / 'wit/platform')

    def test_closed_libc_material_labels_preserve_original_paths_and_recheck_the_same_files(self):
        from types import SimpleNamespace
        from tools.c_guest.compiler import Compiler
        from tools.build_observation import file_identity
        names=sorted(threading.LIBC)
        self.assertEqual([threading.libc_material_name(name) for name in threading.LEGACY_LIBC_PATHS],
                         ['c-threading-libc-'+str(i) for i in range(10)])
        self.assertEqual([threading.libc_material_name(name) for name in threading.ONCE_LIBC_PATHS],
                         ['c-threading-once-libc-0','c-threading-once-libc-1'])
        with self.assertRaisesRegex(ValueError,'original-libc-material-path'):
            threading.libc_material_name('lib/unknown/errno.c')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);paths={}
            for i,name in enumerate(names):
                path=root/('controlled-'+str(i));path.write_bytes(('controlled source '+str(i)).encode())
                paths[name]=path
            zig=root/'zig';zig.write_bytes(b'controlled unchanged tool')
            compiler=Compiler.__new__(Compiler)
            compiler.closed_filesystem=SimpleNamespace(check_unchanged=lambda:None)
            compiler.threading_inputs=paths;compiler.paths={'zig':zig};compiler.isolation=None
            compiler.materials={'zig':file_identity(zig,'zig')}
            compiler.materials.update({name:file_identity(path,threading.libc_material_name(name),32768)
                                      for name,path in paths.items()})
            self.assertEqual(set(compiler.threading_inputs),set(threading.LIBC))
            self.assertTrue(all('/' not in row['name'] for row in compiler.materials.values()))
            with patch.object(threading,'libc_inputs',return_value=paths):
                compiler.check_unchanged()
                original=compiler.materials[names[0]]['name'];compiler.materials[names[0]]['name']=names[0]
                with self.assertRaisesRegex(ValueError,'libc-input-changed'):compiler.check_unchanged()
                compiler.materials[names[0]]['name']=original;paths[names[0]].write_bytes(b'changed source')
                with self.assertRaisesRegex(ValueError,'libc-input-changed'):compiler.check_unchanged()


if __name__ == '__main__':
    unittest.main()
