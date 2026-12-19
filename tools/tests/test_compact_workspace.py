"""Applications keep one selected contract, root and SDK pin per language."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import lsf_launcher
from tools.dev_workflow import (compact_cli as cli, compact_edit, compact_store as store, compact_workspace as workspace,
                                paths, workspace_model as model, workspace_projects as projects)
from tools.dev_workflow.common import DevError, digest
from tools.tests.test_compact_projects import COMMIT, toolkit, selected


class Workspaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = tempfile.TemporaryDirectory()
        cls.addClassCleanup(owner.cleanup)
        cls.kits = {l: toolkit(Path(owner.name), l)[:2] for l in ('typescript', 'rust', 'c')}

    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve()
        self.home = self.root / 'private'
        paths.new_directory(self.home)

        def select(root, spec, pins=None):
            item = selected(*self.kits[spec.language], spec)
            if pins:
                self.assertEqual(pins, item.pins)
            return item

        self.enterContext(patch.object(store, 'select', side_effect=select))
        self.enterContext(patch.object(store, 'lookup', return_value={
            'backend': 'linux', 'helper': digest(b'helper'), 'receipt': digest(b'selection')}))
        result = self.call(self.root, 'workspace', 'new', 'shop')
        self.assertEqual(8, len(result['files']))
        self.assertLess(result['bytes'], 4096)
        self.app = self.root / 'shop'

    def call(self, path, *argv):
        args = cli.parser().parse_args(cli.normalize([*argv, '--json', '--project', str(path),
                                                      '--state-root', str(self.home)]))
        return cli.dispatch(args, cli.Terminal(args))

    def test_two_compilers_share_the_same_contract_and_keep_independent_selections(self):
        result = self.call(self.root, 'workspace', 'new', 'mixed', '--provider', 'c')
        self.assertEqual(len(result['files']), 8)
        self.assertLess(result['bytes'], 4096)
        root = self.root / 'mixed'
        trial = projects.Projects.load(root, self.home)
        consumer = trial.view('checkout')
        self.assertEqual(trial.view('prices').files['app/wit/world.wit'], consumer.files['provider/app/wit/world.wit'])
        self.assertIn(b'void quote', (root / 'prices/src/main.c').read_bytes())
        self.assertNotEqual(trial.view('prices').pins.bundle, consumer.pins.bundle)
        self.assertEqual(consumer.access.request(consumer)['provider']['language'], 'c')
        self.assertEqual(self.call(root, 'workspace', 'plan')['toolkits'], 2)
        self.assertIn('provider', consumer.descriptor['inputRoots'])
        self.assertNotIn('callee', consumer.descriptor['inputRoots'])

    def test_shared_contract_inspection_names_its_author_and_consumers(self):
        seen = self.call(self.app, 'api', 'inspect', '--member', 'prices')
        self.assertEqual('contracts/pricing.wit', seen['origin'])
        self.assertEqual(['checkout'], seen['dependentMembers'])
        self.assertEqual(['quote'], seen['operations'])
        with self.assertRaises(DevError):
            self.call(self.app, 'api', 'export', '--member', 'prices', '--apply')

    def test_explicit_member_binding_plan_and_isolation(self):
        plan = self.call(self.app, 'workspace', 'plan')
        self.assertEqual(1, plan['toolkits'])
        self.assertEqual(['prices', 'checkout'], [m['name'] for m in plan['members']])
        approval = plan['members'][1]['decisions'][-1]
        self.assertEqual(approval['inputs']['provider']['service'], 'examples/prices')
        self.assertEqual('access', approval['scope'])
        selected = self.call(self.app / 'prices/src', 'test', '--affected', '--list')
        self.assertEqual(['prices', 'checkout'], [m['name'] for m in selected['members']])
        with self.assertRaises(DevError):
            self.call(self.app / 'prices', 'build', '--member', 'checkout')
        trial = projects.Projects.load(self.app, self.home)
        consumer = trial.view('checkout')
        self.assertIn(b'examples:pricing/api@1.0.0', consumer.files['app/src/lsf-local.ts'])
        self.assertEqual(consumer.files['callee/app/wit/world.wit'], trial.view('prices').files['app/wit/world.wit'])
        self.assertIn('callee', consumer.descriptor['inputRoots'])
        watch = workspace.WorkspaceWatch(trial, 'checkout', None, None)
        current = watch.capture()
        self.assertEqual(watch.resolve(current).identity, consumer.identity)
        self.call(self.app, 'workspace', 'add', 'stock', '--path', 'other/stock', '--lang', 'rust', '--apply')
        self.assertEqual(current, watch.capture())
        self.assertEqual('rust', self.call(self.app, 'inspect', '--member', 'other/stock')['language'])
        with (self.app / 'other/stock/src/lib.rs').open('ab') as raw:
            raw.write(b'\n// unrelated edit\n')
        self.assertEqual(current, watch.capture())
        self.assertEqual(consumer.identity, watch.resolve(current).identity)
        with (self.app / 'prices/src/main.ts').open('ab') as raw:
            raw.write(b'\n// edited\n')
        self.assertNotEqual(current, watch.capture())
        with self.assertRaises(DevError):
            watch.resolve(current)
        with self.assertRaises(DevError):
            trial.check('checkout')

    def test_shared_contract_changes_need_review_at_both_ends(self):
        public = self.app / 'contracts/pricing.wit'
        old = public.read_bytes()
        public.write_bytes(old.replace(b'quote:', b'net:'))
        with self.assertRaisesRegex(DevError, 'checkout.*prices'):
            self.call(self.app, 'workspace', 'lock', '--apply')
        public.write_bytes(old.replace(b'1.0.0', b'2.0.0'))
        with self.assertRaisesRegex(DevError, 'prices.*checkout'):
            self.call(self.app, 'validate')
        self.assertEqual(['prices', 'checkout'], self.call(self.app, 'workspace', 'lock')['affected'])
        self.call(self.app, 'workspace', 'lock', '--apply')
        self.assertIn('2.0.0', self.call(self.app, 'inspect', '--member', 'prices')['contract'])
        self.assertFalse(self.call(self.app, 'workspace', 'lock')['changed'])

    def test_interrupted_add_pins_and_preserves_a_later_edit(self):
        real = compact_edit.replace

        def interrupt(directory, name, *args):
            if name == 'lsf.toml':
                raise OSError('interrupt')
            return real(directory, name, *args)

        with patch.object(compact_edit, 'replace', interrupt), self.assertRaises(OSError):
            self.call(self.app, 'workspace', 'add', 'other', '--lang', 'typescript', '--apply')
        with self.assertRaisesRegex(DevError, 'recover'):
            self.call(self.app, 'workspace', 'plan')
        source = self.app / 'other/src/main.ts'
        contents = source.read_bytes()
        source.write_bytes(b'new changes')
        with self.assertRaises(DevError):
            self.call(self.app, 'workspace', 'recover', '--apply')
        self.assertEqual(b'new changes', source.read_bytes())
        source.write_bytes(contents)
        self.call(self.app, 'workspace', 'recover', '--apply')
        self.assertEqual(3, len(self.call(self.app, 'workspace', 'list')['members']))
        self.assertEqual(1, (self.app / 'lsf.lock').read_bytes().count(b'[sdk.typescript]'))

    def test_member_boundaries_and_conflicts(self):
        source = projects.ROOT
        for invalid in (
            source.replace(b'name = "checkout"', b'name = "prices"'),
            source.replace(b'calls =', b'path = "prices/sub"\ncalls ='),
            source.replace(b'calls =', b'path = "../outside"\ncalls ='),
            source.replace(b'provides =', b'calls = "checkout.greet"\nprovides ='),
            source.replace(b'"typescript"', b'"rust"', 1),
        ):
            with self.assertRaises(DevError):
                model.parse(invalid)
        (self.app / 'prices/lsf.toml').write_bytes(b'name = "nested"\nlanguage = "rust"\n')
        for where in (self.app, self.app / 'prices/src'):
            with self.assertRaises(DevError):
                self.call(where, 'inspect')

    def test_release_launcher_selects_the_same_public_pins_and_deduplicates_plan(self):
        self.call(self.app, 'workspace', 'add', 'other', '--lang', 'rust', '--apply')
        choices = []
        selection = lsf_launcher.choose(['restore', '--project', str(self.app)], choices)
        self.assertEqual('typescript', selection[1])
        self.assertEqual(['rust'], [row[1] for row in choices])
        self.assertEqual('rust', lsf_launcher.choose(['build', '--project', str(self.app / 'other')])[1])
        report = io.StringIO()
        meta = {'version': '0.1.0-beta.1', 'sourceCommit': COMMIT, 'bytesByRole': {'native': 1024}, 'mode': 'release'}
        with contextlib.redirect_stdout(report):
            status = lsf_launcher.run(['restore', '--plan', '--project', str(self.app), '--state-root',
                                        str(self.home), '--json'], meta)
        self.assertEqual(0, status)
        self.assertEqual(1024, json.loads(report.getvalue())['downloadBytes'])
