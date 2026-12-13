"""Finite emitted-tool/source refusal controls; no Rust compiler is invoked."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import compile_rust_owned_thread_inputs as inputs
from tools.dev_workflow.common import DevError


class OwnedThreadInputs(unittest.TestCase):
    def graph(self, target):
        tool = target / 'debug/rust-context'
        tool.parent.mkdir(parents=True)
        tool.write_bytes(b'emission-parser-fixture-only')
        return [{'reason': 'compiler-artifact',
                 'manifest_path': str(inputs.ROOT / inputs.CRATE / 'Cargo.toml'),
                 'target': {'name': 'rust-context', 'kind': ['bin']},
                 'profile': {'test': False}, 'executable': str(tool)},
                {'reason': 'build-finished', 'success': True}]

    def encoded(self, rows):
        return b'\n'.join(json.dumps(row).encode() for row in rows)

    def test_only_exact_successful_emission_can_select_a_tool_despite_stale_files(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory); rows = self.graph(target)
            stale = target / 'debug/rust-context-stale'
            stale.write_bytes(b'earlier-failed-build')
            self.assertEqual(inputs.emitted_tool(self.encoded(rows), target), target / 'debug/rust-context')
            for changed in (rows[:-1], [*rows, rows[0]],
                            [*rows[:-1], {'reason': 'build-finished', 'success': False}],
                            [rows[0], rows[0], rows[1]]):
                with self.subTest(changed=changed), self.assertRaises(DevError):
                    inputs.emitted_tool(self.encoded(changed), target)
            for field, value in (('manifest_path', str(target / 'foreign/Cargo.toml')),
                                 ('profile', {'test': True}),
                                 ('target', {'name': 'rust-context', 'kind': ['test']}),
                                 ('executable', str(Path(__file__).resolve()))):
                changed = [{**rows[0], field: value}, rows[1]]
                with self.subTest(field=field), self.assertRaises(DevError):
                    inputs.emitted_tool(self.encoded(changed), target)

    def test_invalid_or_dirty_head_is_refused_before_any_source_or_compiler_access(self):
        with patch.object(inputs, 'git', side_effect=AssertionError('Git must not be read')):
            for value in ('', 'foreign', '0' * 39, 'A' * 40):
                with self.subTest(value=value), self.assertRaisesRegex(DevError, 'expected-head'):
                    inputs.sources(value)
        head = 'a' * 40
        for responses in ([b'b' * 40 + b'\n'],
                          [head.encode() + b'\n', b' M Cargo.toml\n']):
            with patch.object(inputs, 'git', side_effect=responses), self.assertRaisesRegex(DevError, 'clean-exact-head'):
                inputs.sources(head)

    def test_source_control_count_and_reconstructed_inputs_match_the_reviewed_suite(self):
        suite_path = inputs.ROOT / 'tools/ci/suites.d/component-threading.json'
        suite, = json.loads(suite_path.read_text())['suites']
        self.assertEqual(suite['id'], 'latent-component-threading.lib.latent-component-threading')
        self.assertNotIn('expectedCases', suite)
        self.assertTrue({name.encode() for name in suite['requiredCases']} <= inputs.REQUIRED_SOURCE_CONTROLS)
        self.assertIn('legacy_delta_tests::tests::selected_catalogue_never_admits_the_other_authenticated_origin',
                      suite['requiredCases'])
        expected = {inputs.CRATE + 'build.rs', inputs.CRATE + 'build-support/legacy_delta.rs',
                    *(inputs.CRATE + f'src/rust_catalogue/legacy/legacy-delta-{index}.bin'
                      for index in range(5))}
        self.assertTrue(expected <= set(inputs.RECIPE))

    def test_application_recipe_covers_the_verifier_and_every_timer_preimage(self):
        from tools import compile_rust_owned_thread_application as application
        files = set(inputs.RECIPE) | set(application.RECIPE)
        source = inputs.ROOT / inputs.CRATE / 'src'
        expected = set(source.rglob('*.rs')) | set(source.glob('rust_catalogue/timer-*/*'))
        self.assertFalse({p.relative_to(inputs.ROOT).as_posix() for p in expected if p.is_file()} - files)
        self.assertLessEqual(len(files), 320)
        self.assertLess(sum((inputs.ROOT / name).stat().st_size + 64 for name in files), 16 * 1024**2)

    def test_execution_requires_all_discovered_and_mandatory_source_controls(self):
        names = sorted(inputs.REQUIRED_SOURCE_CONTROLS | {b'new_case'})
        listing = b'\n'.join(name + b': test' for name in names)
        rows = [b'test ' + name + b' ... ok' for name in names]
        summary = f'test result: ok. {len(names)} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;'.encode()
        def result(cases):
            return b'\n'.join([*cases, summary])
        self.assertEqual(inputs.executed_source_controls(listing, result(rows)), len(names))
        for bad_listing, bad_rows in ((listing, rows[:-1]), (listing, [*rows[:-1], rows[0]]),
                                      (listing + b'\nnew_case: test', rows),
                                      (b'new_case: test', [b'test new_case ... ok'])):
            with self.assertRaisesRegex(DevError, 'exact-source-mechanism-controls'):
                inputs.executed_source_controls(bad_listing, result(bad_rows))


if __name__ == '__main__': unittest.main()
