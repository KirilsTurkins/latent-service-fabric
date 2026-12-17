"""Selection controls for the bounded C IPv4 stream adapter."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import c_capsule, c_capsule_build, c_capsule_project
from tools.c_guest import standard_facilities, threading
from tools.c_guest.compiler import Compiler
from tools.rust_capsule_project import ROOT, inventory, snapshot


class CStreamProfile(unittest.TestCase):
    def test_dependency_material_order_remains_stable_and_stream_receipt_is_bound(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            names = ('application-dependencies', 'c-libraries', 'c-resources')
            expected = []
            for name in names:
                data = (name + '-receipt').encode()
                (output / (name + '.json')).write_bytes(data)
                expected.append({'name': name, 'digest': 'sha256:' + hashlib.sha256(data).hexdigest(),
                                 'size': len(data)})
            for profile in (standard_facilities.DEFAULT, *standard_facilities.STREAM_PROFILES):
                self.assertEqual(c_capsule_build.dependency_materials(output, True, profile), expected)
            for profile in standard_facilities.STREAM_PROFILES:
                self.assertEqual(c_capsule_build.dependency_materials(output, False, profile), [expected[1]])
            self.assertEqual(c_capsule_build.dependency_materials(output, False, standard_facilities.DEFAULT), [])

    def test_creation_captures_profile_without_grant_and_requires_threads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, 'requires-cooperative-threading'):
                c_capsule_project.create(root / 'refused', 'greeting', runtime_profile=standard_facilities.STREAM_PROFILE)
            self.assertFalse((root / 'refused').exists())
            with self.assertRaisesRegex(ValueError, 'template-requires-greeting'):
                c_capsule_project.create(root / 'unsupported-template', 'shipping',
                    runtime_profile=standard_facilities.STREAM_PROFILE, threading_profile=threading.PROFILE)
            self.assertFalse((root / 'unsupported-template').exists())
            project = c_capsule_project.create(root / 'selected', 'greeting',
                runtime_profile=standard_facilities.STREAM_PROFILE, threading_profile=threading.PROFILE)
            files = snapshot(project)
            selected, _, _ = c_capsule_project.validate(files)
            self.assertEqual(selected['runtimeProfile'], standard_facilities.STREAM_PROFILE)
            self.assertEqual(selected['threadingProfile'], threading.PROFILE)
            self.assertEqual(c_capsule.main(['new', str(root / 'cli'), '--threading-profile', threading.PROFILE,
                                             '--runtime-profile', standard_facilities.STREAM_PROFILE]), 0)
            cli_project, _, _ = c_capsule_project.validate(snapshot(root / 'cli'))
            self.assertEqual(cli_project['runtimeProfile'], standard_facilities.STREAM_PROFILE)
            self.assertIn(b'greet: async func(name: string)', files['wit/world.wit'])
            self.assertIn('vendor/lsf/sdk/c-guest/src/standard-streams.c', files)
            self.assertIn('vendor/lsf/sdk/c-guest/include/lsf/standard-streams.h', files)
            changed = dict(files)
            value = json.loads(changed['capsule-project.json'])
            value.pop('threadingProfile')
            changed['capsule-project.json'] = json.dumps(value).encode()
            with self.assertRaisesRegex(ValueError, 'requires-cooperative-threading'):
                c_capsule_project.validate(changed)
            for missing in ('vendor/lsf/sdk/c-guest/src/standard-streams.c',
                            'vendor/lsf/sdk/c-guest/include/lsf/standard-streams.h',
                            'vendor/lsf/wit/platform/network/package.wit'):
                incomplete = dict(files)
                incomplete.pop(missing)
                with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'requires-captured-runtime'):
                    c_capsule_project.validate(incomplete)
            resolver = 'vendor/lsf/sdk/c-guest/src/standard-resolver.c'
            self.assertIn(resolver, files)
            self.assertIn('standard-resolver.c', standard_facilities.captured_sources(selected['runtimeProfile'], files))
            old_capture = dict(files)
            old_capture.pop(resolver)
            with self.assertRaisesRegex(ValueError, 'vendored SDK changed'):
                c_capsule_project.validate(old_capture)
            # Simulate an already-reviewed capture made before this SDK source
            # existed. The current build must keep its original adapter set.
            old_lock = json.loads(old_capture['sdk-lock.json'])
            old_vendor = {path.removeprefix('vendor/lsf/'): data for path, data in old_capture.items()
                          if path.startswith('vendor/lsf/')}
            old_lock['sdk'] = json.loads(inventory(old_vendor))
            old_capture['sdk-lock.json'] = json.dumps(old_lock).encode()
            c_capsule_project.validate(old_capture)
            self.assertNotIn('standard-resolver.c', standard_facilities.captured_sources(selected['runtimeProfile'], old_capture))
            combined = c_capsule_project.create(root / 'combined', 'greeting',
                runtime_profile=standard_facilities.STREAM_STDIO_PROFILE, threading_profile=threading.PROFILE)
            combined_files = snapshot(combined)
            combined_value, _, _ = c_capsule_project.validate(combined_files)
            self.assertEqual(combined_value['runtimeProfile'], standard_facilities.STREAM_STDIO_PROFILE)
            self.assertEqual(combined_value['limits']['logBytes'], 0)
            self.assertIn(b'greet: async func(name: string)', combined_files['wit/world.wit'])
            for missing in ('vendor/lsf/sdk/c-guest/src/standard-stdio.c',
                            'vendor/lsf/wit/platform/log/package.wit'):
                incomplete = dict(combined_files)
                incomplete.pop(missing)
                with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'requires-captured-runtime'):
                    c_capsule_project.validate(incomplete)
            # The combined profile resolves its four stdio ABI calls in the
            # core; it need not select the separate preview1 adapter file.
            without_adapter = dict(combined_files)
            without_adapter.pop('vendor/lsf/sdk/c-guest/src/standard-stdio.wat')
            lock = json.loads(without_adapter['sdk-lock.json'])
            vendor = {path.removeprefix('vendor/lsf/'): data for path, data in without_adapter.items()
                      if path.startswith('vendor/lsf/')}
            lock['sdk'] = json.loads(inventory(vendor))
            without_adapter['sdk-lock.json'] = json.dumps(lock).encode()
            c_capsule_project.validate(without_adapter)

    def test_selected_threaded_libc_owns_the_termination_symbol_across_dependency_objects(self):
        facilities = standard_facilities
        for profile in facilities.SUPPORTED:
            with self.subTest(profile=profile):
                flags = facilities.compiler_defines(profile, (), linked_trap=True)
                self.assertEqual(flags.count('abort=__lsf_c_abort'), 1)
                for symbol in ('abort', '__lsf_c_abort'):
                    with self.assertRaises(ValueError):
                        facilities.compiler_defines(profile, (symbol + '=foreign',), linked_trap=True)
        self.assertNotIn('abort=__lsf_c_abort', facilities.compiler_defines(facilities.DEFAULT, ()))

    def test_compiler_owns_the_selected_symbols_and_refuses_unthreaded_before_generation(self):
        facilities = standard_facilities
        selected = facilities.compiler_defines(facilities.STREAM_PROFILE, ('CUSTOM=1',))
        self.assertEqual(selected, ('CUSTOM=1', 'LSF_C_STREAM_NETWORK=1', 'abort=__lsf_c_abort'))
        self.assertEqual(facilities.compiler_defines(facilities.STREAM_STDIO_PROFILE, ('CUSTOM=1',)),
                         (*selected, 'LSF_C_STREAM_STDIO=1'))
        for symbol in (*facilities.STREAM_SYMBOLS, 'LSF_C_STREAM_NETWORK', 'MSG_NOSIGNAL', 'POLLPRI',
                       '__lsf_c_net_send', 'LSF_C_STREAM_STDIO', 'net_stdio_write',
                       '__lsf_c_stdio_initialize',
                       *('__imported_wasi_snapshot_preview1_' + name for name in
                         ('fd_write', 'fd_fdstat_get', 'fd_seek', 'fd_close')),
                       'LSF_C_STANDARD_STREAMS_H', 'abort', '__lsf_c_abort'):
            for profile in facilities.STREAM_PROFILES:
                with self.subTest(symbol=symbol, profile=profile), self.assertRaisesRegex(ValueError, 'compiler-owned-symbol'):
                    facilities.compiler_defines(profile, (symbol + '=1',))
        for symbol in ('getaddrinfo', 'freeaddrinfo'):
            for profile in facilities.STREAM_PROFILES:
                self.assertIn(symbol + '=foreign', facilities.compiler_defines(profile, (symbol + '=foreign',)))
                with self.subTest(symbol=symbol, profile=profile), self.assertRaisesRegex(ValueError, 'compiler-owned-symbol'):
                    facilities.compiler_defines(profile, (symbol + '=foreign',), numeric_resolver=True)
        compiler = Compiler.__new__(Compiler)
        with tempfile.TemporaryDirectory() as temporary, patch('tools.c_guest.compiler.generate') as generate:
            output = Path(temporary) / 'no-output'
            with self.assertRaisesRegex(ValueError, 'requires-cooperative-threading'):
                compiler.compile([Path('missing.c')], Path('missing-wit'), 'service', output,
                                 runtime_profile=facilities.STREAM_PROFILE)
            with self.assertRaisesRegex(ValueError, 'requires-cooperative-threading'):
                compiler.compile([Path('missing.c')], Path('missing-wit'), 'service', output,
                                 runtime_profile=facilities.STREAM_STDIO_PROFILE)
            generate.assert_not_called()
            self.assertFalse(output.exists())

    def test_companion_requires_opt_in_and_the_original_import(self):
        from tools import guest_compatibility_build
        v2 = 'latent:network-nonblocking/streams@0.2.0'
        v1 = 'latent:network/streams@0.1.0'
        for profile in standard_facilities.NONBLOCKING_PROFILES:
            imports = standard_facilities.PROFILE_IMPORTS[profile]
            self.assertIn(v1, imports)
            self.assertIn(v2, imports)
            self.assertIn('LSF_C_STREAM_NONBLOCKING=1', standard_facilities.compiler_defines(profile, ()))
            named = profile == standard_facilities.NAMED_IPV4_PROFILE
            self.assertEqual(standard_facilities.NAMED_IPV4_IMPORT in imports, named)
            self.assertEqual('LSF_C_NAMED_IPV4=1' in standard_facilities.compiler_defines(profile, ()), named)
            self.assertEqual(guest_compatibility_build.declared_host_abi({'imports': list(imports)}),
                             'lsf-host-abi-phase3-v9' if named else 'lsf-host-abi-phase3-v8')
        with self.assertRaisesRegex(ValueError, 'named-ipv4-nonblocking-import-required'):
            guest_compatibility_build.declared_host_abi({'imports': [v1, standard_facilities.NAMED_IPV4_IMPORT]})
        for profile in standard_facilities.STREAM_PROFILES:
            with self.assertRaisesRegex(ValueError, 'compiler-owned-symbol'):
                standard_facilities.compiler_defines(profile, ('LSF_C_STREAM_NONBLOCKING=1',))
        for profile in (standard_facilities.STREAM_PROFILE, standard_facilities.STREAM_STDIO_PROFILE):
            self.assertNotIn(v2, standard_facilities.PROFILE_IMPORTS[profile])
            self.assertNotIn('LSF_C_STREAM_NONBLOCKING=1', standard_facilities.compiler_defines(profile, ()))
        from tools.dev_workflow.common import DevError
        with self.assertRaisesRegex(DevError, 'original-stream-import-required'):
            guest_compatibility_build.declared_host_abi({'imports': [v2]})
        with self.assertRaisesRegex(DevError, 'transaction-profile-unsupported'):
            guest_compatibility_build.declared_host_abi({'imports': [v1, v2, 'latent:state/key-value@0.2.0']})

    def test_derived_world_imports_only_existing_network_and_standard_ports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            source.mkdir()
            original = b'package tests:stream@1.0.0; world service { export api; } interface api { run: func(); }\n'
            (source / 'world.wit').write_bytes(original)
            staged = standard_facilities.stage(source, 'service', root / 'derived', ROOT / 'wit/platform',
                                               profile=standard_facilities.STREAM_PROFILE)
            result = (staged / 'world.wit').read_text()
            for name in standard_facilities.PROFILE_IMPORTS[standard_facilities.STREAM_PROFILE]:
                self.assertEqual(result.count('import ' + name + ';'), 1)
            self.assertEqual((source / 'world.wit').read_bytes(), original)
            self.assertNotIn('wasi:', result)
            self.assertNotIn('latent:log', result)
            combined = standard_facilities.stage(source, 'service', root / 'combined', ROOT / 'wit/platform',
                                                profile=standard_facilities.STREAM_STDIO_PROFILE)
            combined_text = (combined / 'world.wit').read_text()
            for name in standard_facilities.PROFILE_IMPORTS[standard_facilities.STREAM_STDIO_PROFILE]:
                self.assertEqual(combined_text.count('import ' + name + ';'), 1)
            self.assertEqual(combined_text.count('latent:log/log@0.1.0'), 1)
            self.assertNotIn('wasi:', combined_text)


if __name__ == '__main__':
    unittest.main()
