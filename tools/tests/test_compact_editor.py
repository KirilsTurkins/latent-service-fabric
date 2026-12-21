from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.dev_workflow import (compact_backup, compact_cli, compact_edit, compact_editor, compact_model as model,
    compact_native, compact_project as project, compact_store, paths, snapshot)
from tools.dev_workflow.common import DevError, decode
from tools.tests.test_compact_projects import toolkit, selected


class SmallRepository(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.install = self.root / 'install'
        paths.new_directory(self.install)
        self.app = self.root / 'Small Project'
        slot, inventory, _ = toolkit(self.install)
        self.spec = model.Spec('sample', 'c')
        self.kit = selected(slot, inventory, self.spec)
        self.files = self.kit.scaffold(self.spec)
        self.view = project.expand(self.spec, self.kit, self.files)

    def test_external_workspace_is_scoped_idempotent_and_removes_only_owned_bytes(self):
        project.create(self.app, self.files)
        def run(*options):
            args = compact_cli.parser().parse_args(['editor', *options])
            return compact_editor.dispatch(args, self.view, self.app, self.install)
        before = run('--link', '--tasks')
        self.assertFalse(Path(before['editor']).exists())
        self.assertFalse((self.app / '.clangd').exists())
        applied = run('--apply', '--link', '--tasks')
        settings = decode(Path(applied['editor']).read_bytes())
        self.assertEqual(settings['folders'][0]['path'], str(self.app))
        for task in settings['tasks']['tasks']:
            self.assertEqual(task['type'], 'process')
            self.assertEqual(task['command'], 'lsf')
            self.assertIn(task['args'][0], compact_editor.TASKS)
        self.assertTrue(run('check')['passed'])
        self.assertEqual(run('--apply')['files'], [])
        pointer = self.app / '.clangd'
        raw = pointer.read_bytes()
        pointer.write_bytes(raw + b'# my setting\n')
        with self.assertRaises(DevError):
            run('clean', '--apply')
        self.assertTrue(pointer.read_bytes().endswith(b'# my setting\n'))
        pointer.write_bytes(raw)
        run('clean', '--apply')
        self.assertFalse(pointer.exists())
        self.assertFalse(Path(applied['editor']).exists())
        self.assertEqual(self.files[model.LOCK], (self.app / model.LOCK).read_bytes())
        self.assertFalse(compact_store.project_home(self.install, self.app).joinpath('approve-build.json').exists())

    def test_adopt_a_handler_without_changing_user_files(self):
        custom = self.files['src/main.c'].replace(b'Hello, ', b'Welcome, ')
        project.create(self.app, {'src/main.c': custom, 'README.md': b'do not change'})
        with self.assertRaises(DevError):
            compact_edit.adoption(self.install, self.app, self.kit, self.spec, commit=False)
        preview = compact_edit.adoption(self.install, self.app, self.kit, self.spec, commit=False, adopt=True)
        self.assertIn('src/main.c', preview['preserved'])
        self.assertFalse((self.app / model.MANIFEST).exists())
        compact_edit.adoption(self.install, self.app, self.kit, self.spec, commit=True, adopt=True)
        self.assertEqual((self.app / 'src/main.c').read_bytes(), custom)
        self.assertEqual((self.app / 'README.md').read_bytes(), b'do not change')
        with self.assertRaises(DevError):
            project.expand(self.spec, self.kit, dict(self.files, **{'src/lsf/handler.h': b'shadow'}))

    def test_interrupted_in_place_move_and_rollback_preserve_the_original(self):
        original = {'app/src/main.c': b'original', 'tests/a.json': b'[]', 'latent.project.json': b'{}'}
        project.create(self.app, original)
        paths.new_directory(self.app / '.git')
        (self.app / '.git/config').write_bytes(b'[core]\n')
        def current():
            return snapshot.observe(self.app, ['app', 'tests'])[0]['identity']
        report = {'inputs': current(), 'legacyRoots': ['app', 'tests', 'latent.project.json']}
        real = paths.rename_new
        events = []
        def interrupt(*args):
            events.append(True)
            if len(events) == 3:
                raise OSError('simulated interruption')
            return real(*args)
        with patch.object(paths, 'rename_new', side_effect=interrupt), self.assertRaises(OSError):
            compact_backup.begin(self.app, self.install, report, self.files, check=lambda: current() == report['inputs'])
        resumed = compact_backup.reopen(self.app, self.install, undo=False, apply=True)
        self.assertEqual(resumed['stage'], 'compact')
        source = self.app / 'src/main.c'
        source.write_bytes(b'later edit')
        with self.assertRaises(DevError):
            compact_backup.reopen(self.app, self.install, undo=True, apply=True)
        self.assertEqual(source.read_bytes(), b'later edit')
        source.write_bytes(self.files['src/main.c'])
        compact_backup.reopen(self.app, self.install, undo=True, apply=True)
        for name, value in original.items():
            self.assertEqual((self.app / name).read_bytes(), value)
        self.assertEqual((self.app / '.git/config').read_bytes(), b'[core]\n')

    def test_native_test_results_do_not_count_an_empty_or_skipped_suite(self):
        from subprocess import CompletedProcess
        for line in (b'', b'test case ... ignored\n', b'test case ... FAILED\n'):
            self.assertFalse(compact_native.report('rust', CompletedProcess([], 0, stdout=line))['passed'])
        self.assertTrue(compact_native.report('go', CompletedProcess([], 0, stdout=b'--- PASS: TestCase (0s)\n'))['passed'])
