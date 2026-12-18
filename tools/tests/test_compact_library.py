"""A signed toolkit selects the compiler. An application lock selects its libraries."""
from dataclasses import asdict, replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import application_dependencies as capture
from tools.application_dependency_store import Store
from tools.dev_workflow import (compact_edit, compact_graph as graph, compact_library as library,
    compact_model as model, compact_project as project, compact_store as store, library_wire, paths, state)
from tools.dev_workflow.common import DevError, digest, encode
from tools.tests.test_compact_projects import toolkit, selected


class FrozenPackages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.spec = model.Spec('example', 'c')
        slot, inventory, _ = toolkit(Path(temporary.name).resolve())
        cls.kit = selected(slot, inventory, cls.spec)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / 'state'
        paths.new_directory(self.home)
        self.files = self.kit.scaffold(self.spec)
        self.files['libraries/phrase/greeting.h'] = b'/* author-owned source */\n'
        self.app = self.root / 'checkout'
        project.create(self.app, self.files)
        self.authority = store.project_home(self.home, self.app, create=True)
        work = self.root / 'capture'
        paths.new_directory(work)
        manifest = {'formatVersion': 1, 'language': 'c', 'selection': {'target': 'wasm32-wasi'},
                    'nativeLocks': [], 'transformations': [], 'artifacts': [{
                        'id': 'phrase', 'role': 'application', 'format': 'directory', 'mount': 'dependencies/phrase',
                        'source': {'path': '../checkout/libraries/phrase'}, 'dependencies': [],
                        'metadata': {'cSources': [], 'includeDirectories': ['.'], 'license': 'MIT'}}]}
        raw = encode(manifest)
        (work / capture.MANIFEST).write_bytes(raw)
        lock = encode(capture.capture(work))
        self.transfer = self.root / 'move.lsf'
        self.key = graph.create(self.transfer, self.spec, self.kit.pins, {},
            {capture.MANIFEST: raw, capture.LOCK: lock}, self.files, Store(work / 'dependency-inputs/objects'),
            direct=['phrase'], origin='local')
        self.pins = replace(self.kit.pins, dependencies=self.key, library_origin='local',
                            library_bytes=str(self.transfer.stat().st_size))

        def cached(home, spec, pins):
            return replace(self.kit, pins=pins).with_libraries(home, spec)
        stub = patch.object(project.Template, 'cached', side_effect=cached)
        stub.start()
        self.addCleanup(stub.stop)

    def receive(self):
        return graph.receive(self.home, self.spec, self.pins, self.key, graph.chunks(self.transfer))

    def pending(self):
        self.receive()
        before = library.observe(self.app, self.spec, self.kit.pins)
        state.atomic(self.authority, library.PROPOSAL, {'identity': self.key, 'previous': '',
                     'before': library.inputs(before), 'request': {'action': 'add', 'name': 'phrase'}})

    def review(self, apply=False):
        return library.review(self.home, self.app, self.spec, self.kit.pins, apply)

    def test_explicit_review_projects_only_in_private_storage(self):
        self.pending()
        self.transfer.unlink()
        with self.assertRaisesRegex(DevError, 'read lsf library review'):
            self.review(True)
        info = self.review()
        self.assertEqual(info['libraries']['added'], ['phrase'])
        self.assertEqual(project.manifest(self.app)[1], self.kit.pins)
        self.assertEqual(self.review(True)['stage'], 'accepted')
        self.assertEqual(project.manifest(self.app)[1], self.pins)
        pristine = project.resolve(self.app, self.home)
        with pristine.private(self.home) as directory:
            self.assertTrue(capture.verify_inputs(directory, 'c'))
        self.assertFalse((self.app / capture.LOCK).exists())
        self.assertFalse((self.app / 'dependency-inputs').exists())
        self.assertNotIn(str(self.root), (self.app / model.LOCK).read_text())
        with (self.app / 'src/main.c').open('ab') as stream:
            stream.write(b'\n/* edit */\n')
        edited = project.resolve(self.app, self.home)
        self.assertNotEqual(pristine.identity, edited.identity)
        self.assertEqual(pristine.pins, edited.pins)
        (self.app / 'libraries/phrase/greeting.h').write_bytes(b'changed')
        with self.assertRaisesRegex(DevError, 'library inputs changed'):
            project.resolve(self.app, self.home)

    def test_stale_review_and_failed_copy_do_not_change_user_files(self):
        self.pending()
        self.review()
        (self.app / 'libraries/phrase/greeting.h').write_bytes(b'changed')
        with self.assertRaisesRegex(DevError, 'stale library preview'):
            self.review(True)
        self.assertEqual(project.manifest(self.app)[1], self.kit.pins)
        (self.app / 'libraries/phrase/greeting.h').write_bytes(self.files['libraries/phrase/greeting.h'])
        with patch.object(compact_edit, 'replace', side_effect=OSError('full')), self.assertRaises(OSError):
            self.review(True)
        self.assertEqual(project.manifest(self.app)[1], self.kit.pins)
        self.assertEqual(self.review(True)['stage'], 'accepted')

    def test_warm_cache_cannot_mask_bad_input_or_import_authority(self):
        library_wire.verify(self.transfer, asdict(self.pins))
        self.receive()
        original = self.transfer.read_bytes()
        for bad in [original[:-1], original + b'x', original[:-1] + bytes([original[-1] ^ 1]), b'not a transfer']:
            self.transfer.write_bytes(bad)
            with self.assertRaises(DevError):
                library_wire.verify(self.transfer, asdict(self.pins))
            with self.assertRaises(DevError):
                self.receive()
            selected_graph = graph.Graph.cached(self.home, self.spec, self.pins)
            self.assertEqual(selected_graph.identity, self.key)
        self.transfer.write_bytes(original)
        with self.assertRaisesRegex(DevError, 'library-toolkit-mismatch'):
            library_wire.verify(self.transfer, dict(asdict(self.pins), manifest=digest(b'other')))
        with self.assertRaisesRegex(DevError, 'library-selection-differs'):
            library_wire.verify(self.transfer, dict(asdict(self.pins), dependencies=digest(b'new')))
        with self.assertRaisesRegex(DevError, 'offline'):
            library.restore(self.home, self.app, self.spec, self.pins, registry=self.root / 'absent', offline=True)

    def test_interrupted_multi_lock_edit_replays_by_digest_without_storing_author_files(self):
        original = b'# application comments\n' * 16000
        before = {'Cargo.toml': digest(original)}
        (self.app / 'Cargo.toml').write_bytes(original)
        changes = {'Cargo.toml': (original, b'new'), 'Cargo.lock': (None, b'lock')}
        actual = compact_edit.replace
        def fail(root, name, old, raw):
            if name == 'Cargo.lock':
                raise OSError('out of space')
            actual(root, name, old, raw)
        with patch.object(compact_edit, 'replace', side_effect=fail), self.assertRaises(OSError):
            compact_edit.apply(self.app, self.authority, changes, action='trial', reviewed=before)
        changes['Cargo.toml'] = (b'new', b'new')
        compact_edit.apply(self.app, self.authority, changes, action='trial', reviewed=before)
        self.assertEqual((self.app / 'Cargo.lock').read_bytes(), b'lock')
        self.assertLess((self.authority / compact_edit.JOURNAL).stat().st_size, 1024)

    def test_executable_tools_need_a_matching_refusal_and_separate_grant(self):
        from types import SimpleNamespace
        from tools.build_snapshot import canonical
        from tools.dev_workflow import compact_session as session
        from unittest.mock import Mock
        driver = object.__new__(session.Session)
        driver.ws, driver.home, driver.connection = self.home, self.authority, Mock()
        driver.installation = {'backend': 'linux'}
        driver.unchanged, driver.check = None, Mock()
        driver.view = SimpleNamespace(recipe='reviewed', pins=self.pins,
            descriptor={'dependencyInputs': {'executableInputs': ['macro']}})
        chose = {'tool': 'macro'}
        selection = digest(canonical(chose))
        refused = {'executionApproved': False, 'trustedRecipe': 'reviewed', 'source': 'wrong',
                   'request': {'identity': selection, 'specification': chose}}
        driver.connection.call.return_value = refused
        driver.ask = Mock(return_value=False)
        def run(*args, **kwargs):
            kwargs['observe_identity']('reviewed', 'exact')
            if not kwargs['executable_approval']:
                raise DevError('guest-build-failed-last-deployment-retained')
            return {'source': 'exact', 'recipe': 'reviewed', 'executableApproval': selection}
        with patch.object(session.build_client, 'run', side_effect=run):
            with self.assertRaisesRegex(DevError, 'no longer matches'):
                driver.run_compiler(None, None)
            driver.ask.assert_not_called()
            refused['source'] = 'exact'
            with self.assertRaisesRegex(DevError, 'approval-required'):
                driver.run_compiler(None, None)
            self.assertEqual(driver.ask.call_args.args[0]['scope'], 'build-tools')
            driver.ask.return_value = True
            self.assertEqual(driver.run_compiler(None, None)['executableApproval'], selection)
