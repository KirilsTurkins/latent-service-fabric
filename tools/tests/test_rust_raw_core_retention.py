"""Actual core retention cannot replace original Rust assembly failure semantics."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import guest_compatibility, guest_compatibility_build, rust_capsule_build as suite
from tools import rust_owned_thread_component as threads


class RustRawCoreRetention(unittest.TestCase):
    def test_assembly_failure_retains_exact_core_and_source_without_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); module = root / 'module.wasm'; output = root / 'output'; output.mkdir()
            raw = b'\x00asm\x01\x00\x00\x00'; module.write_bytes(raw)
            original = ValueError('original assembly failure')
            commands = Mock(); commands.run.side_effect = original
            with self.assertRaises(ValueError) as observed:
                suite.componentize(commands, root / 'wasm-tools', module, output, 'sha256:' + 'a' * 64)
            self.assertIs(observed.exception, original)
            self.assertEqual((output / 'raw-core.wasm').read_bytes(), raw)
            receipt = json.loads((output / 'raw-core-observation.json').read_bytes())
            self.assertEqual(receipt['coreDigest'], suite.digest(raw))
            self.assertEqual(receipt['coreBytes'], len(raw))
            self.assertEqual(receipt['sourceDigest'], 'sha256:' + 'a' * 64)
            self.assertEqual(receipt['authority'], 'none')
            self.assertFalse((output / 'BUILD-COMPLETE.json').exists())
            commands.run.assert_called_once_with('component', root / 'wasm-tools', 'component', 'new',
                module, '-o', output / 'component.wasm')

    def test_missing_noncore_and_overlimit_original_never_mask_assembly_fault(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); output = root / 'output'; output.mkdir()
            for failure in (OSError('gone'), ValueError('over limit')):
                original = RuntimeError('original')
                commands = Mock(); commands.run.side_effect = original
                with patch.object(suite, 'read_file', side_effect=failure), self.assertRaises(RuntimeError) as observed:
                    suite.componentize(commands, root / 'tool', root / 'module', output, 'sha256:' + 'a' * 64)
                self.assertIs(observed.exception, original)
            module = root / 'component'; module.write_bytes(b'\x00asm\x0d\x00\x01\x00')
            with self.assertRaises(RuntimeError) as observed:
                suite.componentize(commands, root / 'tool', module, output, 'sha256:' + 'a' * 64)
            self.assertIs(observed.exception, original)
            self.assertFalse((output / 'raw-core-observation.json').exists())
            module.write_bytes(b'\x00asm\x01\x00\x00\x00')
            with patch.object(suite, 'write_json', side_effect=RuntimeError('diagnostic writer failure')):
                with self.assertRaises(RuntimeError) as observed:
                    suite.componentize(commands, root / 'tool', module, output, 'sha256:' + 'a' * 64)
            self.assertIs(observed.exception, original)

    def test_success_and_cancellation_keep_the_original_outcome(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            commands = Mock()
            with patch.object(suite, 'read_file') as read:
                suite.componentize(commands, root / 'tool', root / 'module', root, 'sha256:' + 'a' * 64)
            read.assert_not_called()
            original = KeyboardInterrupt()
            commands.run.side_effect = original
            with patch.object(suite, 'read_file', side_effect=OSError('gone')), self.assertRaises(KeyboardInterrupt) as observed:
                suite.componentize(commands, root / 'tool', root / 'module', root, 'sha256:' + 'a' * 64)
            self.assertIs(observed.exception, original)

    def test_selected_thread_failure_binds_original_core_and_reports_only_infrastructure_counts(self):
        from tools.rust_thread_callback_paths import section, unsigned

        def name(value):
            blob = value.encode()
            return unsigned(len(blob)) + blob

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            module = output / 'from-cargo.wasm'
            imports = [('$root', '[thread-index]'), ('other-private-module', 'private-callback')]
            raw = b'\0asm\x01\0\0\0' + section(1, b'\x01\x60\0\0') + section(2,
                unsigned(len(imports)) + b''.join(name(a) + name(b) + b'\0\0' for a, b in imports))
            module.write_bytes(raw)
            source = b'{}'
            (output / 'source-inputs.json').write_bytes(source)
            compiler, capture = ('sha256:' + char * 64 for char in 'ab')
            prepared = Mock(profile='rust-standard-owned-thread-v1')
            prepared.material.return_value = b'owned-runtime-receipt'
            prepared.value = {'tools': {'rustc': {'digest': compiler}}, 'identity': 'sha256:' + 'c' * 64}
            with self.assertRaises(threads.UnqualifiedLinkedProfile) as raised:
                threads.select_linked(prepared, Path('compiler'), module, output, suite.digest(source), capture)
            linked = json.loads((output / 'rust-thread-linked-core.json').read_bytes())
            self.assertEqual((output / 'raw-core.wasm').read_bytes(), raw)
            self.assertEqual(linked['coreDigest'], suite.digest(raw))
            self.assertEqual(linked['functionImports'], 2)
            self.assertEqual(linked['runtimeFunctionImports']['$root'], 1)
            self.assertNotIn('private-callback', json.dumps(linked))
            guest_compatibility_build.failure_report(output, 'rust', 'component', cause=raised.exception)
            report = guest_compatibility.read((output / 'compatibility-report.json').read_bytes())
            self.assertEqual(report['runtimeProfile'], prepared.profile)
            self.assertEqual(report['inputs'], linked['inputs'])
            self.assertEqual(report['sourceDigest'], suite.digest(source))
            self.assertIsNone(report['componentDigest'])
            self.assertEqual(report['findings'][0]['classification'], 'unqualified-profile')
            self.assertEqual(report['findings'][0]['ownerIssue'], 743)
            self.assertFalse((output / 'component.wasm').exists())

            second_build = output / 'native-rejection'
            second_build.mkdir()
            commands = Mock(root=second_build / 'source')
            route = threads.select_linked(prepared, Path('compiler'), module, second_build,
                                          suite.digest(source), capture, commands=commands, contracts=Path('contracts'))
            failure = ValueError('native tool failed')
            commands.run.side_effect = failure
            commands.records = [{'stage': 'rust-thread-original', 'exitCode': 3}]
            with self.assertRaises(threads.UnqualifiedLinkedProfile) as rejected:
                route.componentize(commands, Path('wasm-tools'))
            self.assertEqual(rejected.exception.inputs, linked['inputs'])
            self.assertFalse((second_build / 'component.wasm').exists())
            commands.records[-1]['exitCode'] = 1
            with self.assertRaises(ValueError) as tool_error:
                route.componentize(commands, Path('wasm-tools'))
            self.assertIs(tool_error.exception, failure)

    def test_thread_selector_requires_original_compiler_bytes_for_compiler_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            with self.assertRaises(threads.UnqualifiedProfile) as raised:
                threads.select_linked(Mock(), Path('compiler'), output / 'missing.wasm', output,
                                      'sha256:' + 'a' * 64, None)
            self.assertNotIsInstance(raised.exception, threads.UnqualifiedLinkedProfile)
            self.assertFalse((output / 'rust-thread-linked-core.json').exists())
