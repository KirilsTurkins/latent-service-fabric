from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.dev_workflow import (author_locations, compact_cli, compact_editor, compact_model as model,
                                compact_project as project, editor_prepare, editor_wire, paths)
from tools.dev_workflow.common import DevError, decode, digest, encode
from tools.tests.test_compact_projects import selected, toolkit


class EditorInputs(unittest.TestCase):
    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve()
        self.app = self.root / 'application and \u03bb'
        self.home = self.root / 'private'
        paths.new_directory(self.home)

    def test_prepared_files_are_scoped_stable_and_only_regenerated_explicitly(self):
        slot, inventory, _ = toolkit(self.root, 'java')
        spec = model.Spec('sample', 'java')
        kit = selected(slot, inventory, spec)
        authored = kit.scaffold(spec)
        project.create(self.app, authored)
        inputs = {'prepared/generated/dev/latent/generated/Bindings.java': b'package dev.latent.generated;',
                  'prepared/test.jar': b'jar'}
        selection = {'backend': 'ssh', 'sshDigest': digest(b'backend'), 'helper': digest(b'helper'),
                     'receipt': digest(b'test')}
        def run(*options):
            args = compact_cli.parser().parse_args(['editor', *options])
            view = project.expand(spec, kit, authored)
            return compact_editor.dispatch(args, view, self.app, self.home, installation=selection)
        with patch.object(editor_prepare, 'run', return_value=inputs) as prepare:
            preview = run('--tasks', '--prepare')
            self.assertFalse(Path(preview['editor']).exists())
            self.assertIn('remote', [d['scope'] for d in preview['decisions']])
            prepare.assert_not_called()
            result = run('--tasks', '--prepare', '--apply')
            config = decode(Path(result['editor']).read_bytes())
            self.assertIn('test.jar', config['settings']['java.project.referencedLibraries'][0])
            self.assertTrue(all('ssh' in t['args'] and '--approve' not in t['args'] for t in config['tasks']['tasks']))
            name = 'src/app/Handler.java'
            authored[name] += b'\n'
            (self.app / name).write_bytes(authored[name])
            self.assertTrue(run('check')['passed'])
            self.assertEqual([], run('--apply')['files'])
            prepare.assert_called_once()
            self.assertTrue(run('clean', '--apply')['applied'])
            self.assertEqual((self.app / 'lsf.lock').read_bytes(), authored['lsf.lock'])

    def test_generated_inputs_refuse_other_languages_executables_and_links(self):
        for path in ('../elsewhere.java', 'generated/dev/latent/a.cs', 'generated/settings.json', 'tasks.json'):
            body = encode({path: 'YQ=='})
            with self.assertRaises(DevError):
                editor_wire.verify('java', body, digest(body))

    def test_wrappers_unicode_rewrites_and_superseded_files(self):
        paths.new_directory(self.app)
        paths.new_directory(self.app / 'handlers')
        def diagnostic(language, file, original, generated, number, column, kind='greeting', stale=False):
            spec = model.Spec('small', language, kind, source='handlers')
            path = 'handlers/' + file
            guest = 'app/src/' + file
            view = SimpleNamespace(spec=spec, originals={path: original.encode()}, files={guest: generated.encode()})
            (self.app / path).write_bytes(original.encode() + (b'changed' if stale else b''))
            row = dict(path=guest, line=number, column=column, severity='error', message='bad', code='',
                       hostPath='/tmp/remote/hidden')
            return project.author_diagnostics(view, self.app, [row])
        raw = '/* \u03bb */ return value;\n'
        row, = diagnostic('c', 'main.c', raw, '#define count replacement\n' + raw, 2, 10, 'word-count')
        self.assertEqual((1, 9, 'handlers/main.c'), (row['line'], row['column'], row['path']))
        self.assertNotIn('hostPath', row)
        row, = diagnostic('rust', 'lib.rs', raw, 'mod generated {}\n\n' + raw, 3, 10, 'counter')
        self.assertEqual((1, 10), (row['line'], row['column']))
        self.assertFalse(diagnostic('rust', 'lib.rs', raw, raw, 1, 1, stale=True))
        self.assertEqual(4, author_locations.column('a\U0001F680bc', 5, 'typescript'))
        self.assertEqual(13, author_locations.remap("from 'a';   x", "from 'aaa';   x", 15))
