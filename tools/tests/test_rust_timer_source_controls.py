"""Adversarial parser/receipt controls, not synthetic runtime execution evidence."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_timer_source_controls as controls
from tools.build_snapshot import canonical, digest
from tools.dev_workflow.common import DevError


def listing(cases):
    return ('\n'.join(case + ': test' for case in sorted(cases))
            + f'\n\n{len(cases)} tests, 0 benchmarks\n').encode()


def execution(cases):
    return (f'\nrunning {len(cases)} tests\n'
            + '\n'.join(f'test {case} ... ok' for case in sorted(cases))
            + f'\n\ntest result: ok. {len(cases)} passed; 0 failed; 0 ignored; '
            + '0 measured; 0 filtered out; finished in 0.01s\n\n').encode()


def dependencies(sources):
    names = ' '.join(sources)
    return (f'control.d: {names}\n\ncontrol: {names}\n\n'
            + '\n'.join(name + ':' for name in sources) + '\n').encode()


def retained_fixture(output):
    # Deliberately fake binary bytes. These fixtures test consistency/refusal
    # logic only and are never fed into the native execution command or evidence.
    suites = controls.manifest()
    sources = controls.source_inventory(controls.ROOT, suites)
    artifacts = [controls.retain(output, 'compiler-version.txt', (controls.VERSION + '\n').encode())]
    results = []
    for mode in controls.MODES:
        for name, suite in suites.items():
            binary = f'{name}-{mode}'
            for path, raw in [(binary, b'synthetic-not-an-executable'),
                              (binary + '.d', dependencies(suite['sources'])),
                              (binary + '.list.txt', listing(suite['cases'])),
                              (binary + '.run.txt', execution(suite['cases']))]:
                artifacts.append(controls.retain(output, path, raw))
            results.append({'suite': name, 'mode': mode, 'passed': len(suite['cases'])})
    result = {'schema': controls.SCHEMA, 'compilerVersion': controls.VERSION,
              'qualification': deepcopy(controls.QUALIFICATION),
              'compiler': {'name': 'rustc', 'digest': 'sha256:' + '0' * 64, 'size': 1},
              'sources': sources, 'sourceDigest': digest(canonical(sources)),
              'suites': results, 'distinctCases': sum(len(row['cases']) for row in suites.values()),
              'artifacts': sorted(artifacts, key=lambda row: row['path'])}
    controls.retain(output, 'receipt.json', canonical(result))
    return result


def rewrite_receipt(output, receipt):
    (output / 'receipt.json').write_bytes(canonical(receipt))


def replace_artifact(output, receipt, name, raw):
    (output / name).write_bytes(raw)
    row = next(row for row in receipt['artifacts'] if row['path'] == name)
    row.update(digest=digest(raw), size=len(raw))
    rewrite_receipt(output, receipt)


class TimerSourceProtocol(unittest.TestCase):
    def test_committed_manifest_has_distinct_cases_and_real_source_closures(self):
        suites = controls.manifest()
        self.assertEqual(sum(len(row['cases']) for row in suites.values()), 72)
        for name, row in suites.items():
            self.assertEqual(row['source'], f'sdk/rust-standard-runtime/tests/{name}.rs')
            for path in row['sources']:
                self.assertTrue((controls.ROOT / path).is_file())
        self.assertIn('sdk/rust-standard-runtime/thread_wait_driver.rs', suites['timer_driver_native']['sources'])
        self.assertIn('sdk/rust-standard-runtime/runtime_owner.rs', suites['timer_waker_native']['sources'])

    def test_listing_rejects_missing_extra_duplicate_benchmark_and_unknown_lines(self):
        expected = listing(['alpha', 'beta'])
        controls.check_listing(expected, ['alpha', 'beta'])
        mutations = [expected.replace(b'beta: test\n', b''),
                     expected.replace(b'beta: test', b'alpha: test'),
                     expected.replace(b'beta: test', b'beta: benchmark'),
                     expected.replace(b'2 tests', b'1 tests'), expected + b'unknown\n',
                     expected.replace(b'0 benchmarks', b'1 benchmarks'), b'', b'\xff']
        for raw in mutations:
            with self.subTest(raw=raw), self.assertRaises(DevError):
                controls.check_listing(raw, ['alpha', 'beta'])

    def test_execution_requires_every_named_case_not_just_success_summary(self):
        raw = execution(['alpha', 'beta'])
        controls.check_execution(raw, ['alpha', 'beta'])
        for altered in [raw.replace(b'test beta ... ok\n', b''),
                        raw.replace(b'test beta ... ok', b'test alpha ... ok'),
                        raw.replace(b'test beta ... ok', b'test unknown ... ok'),
                        raw.replace(b'test beta ... ok', b'test beta ... ignored'),
                        raw.replace(b'test beta ... ok', b'test beta ... FAILED'),
                        raw + b'error after success\n', raw[1:], b'\xff']:
            with self.subTest(raw=altered), self.assertRaises(DevError):
                controls.check_execution(altered, ['alpha', 'beta'])

    def test_execution_rejects_filtered_ignored_measured_and_malformed_summaries(self):
        raw = execution(['alpha'])
        for old, new in [(b'0 filtered out', b'1 filtered out'), (b'0 ignored', b'1 ignored'),
                         (b'0 measured', b'1 measured'), (b'0 failed', b'1 failed'),
                         (b'1 passed', b'0 passed'), (b'0.01s', b'NaNs'),
                         (b'result: ok', b'result: FAILED')]:
            with self.subTest(new=new), self.assertRaises(DevError):
                controls.check_execution(raw.replace(old, new), ['alpha'])

    def test_list_and_execution_output_caps_apply_before_parsing(self):
        for function in [controls.check_listing, controls.check_execution]:
            for value in ['text', bytearray(), b'x' * (controls.MAX_LOG + 1)]:
                with self.subTest(function=function.__name__), self.assertRaises(DevError):
                    function(value, ['alpha'])

    def test_dependency_words_decode_supported_make_escapes_only(self):
        self.assertEqual(controls.dep_words(b'one two\\ three four\\#five six\\\\seven'),
                         [b'one', b'two three', b'four#five', b'six\\seven'])
        for value in [b'a\\', b'a\\q', b'a\0', b'a\x7f']:
            with self.subTest(value=value), self.assertRaises(DevError):
                controls.dep_words(value)

    def test_compiler_dependency_output_requires_exact_actual_source_set(self):
        source = 'sdk/rust-standard-runtime/timer_registry.rs'
        raw = dependencies([source])
        controls.check_dependencies(raw, [source])
        for value in [raw.replace(source.encode(), b'Cargo.toml'),
                      dependencies([source, source]), raw.split(b'\n\n', 1)[0],
                      raw + b'# env-dep:RUSTFLAGS=--cfg=other\n', b'', b'x' * (controls.MAX_LOG + 1)]:
            with self.subTest(value=value[:70]), self.assertRaises(DevError):
                controls.check_dependencies(value, [source])

    def test_dependency_paths_cannot_escape_repository_or_name_absent_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'repository'
            root.mkdir()
            (Path(directory) / 'outside.rs').write_text('outside')
            for source in ['../outside.rs', 'missing.rs']:
                with self.subTest(source=source), self.assertRaises(DevError):
                    controls.check_dependencies(dependencies([source]), [source], root)

    def test_manifest_rejects_duplicate_inventory_changed_suite_and_unknown_fields(self):
        original = json.loads((controls.ROOT / controls.MANIFEST).read_bytes())
        mutations = []
        value = deepcopy(original)
        value['schemaVersion'] = True
        mutations.append(value)
        value = deepcopy(original)
        value['suites'].pop('timer_registry_native')
        mutations.append(value)
        for field in ['sources', 'cases']:
            value = deepcopy(original)
            row = value['suites']['timer_registry_native']
            row[field].append(row[field][0])
            mutations.append(value)
        value = deepcopy(original)
        value['suites']['timer_registry_native']['source'] = 'other.rs'
        mutations.append(value)
        value = deepcopy(original)
        value['suites']['timer_registry_native']['ignored'] = True
        mutations.append(value)
        for value in mutations:
            with patch.object(controls, 'regular', return_value=canonical(value)), self.assertRaises(DevError):
                controls.manifest()

    def test_relative_material_names_and_missing_files_are_refused(self):
        for value in ['', '/', '/tmp/file', '.', '../file', 'a/../b', 'a//b', 'a\\b',
                      'a\0b', 'C:/file', 'a b', None, False]:
            with self.subTest(value=value), self.assertRaises(DevError):
                controls.relative_path(value)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(DevError):
                controls.regular(root, 'absent', 10)
            (root / 'too-large').write_bytes(b'1234')
            with self.assertRaises(DevError):
                controls.regular(root, 'too-large', 3)
            self.assertEqual(controls.regular(root, 'too-large', 4), b'1234')

    def test_retention_never_overwrites_an_existing_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = controls.retain(root, 'result.txt', b'first')
            self.assertEqual(first, {'path': 'result.txt', 'digest': digest(b'first'), 'size': 5})
            with self.assertRaisesRegex(DevError, 'output-collision'):
                controls.retain(root, 'result.txt', b'second')
            self.assertEqual((root / 'result.txt').read_bytes(), b'first')


class TimerSourceReceipt(unittest.TestCase):
    def test_consistent_synthetic_receipt_is_only_an_unqualified_byte_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            expected = retained_fixture(root)
            self.assertEqual(controls.verify(root), expected)
            self.assertTrue(all(value is False for value in expected['qualification'].values()))
            self.assertEqual(expected['distinctCases'], 72)
            self.assertEqual(len(expected['suites']), 10)

    def test_qualification_cannot_be_elevated_or_represented_as_integer_false(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = retained_fixture(root)
            for field in controls.QUALIFICATION:
                for value in [True, 0, 'false', None]:
                    altered = deepcopy(original)
                    altered['qualification'][field] = value
                    rewrite_receipt(root, altered)
                    with self.subTest(field=field, value=value), self.assertRaisesRegex(DevError, 'unqualified'):
                        controls.verify(root)

    def test_receipt_requires_closed_schema_profile_and_complete_case_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = retained_fixture(root)
            mutations = [{'schema': 'other'}, {'compilerVersion': 'other'}, {'distinctCases': True},
                         {'distinctCases': 144}, {'suites': original['suites'][:-1]},
                         {'suites': original['suites'] + original['suites'][:1]}, {'extra': 1}]
            for change in mutations:
                altered = {**original, **change}
                rewrite_receipt(root, altered)
                with self.subTest(change=list(change)), self.assertRaises(DevError):
                    controls.verify(root)

    def test_replay_checks_current_source_bytes_not_only_receipt_self_consistency(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = retained_fixture(root)
            changed = deepcopy(original['sources'])
            changed[0]['digest'] = 'sha256:' + '1' * 64
            rewrite_receipt(root, {**original, 'sources': changed, 'sourceDigest': digest(canonical(changed))})
            with self.assertRaisesRegex(DevError, 'source-drift'):
                controls.verify(root)

    def test_executable_and_logs_must_match_retained_digest_and_size(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = retained_fixture(root)
            for name in ['timer_registry_native-debug', 'timer_registry_native-debug.run.txt']:
                old = (root / name).read_bytes()
                (root / name).write_bytes(old + b'changed')
                with self.subTest(name=name), self.assertRaises(DevError):
                    controls.verify(root)
                (root / name).write_bytes(old)
            original['artifacts'][0]['size'] = True
            rewrite_receipt(root, original)
            with self.assertRaises(DevError):
                controls.verify(root)

    def test_rehashed_false_green_log_still_fails_exact_execution_parser(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = retained_fixture(root)
            name = 'timer_registry_native-debug.run.txt'
            old = (root / name).read_bytes()
            altered = old.replace(b' ... ok\n', b' ... ignored\n', 1)
            replace_artifact(root, receipt, name, altered)
            with self.assertRaisesRegex(DevError, 'exact-execution'):
                controls.verify(root)

    def test_rehashed_foreign_source_dependency_cannot_stand_in_for_production_module(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = retained_fixture(root)
            name = 'timer_registry_native-debug.d'
            old = (root / name).read_bytes()
            altered = old.replace(b'sdk/rust-standard-runtime/timer_registry.rs', b'Cargo.toml')
            replace_artifact(root, receipt, name, altered)
            with self.assertRaisesRegex(DevError, 'source-closure'):
                controls.verify(root)

    def test_missing_duplicate_unrecorded_and_traversing_artifacts_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = retained_fixture(root)
            for change in ['missing', 'duplicate', 'traversal']:
                receipt = deepcopy(original)
                if change == 'missing':
                    receipt['artifacts'].pop()
                elif change == 'duplicate':
                    receipt['artifacts'].append(receipt['artifacts'][0])
                else:
                    receipt['artifacts'][0]['path'] = '../other'
                rewrite_receipt(root, receipt)
                with self.subTest(change=change), self.assertRaises(DevError):
                    controls.verify(root)
            rewrite_receipt(root, original)
            (root / 'unrecorded').write_bytes(b'extra')
            with self.assertRaisesRegex(DevError, 'unrecorded-output'):
                controls.verify(root)

    def test_invalid_compiler_identity_does_not_pass_as_recorded_toolchain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = retained_fixture(root)
            for change in [{'name': 'cargo'}, {'size': True}, {'size': 0}, {'digest': 'sha256:bad'},
                           {'digest': 'sha256:' + 'A' * 64}, {'unknown': 1}]:
                receipt = deepcopy(original)
                receipt['compiler'].update(change)
                rewrite_receipt(root, receipt)
                with self.subTest(change=change), self.assertRaises(DevError):
                    controls.verify(root)
