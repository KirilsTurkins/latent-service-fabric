"""The migrator has no build, install or deployment side effects."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import application_dependencies as capture, guest_resources
from tools.dev_workflow import (compact_graph, compact_migration as migration, compact_model as model,
    compact_project as project, compact_tests, paths)
from tools.dev_workflow.common import DevError, decode, digest, encode
from tools.tests.test_compact_projects import selected, toolkit


class Conversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        slot, index, _ = toolkit(Path(temp.name).resolve())
        cls.kit = selected(slot, index, model.Spec('example', 'c'))
        cls.spec = model.Spec(cls.kit.recipe['name'], 'c')
        cls.slot = slot

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / 'private'
        paths.new_directory(self.state)
        self.source = self.root / 'legacy'
        self.new = self.root / 'new'
        project.create(self.source, {**self.kit.files, migration.DESCRIPTOR: encode(self.kit.recipe),
            'snapshot.json': encode(project.snapshot_of(self.kit.files)), 'README.md': b'my docs',
            'LICENSES/Example.txt': b'my license'})
        stub = patch.object(migration, 'identify', return_value=(self.spec, self.kit))
        stub.start()
        self.addCleanup(stub.stop)

    def convert(self, apply=False, *, in_place=False, undo=False):
        return migration.migrate(self.source, self.state, destination=None if in_place or undo else self.new,
                                 apply=apply, in_place=in_place, undo=undo)

    def manifest(self):
        return {p.relative_to(self.source): digest(p.read_bytes()) for p in self.source.rglob('*') if p.is_file()}

    def test_preview_keeps_custom_case_asset_and_notices_independent_of_original_tree(self):
        path = self.source / compact_tests.SCENARIOS
        plan = decode(path.read_bytes())
        case = deepcopy(plan['scenarios'][0])
        value = 'e\u0301' * 1100
        case.update(id='unicode', input='tests/some-input.json')
        case['expect']['payload'] = 'tests/some-value.json'
        (self.source / case['input']).write_bytes(compact_tests.payload([value]))
        (self.source / case['expect']['payload']).write_bytes(compact_tests.payload([{'ok': value}]))
        plan['scenarios'].insert(2, case)
        path.write_bytes(encode(plan))
        (self.source / 'assets').mkdir()
        (self.source / 'assets/hello.bin').write_bytes(b'\0\xff')
        (self.source / guest_resources.MANIFEST).write_bytes(encode({'schemaVersion': guest_resources.PROFILE,
            'resources': [{'source': 'assets/hello.bin', 'path': 'public/blob', 'mediaType': 'application/octet-stream'}]}))
        before = self.manifest()
        report = self.convert()
        self.assertEqual(list(self.state.iterdir()), [])
        self.assertFalse(self.new.exists())
        self.assertEqual(report['previousFiles'], len(before))
        self.assertTrue(report['savedBytes'] > 0)
        from tools.dev_workflow import compact_cli
        with patch('builtins.print') as output:
            compact_cli.human(report)
        self.assertTrue(output.called)
        self.assertIsNone(report['execution'])
        self.assertFalse(report['trustTransferred'])
        self.convert(True)
        self.assertEqual(self.manifest(), before)
        self.assertEqual((self.new / 'tests/data/unicode-arg-0.txt').read_text('utf-8'), value)
        self.assertEqual((self.new / 'LICENSES/Example.txt').read_bytes(), b'my license')
        self.assertEqual((self.new / 'assets/hello.bin').read_bytes(), b'\0\xff')
        spec, _ = project.manifest(self.new)
        _, files = project.observe(self.new, spec, self.kit.pins)
        expanded = project.expand(spec, self.kit, files)
        self.assertEqual(expanded.identity, report['identity'])
        self.assertEqual(expanded.files['app/content/0'], b'\0\xff')
        self.assertIn('unicode', [row['id'] for row in expanded.cases])

    def test_capture_survives_fresh_store_and_source_loss_without_resolving(self):
        (self.source / 'libraries/words').mkdir(parents=True)
        (self.source / 'libraries/words/hello.h').write_bytes(b'/* header */\n')
        raw = {'formatVersion': 1, 'language': 'c', 'selection': {'target': 'wasm32-wasi'},
               'nativeLocks': [], 'transformations': [], 'artifacts': [{
                   'id': 'words', 'role': 'application', 'format': 'directory', 'mount': 'dependencies/words',
                   'source': {'path': 'libraries/words'}, 'dependencies': [],
                   'metadata': {'cSources': [], 'includeDirectories': ['.'], 'license': 'MIT'}}]}
        (self.source / capture.MANIFEST).write_bytes(encode(raw))
        (self.source / capture.LOCK).write_bytes(encode(capture.capture(self.source)))
        self.assertEqual(self.convert()['libraries']['direct'], ['words'])
        self.assertEqual(list(self.state.iterdir()), [])
        result = self.convert(True)
        self.source.rename(self.root / 'archived')
        spec, pins = project.manifest(self.new)
        fresh = self.root / 'fresh'
        paths.new_directory(fresh)
        pack = self.state / compact_graph.filename(pins.dependencies)
        graph = compact_graph.receive(fresh, spec, pins, pins.dependencies, compact_graph.chunks(pack))
        self.assertEqual(graph.summary(), result['libraries'])
        self.assertEqual(graph.identity, pins.dependencies)
        self.assertEqual((self.new / 'libraries/words/hello.h').read_bytes(), b'/* header */\n')
        self.assertFalse((self.new / capture.LOCK).exists())

    def test_unknown_ignored_and_changed_files_survive_failed_conversion(self):
        for path in ('app/.env', 'tests/unclaimed.json', 'app/vendor/custom.wit', 'secret.key'):
            with self.subTest(path=path):
                file = self.source / path
                file.write_bytes(b'no')
                with self.assertRaisesRegex(DevError, path):
                    self.convert(True)
                self.assertEqual(file.read_bytes(), b'no')
                self.assertFalse(self.new.exists())
                file.unlink()
        vendor = next(n for n in self.kit.files if n.startswith('app/vendor/'))
        (self.source / vendor).write_bytes(b'modified')
        with self.assertRaises(DevError):
            self.convert(True)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_backup_cannot_replace_newer_edits_and_replay_preserves_git(self):
        (self.source / '.git').write_bytes(b'untouched')
        original = self.manifest()
        self.convert(True, in_place=True)
        self.assertEqual(self.convert(True, in_place=True)['stage'], 'compact')
        (self.source / 'README.md').write_bytes(b'my new edits')
        with self.assertRaises(DevError):
            self.convert(True, undo=True)
        self.assertEqual((self.source / 'README.md').read_bytes(), b'my new edits')
        (self.source / 'README.md').write_bytes(b'my docs')
        self.convert(True, undo=True)
        self.assertEqual(original, self.manifest())
