"""Independent measurement, archive and approval boundaries for the installed schedule."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from tools.dev_workflow.common import DevError, timing
from tools.experience import invocations, measure, package, terminal


class Measurements(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_isolated_zipapp_imports_without_project_code_sdk_or_checkout(self):
        binary = self.root / 'experience.pyz'
        package.probe(binary)
        with zipfile.ZipFile(binary) as reader:
            for path in reader.namelist():
                self.assertFalse(path.endswith(('compact_project.py', 'helper.py', '.wit', '.wasm', '.exe')))
                self.assertNotIn('sdk/', path)
        result = subprocess.run([sys.executable, '-I', '-B', binary, '--help'], cwd=self.root, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'--language', result.stdout)

    def test_fresh_git_history_counts_hidden_files_and_detects_one_line_diff(self):
        app = self.root / 'example'
        app.mkdir()
        handler = app / 'index.html'
        handler.write_text('one\n', encoding='utf-8', newline='\n')
        (app / '.gitignore').write_bytes(b'discard\n')
        probe = measure.Project(app, starter=False, author=['index.html'])
        self.assertEqual(probe.samples['creation']['otherBytes'], 8)
        self.assertGreater(probe.history[0]['packedBytes'], 0)
        with self.assertRaises(DevError):
            measure.Project(app, starter=False)
        (app / 'discard').write_bytes(b'ignored data')
        with self.assertRaisesRegex(DevError, 'discard'):
            probe.capture('run')
        (app / 'discard').unlink()
        handler.write_bytes(b'two\n')
        with self.assertRaisesRegex(ValueError, 'index.html'):
            probe.capture('unchanged')
        probe.commit('one-line', {'index.html'})
        self.assertEqual(probe.history[-1]['files'], ['index.html'])
        self.assertEqual(measure.blobs(probe.clone(self.root / 'cold clone')), probe.original)

    def test_recipient_archive_uses_only_tracked_history_and_selected_export(self):
        import tarfile
        from tools.experience import transfer

        app = self.root / 'donor'
        app.mkdir()
        (app / 'handler.c').write_bytes(b'int main(void) { return 0; }\n')
        history = measure.Project(app, starter=False)
        (app / 'local.secret').write_bytes(b'should not cross accounts')
        record = transfer.archive(self.root, app, 'online')
        self.assertGreater(record['repositoryBytes'], 0)
        target = self.root / 'isolated'
        target.mkdir()
        with tarfile.open(self.root / 'online.tar') as tar:
            self.assertEqual(tar.getnames(), ['git.bundle'])
            tar.extractall(target, filter='data')
        measure.git(target, 'clone', '--quiet', '--branch', 'main', 'git.bundle', 'cloned')
        self.assertEqual(measure.blobs(target / 'cloned'), history.original)
        inputs = self.root / 'transfer'
        inputs.mkdir()
        (inputs / 'manifest').write_bytes(b'owned')
        transfer.archive(self.root, app, 'offline', inputs)
        with tarfile.open(self.root / 'offline.tar') as tar:
            self.assertEqual(tar.getnames(), ['git.bundle', 'inputs/manifest'])

    def test_old_project_metadata_requires_authenticated_template_digest(self):
        from tools.experience import predecessor

        stub = self.root / 'wrong.zip'
        with zipfile.ZipFile(stub, 'x') as archive:
            archive.writestr('templates/c/greeting/template.json', b'{"project":{"language":"c"}}')
        with zipfile.ZipFile(stub) as archive, self.assertRaisesRegex(DevError, 'digest mismatch'):
            predecessor.read_fixture(archive, 'c', 'greeting')

    def test_retained_bytes_and_measured_regression_thresholds(self):
        (self.root / 'bundles').mkdir()
        (self.root / 'distribution-test').mkdir()
        (self.root / 'bundles/sdk').write_bytes(b'abc')
        (self.root / 'distribution-test/sdk').write_bytes(b'toolkit')
        initial = measure.storage(self.root)
        (self.root / 'app-123').mkdir()
        (self.root / 'app-123/receipt').write_bytes(b'proof')
        later = measure.storage(self.root)
        self.assertEqual(later['bytes'] - initial['bytes'], 5)
        measure.unchanged_shared(initial, later, downloaded=0)
        with self.assertRaises(DevError):
            measure.unchanged_shared(initial, later, downloaded=1)
        baseline = {'host': measure.host(), 'workload': 'reused', 'samples': [1000, 1100, 1050]}
        self.assertEqual(measure.evaluate(baseline, baseline)['medianMillis'], 1050)
        with self.assertRaises(DevError):
            measure.evaluate(baseline, dict(baseline, samples=[3200, 3500, 3300]))
        with self.assertRaises(DevError):
            measure.evaluate(baseline, dict(baseline, workload='cold'))

    def test_metrics_and_prompt_sequences_are_bounded(self):
        with patch.dict(os.environ, {'LSF_TIMINGS': '1'}), patch('builtins.print') as sink:
            timing('download', time.monotonic(), payload=215, reused=31)
        value = ' '.join(map(str, sink.call_args.args)).encode()
        counters = measure.events(value + b'\nlsf.timing build 321 0 0\n')
        self.assertEqual((counters['downloadBytes'], counters['reusedBytes']), (215, 31))
        self.assertEqual(counters['stagesMillis']['build'], 321)
        good = b'Build examples/hello with the verified c recipe? [y/N] '
        answered = []
        self.assertTrue(terminal.approve(good, ['build'], answered))
        self.assertFalse(terminal.approve(good, ['build'], answered))
        with self.assertRaises(DevError):
            terminal.approve(good + b'\n' + good, ['build'], answered)
        with self.assertRaises(DevError):
            terminal.approve(b'Unknown operation? [y/N] ', ['build'], [])

    def test_missing_activation_or_skip_never_claims_node_execution(self):
        for result in ({'status': 'passed'}, {'status': 'skipped', 'activationId': 'one', 'expectedRevision': 'r'}):
            with self.assertRaises(DevError):
                invocations.assertions({'passed': True, 'tests': [dict(result, id='greeting')]}, ['greeting'])
